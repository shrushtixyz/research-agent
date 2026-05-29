"""
FastAPI server for the trading dashboard React frontend.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import BackgroundTasks, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.data_collectors.market_data import MarketDataCollector
from backend.processing.agent import SignalExtractionAgent
from backend.processing.signals import SignalGenerator
from backend.processing.technical_analysis import TechnicalAnalyzer


logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "market.db"

VALID_SECTORS = frozenset(MarketDataCollector.DEFAULT_TICKERS.keys())

app = FastAPI(
    title="Trading Dashboard API",
    description="Market data, technicals, and signals for yfinance trading dashboard",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

collector = MarketDataCollector(DB_PATH)
analyzer = TechnicalAnalyzer(DB_PATH)
signal_gen = SignalGenerator(DB_PATH)
agent = SignalExtractionAgent(DB_PATH)

connected_clients: Set[WebSocket] = set()
agent_ws_clients: Set[WebSocket] = set()
_refresh_lock = asyncio.Lock()


class IngestRequest(BaseModel):
    text: str = Field(..., min_length=10, description="Raw transcript or research text")


async def _broadcast_agent(payload: Dict[str, Any]) -> None:
    """Push agent output to all /ws/agent subscribers."""
    if not agent_ws_clients:
        return
    message = json.dumps({"type": "agent", "data": payload, "timestamp": _now_iso()}, default=str)
    dead: Set[WebSocket] = set()
    for ws in agent_ws_clients:
        try:
            await ws.send_text(message)
        except Exception:
            dead.add(ws)
    agent_ws_clients.difference_update(dead)


async def _broadcast_research(research: Dict[str, Any], ingest_id: Optional[int] = None) -> None:
    """Notify clients that ticker research was updated."""
    if not agent_ws_clients:
        return
    message = json.dumps(
        {
            "type": "research_updated",
            "data": {"research": research, "ingest_id": ingest_id},
            "timestamp": _now_iso(),
        },
        default=str,
    )
    dead: Set[WebSocket] = set()
    for ws in agent_ws_clients:
        try:
            await ws.send_text(message)
        except Exception:
            dead.add(ws)
    agent_ws_clients.difference_update(dead)


async def _broadcast_brief(brief: Dict[str, Any], ingest_id: Optional[int] = None) -> None:
    if not agent_ws_clients:
        return
    message = json.dumps(
        {
            "type": "brief_updated",
            "data": {**brief, "ingest_id": ingest_id},
            "timestamp": _now_iso(),
        },
        default=str,
    )
    dead: Set[WebSocket] = set()
    for ws in agent_ws_clients:
        try:
            await ws.send_text(message)
        except Exception:
            dead.add(ws)
    agent_ws_clients.difference_update(dead)


async def _run_ingest_background(ingest_id: int) -> None:
    """Background transcript processing + WebSocket push."""
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, lambda: agent.run_ingest(ingest_id))
        if result.get("error"):
            logger.warning("Background ingest %s failed: %s", ingest_id, result["error"])
            return
        research = agent.get_all_ticker_research()
        await _broadcast_research(research, ingest_id)
        brief = agent.get_research_brief()
        await _broadcast_brief(brief, ingest_id)
    except Exception:
        logger.exception("Background ingest failed for id=%s", ingest_id)


def _now_iso() -> str:
    return datetime.now().isoformat()


def _all_tickers() -> List[str]:
    tickers: List[str] = []
    for group in collector.tickers.values():
        tickers.extend([str(t).upper().strip() for t in group if str(t).strip()])
    return sorted(set(tickers))


def _prices_df_to_dict(df) -> Dict[str, Any]:
    if df is None or getattr(df, "empty", True):
        return {}
    out: Dict[str, Any] = {}
    for _, row in df.iterrows():
        ticker = str(row.get("ticker", "")).upper()
        if not ticker:
            continue
        out[ticker] = {
            "price": row.get("price"),
            "change_pct": row.get("change_pct"),
            "high_52w": row.get("high_52w"),
            "low_52w": row.get("low_52w"),
            "volume": row.get("volume"),
            "timestamp_utc": row.get("timestamp_utc"),
        }
    return out


def _merge_prices_with_technicals(
    prices: Dict[str, Any], technicals: Dict[str, Any]
) -> Dict[str, Any]:
    """Fill missing live prices from DB technicals (close) so the UI always has a number."""
    merged = dict(prices)
    for ticker, tech in technicals.items():
        if not tech or tech.get("error"):
            continue
        row = dict(merged.get(ticker) or {})
        if row.get("price") is None and tech.get("close") is not None:
            row["price"] = tech["close"]
        if row.get("high_52w") is None and tech.get("year_high") is not None:
            row["high_52w"] = tech["year_high"]
        if row.get("low_52w") is None and tech.get("year_low") is not None:
            row["low_52w"] = tech["year_low"]
        merged[ticker] = row
    return merged


def _technicals_from_db(tickers: List[str]) -> Dict[str, Any]:
    """Fast path: latest technical snapshot per ticker (no Yahoo calls)."""
    return {t: analyzer.analyze(t) for t in tickers}


def _run_full_refresh() -> Dict[str, Any]:
    """Blocking sync: OHLCV → technicals → signals."""
    logger.info("Starting full data refresh...")
    sync_results = collector.sync_all_tickers(period="2y")
    synced = sum(1 for n in sync_results.values() if n > 0)

    tech_saved = 0
    for ticker in _all_tickers():
        if analyzer.save_technicals(ticker) > 0:
            tech_saved += 1

    signal_rows = 0
    for ticker in _all_tickers():
        signals = signal_gen.generate_signals(ticker)
        if signals:
            signal_rows += signal_gen.save_signals(ticker, signals)

    logger.info(
        "Refresh complete: synced=%d/%d technicals=%d signal_rows=%d",
        synced,
        len(sync_results),
        tech_saved,
        signal_rows,
    )
    return {
        "synced_tickers": synced,
        "technicals_tickers": tech_saved,
        "signal_rows": signal_rows,
    }


@app.get("/")
async def root() -> Dict[str, Any]:
    """API index — the React UI runs on http://localhost:3000 (npm start)."""
    return {
        "message": "Trading Dashboard API (backend only)",
        "ui": "Start React: cd frontend && npm start → http://localhost:3000",
        "docs": "/docs",
        "health": "/api/health",
        "dashboard_data": "/api/dashboard",
        "endpoints": {
            "tickers": "/api/tickers",
            "dashboard": "/api/dashboard",
            "signals": "/api/signals",
            "ticker": "/api/ticker/{ticker}",
            "sector": "/api/sector/{sector}",
            "top_movers": "/api/top-movers",
            "refresh": "POST /api/refresh",
            "ingest": "POST /api/ingest",
            "ingest_status": "GET /api/ingest/{ingest_id}",
            "research": "GET /api/research",
            "research_brief": "GET /api/research/brief",
            "ticker_research": "GET /api/ticker/{ticker}/research",
            "agent_latest": "GET /api/agent/latest",
            "ws_prices": "ws://localhost:8000/ws/prices",
            "ws_signals": "ws://localhost:8000/ws/signals",
            "ws_agent": "ws://localhost:8000/ws/agent",
        },
    }


@app.on_event("startup")
async def startup_event() -> None:
    logger.info("🚀 Starting server...")
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, _run_full_refresh)


@app.get("/api/health")
async def health_check() -> Dict[str, str]:
    return {"status": "ok", "timestamp": _now_iso()}


@app.get("/api/tickers")
async def get_all_tickers() -> Dict[str, List[str]]:
    return collector.tickers


@app.get("/api/ticker/{ticker}")
async def get_ticker_data(ticker: str) -> Dict[str, Any]:
    try:
        tech_data = analyzer.analyze(ticker.upper())
        if tech_data.get("error"):
            return {"success": False, "error": tech_data["error"], "data": tech_data}
        return {"success": True, "data": tech_data}
    except Exception as exc:
        logger.exception("get_ticker_data failed for %s", ticker)
        return {"success": False, "error": str(exc)}


@app.get("/api/ticker/{ticker}/signals")
async def get_ticker_signals_endpoint(ticker: str) -> Dict[str, Any]:
    try:
        signals = signal_gen.get_ticker_signals(ticker.upper())
        return {"ticker": ticker.upper(), "signals": signals}
    except Exception as exc:
        logger.exception("get_ticker_signals failed for %s", ticker)
        return {"ticker": ticker.upper(), "signals": [], "error": str(exc)}


@app.get("/api/ticker/{ticker}/research")
async def get_ticker_research_endpoint(ticker: str) -> Dict[str, Any]:
    """Latest conviction research for a ticker (backed by stored transcript)."""
    try:
        data = agent.get_ticker_research(ticker.upper())
        if not data:
            return {"success": True, "ticker": ticker.upper(), "data": None}
        # Don't send full transcript in list views; include here for detail panel
        return {"success": True, "ticker": ticker.upper(), "data": data}
    except Exception as exc:
        logger.exception("get_ticker_research failed for %s", ticker)
        return {"success": False, "ticker": ticker.upper(), "error": str(exc)}


@app.get("/api/research")
async def get_all_research() -> Dict[str, Any]:
    try:
        research = agent.get_all_ticker_research()
        return {"success": True, "research": research, "count": len(research)}
    except Exception as exc:
        logger.exception("get_all_research failed")
        return {"success": False, "research": {}, "error": str(exc)}


@app.get("/api/research/brief")
async def get_research_brief() -> Dict[str, Any]:
    try:
        brief = agent.get_research_brief()
        return {"success": True, **brief}
    except Exception as exc:
        logger.exception("get_research_brief failed")
        return {"success": False, "error": str(exc)}


@app.get("/api/signals")
async def get_all_signals_endpoint(limit: int = 20) -> Dict[str, Any]:
    try:
        signals = signal_gen.get_all_signals(limit=limit)
        return {"count": len(signals), "signals": signals}
    except Exception as exc:
        logger.exception("get_all_signals failed")
        return {"count": 0, "signals": [], "error": str(exc)}


@app.get("/api/dashboard")
async def get_dashboard_data() -> Dict[str, Any]:
    now = _now_iso()
    tickers = _all_tickers()
    try:
        loop = asyncio.get_running_loop()
        # Fast: technicals + signals from SQLite first
        technicals = await loop.run_in_executor(None, lambda: _technicals_from_db(tickers))
        signals = signal_gen.get_all_signals(20)

        # Start from DB cache so the UI loads instantly
        prices = _merge_prices_with_technicals({}, technicals)

        try:
            prices_df = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: collector.fetch_current_data(tickers)),
                timeout=10.0,
            )
            prices = _merge_prices_with_technicals(
                _prices_df_to_dict(prices_df), technicals
            )
        except asyncio.TimeoutError:
            logger.warning("Live price fetch timed out — using DB cache")
        except Exception:
            logger.exception("Live price fetch failed — using DB cache")

        research = await loop.run_in_executor(None, agent.get_all_ticker_research)
        brief = await loop.run_in_executor(
            None, lambda: agent.get_research_brief(live_quotes=False)
        )

        return {
            "prices": prices,
            "signals": signals,
            "technicals": technicals,
            "research": research,
            "brief": brief,
            "timestamp": now,
            "last_updated": now,
        }
    except Exception as exc:
        logger.exception("get_dashboard_data failed")
        return {
            "prices": {},
            "signals": [],
            "technicals": {},
            "research": {},
            "brief": {},
            "timestamp": now,
            "last_updated": now,
            "error": str(exc),
        }


@app.get("/api/sector/{sector}")
async def get_sector_data(sector: str) -> Dict[str, Any]:
    sector_u = sector.upper()
    now = _now_iso()
    if sector_u not in VALID_SECTORS:
        return {
            "sector": sector_u,
            "tickers": [],
            "data": {},
            "timestamp": now,
            "error": f"Invalid sector. Use one of: {sorted(VALID_SECTORS)}",
        }

    tickers = [str(t).upper() for t in collector.tickers.get(sector_u, [])]
    if not tickers:
        return {"sector": sector_u, "tickers": [], "data": {}, "timestamp": now}

    try:
        loop = asyncio.get_running_loop()
        prices_df = await loop.run_in_executor(
            None, lambda: collector.fetch_current_data(tickers)
        )
        technicals = {t: analyzer.analyze(t) for t in tickers}
        prices = _merge_prices_with_technicals(_prices_df_to_dict(prices_df), technicals)

        data: Dict[str, Any] = {}
        for t in tickers:
            data[t] = {
                "price": prices.get(t, {}),
                "signals": signal_gen.get_ticker_signals(t),
                "technical": technicals[t],
            }

        return {"sector": sector_u, "tickers": tickers, "data": data, "timestamp": now}
    except Exception as exc:
        logger.exception("get_sector_data failed for %s", sector_u)
        return {
            "sector": sector_u,
            "tickers": tickers,
            "data": {},
            "timestamp": now,
            "error": str(exc),
        }


@app.get("/api/top-movers")
async def get_top_movers(limit: int = 10) -> Dict[str, Any]:
    now = _now_iso()
    tickers = _all_tickers()
    half = max(1, limit // 2)

    try:
        loop = asyncio.get_running_loop()
        prices_df = await loop.run_in_executor(
            None, lambda: collector.fetch_current_data(tickers)
        )
        if prices_df is None or prices_df.empty:
            return {"gainers": [], "losers": [], "timestamp": now}

        df = prices_df.copy()
        df["change_pct"] = df["change_pct"].fillna(0)
        df = df.sort_values("change_pct", ascending=False)

        gainers = df.head(half).to_dict(orient="records")
        losers = df.tail(half).sort_values("change_pct", ascending=True).to_dict(orient="records")

        return {"gainers": gainers, "losers": losers, "timestamp": now}
    except Exception as exc:
        logger.exception("get_top_movers failed")
        return {"gainers": [], "losers": [], "timestamp": now, "error": str(exc)}


async def _refresh_background() -> None:
    async with _refresh_lock:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _run_full_refresh)


@app.post("/api/refresh")
async def refresh_data(background_tasks: BackgroundTasks) -> Dict[str, str]:
    background_tasks.add_task(_refresh_background)
    return {"status": "refreshing", "timestamp": _now_iso()}


@app.post("/api/ingest")
async def ingest_transcript(
    body: IngestRequest, background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """Queue transcript for background analysis; returns immediately."""
    try:
        text = body.text.strip()
        if len(text) < 10:
            return {"success": False, "error": "Transcript too short (min 10 chars)"}
        ingest_id = agent.queue_transcript(text)
        background_tasks.add_task(_run_ingest_background, ingest_id)
        return {
            "success": True,
            "ingest_id": ingest_id,
            "status": "processing",
            "message": "Transcript queued — conviction will update on matching tickers",
        }
    except Exception as exc:
        logger.exception("ingest_transcript queue failed")
        return {"success": False, "error": str(exc)}


@app.get("/api/ingest/{ingest_id}")
async def get_ingest_status(ingest_id: int) -> Dict[str, Any]:
    try:
        status = agent.get_ingest_status(ingest_id)
        if not status:
            return {"success": False, "error": "Ingest not found"}
        research = agent.get_research_for_ingest(ingest_id) if status["status"] == "done" else {}
        return {"success": True, **status, "research": research}
    except Exception as exc:
        logger.exception("get_ingest_status failed")
        return {"success": False, "error": str(exc)}


@app.get("/api/agent/latest")
async def get_latest_agent_output() -> Dict[str, Any]:
    """Return last agent dashboard output (conviction maps, divergences, etc.)."""
    try:
        data = agent.get_latest_dashboard()
        if not data:
            return {"success": True, "data": None, "message": "No research ingested yet"}
        return {"success": True, "data": data}
    except Exception as exc:
        logger.exception("get_latest_agent_output failed")
        return {"success": False, "error": str(exc)}


@app.websocket("/ws/agent")
async def websocket_agent(websocket: WebSocket) -> None:
    """Stream latest agent conviction output (pushes on ingest + heartbeat)."""
    await websocket.accept()
    agent_ws_clients.add(websocket)
    logger.info("WebSocket /ws/agent connected (%d clients)", len(agent_ws_clients))

    latest = agent.get_latest_dashboard()
    research = agent.get_all_ticker_research()
    brief = agent.get_research_brief()
    if research or brief.get("has_research"):
        try:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "brief_updated",
                        "data": {**brief, "ingest_id": None},
                        "timestamp": _now_iso(),
                    },
                    default=str,
                )
            )
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "research_updated",
                        "data": {"research": research, "ingest_id": None},
                        "timestamp": _now_iso(),
                    },
                    default=str,
                )
            )
        except Exception:
            logger.exception("Failed sending initial research snapshot")

    try:
        while True:
            await asyncio.sleep(60)
            research = agent.get_all_ticker_research()
            if research:
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "research_updated",
                            "data": {"research": research, "ingest_id": None},
                            "timestamp": _now_iso(),
                        },
                        default=str,
                    )
                )
    except WebSocketDisconnect:
        logger.info("WebSocket /ws/agent disconnected")
    except Exception:
        logger.exception("WebSocket /ws/agent error")
    finally:
        agent_ws_clients.discard(websocket)


@app.websocket("/ws/prices")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    connected_clients.add(websocket)
    logger.info("WebSocket /ws/prices connected (%d clients)", len(connected_clients))

    try:
        while True:
            try:
                tickers = _all_tickers()
                loop = asyncio.get_running_loop()
                prices_df = await loop.run_in_executor(
                    None, lambda: collector.fetch_current_data(tickers)
                )
                payload = {
                    "type": "prices",
                    "data": _prices_df_to_dict(prices_df),
                    "timestamp": _now_iso(),
                }
                await websocket.send_text(json.dumps(payload, default=str))
            except Exception:
                logger.exception("Error sending price update over WebSocket")

            await asyncio.sleep(30)
    except WebSocketDisconnect:
        logger.info("WebSocket /ws/prices disconnected")
    except Exception:
        logger.exception("WebSocket /ws/prices error")
    finally:
        connected_clients.discard(websocket)


@app.websocket("/ws/signals")
async def websocket_signals(websocket: WebSocket) -> None:
    await websocket.accept()
    logger.info("WebSocket /ws/signals connected")

    try:
        while True:
            try:
                signals = signal_gen.get_all_signals(50)
                payload = {
                    "type": "signals",
                    "data": signals,
                    "timestamp": _now_iso(),
                }
                await websocket.send_text(json.dumps(payload, default=str))
            except Exception:
                logger.exception("Error sending signals over WebSocket")

            await asyncio.sleep(60)
    except WebSocketDisconnect:
        logger.info("WebSocket /ws/signals disconnected")
    except Exception:
        logger.exception("WebSocket /ws/signals error")


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
