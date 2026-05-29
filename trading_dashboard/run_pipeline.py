#!/usr/bin/env python3
"""Sync OHLCV from Yahoo and compute technical indicators."""

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backend.data_collectors.market_data import MarketDataCollector
from backend.processing.technical_analysis import TechnicalAnalyzer
from backend.processing.signals import SignalGenerator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("run_pipeline")

DB_PATH = ROOT / "data" / "market.db"


def main() -> int:
    logger.info("Database: %s", DB_PATH)

    collector = MarketDataCollector(DB_PATH)
    logger.info("Syncing historical data for all tickers...")
    sync_results = collector.sync_all_tickers(period="2y")
    ok = sum(1 for n in sync_results.values() if n > 0)
    logger.info("Sync complete: %d/%d tickers inserted rows", ok, len(sync_results))

    analyzer = TechnicalAnalyzer(DB_PATH)
    tickers = sorted({t for group in collector.tickers.values() for t in group})
    saved = 0
    for ticker in tickers:
        n = analyzer.save_technicals(ticker)
        if n > 0:
            saved += 1
        summary = analyzer.analyze(ticker)
        if summary.get("error"):
            logger.warning("%s: %s", ticker, summary["error"])
        else:
            logger.info(
                "%s close=%s rsi=%s macd=%s sma50=%s sma200=%s",
                ticker,
                summary.get("close"),
                summary.get("rsi"),
                summary.get("macd"),
                summary.get("sma_50"),
                summary.get("sma_200"),
            )

    logger.info("Technicals saved for %d tickers", saved)

    generator = SignalGenerator(DB_PATH)
    signal_count = 0
    for ticker in tickers:
        sigs = generator.generate_signals(ticker)
        if sigs:
            generator.save_signals(ticker, sigs)
            signal_count += len(sigs)
            logger.info("%s signals: %s", ticker, [s["type"] for s in sigs])

    top = generator.get_all_signals(limit=10)
    logger.info("Top signals today (%d): %s", len(top), top)
    logger.info("Total signals saved today: %d", signal_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
