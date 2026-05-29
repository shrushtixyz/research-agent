import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import pandas as pd
import yfinance as yf


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CurrentQuote:
    ticker: str
    price: Optional[float]
    change_pct: Optional[float]
    high_52w: Optional[float]
    low_52w: Optional[float]
    volume: Optional[int]
    timestamp_utc: str


class MarketDataCollector:
    """
    Collects market data using yfinance and stores historical OHLCV into SQLite.

    Notes:
    - SQLite is used as a local cache for historical OHLCV. "Current" snapshot data
      is fetched from Yahoo via yfinance; you may optionally persist those values
      into `price_changes`/`signals`/`technicals` in later tasks.
    """

    DEFAULT_TICKERS: Dict[str, List[str]] = {
        # Agent-curated watchlists — 5 names per thesis niche
        "AI_COMPUTE": ["NVDA", "AMD", "AVGO", "MRVL", "TSM"],
        "MEMORY": ["MU", "WDC", "STX", "PSTG", "NTAP"],
        "POWER_GRID": ["VST", "CEG", "NRG", "NEE", "ETN"],
        "QUANTUM": ["IONQ", "QBTS", "RGTI", "QUBT", "IBM"],
        "CRYPTO_RAILS": ["COIN", "MSTR", "HOOD", "MARA", "CLSK"],
        "MACRO": ["GLD", "USO", "XLE", "TLT", "UUP"],
    }

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = str(db_path)
        self.tickers: Dict[str, List[str]] = dict(self.DEFAULT_TICKERS)
        self.init_database()

    # -------------------------
    # Database helpers
    # -------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_database(self) -> None:
        """
        Create SQLite tables:
        - ohlcv: historical daily OHLCV + adj close
        - technicals: placeholder for technical indicators (computed later)
        - signals: placeholder for buy/sell signals (computed later)
        - price_changes: placeholder for storing snapshot % changes (computed later)
        """
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ohlcv (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticker TEXT NOT NULL,
                        date TEXT NOT NULL,          -- ISO date/datetime string
                        open REAL,
                        high REAL,
                        low REAL,
                        close REAL,
                        adj_close REAL,
                        volume INTEGER,
                        interval TEXT DEFAULT '1d',
                        source TEXT DEFAULT 'yfinance',
                        created_at_utc TEXT NOT NULL,
                        UNIQUE (ticker, date, interval)
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS technicals (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticker TEXT NOT NULL,
                        date TEXT NOT NULL,
                        name TEXT NOT NULL,
                        value REAL,
                        created_at_utc TEXT NOT NULL,
                        UNIQUE (ticker, date, name)
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS signals (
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
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS price_changes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticker TEXT NOT NULL,
                        timestamp_utc TEXT NOT NULL,
                        price REAL,
                        change_pct REAL,
                        volume INTEGER,
                        high_52w REAL,
                        low_52w REAL,
                        source TEXT DEFAULT 'yfinance',
                        created_at_utc TEXT NOT NULL,
                        UNIQUE (ticker, timestamp_utc)
                    );
                    """
                )
        except Exception:
            logger.exception("Failed to initialize database at %s", self.db_path)
            raise

    # -------------------------
    # Data fetchers
    # -------------------------
    def fetch_historical_data(self, ticker: str, period: str = "2y") -> pd.DataFrame:
        """
        Download historical OHLCV data for a ticker from yfinance.
        Returns a DataFrame indexed by datetime, with OHLCV columns.
        """
        try:
            df = yf.Ticker(ticker).history(period=period, auto_adjust=False, actions=False)
        except Exception:
            logger.exception("Failed fetching historical data for %s", ticker)
            return pd.DataFrame()

        if df is None or df.empty:
            logger.warning("No historical data returned for %s (period=%s)", ticker, period)
            return pd.DataFrame()

        # Standardize expected columns
        expected = ["Open", "High", "Low", "Close", "Volume"]
        for col in expected:
            if col not in df.columns:
                df[col] = pd.NA
        if "Adj Close" not in df.columns:
            df["Adj Close"] = pd.NA

        return df

    def _safe_float(self, v) -> Optional[float]:
        try:
            if v is None or (isinstance(v, float) and pd.isna(v)):
                return None
            return float(v)
        except Exception:
            return None

    def _safe_int(self, v) -> Optional[int]:
        try:
            if v is None or (isinstance(v, float) and pd.isna(v)):
                return None
            return int(v)
        except Exception:
            return None

    def fetch_current_data(self, tickers_list: List[str]) -> pd.DataFrame:
        """
        Fetch a "current snapshot" for each ticker via batch download when possible.
        """
        tickers = sorted({str(t).upper().strip() for t in tickers_list if str(t).strip()})
        ts = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        if not tickers:
            return pd.DataFrame()

        snapshots: Dict[str, Dict[str, Optional[float]]] = {}

        try:
            if len(tickers) == 1:
                hist = yf.download(
                    tickers[0], period="5d", auto_adjust=False, progress=False, threads=False
                )
                if hist is not None and not hist.empty and "Close" in hist.columns:
                    closes = hist["Close"].dropna()
                    if not closes.empty:
                        price = self._safe_float(closes.iloc[-1])
                        change_pct = None
                        if len(closes) >= 2:
                            prev = self._safe_float(closes.iloc[-2])
                            if prev and price:
                                change_pct = ((price - prev) / prev) * 100.0
                        snapshots[tickers[0]] = {"price": price, "change_pct": change_pct}
            else:
                hist = yf.download(
                    tickers,
                    period="5d",
                    group_by="ticker",
                    auto_adjust=False,
                    progress=False,
                    threads=False,
                )
                if hist is not None and not hist.empty:
                    for t in tickers:
                        try:
                            if isinstance(hist.columns, pd.MultiIndex):
                                if t not in hist.columns.get_level_values(0):
                                    continue
                                closes = hist[t]["Close"].dropna()
                            elif "Close" in hist.columns:
                                closes = hist["Close"].dropna()
                            else:
                                continue
                            if closes.empty:
                                continue
                            price = self._safe_float(closes.iloc[-1])
                            change_pct = None
                            if len(closes) >= 2:
                                prev = self._safe_float(closes.iloc[-2])
                                if prev and price:
                                    change_pct = ((price - prev) / prev) * 100.0
                            snapshots[t] = {"price": price, "change_pct": change_pct}
                        except Exception:
                            continue
        except Exception:
            logger.exception("Batch yfinance download failed")

        rows: List[Dict[str, object]] = []
        for t in tickers:
            snap = snapshots.get(t, {})
            price = snap.get("price")
            change_pct = snap.get("change_pct")

            if price is None:
                try:
                    with self._connect() as conn:
                        cur = conn.execute(
                            """
                            SELECT close FROM ohlcv
                            WHERE ticker = ? AND close IS NOT NULL
                            ORDER BY date DESC LIMIT 1
                            """,
                            (t,),
                        )
                        row = cur.fetchone()
                        if row and row[0] is not None:
                            price = float(row[0])
                except Exception:
                    pass

            rows.append(
                {
                    "ticker": t,
                    "price": price,
                    "change_pct": change_pct,
                    "high_52w": None,
                    "low_52w": None,
                    "volume": None,
                    "timestamp_utc": ts,
                }
            )

        return pd.DataFrame(rows)

    # -------------------------
    # Persistence
    # -------------------------
    def save_to_db(self, ticker: str, data: pd.DataFrame) -> int:
        """
        Save OHLCV DataFrame into SQLite.
        Returns number of rows inserted (best-effort; ignores duplicates).
        """
        if data is None or data.empty:
            return 0

        ticker = str(ticker).upper().strip()
        if not ticker:
            return 0

        created_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        inserted = 0

        # Ensure index is datetime-like
        df = data.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            try:
                df.index = pd.to_datetime(df.index)
            except Exception:
                logger.exception("OHLCV index could not be coerced to datetime for %s", ticker)
                return 0

        cols = {
            "open": "Open",
            "high": "High",
            "low": "Low",
            "close": "Close",
            "adj_close": "Adj Close",
            "volume": "Volume",
        }
        for src in cols.values():
            if src not in df.columns:
                df[src] = pd.NA

        records: List[Tuple] = []
        for dt_idx, row in df.iterrows():
            # Store ISO string for compatibility (can be date-only or datetime)
            dt_str = pd.Timestamp(dt_idx).to_pydatetime().isoformat()
            records.append(
                (
                    ticker,
                    dt_str,
                    self._safe_float(row[cols["open"]]),
                    self._safe_float(row[cols["high"]]),
                    self._safe_float(row[cols["low"]]),
                    self._safe_float(row[cols["close"]]),
                    self._safe_float(row[cols["adj_close"]]),
                    self._safe_int(row[cols["volume"]]),
                    "1d",
                    "yfinance",
                    created_at,
                )
            )

        try:
            with self._connect() as conn:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO ohlcv
                    (ticker, date, open, high, low, close, adj_close, volume, interval, source, created_at_utc)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    records,
                )
                inserted = conn.total_changes
        except Exception:
            logger.exception("Failed saving OHLCV rows to DB for %s", ticker)
            return 0

        return int(inserted)

    def sync_all_tickers(self, period: str = "2y") -> Dict[str, int]:
        """
        Fetch and save historical data for all tickers in self.tickers dict.
        Returns dict[ticker] = inserted_rows
        """
        all_tickers: List[str] = []
        for group, tks in self.tickers.items():
            if not isinstance(tks, list):
                logger.warning("Ticker group %s is not a list; skipping", group)
                continue
            all_tickers.extend([str(t).upper().strip() for t in tks if str(t).strip()])

        results: Dict[str, int] = {}
        for t in sorted(set(all_tickers)):
            df = self.fetch_historical_data(t, period=period)
            n = self.save_to_db(t, df)
            results[t] = n
            logger.info("Synced %s (%s): inserted %d rows", t, period, n)
        return results

    def get_latest_price(self, ticker: str) -> Optional[float]:
        """
        Get latest close price from DB if available, otherwise fetch live snapshot.
        """
        ticker = str(ticker).upper().strip()
        if not ticker:
            return None

        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    SELECT close
                    FROM ohlcv
                    WHERE ticker = ? AND close IS NOT NULL
                    ORDER BY date DESC
                    LIMIT 1
                    """,
                    (ticker,),
                )
                row = cur.fetchone()
                if row and row[0] is not None:
                    return float(row[0])
        except Exception:
            logger.exception("Failed querying latest price from DB for %s", ticker)

        # Fallback: direct yfinance history (do not call fetch_current_data — recursion)
        try:
            tk = yf.Ticker(ticker)
            hist = tk.history(period="5d", auto_adjust=False)
            if hist is not None and not hist.empty:
                return self._safe_float(hist["Close"].iloc[-1])
        except Exception:
            logger.exception("Failed fetching live price for %s", ticker)

        return None

