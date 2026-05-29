import React from 'react';

const TREND_LABEL = {
  rising: '↑ rising',
  falling: '↓ falling',
  stable: '→ stable',
};

function ConfidenceMeter({ confidence, trend, delta }) {
  return (
    <div className="confidence-meter">
      <div className="confidence-meter-header">
        <span className="confidence-label">Confidence</span>
        <span className={`confidence-trend trend-${trend}`}>
          {confidence}% {TREND_LABEL[trend] || trend}
          {delta != null && delta !== 0 && (
            <span className="confidence-delta"> ({delta > 0 ? '+' : ''}{delta})</span>
          )}
        </span>
      </div>
      <div className="confidence-track">
        <div className="confidence-fill" style={{ width: `${Math.min(100, confidence || 0)}%` }} />
      </div>
    </div>
  );
}

export function NarrativeHero({ narrative }) {
  if (!narrative) return null;

  return (
    <section className="narrative-hero">
      <div className="terminal-badge">Emerging narrative</div>
      <h2 className="narrative-title">{narrative.title}</h2>
      <ConfidenceMeter
        confidence={narrative.confidence}
        trend={narrative.confidence_trend}
        delta={narrative.confidence_delta}
      />
      <div className="why-now-block">
        <span className="why-now-label">Why now</span>
        <p>{narrative.why_now}</p>
      </div>
      <div className="narrative-columns">
        <div className="narrative-col">
          <span className="col-label">Supporting evidence</span>
          <ul>
            {(narrative.evidence || []).map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </div>
        <div className="narrative-col beneficiaries">
          <span className="col-label">Likely beneficiaries</span>
          <ul>
            {(narrative.beneficiaries || []).map((b, i) => (
              <li key={i}>{b}</li>
            ))}
          </ul>
        </div>
        <div className="narrative-col losers">
          <span className="col-label">Likely losers</span>
          <ul>
            {(narrative.losers || []).map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

export function CausalChain({ chain, embedded = false }) {
  if (!chain?.length) return null;

  return (
    <div className={`causal-chain ${embedded ? 'causal-chain-embedded' : ''}`}>
      {!embedded && <p className="research-section-title">Causal chain</p>}
      <div className="chain-flow">
        {chain.map((node, i) => (
          <React.Fragment key={node.id || i}>
            <div className={`chain-node layer-${node.layer}`}>
              <span className="chain-layer">{node.layer}</span>
              <span className="chain-label">{node.label}</span>
            </div>
            {i < chain.length - 1 && <span className="chain-arrow">→</span>}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}

export function RegimeBar({ regime }) {
  if (!regime) return null;

  return (
    <div className="regime-bar">
      <span className="regime-pulse" />
      <span className="regime-name">{regime.name}</span>
      <span className="regime-stat">Shift prob {regime.shift_probability}%</span>
      <span className="regime-stat">Momentum: {regime.momentum_state}</span>
      <span className="regime-stat">{regime.active_narratives} narratives active</span>
    </div>
  );
}

export function WhyNow({ text }) {
  if (!text) return null;
  return (
    <div className="why-now-inline">
      <span className="why-now-label">Why now</span>
      <p>{text}</p>
    </div>
  );
}

export function InvalidationList({ items }) {
  if (!items?.length) return null;
  return (
    <div className="invalidation-block">
      <span className="col-label">Would invalidate</span>
      <ul>
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function HierarchyBadge({ hierarchy }) {
  const labels = {
    existential: 'Existential',
    root_cause: 'Root cause',
    actionable: 'Actionable',
    downstream: 'Downstream',
    watch: 'Watch',
  };
  return (
    <span className={`hierarchy-badge tier-${hierarchy}`}>
      {labels[hierarchy] || hierarchy}
    </span>
  );
}
