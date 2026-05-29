import React, { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import StockCard from '../components/StockCard';
import TranscriptDropzone from '../components/TranscriptDropzone';
import TickerResearchPanel from '../components/TickerResearchPanel';
import ResearchHome from '../components/ResearchHome';
import { useWebSocket } from '../hooks/useWebSocket';

const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000/api';
const WS_URL = process.env.REACT_APP_WS_URL || 'ws://localhost:8000/ws/prices';
const WS_AGENT_URL =
  process.env.REACT_APP_WS_AGENT_URL || 'ws://localhost:8000/ws/agent';

const SECTORS = {
  AI_COMPUTE: ['NVDA', 'AMD', 'AVGO', 'MRVL', 'TSM'],
  MEMORY: ['MU', 'WDC', 'STX', 'PSTG', 'NTAP'],
  POWER_GRID: ['VST', 'CEG', 'NRG', 'NEE', 'ETN'],
  QUANTUM: ['IONQ', 'QBTS', 'RGTI', 'QUBT', 'IBM'],
  CRYPTO_RAILS: ['COIN', 'MSTR', 'HOOD', 'MARA', 'CLSK'],
  MACRO: ['GLD', 'USO', 'XLE', 'TLT', 'UUP'],
};

const SECTOR_LABELS = {
  AI_COMPUTE: 'AI Compute',
  MEMORY: 'Memory',
  POWER_GRID: 'Power & Grid',
  QUANTUM: 'Quantum',
  CRYPTO_RAILS: 'Crypto Rails',
  MACRO: 'Macro',
};

const emptyBrief = {
  brief: { date: '', sources: [], summary: '' },
  narrative_engine: {},
  signal_layers: {},
  positions: [],
  opportunities: [],
  macro_risks: [],
  has_research: false,
};

const emptyDashboard = {
  prices: {},
  signals: [],
  technicals: {},
  research: {},
  brief: emptyBrief,
  timestamp: null,
};

function formatToday() {
  return new Date().toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  });
}

function normalizePriceData(priceData, technicalData) {
  if (!priceData && !technicalData) return null;
  const p = { ...(priceData || {}) };
  if ((p.price == null || Number.isNaN(p.price)) && technicalData?.close != null) {
    p.price = technicalData.close;
  }
  if (p.change_pct == null) p.change_pct = 0;
  return p;
}

function Dashboard() {
  const [activeSector, setActiveSector] = useState('AI_COMPUTE');
  const [dashboardData, setDashboardData] = useState(emptyDashboard);
  const [loading, setLoading] = useState(true);
  const [selectedTicker, setSelectedTicker] = useState(null);
  const [showMarkets, setShowMarkets] = useState(false);
  const [error, setError] = useState(null);

  const { data: wsData } = useWebSocket(WS_URL);
  const { data: agentWsData } = useWebSocket(WS_AGENT_URL);

  const fetchDashboard = useCallback(async () => {
    try {
      const response = await axios.get(`${API_URL}/dashboard`, { timeout: 25000 });
      setDashboardData((prev) => ({
        ...prev,
        ...response.data,
        research: response.data.research || prev.research || {},
        brief: response.data.brief || prev.brief || emptyBrief,
      }));
      setError(null);

      // Enrich opportunities with live quotes in background (non-blocking)
      axios.get(`${API_URL}/research/brief`, { timeout: 30000 }).then((res) => {
        if (res.data?.opportunities?.length) {
          setDashboardData((prev) => ({
            ...prev,
            brief: {
              ...prev.brief,
              ...res.data,
              brief: res.data.brief || prev.brief?.brief,
            },
          }));
        }
      }).catch(() => {});
    } catch (err) {
      console.error('Error fetching dashboard:', err);
      setError('Cannot reach API. Is the backend running on port 8000?');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDashboard();
    const interval = setInterval(fetchDashboard, 30000);
    return () => clearInterval(interval);
  }, [fetchDashboard]);

  useEffect(() => {
    if (wsData?.type === 'prices' && wsData.data) {
      setDashboardData((prev) => ({
        ...prev,
        prices: { ...prev.prices, ...wsData.data },
        timestamp: wsData.timestamp || prev.timestamp,
      }));
    }
  }, [wsData]);

  useEffect(() => {
    if (agentWsData?.type === 'research_updated' && agentWsData.data?.research) {
      setDashboardData((prev) => ({
        ...prev,
        research: { ...prev.research, ...agentWsData.data.research },
      }));
    }
    if (agentWsData?.type === 'brief_updated' && agentWsData.data) {
      const { ingest_id: _ingestId, ...briefPayload } = agentWsData.data;
      setDashboardData((prev) => ({
        ...prev,
        brief: {
          ...prev.brief,
          ...briefPayload,
        },
      }));
    }
  }, [agentWsData]);

  const handleResearchComplete = useCallback(async (research) => {
    setDashboardData((prev) => ({
      ...prev,
      research: { ...prev.research, ...research },
    }));
    try {
      const res = await axios.get(`${API_URL}/research/brief`);
      if (res.data?.success !== false) {
        setDashboardData((prev) => ({
          ...prev,
          brief: {
            brief: res.data.brief,
            narrative_engine: res.data.narrative_engine || {},
            signal_layers: res.data.signal_layers || {},
            positions: res.data.positions,
            opportunities: res.data.opportunities,
            macro_risks: res.data.macro_risks,
            has_research: res.data.has_research,
          },
        }));
      }
    } catch (err) {
      console.error('Failed to refresh brief:', err);
    }
  }, []);

  const handleSelectTicker = (ticker) => {
    setSelectedTicker(ticker);
    setShowMarkets(true);
    const sectorForTicker = Object.entries(SECTORS).find(([, tickers]) =>
      tickers.includes(ticker)
    );
    if (sectorForTicker) {
      setActiveSector(sectorForTicker[0]);
    }
    setTimeout(() => {
      document.getElementById('markets-section')?.scrollIntoView({ behavior: 'smooth' });
    }, 100);
  };

  const sectorTickers = SECTORS[activeSector] || [];
  const research = dashboardData.research || {};
  const brief = dashboardData.brief || emptyBrief;

  const signalsForTicker = (ticker) =>
    (dashboardData.signals || []).filter((s) => s.ticker === ticker);

  if (loading) {
    return <div className="dashboard loading">Loading dashboard...</div>;
  }

  const selectedResearch = selectedTicker ? research[selectedTicker] : null;
  const briefDate = brief?.brief?.date || formatToday();

  return (
    <div className="dashboard research-dashboard">
      <div className="page-header">
        <p className="page-label">Research Agent</p>
        <p className="page-date">{briefDate}</p>
      </div>

      {error && <div className="dashboard-error">{error}</div>}

      <ResearchHome
        brief={brief}
        research={research}
        onSelectTicker={handleSelectTicker}
      />

      <div className="markets-toggle-wrap">
        <button
          type="button"
          className="markets-toggle"
          onClick={() => setShowMarkets((v) => !v)}
        >
          {showMarkets ? '▾ Hide live markets' : '▸ Show live markets & prices'}
        </button>
      </div>

      {showMarkets && (
        <div id="markets-section" className="markets-section">
          <nav className="sector-tabs">
            {Object.keys(SECTORS).map((sector) => (
              <button
                key={sector}
                type="button"
                className={`tab ${activeSector === sector ? 'active' : ''}`}
                onClick={() => setActiveSector(sector)}
              >
                {SECTOR_LABELS[sector] || sector.replace(/_/g, ' ')}
              </button>
            ))}
          </nav>

          <div className="dashboard-content">
            <section className="stocks-section">
              <h2>{SECTOR_LABELS[activeSector] || activeSector.replace(/_/g, ' ')}</h2>
              <div className="stocks-grid">
                {sectorTickers.map((ticker) => (
                  <StockCard
                    key={ticker}
                    ticker={ticker}
                    priceData={normalizePriceData(
                      dashboardData.prices[ticker],
                      dashboardData.technicals[ticker]
                    )}
                    technicalData={dashboardData.technicals[ticker]}
                    signals={signalsForTicker(ticker)}
                    research={research[ticker]}
                    highlighted={selectedTicker === ticker}
                    onSelect={setSelectedTicker}
                  />
                ))}
              </div>
            </section>

            <aside className="signals-panel">
              {selectedTicker ? (
                <TickerResearchPanel
                  ticker={selectedTicker}
                  researchSummary={selectedResearch}
                  onClose={() => setSelectedTicker(null)}
                />
              ) : (
                <p className="muted small">
                  Click a position above or a stock card to view conviction & source.
                </p>
              )}
            </aside>
          </div>
        </div>
      )}

      <TranscriptDropzone
        onComplete={handleResearchComplete}
        onError={(msg) => setError(msg)}
      />

      <footer className="dashboard-footer">
        <p>
          Last updated:{' '}
          {dashboardData.timestamp
            ? new Date(dashboardData.timestamp).toLocaleString()
            : '—'}
        </p>
      </footer>
    </div>
  );
}

export default Dashboard;
