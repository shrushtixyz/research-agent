import React from 'react';

function TechnicalMetrics({ technicalData }) {
  if (!technicalData || technicalData.error) {
    return <p className="technical-metrics empty">No technical data</p>;
  }

  const items = [
    { label: 'RSI', value: technicalData.rsi?.toFixed(1) },
    { label: 'MACD', value: technicalData.macd?.toFixed(4) },
    { label: 'Signal', value: technicalData.macd_signal?.toFixed(4) },
    { label: 'BB Upper', value: technicalData.bb_upper?.toFixed(2) },
    { label: 'BB Mid', value: technicalData.bb_middle?.toFixed(2) },
    { label: 'BB Lower', value: technicalData.bb_lower?.toFixed(2) },
    { label: 'SMA 50', value: technicalData.sma_50?.toFixed(2) },
    { label: 'SMA 200', value: technicalData.sma_200?.toFixed(2) },
  ];

  return (
    <div className="technical-metrics">
      {items.map((item) => (
        <div key={item.label} className="technical-metric">
          <span className="label">{item.label}</span>
          <span className="value">{item.value ?? '—'}</span>
        </div>
      ))}
    </div>
  );
}

export default TechnicalMetrics;
