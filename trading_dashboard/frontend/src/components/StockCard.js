import React from 'react';

function actionClass(action) {
  const a = (action || '').toUpperCase();
  if (a.includes('BUY')) return 'action-buy';
  if (a.includes('TRIM') || a.includes('SELL')) return 'action-trim';
  return 'action-hold';
}

function StockCard({
  ticker,
  priceData,
  technicalData,
  signals,
  research,
  highlighted,
  onSelect,
}) {
  if (!priceData && !technicalData) {
    return <div className="stock-card loading">Loading {ticker}...</div>;
  }
  if (!priceData) {
    priceData = { price: technicalData?.close, change_pct: 0 };
  }

  const priceChange = priceData.change_pct ?? priceData.pct_change ?? 0;
  const priceChangeColor = priceChange >= 0 ? '#10b981' : '#ef4444';
  const price = priceData.price ?? 0;

  const high52 = priceData.high_52w ?? priceData['52w_high'];
  const low52 = priceData.low_52w ?? priceData['52w_low'];
  const volume = priceData.volume ?? 0;

  const rsi = technicalData?.rsi;
  const rsiColor = rsi < 30 ? '#3b82f6' : rsi > 70 ? '#f59e0b' : '#6b7280';

  const macd = technicalData?.macd;
  const macdSignal = technicalData?.macd_signal;
  const isMacdBullish = macd != null && macdSignal != null && macd > macdSignal;

  const sma50 = technicalData?.sma_50;
  const sma200 = technicalData?.sma_200;
  const isGoldenCross = sma50 != null && sma200 != null && sma50 > sma200;

  const topSignal = signals && signals.length > 0 ? signals[0] : null;

  return (
    <div
      className={`stock-card ${highlighted ? 'highlighted' : ''} ${research ? 'has-research' : ''}`}
      onClick={() => onSelect?.(ticker)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect?.(ticker);
        }
      }}
      role="button"
      tabIndex={0}
    >
      <div className="card-header">
        <h3>{ticker}</h3>
        <span className="price" style={{ color: priceChangeColor }}>
          ${Number(price).toFixed(2)}
        </span>
      </div>

      <div className="price-change" style={{ color: priceChangeColor }}>
        {priceChange >= 0 ? '+' : ''}
        {Number(priceChange).toFixed(2)}%
      </div>

      <div className="metrics-grid">
        <div className="metric">
          <label>52W High</label>
          <span>{high52 != null ? `$${Number(high52).toFixed(2)}` : 'N/A'}</span>
        </div>
        <div className="metric">
          <label>52W Low</label>
          <span>{low52 != null ? `$${Number(low52).toFixed(2)}` : 'N/A'}</span>
        </div>
        <div className="metric">
          <label>Volume</label>
          <span>{volume ? `${(volume / 1_000_000).toFixed(1)}M` : 'N/A'}</span>
        </div>
        {priceData.pe_ratio != null && (
          <div className="metric">
            <label>P/E</label>
            <span>{Number(priceData.pe_ratio).toFixed(2)}x</span>
          </div>
        )}
      </div>

      {technicalData && !technicalData.error && (
        <div className="technicals">
          <div className="technical-item">
            <label>RSI (14)</label>
            <div className="rsi-bar">
              <div
                className="rsi-fill"
                style={{
                  width: `${Math.min(100, Math.max(0, rsi ?? 0))}%`,
                  backgroundColor: rsiColor,
                }}
              />
            </div>
            <span style={{ color: rsiColor }}>
              {rsi != null ? rsi.toFixed(1) : '—'}
              {rsi != null && rsi < 30 ? ' (OVERSOLD)' : ''}
              {rsi != null && rsi > 70 ? ' (OVERBOUGHT)' : ''}
            </span>
          </div>

          <div className="technical-item">
            <label>MACD</label>
            <span style={{ color: isMacdBullish ? '#10b981' : '#ef4444' }}>
              {isMacdBullish ? '✓ BULLISH' : '✗ BEARISH'}
            </span>
          </div>

          <div className="technical-item">
            <label>Moving Averages</label>
            <div>
              <span>SMA50: {sma50 != null ? `$${sma50.toFixed(2)}` : '—'}</span>
              <span style={{ marginLeft: '10px' }}>
                SMA200: {sma200 != null ? `$${sma200.toFixed(2)}` : '—'}
              </span>
            </div>
            {isGoldenCross && (
              <span className="golden-cross">✓ Golden Cross</span>
            )}
          </div>
        </div>
      )}

      {research && (
        <div className="research-strip">
          <div className="research-strip-header">
            <span className="research-label">Research</span>
            <span className={`action-badge ${actionClass(research.action)}`}>
              {research.action}
            </span>
          </div>
          <div className="research-conviction-row">
            <div
              className="research-conviction-bar"
              style={{ width: `${Math.min(100, research.conviction || 0)}%` }}
            />
            <span>{research.conviction}% conviction</span>
            {research.change != null && research.change !== 0 && (
              <span className={research.change > 0 ? 'change-up' : 'change-down'}>
                {research.change > 0 ? '+' : ''}
                {research.change}
              </span>
            )}
          </div>
          {research.source_excerpt && (
            <p className="research-snippet">
              {research.source_excerpt.length > 120
                ? `${research.source_excerpt.slice(0, 120)}…`
                : research.source_excerpt}
            </p>
          )}
        </div>
      )}

      {topSignal && (
        <div className="signal-badge">
          <div className="signal-type">{topSignal.type}</div>
          <div className="signal-bar">
            <div className="signal-fill" style={{ width: `${topSignal.strength}%` }} />
          </div>
          <div className="signal-strength">{Number(topSignal.strength).toFixed(0)}%</div>
        </div>
      )}
    </div>
  );
}

export default StockCard;
