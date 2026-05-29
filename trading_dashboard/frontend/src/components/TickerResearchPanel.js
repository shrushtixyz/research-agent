import React, { useEffect, useState } from 'react';
import axios from 'axios';

const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000/api';

function actionClass(action) {
  const a = (action || '').toUpperCase();
  if (a.includes('BUY')) return 'action-buy';
  if (a.includes('TRIM') || a.includes('SELL')) return 'action-trim';
  return 'action-hold';
}

function TickerResearchPanel({ ticker, researchSummary, onClose }) {
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [showFullSource, setShowFullSource] = useState(false);

  useEffect(() => {
    if (!ticker) return;
    setLoading(true);
    setShowFullSource(false);
    axios
      .get(`${API_URL}/ticker/${ticker}/research`)
      .then((res) => {
        setDetail(res.data?.data || researchSummary || null);
      })
      .catch(() => setDetail(researchSummary || null))
      .finally(() => setLoading(false));
  }, [ticker, researchSummary]);

  if (!ticker) return null;

  const data = detail || researchSummary;
  if (loading && !data) {
    return (
      <div className="ticker-research-panel loading">
        <p>Loading research for {ticker}…</p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="ticker-research-panel empty">
        <div className="panel-header">
          <h2>{ticker}</h2>
          {onClose && (
            <button type="button" className="panel-close" onClick={onClose}>
              ×
            </button>
          )}
        </div>
        <p className="muted">No research conviction for this ticker yet.</p>
        <p className="muted small">Drop a transcript above to extract thesis and conviction.</p>
      </div>
    );
  }

  const causal = data.causal_map || {};
  const drivers = causal.drivers || causal.signals_supporting_thesis || [];
  const breaking = causal.signals_breaking_thesis || [];

  return (
    <div className="ticker-research-panel">
      <div className="panel-header">
        <h2>{ticker} — Research</h2>
        {onClose && (
          <button type="button" className="panel-close" onClick={onClose}>
            ×
          </button>
        )}
      </div>

      <div className="conviction-hero">
        <div className="conviction-score">{data.conviction}%</div>
        <div className="conviction-meta">
          <span className={`action-badge ${actionClass(data.action)}`}>{data.action}</span>
          {data.change != null && data.change !== 0 && (
            <span className={data.change > 0 ? 'change-up' : 'change-down'}>
              {data.change > 0 ? '+' : ''}
              {data.change} vs prior
            </span>
          )}
          {data.status && <span className="status-tag">{data.status}</span>}
        </div>
      </div>

      {data.thesis && <p className="research-thesis">{data.thesis}</p>}
      {causal.thesis && !data.thesis && <p className="research-thesis">{causal.thesis}</p>}

      {data.next_catalyst && (
        <div className="research-block">
          <strong>Next catalyst</strong>
          <p>{data.next_catalyst}</p>
        </div>
      )}

      {drivers.length > 0 && (
        <div className="research-block">
          <strong>Supporting drivers</strong>
          <ul>
            {drivers.map((d, i) => (
              <li key={i}>{typeof d === 'string' ? d : d.impact || d.signal || JSON.stringify(d)}</li>
            ))}
          </ul>
        </div>
      )}

      {breaking.length > 0 && (
        <div className="research-block warning-block">
          <strong>Thesis breaks</strong>
          <ul>
            {breaking.map((d, i) => (
              <li key={i}>{typeof d === 'string' ? d : d.impact || JSON.stringify(d)}</li>
            ))}
          </ul>
        </div>
      )}

      {data.watch_for?.length > 0 && (
        <div className="research-block">
          <strong>Watch for</strong>
          <ul>
            {data.watch_for.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="research-block source-block">
        <strong>Source</strong>
        <p className="source-meta">
          Transcript #{data.ingest_id}
          {data.ingested_at && (
            <> · {new Date(data.ingested_at).toLocaleString()}</>
          )}
        </p>
        {data.source_excerpt && (
          <blockquote className="source-excerpt">{data.source_excerpt}</blockquote>
        )}
        {data.full_source && (
          <>
            <button
              type="button"
              className="btn-link"
              onClick={() => setShowFullSource((v) => !v)}
            >
              {showFullSource ? 'Hide full transcript' : 'Show full transcript'}
            </button>
            {showFullSource && (
              <pre className="full-source">{data.full_source}</pre>
            )}
          </>
        )}
      </div>

      {data.signals?.length > 0 && (
        <div className="research-block">
          <strong>Extracted signals</strong>
          <ul className="extracted-signals">
            {data.signals.map((s, i) => (
              <li key={i}>
                <span className="signal-type-tag">{s.signal_type}</span>
                <span className={`sentiment-${(s.sentiment || '').toLowerCase()}`}>
                  {s.sentiment}
                </span>
                {s.confidence != null && (
                  <span className="signal-conf">{Math.round(s.confidence * 100)}%</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default TickerResearchPanel;
