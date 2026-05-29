#!/usr/bin/env python3
"""
Signal extraction agent: transcript/research → causal maps + conviction scores.

Rules-based (transparent) NLP using regex + keyword patterns.
Optional: install spacy + en_core_web_sm for richer NER.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import yfinance as yf

logger = logging.getLogger(__name__)

# Tickers we recognize (portfolio + dashboard universe + common macro proxies)
DEFAULT_TICKERS: Set[str] = {
    "IONQ", "QBTS", "RGTI", "QUBT", "IBM",
    "NVDA", "AMD", "MU", "AVGO", "MRVL", "TSM", "INTC",
    "WDC", "STX", "PSTG", "NTAP",
    "VST", "NEE", "CEG", "NRG", "ETN",
    "COIN", "MSTR", "HOOD", "MARA", "CLSK",
    "GLD", "USO", "XLE", "TLT", "UUP",
    "SMH", "BTC-USD", "ETH-USD",
}

TICKER_NAMES: Dict[str, str] = {
    "MRVL": "Marvell Technology",
    "MU": "Micron Technology",
    "VST": "Vistra Energy",
    "INTC": "Intel",
    "NVDA": "NVIDIA",
    "AMD": "AMD",
    "IONQ": "IonQ",
    "CEG": "Constellation Energy",
    "NRG": "NRG Energy",
    "NEE": "NextEra Energy",
    "DUK": "Duke Energy",
    "USO": "US Oil Fund",
    "XLE": "Energy Select SPDR",
    "SMH": "Semiconductor ETF",
    "COIN": "Coinbase",
    "MSTR": "MicroStrategy",
    "ETN": "Eaton",
    "CAT": "Caterpillar",
    "BTC-USD": "Bitcoin",
    "ETH-USD": "Ethereum",
}

# Theme → tradeable Yahoo Finance symbols (long / short / watch)
OPPORTUNITY_THEME_STOCKS: Dict[str, Dict[str, Any]] = {
    "oil_stocks_vs_companies": {
        "theme": "Oil inventory vs energy equities",
        "action": "Long USO / fade XLE on inventory draw vs equity hope",
        "stocks": [("USO", "long"), ("XLE", "short")],
    },
    "chips_vs_industrials": {
        "theme": "Semis extended vs industrial weakness",
        "action": "Trim SMH exposure; rotate to defensive power",
        "stocks": [("SMH", "trim"), ("VST", "long"), ("CEG", "long")],
    },
    "ai_capex_vs_energy_capacity": {
        "theme": "AI capex vs grid capacity",
        "action": "Long power IPPs — grid is the binding constraint",
        "stocks": [("VST", "long"), ("NRG", "long"), ("NEE", "long"), ("CEG", "long")],
    },
    "price_vs_fundamentals": {
        "theme": "Price vs fundamentals gap",
        "action": "Pair trade: long reality, fade hope",
        "stocks": [("USO", "long"), ("XLE", "short")],
    },
    "ipp_power": {
        "theme": "Independent power / grid buildout",
        "action": "Accumulate IPPs on grid stress + power contract signings",
        "stocks": [("VST", "long"), ("CEG", "long"), ("NRG", "long"), ("DUK", "long"), ("NEE", "long")],
    },
    "crypto_rails": {
        "theme": "Crypto financial rails / agent payments",
        "action": "Scale into onchain rails before agent-payment handoff",
        "stocks": [("COIN", "long"), ("MSTR", "long"), ("BTC-USD", "long"), ("ETH-USD", "long")],
    },
    "interconnect_platform": {
        "theme": "Optical interconnect platform",
        "action": "Buy MRVL — platform moat vs memory commodity",
        "stocks": [("MRVL", "long")],
    },
    "cpu_optical": {
        "theme": "CPU + optical demand surprise",
        "action": "Scale INTC on demand vs supply mismatch",
        "stocks": [("INTC", "long"), ("MRVL", "long")],
    },
}

MACRO_ALIASES = {
    "oil_inventory_draw": [
        r"inventor(?:y|ies)\s+(?:fell|drop(?:ped)?|declin(?:ed|e))\s+([\d.]+)\s*million",
        r"crude inventories fell\s+([\d.]+)",
        r"inventory draw\s+([\d.]+)",
    ],
    "fed_repriced": [
        r"fed\s+(?:repriced|hawkish).*?(\d+)\s*(?:bps|basis points)",
        r"(\d+)\s*(?:bps|basis points)\s+hawkish",
    ],
    "long_rates_move": [
        r"(?:long|10[- ]?year).*?(\d+)\s*(?:bps|basis points)\s+(?:up|higher)",
        r"rates.*?(\d+)\s*(?:bps|basis points)\s+up",
    ],
    "inflation_signal": [
        r"CPI\s+(?:trending|heading|toward)\s+([\d.]+%?)",
        r"inflation\s+(?:at|near|toward)\s+([\d.]+%?)",
    ],
    "geopolitical": [
        r"(Strait of Hormuz[^.]*)",
        r"(blockade[^.]*)",
        r"(geopolitical[^.]*)",
    ],
}

BEARISH_KEYWORDS = [
    "efficiency", "improving", "less memory", "cost ceiling", "too high",
    "chinese", "competition", "price cut", "guidance miss", "delay", "delays",
    "demand destruction", "overbought", "bubble", "euphoria", "crowded",
]

BULLISH_KEYWORDS = [
    "bottleneck", "moat", "accelerating", "capex", "defensible", "optical",
    "interconnect", "yield", "accumulate", "buy", "intact", "holding",
]

DIVERGENCE_PATTERNS = [
    {
        "name": "oil_stocks_vs_companies",
        "price_re": r"XLE\s+(?:up|\+)\s*([\d.]+)%",
        "ops_re": r"inventor(?:y|ies)\s+(?:fell|draw).*?([\d.]+)\s*million",
        "implication": "stocks rallying on hope, reality diverging",
        "trade": "short XLE >15%, long USO",
    },
    {
        "name": "chips_vs_industrials",
        "price_re": r"SMH\s+(?:up|\+)\s*([\d.]+)%",
        "ops_re": r"(?:machinery orders down|construction down|industrial.*?down)",
        "implication": "supply chain weakness not yet priced in semis",
        "trade": "trim SMH, accumulate Vistra",
    },
    {
        "name": "ai_capex_vs_energy_capacity",
        "price_re": r"(?:AI|hyperscaler).*?(?:rally|contracts|\$[\d.]+T)",
        "ops_re": r"grid\s+(?:stressed|capacity|already stressed)",
        "implication": "contracts signed but delivery timeline at risk",
        "trade": "position for delays; favor IPPs over pure AI beta",
    },
]

TICKER_THESIS_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "MU": {
        "prior_conviction": 85,
        "thesis": "HBM memory = bottleneck for AI inference",
        "what_drove_move": [
            "AI inference exploding (token growth parabolic)",
            "HBM memory became critical bottleneck",
            "Multiple expansion + capacity constraint",
        ],
        "conditions_must_stay_true": [
            "Memory demand stays parabolic despite costs",
            "Chinese competition doesn't steal share",
            "Vera Rubin cycle starts by Q4 2026",
        ],
        "breaking_keywords": {
            "efficiency": ("Model efficiency improving", "Less memory per query", "HIGH", "Already happening"),
            "chinese": ("Chinese memory supply coming online", "Price competition in 2026-2027", "HIGH", "2-3 quarters out"),
            "cost": ("Customers hitting cost ceiling", "Demand destruction possible", "MEDIUM", "Already visible in enterprise"),
            "vera rubin": ("Vera Rubin delays extending", "Revenue cycle delayed", "MEDIUM", "Q4 2026 at earliest"),
        },
        "early_warning_signals": [
            "Q2 guidance miss on pricing power",
            "Announcement of price cuts",
            "Chinese vendor announcement of competitive product",
            "Vera Rubin construction delays",
            "Customer commentary on cost reduction initiatives",
        ],
        "recommended_action": "TRIM 25% now, stop-loss $55, re-evaluate if breaks $48",
    },
    "MRVL": {
        "prior_conviction": 70,
        "thesis": "Optical/interconnect = platform moat (not commodity like memory)",
        "what_drove_move": [
            "Nvidia needs custom interconnect",
            "Design cycle (12-18mo) = defensible moat",
            "Data center capex still accelerating",
        ],
        "conditions_must_stay_true": [
            "Nvidia stays #1 (spends on interconnect)",
            "Data center capex doesn't freeze",
            "Design cycles don't speed up materially",
        ],
        "breaking_keywords": {
            "cut capex": ("Nvidia cuts interconnect capex", "Optical demand slows", "HIGH", "Next 1-2 quarters"),
            "amd": ("Nvidia shifting to AMD designs", "Share loss at hyperscaler", "MEDIUM", "6-12 months"),
        },
        "early_warning_signals": [
            "Q2 customer commentary on interconnect spend",
            "Hyperscaler capex freeze headlines",
        ],
        "recommended_action": "BUY <$68 this week, target $85, stop $60",
    },
    "VST": {
        "prior_conviction": 70,
        "stable_prior": True,
        "thesis": "Defensive hedge if growth stalls (IPP yields + structural power demand)",
        "what_drove_move": [
            "De-correlated from AI sentiment",
            "7-8% yield floor even if AI stalls",
            "Long-term power demand intact",
        ],
        "conditions_must_stay_true": [
            "Power demand stays elevated",
            "Rates don't spike >6%",
            "Utility regulations stay favorable",
        ],
        "breaking_keywords": {
            "regulation": ("Utility regulations turn hostile", "Yield compression", "MEDIUM", "Policy cycle"),
        },
        "early_warning_signals": [
            "Grid reliability deterioration reports",
            "Midwest transmission permit delays",
        ],
        "recommended_action": "ACCUMULATE 2-3% of portfolio over 4 weeks",
    },
}


class SignalExtractionAgent:
    """
    Extract structured trading signals, causal maps, and conviction scores
    from unstructured research text.
    """

    def __init__(self, db_path: Optional[Union[str, Path]] = None):
        if db_path is None:
            root = Path(__file__).resolve().parents[2]
            db_path = root / "data" / "market.db"
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.known_tickers = set(DEFAULT_TICKERS)
        self._init_database()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_database(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conviction_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    date TEXT NOT NULL,
                    conviction INTEGER NOT NULL,
                    change_amount INTEGER,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE (ticker, date)
                );
                CREATE TABLE IF NOT EXISTS causal_maps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    date TEXT NOT NULL,
                    map_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE (ticker, date)
                );
                CREATE TABLE IF NOT EXISTS signals_raw (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_utc TEXT NOT NULL,
                    signal_type TEXT,
                    ticker TEXT,
                    source_text TEXT,
                    sentiment TEXT,
                    confidence REAL,
                    payload_json TEXT
                );
                CREATE TABLE IF NOT EXISTS divergences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    name TEXT NOT NULL,
                    pattern TEXT,
                    confidence REAL,
                    timeline TEXT,
                    payload_json TEXT,
                    UNIQUE (date, name)
                );
                CREATE TABLE IF NOT EXISTS agent_outputs (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload_json TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transcript_ingests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    created_at_utc TEXT NOT NULL,
                    completed_at_utc TEXT
                );
                CREATE TABLE IF NOT EXISTS ticker_research (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    ingest_id INTEGER NOT NULL,
                    conviction INTEGER NOT NULL,
                    change_amount INTEGER,
                    action TEXT,
                    status TEXT,
                    source_excerpt TEXT,
                    causal_map_json TEXT,
                    watch_for_json TEXT,
                    next_catalyst TEXT,
                    signals_json TEXT,
                    updated_at_utc TEXT NOT NULL,
                    FOREIGN KEY (ingest_id) REFERENCES transcript_ingests(id)
                );
                CREATE INDEX IF NOT EXISTS idx_ticker_research_ticker
                    ON ticker_research (ticker, updated_at_utc DESC);
                CREATE TABLE IF NOT EXISTS macro_risk_flags (
                    slug TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    impact TEXT,
                    source_json TEXT,
                    first_flagged_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS narrative_snapshots (
                    narrative_id TEXT NOT NULL,
                    confidence INTEGER NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    PRIMARY KEY (narrative_id, recorded_at_utc)
                );
                """
            )
        self._ensure_thesis_status_column()

    def _ensure_thesis_status_column(self) -> None:
        with self._connect() as conn:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(ticker_research)")}
            if "thesis_status" not in cols:
                conn.execute("ALTER TABLE ticker_research ADD COLUMN thesis_status TEXT")

    THESIS_STATUS_LABELS: Dict[str, str] = {
        "intact": "Intact",
        "weakening": "Weakening",
        "broken": "Broken",
        "watch": "Watch",
        "opportunity": "Opportunity",
    }

    THESIS_STATUS_RANK: Dict[str, int] = {
        "broken": 0,
        "weakening": 1,
        "watch": 2,
        "opportunity": 3,
        "intact": 4,
    }

    def save_latest_dashboard(self, payload: Dict[str, Any]) -> None:
        """Persist latest agent dashboard JSON (single row, id=1)."""
        ts = self._utc_now()
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO agent_outputs (id, payload_json, updated_at_utc)
                    VALUES (1, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        updated_at_utc = excluded.updated_at_utc
                    """,
                    (json.dumps(payload, default=str), ts),
                )
        except Exception:
            logger.exception("Failed saving latest agent dashboard")

    def get_latest_dashboard(self) -> Optional[Dict[str, Any]]:
        """Load most recent agent dashboard output."""
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT payload_json FROM agent_outputs WHERE id = 1"
                ).fetchone()
            if not row:
                return None
            return json.loads(row["payload_json"])
        except Exception:
            logger.exception("Failed loading latest agent dashboard")
            return None

    def queue_transcript(self, text: str) -> int:
        """Store transcript for background processing; returns ingest id."""
        ts = self._utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO transcript_ingests (text, status, created_at_utc)
                VALUES (?, 'pending', ?)
                """,
                (text.strip(), ts),
            )
            return int(cur.lastrowid)

    def get_ingest_status(self, ingest_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, status, error, created_at_utc, completed_at_utc,
                       LENGTH(text) AS char_count
                FROM transcript_ingests WHERE id = ?
                """,
                (ingest_id,),
            ).fetchone()
        if not row:
            return None
        tickers = self.get_research_for_ingest(ingest_id)
        return {
            "ingest_id": row["id"],
            "status": row["status"],
            "error": row["error"],
            "created_at": row["created_at_utc"],
            "completed_at": row["completed_at_utc"],
            "char_count": row["char_count"],
            "tickers": list(tickers.keys()),
        }

    def get_research_for_ingest(self, ingest_id: int) -> Dict[str, Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT tr.*, ti.created_at_utc AS ingested_at
                FROM ticker_research tr
                JOIN transcript_ingests ti ON ti.id = tr.ingest_id
                WHERE tr.ingest_id = ?
                ORDER BY tr.ticker
                """,
                (ingest_id,),
            ).fetchall()
        return {row["ticker"]: self._row_to_research(row) for row in rows}

    def get_all_ticker_research(self) -> Dict[str, Dict[str, Any]]:
        """Latest research note per ticker (from most recent ingest touching that ticker)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT tr.*, ti.created_at_utc AS ingested_at
                FROM ticker_research tr
                JOIN transcript_ingests ti ON ti.id = tr.ingest_id
                WHERE tr.id IN (
                    SELECT MAX(id) FROM ticker_research GROUP BY ticker
                )
                ORDER BY tr.ticker
                """
            ).fetchall()
        return {row["ticker"]: self._row_to_research(row) for row in rows}

    def get_ticker_research(self, ticker: str) -> Optional[Dict[str, Any]]:
        ticker = ticker.upper()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT tr.*, ti.created_at_utc AS ingested_at, ti.text AS full_source
                FROM ticker_research tr
                JOIN transcript_ingests ti ON ti.id = tr.ingest_id
                WHERE tr.ticker = ?
                ORDER BY tr.updated_at_utc DESC, tr.id DESC
                LIMIT 1
                """,
                (ticker,),
            ).fetchone()
        if not row:
            return None
        data = self._row_to_research(row)
        data["full_source"] = row["full_source"]
        return data

    def run_ingest(self, ingest_id: int) -> Dict[str, Any]:
        """Process a queued transcript (background worker entry point)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT text, status FROM transcript_ingests WHERE id = ?",
                (ingest_id,),
            ).fetchone()
        if not row:
            return {"error": "ingest not found", "ingest_id": ingest_id}
        if row["status"] == "done":
            return self.get_research_for_ingest(ingest_id)

        ts = self._utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE transcript_ingests SET status = 'processing' WHERE id = ?",
                (ingest_id,),
            )

        try:
            result = self.ingest_transcript(row["text"], ingest_id=ingest_id)
            if result.get("error"):
                with self._connect() as conn:
                    conn.execute(
                        """
                        UPDATE transcript_ingests
                        SET status = 'error', error = ?, completed_at_utc = ?
                        WHERE id = ?
                        """,
                        (result["error"], ts, ingest_id),
                    )
                return result

            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE transcript_ingests
                    SET status = 'done', completed_at_utc = ?
                    WHERE id = ?
                    """,
                    (self._utc_now(), ingest_id),
                )
            result["ingest_id"] = ingest_id
            return result
        except Exception as exc:
            logger.exception("run_ingest failed for id=%s", ingest_id)
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE transcript_ingests
                    SET status = 'error', error = ?, completed_at_utc = ?
                    WHERE id = ?
                    """,
                    (str(exc), self._utc_now(), ingest_id),
                )
            return {"error": str(exc), "ingest_id": ingest_id}

    @staticmethod
    def _row_to_research(row: sqlite3.Row) -> Dict[str, Any]:
        causal_map = json.loads(row["causal_map_json"]) if row["causal_map_json"] else {}
        watch_for = json.loads(row["watch_for_json"]) if row["watch_for_json"] else []
        signals = json.loads(row["signals_json"]) if row["signals_json"] else []
        return {
            "ticker": row["ticker"],
            "conviction": row["conviction"],
            "change": row["change_amount"] or 0,
            "action": row["action"],
            "status": row["status"],
            "source_excerpt": row["source_excerpt"],
            "ingest_id": row["ingest_id"],
            "ingested_at": row["ingested_at"],
            "updated_at": row["updated_at_utc"],
            "causal_map": causal_map,
            "watch_for": watch_for,
            "next_catalyst": row["next_catalyst"],
            "signals": signals,
            "thesis": causal_map.get("thesis"),
        }

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _today() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def _find_tickers(self, text: str) -> Set[str]:
        found: Set[str] = set()
        upper = text.upper()
        for t in self.known_tickers:
            if re.search(rf"\b{re.escape(t)}\b", upper):
                found.add(t)
        # $TICKER style
        for m in re.finditer(r"\$([A-Z]{1,5})\b", upper):
            sym = m.group(1)
            if sym in self.known_tickers:
                found.add(sym)
        return found

    def extract_signals(self, text: str) -> List[Dict[str, Any]]:
        """Parse text for tradable signals (tickers, macro, fundamentals)."""
        signals: List[Dict[str, Any]] = []
        text_lower = text.lower()
        tickers = self._find_tickers(text)

        for ticker in tickers:
            ctx = self._sentence_context(text, ticker)
            ctx_lower = ctx.lower()
            bear = sum(1 for k in BEARISH_KEYWORDS if k in ctx_lower)
            bull = sum(1 for k in BULLISH_KEYWORDS if k in ctx_lower)
            if bear > bull:
                sentiment = "BEARISH"
                confidence = min(0.95, 0.5 + bear * 0.08)
            elif bull > bear:
                sentiment = "BULLISH"
                confidence = min(0.95, 0.5 + bull * 0.08)
            else:
                sentiment = "NEUTRAL"
                confidence = 0.55

            signal_type = self._infer_signal_type(ctx_lower, ticker)
            time_sensitivity = "HIGH" if bear >= 2 or bull >= 2 else "MEDIUM"
            if "critical" in ctx_lower or "this week" in ctx_lower:
                time_sensitivity = "CRITICAL"

            data_point = self._first_number(ctx)
            signals.append(
                {
                    "ticker": ticker,
                    "signal_type": signal_type,
                    "source_text": ctx[:500],
                    "sentiment": sentiment,
                    "time_sensitivity": time_sensitivity,
                    "data_point": data_point,
                    "confidence": round(confidence, 2),
                }
            )

        # Macro-only signals
        macro = self.extract_macro(text)
        if macro.get("oil_inventory_draw") is not None:
            signals.append(
                {
                    "ticker": None,
                    "signal_type": "OIL_INVENTORY_DRAW",
                    "source_text": self._first_match(text, MACRO_ALIASES["oil_inventory_draw"]) or "",
                    "sentiment": "BEARISH_FOR_GROWTH",
                    "time_sensitivity": "CRITICAL",
                    "data_point": macro["oil_inventory_draw"],
                    "confidence": 0.95,
                }
            )
        if macro.get("geopolitical"):
            signals.append(
                {
                    "ticker": None,
                    "signal_type": "GEOPOLITICAL",
                    "source_text": macro["geopolitical"],
                    "sentiment": "RISK_OFF",
                    "time_sensitivity": "HIGH",
                    "data_point": 0.0,
                    "confidence": 0.7,
                }
            )

        return signals

    def extract_technicals(self, text: str) -> Dict[str, Dict[str, Any]]:
        """Extract RSI, MACD, MA mentions per ticker."""
        out: Dict[str, Dict[str, Any]] = {}
        tickers = self._find_tickers(text)
        for ticker in tickers:
            ctx = self._sentence_context(text, ticker).lower()
            tech: Dict[str, Any] = {}
            rsi_m = re.search(r"rsi\s*[:=]?\s*([\d.]+)", ctx, re.I)
            if rsi_m:
                tech["rsi"] = float(rsi_m.group(1))
            if "macd" in ctx:
                tech["macd"] = "BULLISH" if "bullish" in ctx else "BEARISH" if "bearish" in ctx else "NEUTRAL"
            if "golden cross" in ctx or "sma50" in ctx:
                tech["ma_cross"] = "GOLDEN_CROSS"
            if "death cross" in ctx:
                tech["ma_cross"] = "DEATH_CROSS"
            if "overbought" in ctx:
                tech["rsi_state"] = "OVERBOUGHT"
            if "oversold" in ctx:
                tech["rsi_state"] = "OVERSOLD"
            if tech:
                out[ticker] = tech
        return out

    def extract_macro(self, text: str) -> Dict[str, Any]:
        """Extract macro variables from text."""
        macro: Dict[str, Any] = {}
        lower = text.lower()

        for key, patterns in MACRO_ALIASES.items():
            for pat in patterns:
                m = re.search(pat, lower, re.I)
                if not m:
                    continue
                if key in ("geopolitical", "inflation_signal"):
                    macro[key] = m.group(1).strip()
                else:
                    try:
                        macro[key] = float(m.group(1))
                    except (ValueError, IndexError):
                        macro[key] = m.group(0)
                break

        if "fed" in lower and "hawkish" in lower and "fed_repriced" not in macro:
            macro["fed_repriced"] = 100
        if "grid" in lower and ("stressed" in lower or "capacity" in lower):
            macro["grid_stressed"] = True
        if "industrial" in lower and "down" in lower:
            macro["industrial_momentum"] = "DOWN"

        return macro

    def extract_divergences(self, text: str) -> List[Dict[str, Any]]:
        """Find price vs operational reality divergences."""
        divergences: List[Dict[str, Any]] = []
        lower = text.lower()

        for spec in DIVERGENCE_PATTERNS:
            price_m = re.search(spec["price_re"], text, re.I)
            ops_m = re.search(spec["ops_re"], lower, re.I)
            if price_m or ops_m:
                pattern = spec.get("implication", "")
                if price_m:
                    pattern = f"Price signal: {price_m.group(0)}"
                if ops_m:
                    pattern += f" | Ops: {ops_m.group(0)}"
                divergences.append(
                    {
                        "name": spec["name"],
                        "pattern": pattern.strip(" |"),
                        "operational_signal": ops_m.group(0) if ops_m else "",
                        "implication": spec["implication"],
                        "trade_opportunity": spec["trade"],
                        "confidence": 0.80 if price_m and ops_m else 0.65,
                        "timeline": "2-4 weeks" if "oil" in spec["name"] else "4-8 weeks",
                    }
                )

        # Generic divergence phrases
        if re.search(r"stocks?\s+up.*fundamentals?\s+weak", lower):
            divergences.append(
                {
                    "name": "price_vs_fundamentals",
                    "pattern": "Stocks up but fundamentals weak",
                    "operational_signal": "",
                    "implication": "price vs reality gap widening",
                    "trade_opportunity": "fade rally, buy operational reality",
                    "confidence": 0.75,
                    "timeline": "2-4 weeks",
                }
            )

        return divergences

    def build_causal_map(
        self, ticker: str, signals: List[Dict[str, Any]], macro: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Build conviction map for a single position."""
        ticker = ticker.upper()
        template = TICKER_THESIS_TEMPLATES.get(ticker, {})
        text_blob = " ".join(
            s.get("source_text", "") for s in signals if s.get("ticker") == ticker
        ).lower()

        breaking: List[Dict[str, str]] = []
        for kw, (sig, impact, severity, timeline) in template.get("breaking_keywords", {}).items():
            if kw in text_blob:
                breaking.append(
                    {
                        "signal": sig,
                        "impact": impact,
                        "severity": severity,
                        "timeline": timeline,
                    }
                )

        # Supplement with extracted bearish signals only if no template breaks
        if not breaking:
            for s in signals:
                if s.get("ticker") != ticker or s.get("sentiment") != "BEARISH":
                    continue
                breaking.append(
                    {
                        "signal": s.get("signal_type", "BEARISH_SIGNAL"),
                        "impact": s.get("source_text", "")[:120],
                        "severity": "HIGH" if s.get("time_sensitivity") == "CRITICAL" else "MEDIUM",
                        "timeline": "Near-term",
                    }
                )

        seen: Dict[str, Dict[str, str]] = {}
        severity_rank = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
        for b in breaking:
            key = b["signal"]
            if key not in seen or severity_rank.get(b["severity"], 0) > severity_rank.get(seen[key]["severity"], 0):
                seen[key] = b
        unique_breaking = list(seen.values())

        causal_map = {
            "ticker": ticker,
            "thesis": template.get("thesis", f"Thesis for {ticker} (auto-generated from research)"),
            "what_drove_move": template.get("what_drove_move", []),
            "conditions_must_stay_true": template.get("conditions_must_stay_true", []),
            "signals_breaking_thesis": unique_breaking,
            "early_warning_signals": template.get("early_warning_signals", []),
            "macro_context": {k: v for k, v in macro.items() if v is not None},
            "recommended_action": template.get("recommended_action", "HOLD — review weekly"),
        }

        prev = self._previous_conviction(ticker)
        if prev is None:
            prev = template.get("prior_conviction")
        causal_map["_prior_conviction"] = prev
        causal_map["_stable_prior"] = template.get("stable_prior", False)
        score = self.score_conviction(causal_map)
        if prev is None:
            prev = score
        del causal_map["_prior_conviction"]
        del causal_map["_stable_prior"]
        causal_map["current_conviction"] = {
            "score": score,
            "reasoning": self._conviction_reasoning(causal_map, score),
            "changed_from": prev,
            "change": score - prev,
            "change_date": self._today(),
        }
        return causal_map

    def score_conviction(self, causal_map: Dict[str, Any]) -> int:
        """
        Rules-based conviction score 0-100.
        Penalties for thesis breaks; stable boost when thesis intact.
        """
        breaking = causal_map.get("signals_breaking_thesis") or []
        prior = causal_map.get("_prior_conviction")

        if not breaking:
            base = prior if prior is not None else 75
            if causal_map.get("_stable_prior"):
                return int(base)
            return int(min(100, base + 15))

        score = 100
        severity_penalty = {"HIGH": 15, "MEDIUM": 10, "LOW": 5}
        for b in breaking:
            score -= severity_penalty.get(str(b.get("severity", "MEDIUM")).upper(), 10)

        if len(breaking) >= 3:
            score = min(score, 45)

        return int(max(0, min(100, score)))

    def build_conviction_scorecard(
        self,
        positions: List[str],
        all_signals: List[Dict[str, Any]],
        macro: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Score each portfolio position; flag conviction changes."""
        macro = macro or {}
        scorecard: Dict[str, Dict[str, Any]] = {}

        for ticker in positions:
            ticker = ticker.upper()
            cmap = self.build_causal_map(ticker, all_signals, macro)
            conv = cmap["current_conviction"]
            score = conv["score"]
            change = conv.get("change", 0)
            self.update_conviction_history(ticker, score)

            if change <= -20:
                status = "DETERIORATING"
            elif change >= 20:
                status = "IMPROVING"
            elif abs(change) <= 5:
                status = "STABLE"
            else:
                status = "SHIFTING"

            action = self._action_from_score(score, change, ticker)
            scorecard[ticker] = {
                "conviction": score,
                "change": change,
                "status": status,
                "action": action,
                "causal_map": cmap,
            }

        return scorecard

    def output_for_dashboard(
        self,
        causal_maps: Dict[str, Dict[str, Any]],
        divergences: List[Dict[str, Any]],
        conviction: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Format agent output for dashboard consumption."""
        ts = self._utc_now()
        regime_conviction = 92
        if conviction:
            regime_conviction = int(sum(v["conviction"] for v in conviction.values()) / len(conviction))

        positions_out: Dict[str, Any] = {}
        for ticker, data in conviction.items():
            cmap = data.get("causal_map") or causal_maps.get(ticker, {})
            positions_out[ticker] = {
                "conviction": data["conviction"],
                "change": data["change"],
                "action": data["action"],
                "status": data["status"],
                "causal_map": cmap,
                "next_catalyst": self._next_catalyst(ticker),
                "watch_for": (cmap.get("early_warning_signals") or [])[:3],
            }

        opportunities = self._rank_opportunities(conviction)
        div_out = [
            {
                "name": d["name"],
                "conviction": int((d.get("confidence") or 0.7) * 100),
                "timeline": d.get("timeline", "2-4 weeks"),
                "pattern": d.get("pattern"),
                "trade_opportunity": d.get("trade_opportunity"),
            }
            for d in divergences
        ]

        return {
            "timestamp": ts,
            "regime": {
                "name": "Buildout Bottleneck",
                "conviction": regime_conviction,
                "system_health": {
                    "grid_capacity": "RED" if any("grid" in str(c).lower() for c in causal_maps.values()) else "YELLOW",
                    "industrial_backbone": "RED",
                    "oil_critical": "RED",
                    "supply_delays": "YELLOW",
                },
                "shift_probability": max(5, min(40, len(divergences) * 5)),
            },
            "positions": positions_out,
            "opportunities": opportunities,
            "divergences": div_out,
            "early_warnings": self._early_warnings(causal_maps, divergences),
        }

    def update_conviction_history(self, ticker: str, conviction_score: int) -> None:
        """Persist conviction score and day-over-day change."""
        ticker = ticker.upper()
        today = self._today()
        prev = self._previous_conviction(ticker)
        change = conviction_score - prev if prev is not None else 0
        created = self._utc_now()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conviction_history (ticker, date, conviction, change_amount, created_at_utc)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ticker, date) DO UPDATE SET
                    conviction = excluded.conviction,
                    change_amount = excluded.change_amount,
                    created_at_utc = excluded.created_at_utc
                """,
                (ticker, today, conviction_score, change, created),
            )

    def ingest_transcript(self, text: str, ingest_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Main entry: parse transcript → signals, maps, divergences → dashboard JSON.
        """
        if not text or not text.strip():
            logger.warning("Empty transcript ingested")
            return {"error": "empty transcript", "timestamp": self._utc_now()}

        logger.info("Ingesting transcript (%d chars)", len(text))
        signals = self.extract_signals(text)
        technicals = self.extract_technicals(text)
        macro = self.extract_macro(text)
        divergences = self.extract_divergences(text)

        tickers = sorted({s["ticker"] for s in signals if s.get("ticker")})
        if not tickers:
            tickers = sorted(self._find_tickers(text))

        # Default portfolio if mentioned in templates
        portfolio = [t for t in ["MU", "MRVL", "VST"] if t in tickers or t in text.upper()]
        if not portfolio:
            portfolio = tickers[:5] or list(TICKER_THESIS_TEMPLATES.keys())[:3]

        causal_maps = {
            t: self.build_causal_map(t, signals, macro) for t in portfolio
        }
        conviction = self.build_conviction_scorecard(portfolio, signals, macro)
        dashboard = self.output_for_dashboard(causal_maps, divergences, conviction)

        self._persist_ingest(signals, divergences, causal_maps)
        self.save_latest_dashboard(dashboard)
        if ingest_id is not None:
            self._persist_ticker_research(ingest_id, text, dashboard, signals)
        dashboard["signals"] = signals
        dashboard["technicals"] = technicals
        dashboard["causal_maps"] = causal_maps
        return dashboard

    def _persist_ticker_research(
        self,
        ingest_id: int,
        text: str,
        dashboard: Dict[str, Any],
        signals: List[Dict[str, Any]],
    ) -> None:
        """Save per-ticker conviction + source excerpt linked to transcript ingest."""
        ts = self._utc_now()
        positions = dashboard.get("positions") or {}
        try:
            with self._connect() as conn:
                for ticker, pos in positions.items():
                    ticker_signals = [s for s in signals if s.get("ticker") == ticker]
                    excerpt = self._sentence_context(text, ticker).strip()[:1200]
                    if not excerpt and ticker_signals:
                        excerpt = (ticker_signals[0].get("source_text") or "")[:1200]

                    thesis_status = self._map_thesis_status(
                        {
                            "conviction": pos.get("conviction", 0),
                            "action": pos.get("action"),
                            "status": pos.get("status"),
                            "causal_map": pos.get("causal_map") or {},
                        }
                    )

                    conn.execute(
                        """
                        INSERT INTO ticker_research (
                            ticker, ingest_id, conviction, change_amount, action, status,
                            thesis_status, source_excerpt, causal_map_json, watch_for_json,
                            next_catalyst, signals_json, updated_at_utc
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ticker,
                            ingest_id,
                            pos.get("conviction", 0),
                            pos.get("change", 0),
                            pos.get("action"),
                            pos.get("status"),
                            thesis_status,
                            excerpt,
                            json.dumps(pos.get("causal_map") or {}, default=str),
                            json.dumps(pos.get("watch_for") or [], default=str),
                            pos.get("next_catalyst"),
                            json.dumps(ticker_signals, default=str),
                            ts,
                        ),
                    )
        except Exception:
            logger.exception("Failed persisting ticker research for ingest %s", ingest_id)

    # ── persistence & helpers ─────────────────────────────────────────

    def _persist_ingest(
        self,
        signals: List[Dict[str, Any]],
        divergences: List[Dict[str, Any]],
        causal_maps: Dict[str, Dict[str, Any]],
    ) -> None:
        ts = self._utc_now()
        today = self._today()
        try:
            with self._connect() as conn:
                for s in signals:
                    conn.execute(
                        """
                        INSERT INTO signals_raw
                        (timestamp_utc, signal_type, ticker, source_text, sentiment, confidence, payload_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ts,
                            s.get("signal_type"),
                            s.get("ticker"),
                            s.get("source_text"),
                            s.get("sentiment"),
                            s.get("confidence"),
                            json.dumps(s),
                        ),
                    )
                for d in divergences:
                    conn.execute(
                        """
                        INSERT INTO divergences (date, name, pattern, confidence, timeline, payload_json)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(date, name) DO UPDATE SET
                            pattern = excluded.pattern,
                            confidence = excluded.confidence,
                            timeline = excluded.timeline,
                            payload_json = excluded.payload_json
                        """,
                        (
                            today,
                            d.get("name"),
                            d.get("pattern"),
                            d.get("confidence"),
                            d.get("timeline"),
                            json.dumps(d),
                        ),
                    )
                for ticker, cmap in causal_maps.items():
                    conn.execute(
                        """
                        INSERT INTO causal_maps (ticker, date, map_json, created_at_utc)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(ticker, date) DO UPDATE SET
                            map_json = excluded.map_json,
                            created_at_utc = excluded.created_at_utc
                        """,
                        (ticker, today, json.dumps(cmap), ts),
                    )
        except Exception:
            logger.exception("Failed persisting ingest results")

    def _previous_conviction(self, ticker: str) -> Optional[int]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT conviction FROM conviction_history
                WHERE ticker = ? AND date < ?
                ORDER BY date DESC LIMIT 1
                """,
                (ticker.upper(), self._today()),
            ).fetchone()
        return int(row["conviction"]) if row else None

    @staticmethod
    def _sentence_context(text: str, ticker: str, window: int = 400) -> str:
        """Return nearby sentences mentioning ticker."""
        parts = []
        for m in re.finditer(rf"\b{re.escape(ticker)}\b", text, re.I):
            start = max(0, m.start() - window)
            end = min(len(text), m.end() + window)
            parts.append(text[start:end])
        return " ".join(parts) if parts else ""

    @staticmethod
    def _first_number(s: str) -> float:
        m = re.search(r"-?\d+\.?\d*|\d*\.\d+", s)
        if not m:
            return 0.0
        try:
            return float(m.group())
        except ValueError:
            return 0.0

    @staticmethod
    def _first_match(text: str, patterns: List[str]) -> Optional[str]:
        for pat in patterns:
            m = re.search(pat, text, re.I)
            if m:
                return m.group(0)
        return None

    @staticmethod
    def _infer_signal_type(ctx: str, ticker: str) -> str:
        if "efficiency" in ctx and ticker == "MU":
            return "EFFICIENCY_RISK"
        if "optical" in ctx or "interconnect" in ctx:
            return "INTERCONNECT_MOAT"
        if "yield" in ctx or "power" in ctx:
            return "DEFENSIVE_YIELD"
        if "overbought" in ctx or "rsi" in ctx:
            return "TECHNICAL_OVERBOUGHT"
        if "bottleneck" in ctx:
            return "BOTTLENECK_THESIS"
        return "RESEARCH_SIGNAL"

    @staticmethod
    def _conviction_reasoning(causal_map: Dict[str, Any], score: int) -> str:
        n_break = len(causal_map.get("signals_breaking_thesis") or [])
        n_cond = len(causal_map.get("conditions_must_stay_true") or [])
        return (
            f"{n_break} thesis break(s) detected; {n_cond} conditions tracked; "
            f"rules score = {score}/100"
        )

    @staticmethod
    def _action_from_score(score: int, change: int, ticker: str) -> str:
        if score >= 75 and change >= 0:
            return "BUY" if ticker == "MRVL" else "ACCUMULATE"
        if score >= 60:
            return "ACCUMULATE_SLOWLY" if ticker == "VST" else "HOLD"
        if score > 45:
            return "HOLD"
        return "TRIM"

    @staticmethod
    def _next_catalyst(ticker: str) -> str:
        return {"MU": "Q2 guidance (2 weeks)", "MRVL": "Q2 customer commentary", "VST": "Grid reliability reports"}.get(
            ticker, "Next earnings"
        )

    @staticmethod
    def _rank_opportunities(conviction: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        ranked = sorted(conviction.items(), key=lambda x: x[1]["conviction"], reverse=True)
        opps = []
        for i, (ticker, data) in enumerate(ranked, start=1):
            if data["conviction"] < 50:
                continue
            opps.append(
                {
                    "rank": i,
                    "ticker": ticker,
                    "conviction": data["conviction"],
                    "risk_reward": "5:1" if ticker == "MRVL" else "3:1" if ticker == "IONQ" else "2:1",
                    "why_now": data.get("causal_map", {}).get("thesis", ""),
                    "timing": "THIS_WEEK" if data["conviction"] >= 80 else "ACCUMULATE",
                    "entry": "<68" if ticker == "MRVL" else "scale in",
                    "target": "85" if ticker == "MRVL" else "TBD",
                    "stop": "60" if ticker == "MRVL" else "-15%",
                    "thesis_break": (data.get("causal_map", {}).get("early_warning_signals") or ["See causal map"])[0],
                }
            )
        return opps[:5]

    @staticmethod
    def _early_warnings(
        causal_maps: Dict[str, Dict[str, Any]], divergences: List[Dict[str, Any]]
    ) -> Dict[str, str]:
        warnings: Dict[str, str] = {}
        if any(d.get("name") == "oil_stocks_vs_companies" for d in divergences):
            warnings["oil_inventory"] = "CRITICAL"
        if any("industrial" in d.get("name", "") for d in divergences):
            warnings["industrial_momentum"] = "SELL_SIGNAL"
        if "MU" in causal_maps and causal_maps["MU"]["current_conviction"]["score"] < 50:
            warnings["memory_retail_flows"] = "EUPHORIA"
        warnings.setdefault("software_semis_correlation", "BREAKING")
        warnings.setdefault("hyperscaler_below_20ma", "WARNING")
        return warnings

    # ── Narrative Formation Engine ─────────────────────────────────────

    NARRATIVE_SPECS: List[Dict[str, Any]] = [
        {
            "id": "physical_buildout_bottleneck",
            "title": "AI infrastructure demand is outpacing physical grid expansion",
            "hierarchy": "root_cause",
            "keywords": ["grid", "buildout", "bottleneck", "12%", "gigawatt", "power grid", "multi-year delay"],
            "evidence": [
                "Data center pipeline in gigawatts tripled",
                "Only ~12% of $8T physical buildout complete",
                "US power grid stressed before largest spend years",
                "Multi-year delays across racks, cooling, substations",
            ],
            "beneficiaries": ["VST", "IPP Basket", "Utilities", "Industrial cooling", "Transformers", "Gas peakers"],
            "losers": ["AI-dependent software multiples", "Semis with delayed deployments"],
        },
        {
            "id": "energy_inventory_crisis",
            "title": "Energy inventories are drawing faster than markets are pricing",
            "hierarchy": "existential",
            "keywords": ["inventory", "crude", "barrels", "gasoline", "distillate", "hormuz", "oil"],
            "evidence": [
                "US crude inventories fell 17.8M barrels — largest draw since 1982",
                "Gasoline inventories lowest since 2014",
                "Distillate inventories lowest since 2003",
                "Strait of Hormuz disruption ongoing",
            ],
            "beneficiaries": ["USO", "XLE", "Energy infrastructure", "Defensive IPPs"],
            "losers": ["Growth multiples", "Rate-sensitive AI capex financings"],
        },
        {
            "id": "memory_trade_unwind",
            "title": "Memory bottleneck trade is crowding while platform moats widen elsewhere",
            "hierarchy": "downstream",
            "keywords": ["memory", "dram", "micron", "turboquant", "efficiency", "roundhill", "hbm"],
            "evidence": [
                "Model efficiency reducing memory intensity (TurboQuant)",
                "Roundhill DRAM ETF hit ~$10B AUM in two months",
                "Chinese memory supply threat on 2026-2027 horizon",
                "Memory lacks Nvidia-style platform moat",
            ],
            "beneficiaries": ["MRVL", "Optical/interconnect", "Platform semis"],
            "losers": ["MU", "Memory-heavy inference plays", "Retail-crowded DRAM"],
        },
        {
            "id": "industrial_divergence",
            "title": "Industrial backbone is cracking while AI semis make new highs",
            "hierarchy": "root_cause",
            "keywords": ["industrial", "machinery", "korea", "japan", "construction", "smh", "correlation"],
            "evidence": [
                "Korea construction + machinery sectors rolled over",
                "Japan machinery tracking Korea weakness",
                "World industrial index failed to confirm S&P highs",
                "Software vs semi correlation breakdown",
            ],
            "beneficiaries": ["Defensive IPPs", "VST", "Non-beta AI hedges"],
            "losers": ["SMH momentum", "Industrial-dependent buildout timelines"],
        },
        {
            "id": "financial_rails_handoff",
            "title": "Agentic AI is forcing a handoff to crypto financial rails",
            "hierarchy": "actionable",
            "keywords": ["ethereum", "bitcoin", "stablecoin", "coinbase", "circle", "agent", "tokenization"],
            "evidence": [
                "Google IO agent + token usage parabolic",
                "Coinbase onchain economy acceleration",
                "Stripe newsletter + stablecoin bill progress",
            ],
            "beneficiaries": ["BTC / ETH", "Circle", "Payment rails"],
            "losers": ["Legacy fintech multiples lagging agent economy"],
        },
    ]

    HIERARCHY_RANK: Dict[str, int] = {
        "existential": 5,
        "root_cause": 4,
        "actionable": 3,
        "downstream": 2,
        "watch": 1,
    }

    NARRATIVE_EXEC_SUMMARY: Dict[str, str] = {
        "physical_buildout_bottleneck": (
            "AI buildout is hitting physical bottlenecks before markets have fully priced them."
        ),
        "energy_inventory_crisis": (
            "Macro supply stress and inflation risk are building faster than markets reflect."
        ),
        "memory_trade_unwind": (
            "The crowded memory trade is fading while platform and interconnect names look stronger."
        ),
        "industrial_divergence": (
            "Industrial weakness is diverging from AI semis — a late-cycle warning sign."
        ),
        "financial_rails_handoff": (
            "Agentic AI is accelerating a shift toward crypto and onchain financial rails."
        ),
    }

    def build_narrative_engine(
        self,
        ingest_text: str,
        dashboard: Dict[str, Any],
        positions: List[Dict[str, Any]],
        macro_risks: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Detect emerging narratives, confidence evolution, and causal links."""
        lower = ingest_text.lower()
        narratives: List[Dict[str, Any]] = []

        for spec in self.NARRATIVE_SPECS:
            hits = [k for k in spec["keywords"] if k in lower]
            if len(hits) < 2:
                continue
            evidence = list(spec["evidence"])
            if dashboard.get("divergences"):
                for d in dashboard["divergences"][:2]:
                    pat = d.get("pattern") or d.get("name", "")
                    if pat and pat not in evidence:
                        evidence.append(pat[:100])
            confidence = min(95, 42 + len(hits) * 7 + len(evidence) * 3)
            delta = self._record_narrative_confidence(spec["id"], confidence)
            trend = "rising" if delta > 2 else "falling" if delta < -2 else "stable"
            why_now = self._narrative_why_now(spec, ingest_text, hits)

            narratives.append(
                {
                    "id": spec["id"],
                    "title": spec["title"],
                    "hierarchy": spec["hierarchy"],
                    "confidence": confidence,
                    "confidence_delta": delta,
                    "confidence_trend": trend,
                    "why_now": why_now,
                    "evidence": evidence[:6],
                    "beneficiaries": spec["beneficiaries"],
                    "losers": spec["losers"],
                    "linked_tickers": self._narrative_linked_tickers(spec, positions, opportunities),
                }
            )

        narratives.sort(key=lambda n: (self.HIERARCHY_RANK.get(n["hierarchy"], 0), n["confidence"]), reverse=True)
        primary = narratives[0] if narratives else None
        causal_chain = self._build_causal_chain(narratives, macro_risks, positions, opportunities)

        return {
            "primary_narrative": primary,
            "narratives": narratives[:5],
            "causal_chain": causal_chain,
            "regime": self._regime_snapshot(dashboard, narratives, macro_risks),
        }

    def _record_narrative_confidence(self, narrative_id: str, confidence: int) -> int:
        """Persist confidence snapshot; return delta vs previous reading."""
        ts = self._utc_now()
        prev: Optional[int] = None
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT confidence FROM narrative_snapshots
                    WHERE narrative_id = ?
                    ORDER BY recorded_at_utc DESC LIMIT 1
                    """,
                    (narrative_id,),
                ).fetchone()
                prev = int(row["confidence"]) if row else None
                conn.execute(
                    """
                    INSERT INTO narrative_snapshots (narrative_id, confidence, recorded_at_utc)
                    VALUES (?, ?, ?)
                    """,
                    (narrative_id, confidence, ts),
                )
        except Exception:
            logger.exception("Failed recording narrative confidence for %s", narrative_id)
        return confidence - prev if prev is not None else 0

    def _narrative_why_now(
        self, spec: Dict[str, Any], text: str, hits: List[str]
    ) -> str:
        """Generate inflection-focused 'why now' from transcript context."""
        nid = spec["id"]
        if nid == "physical_buildout_bottleneck":
            if "tripled" in text.lower() or "gigawatt" in text.lower():
                return (
                    "Hyperscaler power contracts and GW pipeline tripled while grid capacity "
                    "stress accelerated — physical delivery now lags order books."
                )
            return (
                "Buildout only ~12% complete but bottlenecks already visible — "
                "this week’s industrial weakness confirms physical constraints biting before peak spend."
            )
        if nid == "energy_inventory_crisis":
            m = re.search(r"fell\s+([\d.]+)\s+million\s+barrels", text, re.I)
            draw = m.group(1) if m else "17.8"
            return (
                f"Inventory draw accelerated ({draw}M bbl weekly draw) while markets ignore Hormuz — "
                "CPI/PCE nowcasting toward 4% re-prices Fed path."
            )
        if nid == "memory_trade_unwind":
            return (
                "Retail DRAM ETF crowding + efficiency gains (TurboQuant) converging this week — "
                "memory lacks platform moat while MRVL/interconnect holds."
            )
        if nid == "industrial_divergence":
            return (
                "Korea/Japan machinery + construction rolled over while SMH near highs — "
                "correlation break is the warning sign after a huge momentum run."
            )
        if nid == "financial_rails_handoff":
            return (
                "Google IO agent keynote + Coinbase onchain metrics — same setup as inference "
                "trade last year, market not connected yet."
            )
        ctx = self._sentence_context(text, hits[0].upper() if hits else "AI")[:200]
        return ctx.strip() or f"Multiple accelerating signals detected ({', '.join(hits[:3])})."

    @staticmethod
    def _narrative_linked_tickers(
        spec: Dict[str, Any],
        positions: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
    ) -> List[str]:
        tickers: Set[str] = set()
        for b in spec.get("beneficiaries", []):
            if len(b) <= 5 and b.isupper():
                tickers.add(b)
        pos_map = {p["ticker"] for p in positions}
        for t in list(tickers):
            if t not in pos_map:
                tickers.discard(t)
        for p in positions:
            if any(b.lower() in (p.get("thesis") or "").lower() for b in spec.get("beneficiaries", [])[:3]):
                tickers.add(p["ticker"])
        return sorted(tickers)[:6]

    def _build_causal_chain(
        self,
        narratives: List[Dict[str, Any]],
        macro_risks: List[Dict[str, Any]],
        positions: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        """Root cause → transmission → position impact chain."""
        chain: List[Dict[str, str]] = []
        roots = [n for n in narratives if n["hierarchy"] in ("existential", "root_cause")]
        if not roots:
            return chain

        for root in roots[:2]:
            chain.append({"layer": "root", "label": root["title"], "id": root["id"]})
            if root["id"] == "physical_buildout_bottleneck":
                chain.append(
                    {
                        "layer": "transmission",
                        "label": "Deployment delays → revenue recognition risk → margin compression",
                        "id": "tx_delays",
                    }
                )
            elif root["id"] == "energy_inventory_crisis":
                chain.append(
                    {
                        "layer": "transmission",
                        "label": "Oil spike → inflation → Fed hawkish repricing → multiple compression",
                        "id": "tx_inflation",
                    }
                )
            elif root["id"] == "industrial_divergence":
                chain.append(
                    {
                        "layer": "transmission",
                        "label": "Industrial weakness → supply chain stress → semi momentum unwind",
                        "id": "tx_industrial",
                    }
                )

        for p in positions:
            if p.get("status") in ("weakening", "broken"):
                chain.append(
                    {
                        "layer": "impact",
                        "label": f"{p['ticker']} thesis under pressure",
                        "id": f"impact_{p['ticker']}",
                    }
                )
        for o in opportunities[:2]:
            chain.append(
                {"layer": "action", "label": o.get("action", o.get("ticker", "")), "id": f"action_{o.get('ticker')}"}
            )
        return chain[:8]

    def _regime_snapshot(
        self,
        dashboard: Dict[str, Any],
        narratives: List[Dict[str, Any]],
        macro_risks: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        regime = dashboard.get("regime") or {}
        critical = sum(1 for m in macro_risks if m.get("severity") == "critical")
        return {
            "name": regime.get("name", "Buildout Bottleneck"),
            "shift_probability": regime.get("shift_probability", 15),
            "momentum_state": "unwinding" if critical >= 2 else "extended",
            "active_narratives": len(narratives),
            "critical_macro_count": critical,
        }

    def _enrich_signals(
        self,
        positions: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
        macro_risks: List[Dict[str, Any]],
        narratives: List[Dict[str, Any]],
        ingest_text: str,
        research: Dict[str, Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, List[Any]]]:
        """Add hierarchy, why_now, invalidation, systemic links to all signals."""
        narrative_ids = {n["id"] for n in narratives}

        for risk in macro_risks:
            label_l = risk["label"].lower()
            if risk.get("severity") == "critical":
                risk["hierarchy"] = "existential"
            elif "industrial" in label_l or "buildout" in label_l:
                risk["hierarchy"] = "root_cause"
            else:
                risk["hierarchy"] = "downstream"
            risk["why_now"] = self._macro_why_now(risk, ingest_text)
            risk["invalidation"] = self._macro_invalidation(risk)
            risk["systemic_links"] = self._link_to_narratives(risk["label"], narratives)

        for opp in opportunities:
            opp["hierarchy"] = "actionable"
            opp["why_now"] = opp.get("context") or "Divergence or thematic inflection detected this ingest."
            opp["systemic_links"] = self._link_to_narratives(opp.get("ticker", ""), narratives)

        for pos in positions:
            row = research.get(pos["ticker"], {})
            causal = row.get("causal_map") or {}
            status = pos.get("status", "watch")
            if status in ("intact", "opportunity"):
                pos["hierarchy"] = "actionable"
            elif status == "weakening":
                pos["hierarchy"] = "downstream"
            elif status == "broken":
                pos["hierarchy"] = "existential"
            else:
                pos["hierarchy"] = "watch"
            pos["why_now"] = self._position_why_now(pos["ticker"], row, ingest_text, status)
            inv = (causal.get("early_warning_signals") or causal.get("signals_breaking_thesis") or [])[:3]
            pos["invalidation"] = [
                (x.get("impact") or x.get("signal") or str(x)) if isinstance(x, dict) else str(x)
                for x in inv
            ]
            pos["systemic_links"] = self._link_to_narratives(pos["ticker"], narratives)
            prev_conv = row.get("conviction", 0) - (row.get("change") or 0)
            if row.get("change"):
                pos["confidence_evolution"] = {
                    "previous": prev_conv,
                    "current": row.get("conviction", 0),
                    "label": f"was {prev_conv}%, now {row.get('conviction')}%",
                }

        layers: Dict[str, List[Any]] = {
            "existential": [],
            "root_cause": [],
            "actionable": [],
            "downstream": [],
            "watch": [],
        }
        for n in narratives:
            layers[n.get("hierarchy", "root_cause")].append({"type": "narrative", **n})
        for r in macro_risks:
            layers[r.get("hierarchy", "downstream")].append({"type": "macro", **r})
        for p in positions:
            layers[p.get("hierarchy", "watch")].append({"type": "position", **p})
        # Opportunities render in dedicated UI section (with live tickers), not signal layers

        return positions, opportunities, macro_risks, layers

    def _macro_why_now(self, risk: Dict[str, Any], text: str) -> str:
        label = risk.get("label", "")
        if "oil" in label.lower():
            return (
                "Inventory draws accelerating into May while Hormuz disruption persists — "
                "market pricing lag vs physical reality widening this week."
            )
        if "fed" in label.lower():
            return (
                "Fed path repriced ~100bps hawkish since Hormuz; 10Y up ~75bps — "
                "compresses AI capex financing and growth multiples NOW."
            )
        if "industrial" in label.lower():
            return (
                "Korea/Japan industrial momentum MACD sell signal through Thursday — "
                "manufacturers cracking before semis reflect it."
            )
        if "buildout" in label.lower():
            return (
                "Only 12% of $8T physical spend done but bottlenecks already binding — "
                "lumpy/inflationary buildout now, not modeled smooth curve."
            )
        return risk.get("impact", "Signal intensity increased in latest ingest.")

    @staticmethod
    def _macro_invalidation(risk: Dict[str, Any]) -> List[str]:
        label = risk.get("label", "").lower()
        if "oil" in label:
            return ["Strait reopens + inventory rebuild", "Demand destruction caps price"]
        if "fed" in label:
            return ["CPI surprise below 3%", "Growth scare forces cuts"]
        if "industrial" in label:
            return ["Korea/Japan machinery re-accelerates", "SMH confirms new highs"]
        return ["Signal no longer mentioned in fresh data", "Correlation repairs"]

    def _position_why_now(
        self, ticker: str, row: Dict[str, Any], text: str, status: str
    ) -> str:
        templates = {
            "MU": (
                "DRAM ETF crowding + TurboQuant efficiency narrative accelerating — "
                "Q2 guidance window in ~6 weeks; retail now in, platform moat absent."
            ),
            "MRVL": (
                "Optical interconnect moat intact while memory shows bubble dynamics — "
                "made new highs this week as interconnect scales linearly with GPU count."
            ),
            "VST": (
                "Defensive AI rotation candidate — unchanged since end-2024 while beta names extended; "
                "IPP demand rising as grid stress becomes binding constraint."
            ),
            "INTC": (
                "CPU/optical demand surprise vs supply — bought sub-$110 on demand vs supply mismatch "
                "despite 5x run; memory rotation trade active."
            ),
        }
        if ticker in templates:
            return templates[ticker]
        change = row.get("change") or 0
        if status == "weakening" and change < 0:
            return f"Thesis degrading ({change} conviction pts) — review before next catalyst."
        return f"{ticker} thesis updated in latest research ingest."

    @staticmethod
    def _link_to_narratives(key: str, narratives: List[Dict[str, Any]]) -> List[str]:
        key_l = key.lower()
        links: List[str] = []
        for n in narratives:
            if any(k in key_l for k in n["id"].split("_")[:2]):
                links.append(n["title"][:60])
            elif any(b.lower() in key_l for b in n.get("beneficiaries", []) if isinstance(b, str) and len(b) > 3):
                links.append(n["title"][:60])
        return links[:2]

    def get_research_brief(self, live_quotes: bool = True) -> Dict[str, Any]:
        """Thesis OS brief: narratives → causal chain → layered signals."""
        research = self.get_all_ticker_research()
        dashboard = self.get_latest_dashboard() or {}
        sources = []
        latest_text = self._latest_ingest_text()

        positions = [
            self._research_to_position(ticker, row) for ticker, row in research.items()
        ]
        positions.sort(
            key=lambda p: self.THESIS_STATUS_RANK.get(p.get("status", "watch"), 2),
            reverse=True,
        )

        position_tickers = set(research.keys())
        opportunities = self._build_opportunities(dashboard, latest_text, position_tickers)
        if live_quotes:
            opportunities = self._attach_yahoo_quotes_to_opportunities(opportunities)
        macro_risks = self._build_macro_risks(dashboard, latest_text)
        macro_risks = self._persist_and_enrich_macro_risks(macro_risks)

        narrative_engine = self.build_narrative_engine(
            latest_text, dashboard, positions, macro_risks, opportunities
        )
        narratives = narrative_engine.get("narratives") or []
        positions, opportunities, macro_risks, signal_layers = self._enrich_signals(
            positions, opportunities, macro_risks, narratives, latest_text, research
        )

        summary = self._build_brief_summary(
            positions,
            opportunities,
            macro_risks,
            primary_narrative=narrative_engine.get("primary_narrative"),
        )

        brief_date = self._format_brief_date()

        return {
            "brief": {
                "date": brief_date,
                "sources": sources,
                "summary": summary,
            },
            "narrative_engine": narrative_engine,
            "signal_layers": signal_layers,
            "positions": positions,
            "opportunities": opportunities,
            "macro_risks": macro_risks,
            "has_research": bool(positions or narratives),
        }

    def _recent_ingest_sources(self, limit: int = 3) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, completed_at_utc, created_at_utc
                FROM transcript_ingests
                WHERE status = 'done'
                ORDER BY completed_at_utc DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        labels = []
        for row in rows:
            ts = row["completed_at_utc"] or row["created_at_utc"]
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                date_str = dt.strftime("%b %d, %Y")
            except ValueError:
                date_str = ts[:10] if ts else "Recent"
            labels.append(f"Transcript #{row['id']} ({date_str})")
        return labels or ["No transcripts ingested yet"]

    def _latest_ingest_text(self) -> str:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT text FROM transcript_ingests
                WHERE status = 'done'
                ORDER BY completed_at_utc DESC LIMIT 1
                """
            ).fetchone()
        return row["text"] if row else ""

    @staticmethod
    def _format_brief_date() -> str:
        return datetime.now().strftime("%B %d, %Y")

    def _research_to_position(self, ticker: str, row: Dict[str, Any]) -> Dict[str, Any]:
        causal = row.get("causal_map") or {}
        thesis_status = row.get("thesis_status") or self._map_thesis_status(row)
        previous_status = self._previous_thesis_status(ticker)
        status_change = self._thesis_status_change(thesis_status, previous_status)

        ingested = row.get("ingested_at") or row.get("updated_at")
        updated = "Today"
        if ingested:
            try:
                dt = datetime.fromisoformat(ingested.replace("Z", "+00:00"))
                if dt.date() != datetime.now(dt.tzinfo).date():
                    updated = dt.strftime("%b %d")
            except ValueError:
                updated = ingested[:10]

        source_label = f"Transcript #{row.get('ingest_id', '?')}"
        quote = row.get("source_excerpt") or causal.get("thesis") or ""
        if row.get("signals"):
            quote = row["signals"][0].get("source_text") or quote

        return {
            "ticker": ticker,
            "name": TICKER_NAMES.get(ticker, ticker),
            "status": thesis_status,
            "status_change": status_change,
            "thesis": row.get("thesis") or causal.get("thesis", ""),
            "action": row.get("action"),
            "updated": updated,
            "source": {"label": source_label, "quote": quote.strip()},
        }

    def _previous_thesis_status(self, ticker: str) -> Optional[str]:
        """Thesis status from the prior research snapshot for this ticker."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT thesis_status, conviction, action, status, causal_map_json
                FROM ticker_research
                WHERE ticker = ?
                ORDER BY updated_at_utc DESC, id DESC
                LIMIT 2
                """,
                (ticker.upper(),),
            ).fetchall()
        if len(rows) < 2:
            return None
        prev = rows[1]
        if prev["thesis_status"]:
            return prev["thesis_status"]
        causal = json.loads(prev["causal_map_json"]) if prev["causal_map_json"] else {}
        return self._map_thesis_status(
            {
                "conviction": prev["conviction"],
                "action": prev["action"],
                "status": prev["status"],
                "causal_map": causal,
            }
        )

    @classmethod
    def _thesis_status_change(
        cls, current: str, previous: Optional[str]
    ) -> Optional[Dict[str, str]]:
        if not previous or current == previous:
            return None
        prev_label = cls.THESIS_STATUS_LABELS.get(previous, previous.title())
        cur_rank = cls.THESIS_STATUS_RANK.get(current, 2)
        prev_rank = cls.THESIS_STATUS_RANK.get(previous, 2)
        if cur_rank < prev_rank:
            return {"direction": "down", "previous_status": previous, "label": f"↓ was {prev_label}"}
        if cur_rank > prev_rank:
            return {"direction": "up", "previous_status": previous, "label": f"↑ was {prev_label}"}
        return {"direction": "shift", "previous_status": previous, "label": f"↔ was {prev_label}"}

    @staticmethod
    def _macro_risk_slug(label: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
        return slug[:80] or "macro-risk"

    def _relative_flag_label(self, ts: str) -> str:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            now = datetime.now(dt.tzinfo)
            days = (now.date() - dt.date()).days
            if days <= 0:
                return "Today"
            if days == 1:
                return "Yesterday"
            if days < 7:
                return f"{days} days ago"
            return dt.strftime("%b %d")
        except ValueError:
            return ts[:10] if ts else "Unknown"

    def _persist_and_enrich_macro_risks(
        self, risks: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if not risks:
            return risks
        ts = self._utc_now()
        enriched: List[Dict[str, Any]] = []
        try:
            with self._connect() as conn:
                for risk in risks:
                    slug = self._macro_risk_slug(risk["label"])
                    existing = conn.execute(
                        "SELECT first_flagged_at FROM macro_risk_flags WHERE slug = ?",
                        (slug,),
                    ).fetchone()
                    flagged_at = existing["first_flagged_at"] if existing else ts
                    conn.execute(
                        """
                        INSERT INTO macro_risk_flags
                            (slug, label, severity, impact, source_json, first_flagged_at, last_seen_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(slug) DO UPDATE SET
                            label = excluded.label,
                            severity = excluded.severity,
                            impact = excluded.impact,
                            source_json = excluded.source_json,
                            last_seen_at = excluded.last_seen_at
                        """,
                        (
                            slug,
                            risk["label"],
                            risk.get("severity", "warning"),
                            risk.get("impact"),
                            json.dumps(risk.get("source") or {}, default=str),
                            flagged_at,
                            ts,
                        ),
                    )
                    out = dict(risk)
                    out["flagged_at"] = flagged_at
                    out["flagged_label"] = self._relative_flag_label(flagged_at)
                    enriched.append(out)
        except Exception:
            logger.exception("Failed persisting macro risk flags")
            return risks
        return enriched

    @staticmethod
    def _map_thesis_status(row: Dict[str, Any]) -> str:
        conviction = row.get("conviction") or 0
        action = (row.get("action") or "").upper()
        agent_status = (row.get("status") or "").upper()
        breaking = len((row.get("causal_map") or {}).get("signals_breaking_thesis") or [])

        if conviction < 30 or (breaking >= 3 and conviction < 45):
            return "broken"
        if action == "BUY" and conviction >= 70:
            return "intact"
        if action == "TRIM" or agent_status == "DETERIORATING" or conviction < 50:
            return "weakening"
        if action in ("ACCUMULATE_SLOWLY", "ACCUMULATE"):
            return "opportunity"
        if agent_status == "STABLE" and conviction >= 65:
            return "intact"
        if agent_status in ("SHIFTING", "IMPROVING") or action == "HOLD":
            return "watch"
        return "intact"

    def _build_brief_summary(
        self,
        positions: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
        macro_risks: List[Dict[str, Any]],
        primary_narrative: Optional[Dict[str, Any]] = None,
    ) -> str:
        if not positions and not macro_risks and not primary_narrative:
            return (
                "Drop a research transcript above to populate your briefing — "
                "positions, opportunities, and macro risks will surface automatically."
            )

        theme: Optional[str] = None
        if primary_narrative:
            theme = self.NARRATIVE_EXEC_SUMMARY.get(primary_narrative.get("id", ""))
            if not theme:
                theme = primary_narrative.get("title", "").rstrip(".")
        elif macro_risks:
            theme = "Macro and portfolio signals are active across your coverage."

        conviction = sum(
            1 for p in positions if p.get("status") in ("intact", "opportunity")
        )
        watch = sum(
            1 for p in positions if p.get("status") in ("watch", "weakening", "broken")
        )
        opp_count = len(opportunities)

        rollup_parts: List[str] = []
        if conviction:
            rollup_parts.append(
                f"{conviction} conviction pick{'s' if conviction != 1 else ''}"
            )
        if watch:
            rollup_parts.append(f"{watch} to watch")
        if opp_count:
            rollup_parts.append(
                f"{opp_count} new setup{'s' if opp_count != 1 else ''}"
            )

        if theme and rollup_parts:
            return f"{theme} — {', '.join(rollup_parts)}."
        if theme:
            return f"{theme}."
        if rollup_parts:
            return f"{' · '.join(rollup_parts).capitalize()}."
        return "Research processed — review positions below."

    def _build_opportunities(
        self,
        dashboard: Dict[str, Any],
        ingest_text: str,
        position_tickers: Set[str],
    ) -> List[Dict[str, Any]]:
        opps: List[Dict[str, Any]] = []
        lower = ingest_text.lower()
        seen_ids: Set[str] = set()

        def add_opp(
            opp_id: str,
            theme: str,
            action: str,
            stocks: List[Tuple[str, str]],
            stage: str = "early",
            context: str = "",
            source: Optional[Dict[str, str]] = None,
        ) -> None:
            if opp_id in seen_ids or not stocks:
                return
            seen_ids.add(opp_id)
            opps.append(
                {
                    "id": opp_id,
                    "theme": theme,
                    "ticker": theme,
                    "action": action,
                    "stage": stage,
                    "context": context,
                    "stocks": [
                        {
                            "ticker": sym,
                            "name": TICKER_NAMES.get(sym, sym),
                            "side": side,
                        }
                        for sym, side in stocks
                    ],
                    "source": source or {"label": "Transcript analysis", "quote": context},
                }
            )

        for div in dashboard.get("divergences") or []:
            div_name = div.get("name", "")
            spec = OPPORTUNITY_THEME_STOCKS.get(div_name)
            trade = div.get("trade_opportunity") or "Divergence trade"
            timeline = div.get("timeline", "2-4 weeks")
            if spec:
                add_opp(
                    div_name,
                    spec["theme"],
                    spec.get("action", trade),
                    spec["stocks"],
                    "early" if (div.get("conviction") or 70) < 75 else "forming",
                    timeline,
                    {"label": "Transcript analysis", "quote": div.get("pattern") or trade},
                )
            else:
                add_opp(
                    div_name,
                    div_name.replace("_", " ").title(),
                    trade,
                    [("USO", "long"), ("XLE", "short")],
                    "early",
                    timeline,
                    {"label": "Transcript analysis", "quote": div.get("pattern") or trade},
                )

        if "independent power" in lower or " ipp" in lower or "power producer" in lower:
            spec = OPPORTUNITY_THEME_STOCKS["ipp_power"]
            ctx = self._sentence_context(ingest_text, "VST") or ingest_text[:500]
            add_opp(
                "ipp_power",
                spec["theme"],
                spec["action"],
                spec["stocks"],
                "early",
                "Defensive AI — pricing power before crowd arrives",
                {"label": "Transcript analysis", "quote": ctx[:400].strip()},
            )

        if any(k in lower for k in ("ethereum", "bitcoin", "btc", "circle", "coinbase", "stablecoin")):
            spec = OPPORTUNITY_THEME_STOCKS["crypto_rails"]
            add_opp(
                "crypto_rails",
                spec["theme"],
                spec["action"],
                spec["stocks"],
                "forming",
                "Stablecoin bill + agent-to-agent payment volume",
                {
                    "label": "Transcript analysis",
                    "quote": self._first_match(
                        ingest_text,
                        [r"(?i)(ethereum|bitcoin|circle|coinbase|stablecoin[^.]*)"],
                    )
                    or ingest_text[:300].strip(),
                },
            )

        if "marvell" in lower or "mrvl" in lower or "interconnect" in lower:
            spec = OPPORTUNITY_THEME_STOCKS["interconnect_platform"]
            add_opp(
                "interconnect_platform",
                spec["theme"],
                spec["action"],
                spec["stocks"],
                "forming",
                "Platform moat vs memory commodity",
                {"label": "Transcript analysis", "quote": self._sentence_context(ingest_text, "MRVL")[:300]},
            )

        if "intel" in lower and ("110" in lower or "cpu" in lower or "optical" in lower):
            spec = OPPORTUNITY_THEME_STOCKS["cpu_optical"]
            add_opp(
                "cpu_optical",
                spec["theme"],
                spec["action"],
                spec["stocks"],
                "early",
                "Demand surprise vs supply",
                {"label": "Transcript analysis", "quote": self._sentence_context(ingest_text, "INTC")[:300]},
            )

        for item in dashboard.get("opportunities") or []:
            ticker = item.get("ticker")
            if not ticker or ticker in position_tickers or ticker in seen_ids:
                continue
            entry = item.get("entry", "scale in")
            timing = item.get("timing", "")
            add_opp(
                f"conviction_{ticker}",
                TICKER_NAMES.get(ticker, ticker),
                f"{timing}: enter {entry}".strip(": "),
                [(ticker, "long")],
                "forming" if item.get("conviction", 0) >= 75 else "early",
                (item.get("why_now") or "")[:120],
                {
                    "label": "Conviction model",
                    "quote": item.get("why_now") or item.get("thesis_break", ""),
                },
            )

        return opps[:8]

    @staticmethod
    def _safe_float(val: Any) -> Optional[float]:
        try:
            if val is None:
                return None
            return float(val)
        except (TypeError, ValueError):
            return None

    def _attach_yahoo_quotes_to_opportunities(
        self, opportunities: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Fetch live Yahoo Finance quotes for opportunity tickers."""
        symbols: Set[str] = set()
        for opp in opportunities:
            for s in opp.get("stocks") or []:
                sym = s.get("ticker")
                if sym:
                    symbols.add(sym)

        quotes: Dict[str, Dict[str, Any]] = {}
        for sym in symbols:
            quotes[sym] = self._fetch_yahoo_quote(sym)

        enriched: List[Dict[str, Any]] = []
        for opp in opportunities:
            out = dict(opp)
            stocks_out = []
            for s in opp.get("stocks") or []:
                sym = s["ticker"]
                q = quotes.get(sym, {})
                stocks_out.append(
                    {
                        **s,
                        "price": q.get("price"),
                        "change_pct": q.get("change_pct"),
                        "volume": q.get("volume"),
                    }
                )
            out["stocks"] = stocks_out
            movers = sorted(
                [x for x in stocks_out if x.get("change_pct") is not None],
                key=lambda x: abs(x.get("change_pct") or 0),
                reverse=True,
            )
            out["top_mover"] = movers[0] if movers else None
            enriched.append(out)
        return enriched

    def _fetch_yahoo_quote(self, symbol: str) -> Dict[str, Any]:
        """Single-ticker snapshot from Yahoo Finance."""
        try:
            tk = yf.Ticker(symbol)
            fi = getattr(tk, "fast_info", None)
            price = None
            change_pct = None
            volume = None
            if fi is not None:
                price = self._safe_float(
                    fi.get("last_price") if hasattr(fi, "get") else getattr(fi, "last_price", None)
                )
                change_pct = self._safe_float(
                    fi.get("regular_market_change_percent")
                    if hasattr(fi, "get")
                    else getattr(fi, "regular_market_change_percent", None)
                )
                volume = fi.get("last_volume") if hasattr(fi, "get") else getattr(fi, "last_volume", None)

            if price is None:
                hist = tk.history(period="5d", auto_adjust=False)
                if hist is not None and not hist.empty:
                    price = self._safe_float(hist["Close"].iloc[-1])
                    if len(hist) >= 2:
                        prev = self._safe_float(hist["Close"].iloc[-2])
                        if prev and price:
                            change_pct = round((price - prev) / prev * 100, 2)

            return {
                "ticker": symbol,
                "price": round(price, 2) if price is not None else None,
                "change_pct": round(change_pct, 2) if change_pct is not None else None,
                "volume": volume,
            }
        except Exception:
            logger.exception("Yahoo quote failed for %s", symbol)
            return {"ticker": symbol, "price": None, "change_pct": None}

    def _build_macro_risks(
        self, dashboard: Dict[str, Any], ingest_text: str
    ) -> List[Dict[str, Any]]:
        risks: List[Dict[str, Any]] = []
        lower = ingest_text.lower()

        macro_specs = [
            {
                "keys": ["inventor", "crude", "oil inventory", "barrels"],
                "label": "Oil inventory crisis",
                "severity": "critical",
                "impact": "Could spike inflation, force Fed hike, hit everything",
            },
            {
                "keys": ["fed", "hawkish", "rate hike", "basis points"],
                "label": "Fed repriced hawkish",
                "severity": "critical",
                "impact": "Compresses multiples, slows buildout financing",
            },
            {
                "keys": ["machinery", "construction", "industrial", "korea", "japan"],
                "label": "Industrial breakdown (Korea + Japan)",
                "severity": "warning",
                "impact": "Factories that build AI chips are cracking — threatens buildout timeline",
            },
            {
                "keys": ["12%", "buildout", "multi-year delay", "barely through"],
                "label": "AI buildout still early / bottlenecks ahead",
                "severity": "warning",
                "impact": "Bottlenecks worsen before they improve — lumpy, inflationary, volatile",
            },
        ]

        for spec in macro_specs:
            if not any(k in lower for k in spec["keys"]):
                continue
            quote = ""
            for k in spec["keys"]:
                m = re.search(rf".{{0,80}}{re.escape(k)}.{{0,120}}", ingest_text, re.I)
                if m:
                    quote = m.group(0).strip()
                    break
            risks.append(
                {
                    "label": spec["label"],
                    "severity": spec["severity"],
                    "impact": spec["impact"],
                    "source": {"label": "Transcript analysis", "quote": quote or spec["impact"]},
                }
            )

        for name, level in (dashboard.get("early_warnings") or {}).items():
            if any(r["label"].lower().startswith(name.replace("_", " ")[:8]) for r in risks):
                continue
            severity = "critical" if level in ("CRITICAL", "EUPHORIA", "SELL_SIGNAL") else "warning"
            risks.append(
                {
                    "label": name.replace("_", " ").title(),
                    "severity": severity,
                    "impact": f"Early warning signal: {level}",
                    "source": {"label": "Agent early warning", "quote": f"{name}: {level}"},
                }
            )

        regime = dashboard.get("regime") or {}
        for key, level in (regime.get("system_health") or {}).items():
            if level != "RED":
                continue
            label = key.replace("_", " ").title()
            if any(label.lower() in r["label"].lower() for r in risks):
                continue
            risks.append(
                {
                    "label": label,
                    "severity": "critical",
                    "impact": f"System health flagged RED — {label} under stress",
                    "source": {"label": "Regime monitor", "quote": f"{label}: RED"},
                }
            )

        return risks[:8]


def _demo_transcript() -> str:
    """Sample transcript for CLI testing (matches TASK 6 expected outputs)."""
    return """
    Micron MU — model efficiency is improving (less memory per query) with TurboQuant.
    Chinese memory supply coming online in 2026-2027. Customers saying costs too high.
    Vera Rubin delays extending — Q4 2026 at earliest. Q2 guidance risk on pricing power.

    Marvell MRVL optical interconnect moat intact. Nvidia needs custom interconnect badly.
    Design cycle 12-18 months defensible. Data center capex still accelerating. Buy MRVL below 68.

    Vistra VST defensive IPP yield 7-8%. Power demand elevated. Accumulate slowly over 4 weeks.

    US total crude inventories fell 17.8 million barrels — largest draw since 1982.
    XLE stocks up 12% but oil company fundamentals weak. Strait of Hormuz blockade ongoing.
    SMH semiconductors up 8% but Korea machinery orders down, Japan construction down.
    AI capex contracts $1.4T but US grid already stressed. Fed repriced 100 bps hawkish.
    CPI trending toward 4%. RGTI RSI 78 overbought. QUBT up 18% on no news bubble.
    """


def main() -> None:
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    agent = SignalExtractionAgent()

    if not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        text = _demo_transcript()
        logger.info("No stdin — using demo transcript")

    result = agent.ingest_transcript(text)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
