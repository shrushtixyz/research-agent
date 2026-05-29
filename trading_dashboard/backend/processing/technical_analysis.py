"""
Technical analysis processor for trading dashboard.

This module loads OHLCV data from SQLite and computes indicators using TA-Lib:
- RSI
- MACD
- Bollinger Bands
- SMA (50/200)
"""

import logging
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple, Union

import numpy as np
import pandas as pd

try:
    import talib
except Exception as exc:  # pragma: no cover
    talib = None
    _talib_import_error = exc
else:
    _talib_import_error = None


logger = logging.getLogger(__name__)


class TechnicalAnalyzer:
    """Calculate and persist technical indicators for tracked tickers."""

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._assert_talib_available()

    def _assert_talib_available(self) -> None:
        if talib is None:
            raise ImportError(
                "TA-Lib is required for TechnicalAnalyzer but could not be imported. "
                f"Original error: {_talib_import_error}"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @staticmethod
    def _to_float_array(series: pd.Series) -> np.ndarray:
        return pd.to_numeric(series, errors="coerce").astype(float).to_numpy()

    @staticmethod
    def _clean_sql_value(value) -> Optional[float]:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
            return float(value)
        except Exception:
            return None

    def get_ohlcv_data(self, ticker: str, limit: int = 500) -> pd.DataFrame:
        """
        Query SQLite ohlcv table and return chronologically sorted data.

        Returns DataFrame columns:
        - date, open, high, low, close, volume

        If fewer than 50 rows are available, returns an empty DataFrame.
        """
        ticker = str(ticker).upper().strip()
        if not ticker:
            logger.warning("get_ohlcv_data called with empty ticker.")
            return pd.DataFrame()

        query = """
            SELECT date, open, high, low, close, volume
            FROM ohlcv
            WHERE ticker = ?
            ORDER BY date DESC
            LIMIT ?
        """

        try:
            with self._connect() as conn:
                df = pd.read_sql_query(query, conn, params=(ticker, int(limit)))
        except Exception:
            logger.exception("Failed querying OHLCV for %s", ticker)
            return pd.DataFrame()

        if df.empty:
            logger.warning("No OHLCV rows found for %s", ticker)
            return df

        try:
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        except Exception:
            logger.exception("Failed normalizing OHLCV data for %s", ticker)
            return pd.DataFrame()

        if len(df) < 50:
            logger.warning("Skipping %s: only %d rows (<50 required).", ticker, len(df))
            return pd.DataFrame()

        return df

    def calculate_rsi(self, prices: np.ndarray, period: int = 14) -> np.ndarray:
        """Calculate RSI using TA-Lib RSI function."""
        self._assert_talib_available()
        return talib.RSI(prices, timeperiod=period)

    def calculate_macd(self, prices: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Calculate MACD using TA-Lib MACD function (12, 26, 9)."""
        self._assert_talib_available()
        macd_line, signal_line, histogram = talib.MACD(
            prices, fastperiod=12, slowperiod=26, signalperiod=9
        )
        return macd_line, signal_line, histogram

    def calculate_bollinger_bands(
        self, prices: np.ndarray, period: int = 20, std_dev: int = 2
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Calculate Bollinger Bands using TA-Lib BBANDS."""
        self._assert_talib_available()
        upper, middle, lower = talib.BBANDS(
            prices,
            timeperiod=period,
            nbdevup=std_dev,
            nbdevdn=std_dev,
            matype=0,
        )
        return upper, middle, lower

    def calculate_sma(self, prices: np.ndarray, period: int) -> np.ndarray:
        """Calculate SMA using TA-Lib SMA."""
        self._assert_talib_available()
        return talib.SMA(prices, timeperiod=period)

    def analyze(self, ticker: str) -> Dict[str, Optional[float]]:
        """
        Run full technical analysis for latest row and return a summary dict.
        """
        df = self.get_ohlcv_data(ticker=ticker, limit=500)
        if df.empty:
            return {"ticker": ticker.upper(), "error": "Insufficient or missing OHLCV data"}

        prices = self._to_float_array(df["close"])
        dates = df["date"]

        try:
            rsi = self.calculate_rsi(prices, period=14)
            macd, macd_signal, macd_hist = self.calculate_macd(prices)
            bb_upper, bb_middle, bb_lower = self.calculate_bollinger_bands(prices, period=20, std_dev=2)
            sma_50 = self.calculate_sma(prices, period=50)
            sma_200 = self.calculate_sma(prices, period=200)
        except Exception:
            logger.exception("Failed to calculate indicators for %s", ticker)
            return {"ticker": ticker.upper(), "error": "Indicator calculation failed"}

        i = len(df) - 1
        close = self._clean_sql_value(prices[i])

        result: Dict[str, Optional[float]] = {
            "ticker": ticker.upper(),
            "date": dates.iloc[i].date().isoformat() if pd.notna(dates.iloc[i]) else None,
            "close": close,
            "rsi": self._clean_sql_value(rsi[i]),
            "macd": self._clean_sql_value(macd[i]),
            "macd_signal": self._clean_sql_value(macd_signal[i]),
            "macd_hist": self._clean_sql_value(macd_hist[i]),
            "bb_upper": self._clean_sql_value(bb_upper[i]),
            "bb_middle": self._clean_sql_value(bb_middle[i]),
            "bb_lower": self._clean_sql_value(bb_lower[i]),
            "sma_50": self._clean_sql_value(sma_50[i]),
            "sma_200": self._clean_sql_value(sma_200[i]),
        }
        return result

    def save_technicals(self, ticker: str) -> int:
        """
        Calculate technical indicators for last 500 rows and insert/update `technicals`.

        Because `technicals` schema stores one metric per row (ticker, date, name, value),
        this method writes 7 metrics per date:
        - rsi
        - macd
        - macd_signal
        - macd_hist
        - bb_upper
        - bb_middle
        - bb_lower
        - sma_50
        - sma_200

        NaN indicator values are converted to None.
        Returns number of inserted/updated metric rows.
        """
        df = self.get_ohlcv_data(ticker=ticker, limit=500)
        if df.empty:
            return 0

        prices = self._to_float_array(df["close"])
        dates = pd.to_datetime(df["date"], errors="coerce")

        try:
            rsi = self.calculate_rsi(prices, period=14)
            macd, macd_signal, macd_hist = self.calculate_macd(prices)
            bb_upper, bb_middle, bb_lower = self.calculate_bollinger_bands(prices, period=20, std_dev=2)
            sma_50 = self.calculate_sma(prices, period=50)
            sma_200 = self.calculate_sma(prices, period=200)
        except Exception:
            logger.exception("Failed computing technical arrays for %s", ticker)
            return 0

        metric_map = {
            "rsi": rsi,
            "macd": macd,
            "macd_signal": macd_signal,
            "macd_hist": macd_hist,
            "bb_upper": bb_upper,
            "bb_middle": bb_middle,
            "bb_lower": bb_lower,
            "sma_50": sma_50,
            "sma_200": sma_200,
        }

        rows = []
        created_at = pd.Timestamp.utcnow().isoformat()
        ticker_u = str(ticker).upper().strip()

        for idx in range(len(df)):
            dt = dates.iloc[idx]
            if pd.isna(dt):
                continue
            date_str = dt.date().isoformat()
            for name, arr in metric_map.items():
                rows.append(
                    (
                        ticker_u,
                        date_str,
                        name,
                        self._clean_sql_value(arr[idx]),
                        created_at,
                    )
                )

        if not rows:
            logger.warning("No technical rows generated for %s", ticker_u)
            return 0

        sql = """
            INSERT INTO technicals (ticker, date, name, value, created_at_utc)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(ticker, date, name)
            DO UPDATE SET
                value = excluded.value,
                created_at_utc = excluded.created_at_utc
        """

        try:
            with self._connect() as conn:
                before = conn.total_changes
                conn.executemany(sql, rows)
                changed = conn.total_changes - before
        except Exception:
            logger.exception("Failed saving technicals for %s", ticker_u)
            return 0

        logger.info("✅ Technicals saved for %s (%d rows)", ticker_u, len(df))
        return int(changed)

