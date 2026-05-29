import React from 'react';

const SIGNAL_COLORS = {
  OVERSOLD: '#3b82f6',
  GOLDEN_CROSS: '#10b981',
  MACD_BULLISH: '#8b5cf6',
  SUPPORT: '#f59e0b',
  RSI_MACD_CONVERGENCE: '#ec4899',
  OVERBOUGHT: '#ef4444',
};

function SignalsList({ signals, onSelectTicker, selectedTicker }) {
  if (!signals || signals.length === 0) {
    return <div className="signals-list empty">No signals yet</div>;
  }

  const sortedSignals = [...signals]
    .sort((a, b) => (b.strength ?? 0) - (a.strength ?? 0))
    .slice(0, 15);

  return (
    <div className="signals-list">
      {sortedSignals.map((signal, index) => (
        <button
          type="button"
          key={`${signal.ticker}-${signal.type}-${index}`}
          className={`signal-item ${selectedTicker === signal.ticker ? 'selected' : ''}`}
          onClick={() => onSelectTicker?.(signal.ticker)}
        >
          <div className="signal-rank">{index + 1}</div>

          <div className="signal-content">
            <div className="signal-header">
              <span className="signal-ticker">{signal.ticker}</span>
              <span
                className="signal-type-badge"
                style={{
                  backgroundColor: SIGNAL_COLORS[signal.type] || '#6b7280',
                }}
              >
                {signal.type}
              </span>
            </div>

            <div className="signal-bar">
              <div
                className="signal-bar-fill"
                style={{ width: `${signal.strength ?? 0}%` }}
              />
            </div>

            <p className="signal-reason">{signal.reason}</p>
            <div className="signal-strength">
              {Number(signal.strength ?? 0).toFixed(0)}% strength
            </div>
          </div>
        </button>
      ))}
    </div>
  );
}

export default SignalsList;
