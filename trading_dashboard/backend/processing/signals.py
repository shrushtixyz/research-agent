"""
Buy/sell signal generation from stored technical indicators.
"""

import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd


logger = logging.getLogger(__name__)

SignalDict = Dict[str, Any]

TECHNICAL_METRICS = (
    "rsi",
    "macd",
    "macd_signal",
    "macd_hist",
    "bb_upper",
    "bb_middle",
    "bb_lower",
    "sma_50",
    "sma_200",
)


class SignalGenerator:
    """Generate and persist trading signals from SQLite technicals + OHLCV."""

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._ensure_signals_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_signals_schema(self) -> None:
        """Ensure signals table matches expected columns (migrate legacy schema if needed)."""
        create_sql = """
            CREATE TABLE signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                date TEXT NOT NULL,
                signal TEXT NOT NULL,
                signal_type TEXT NOT NULL,
                strength REAL,
                reason TEXT,
                created_at_utc TEXT NOT NULL,
                UNIQUE (ticker, date, signal_type)
            );
        """
        try:
            with self._connect() as conn:
                cols = {row["name"] for row in conn.execute("PRAGMA table_info(signals)")}
                if not cols:
                    conn.execute(create_sql)
                    return

                required = {"ticker", "date", "signal", "signal_type", "strength", "reason", "created_at_utc"}
                legacy = "signal_name" in cols or "signal_value" in cols
                if legacy or not required.issubset(cols):
                    logger.info("Migrating legacy signals table to new schema")
                    conn.execute("DROP TABLE IF EXISTS signals")
                    conn.execute(create_sql)
        except Exception:
            logger.exception("Failed ensuring signals schema at %s", self.db_path)
            raise

    @staticmethod
    def _today() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    @staticmethod
    def _clamp_strength(value: Optional[float]) -> float:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return 0.0
        return float(max(0.0, min(100.0, value)))

    @staticmethod
    def _safe_float(value) -> Optional[float]:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
            return float(value)
        except Exception:
            return None

    def _pivot_technicals_row(self, rows: List[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if not rows:
            return None
        out: Dict[str, Any] = {"ticker": rows[0]["ticker"]}
        # Use date portion only (stored values may be date or datetime strings)
        raw_date = str(rows[0]["date"])
        out["date"] = raw_date[:10] if len(raw_date) >= 10 else raw_date
        for metric in TECHNICAL_METRICS:
            out[metric] = None
        for row in rows:
            name = row["name"]
            if name in TECHNICAL_METRICS:
                out[name] = self._safe_float(row["value"])
        return out

    def get_latest_technicals(self, ticker: str) -> Optional[Dict[str, Any]]:
        """
        Load latest technical indicator snapshot for a ticker (wide dict format).
        """
        ticker = str(ticker).upper().strip()
        if not ticker:
            return None

        query = """
            SELECT ticker, date, name, value
            FROM technicals
            WHERE ticker = ?
              AND date = (
                  SELECT MAX(date) FROM technicals WHERE ticker = ?
              )
        """
        try:
            with self._connect() as conn:
                rows = conn.execute(query, (ticker, ticker)).fetchall()
        except Exception:
            logger.exception("Failed loading latest technicals for %s", ticker)
            return None

        if not rows:
            logger.warning("No technicals found for %s", ticker)
            return None

        return self._pivot_technicals_row(rows)

    def _get_sma_history(self, ticker: str, limit: int = 2) -> pd.DataFrame:
        """Return last N dates of sma_50 / sma_200 as wide DataFrame (oldest first)."""
        query = """
            SELECT date, name, value
            FROM technicals
            WHERE ticker = ?
              AND name IN ('sma_50', 'sma_200')
            ORDER BY date DESC
            LIMIT ?
        """
        # Pull more rows than needed because table is long format (2 metrics per date)
        try:
            with self._connect() as conn:
                df = pd.read_sql_query(query, conn, params=(ticker, limit * 2))
        except Exception:
            logger.exception("Failed loading SMA history for %s", ticker)
            return pd.DataFrame()

        if df.empty:
            return df

        df["date"] = pd.to_datetime(df["date"], errors="coerce", utc=True)
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        wide = df.pivot_table(index="date", columns="name", values="value", aggfunc="last")
        wide = wide.sort_index()
        if len(wide) > limit:
            wide = wide.iloc[-limit:]
        return wide

    def get_ohlcv(self, ticker: str) -> Optional[Tuple[float, float]]:
        """Return latest (close, volume) from ohlcv table."""
        ticker = str(ticker).upper().strip()
        query = """
            SELECT close, volume
            FROM ohlcv
            WHERE ticker = ?
            ORDER BY date DESC
            LIMIT 1
        """
        try:
            with self._connect() as conn:
                row = conn.execute(query, (ticker,)).fetchone()
        except Exception:
            logger.exception("Failed loading latest OHLCV for %s", ticker)
            return None

        if not row:
            return None
        close = self._safe_float(row["close"])
        volume = self._safe_float(row["volume"])
        if close is None:
            return None
        return close, volume if volume is not None else 0.0

    def check_oversold(self, ticker: str) -> Optional[SignalDict]:
        """BUY #1: RSI < 30 (oversold)."""
        tech = self.get_latest_technicals(ticker)
        if not tech:
            return None
        rsi = tech.get("rsi")
        if rsi is None or rsi >= 30:
            return None
        strength = self._clamp_strength(100 - rsi)
        return {
            "signal": "BUY",
            "type": "OVERSOLD",
            "strength": strength,
            "reason": f"RSI {rsi:.1f} indicates oversold condition",
        }

    def check_golden_cross(self, ticker: str) -> Optional[SignalDict]:
        """BUY #2: SMA50 crossed above SMA200 on latest bar."""
        tech = self.get_latest_technicals(ticker)
        if not tech:
            return None

        hist = self._get_sma_history(ticker, limit=2)
        if hist.shape[0] < 2:
            return None
        if "sma_50" not in hist.columns or "sma_200" not in hist.columns:
            return None

        prev = hist.iloc[-2]
        curr = hist.iloc[-1]
        prev_50, prev_200 = self._safe_float(prev.get("sma_50")), self._safe_float(prev.get("sma_200"))
        curr_50, curr_200 = self._safe_float(curr.get("sma_50")), self._safe_float(curr.get("sma_200"))

        if None in (prev_50, prev_200, curr_50, curr_200):
            return None
        if not (prev_50 < prev_200 and curr_50 > curr_200):
            return None

        return {
            "signal": "BUY",
            "type": "GOLDEN_CROSS",
            "strength": 85.0,
            "reason": f"Golden Cross: SMA50 (${curr_50:.2f}) > SMA200 (${curr_200:.2f})",
        }

    def check_macd_bullish(self, ticker: str) -> Optional[SignalDict]:
        """BUY #3: MACD above signal line."""
        tech = self.get_latest_technicals(ticker)
        if not tech:
            return None

        macd = tech.get("macd")
        macd_signal = tech.get("macd_signal")
        macd_hist = tech.get("macd_hist")
        if macd is None or macd_signal is None or macd <= macd_signal:
            return None

        if macd_hist is not None and macd != 0:
            strength = self._clamp_strength(min(100.0, abs(macd_hist) / abs(macd) * 100.0))
        else:
            strength = 60.0

        return {
            "signal": "BUY",
            "type": "MACD_BULLISH",
            "strength": strength,
            "reason": (
                f"MACD bullish crossover (MACD: {macd:.4f}, Signal: {macd_signal:.4f})"
            ),
        }

    def check_price_near_support(self, ticker: str) -> Optional[SignalDict]:
        """BUY #4: Price within 5% above lower Bollinger Band."""
        tech = self.get_latest_technicals(ticker)
        ohlcv = self.get_ohlcv(ticker)
        if not tech or not ohlcv:
            return None

        price, _volume = ohlcv
        bb_lower = tech.get("bb_lower")
        if bb_lower is None or bb_lower <= 0:
            return None

        # Within 5% above support band
        if price > bb_lower * 1.05:
            return None

        return {
            "signal": "BUY",
            "type": "SUPPORT",
            "strength": 70.0,
            "reason": f"Price ${price:.2f} near support (Lower BB: ${bb_lower:.2f})",
        }

    def check_rsi_macd_convergence(self, ticker: str) -> Optional[SignalDict]:
        """BUY #5: RSI < 35 and MACD > signal (double confirmation)."""
        tech = self.get_latest_technicals(ticker)
        if not tech:
            return None

        rsi = tech.get("rsi")
        macd = tech.get("macd")
        macd_signal = tech.get("macd_signal")
        if rsi is None or macd is None or macd_signal is None:
            return None
        if not (rsi < 35 and macd > macd_signal):
            return None

        return {
            "signal": "BUY",
            "type": "RSI_MACD_CONVERGENCE",
            "strength": 90.0,
            "reason": f"RSI ({rsi:.1f}) AND MACD both bullish - strong entry",
        }

    def check_overbought(self, ticker: str) -> Optional[SignalDict]:
        """SELL: RSI > 70 (overbought)."""
        tech = self.get_latest_technicals(ticker)
        if not tech:
            return None

        rsi = tech.get("rsi")
        if rsi is None or rsi <= 70:
            return None

        return {
            "signal": "SELL",
            "type": "OVERBOUGHT",
            "strength": self._clamp_strength(rsi - 70),
            "reason": f"RSI {rsi:.1f} indicates overbought - consider taking profits",
        }

    def generate_signals(self, ticker: str) -> List[SignalDict]:
        """Run all signal checks and return sorted list (strength desc)."""
        ticker = str(ticker).upper().strip()
        checks = [
            self.check_rsi_macd_convergence,
            self.check_golden_cross,
            self.check_oversold,
            self.check_macd_bullish,
            self.check_price_near_support,
            self.check_overbought,
        ]

        signals: List[SignalDict] = []
        for check in checks:
            try:
                result = check(ticker)
                if result:
                    result["strength"] = self._clamp_strength(result.get("strength"))
                    signals.append(result)
            except Exception:
                logger.exception("Signal check %s failed for %s", check.__name__, ticker)

        signals.sort(key=lambda s: s.get("strength", 0), reverse=True)
        logger.info("Generated %d signals for %s", len(signals), ticker)
        return signals

    def save_signals(self, ticker: str, signals: List[SignalDict]) -> int:
        """Persist signals for today (upsert by ticker/date/type)."""
        ticker = str(ticker).upper().strip()
        today = self._today()
        created_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"

        if not signals:
            return 0

        sql = """
            INSERT INTO signals (ticker, date, signal, signal_type, strength, reason, created_at_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker, date, signal_type)
            DO UPDATE SET
                signal = excluded.signal,
                strength = excluded.strength,
                reason = excluded.reason,
                created_at_utc = excluded.created_at_utc
        """

        rows = [
            (
                ticker,
                today,
                s.get("signal"),
                s.get("type"),
                self._clamp_strength(s.get("strength")),
                s.get("reason"),
                created_at,
            )
            for s in signals
            if s.get("type")
        ]

        try:
            with self._connect() as conn:
                before = conn.total_changes
                conn.executemany(sql, rows)
                changed = conn.total_changes - before
        except Exception:
            logger.exception("Failed saving signals for %s", ticker)
            return 0

        logger.info("Saved %d signals for %s on %s", len(rows), ticker, today)
        return int(changed)

    def _latest_signals_date(self) -> str:
        """Use today if rows exist, else most recent date in signals table."""
        today = self._today()
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM signals WHERE date = ?", (today,)
                ).fetchone()
                if row and row[0] > 0:
                    return today
                row = conn.execute("SELECT MAX(date) FROM signals").fetchone()
                if row and row[0]:
                    return str(row[0])[:10]
        except Exception:
            logger.exception("Failed resolving latest signals date")
        return today

    def get_all_signals(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Top signals for the latest available date."""
        signal_date = self._latest_signals_date()
        query = """
            SELECT ticker, signal, signal_type AS type, strength, reason
            FROM signals
            WHERE date = ?
            ORDER BY strength DESC
            LIMIT ?
        """
        try:
            with self._connect() as conn:
                rows = conn.execute(query, (signal_date, int(limit))).fetchall()
        except Exception:
            logger.exception("Failed loading all signals for %s", signal_date)
            return []

        return [dict(row) for row in rows]

    def get_ticker_signals(self, ticker: str) -> List[Dict[str, Any]]:
        """All signals for a ticker on the latest available date."""
        ticker = str(ticker).upper().strip()
        signal_date = self._latest_signals_date()
        query = """
            SELECT ticker, signal, signal_type AS type, strength, reason
            FROM signals
            WHERE ticker = ? AND date = ?
            ORDER BY strength DESC
        """
        try:
            with self._connect() as conn:
                rows = conn.execute(query, (ticker, signal_date)).fetchall()
        except Exception:
            logger.exception("Failed loading signals for %s on %s", ticker, signal_date)
            return []

        return [dict(row) for row in rows]
