import React, { useState } from 'react';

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

function NarrativeDropdown({ label, items, variant = '' }) {
  const [open, setOpen] = useState(false);
  if (!items?.length) return null;

  return (
    <div className={`narrative-dropdown ${variant}`.trim()}>
      <button
        type="button"
        className={`narrative-dropdown-trigger ${open ? 'open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span className="col-label">{label}</span>
        <span className="narrative-dropdown-count">{items.length}</span>
        <span className="narrative-dropdown-chevron" aria-hidden>
          {open ? '−' : '+'}
        </span>
      </button>
      {open && (
        <ul className="narrative-dropdown-panel">
          {items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      )}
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
      <div className="narrative-dropdowns">
        <NarrativeDropdown label="Supporting evidence" items={narrative.evidence} />
        <NarrativeDropdown
          label="Likely beneficiaries"
          items={narrative.beneficiaries}
          variant="beneficiaries"
        />
        <NarrativeDropdown label="Likely losers" items={narrative.losers} variant="losers" />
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
