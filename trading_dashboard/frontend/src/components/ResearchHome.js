import React, { useState } from 'react';
import {
  NarrativeHero,
  CausalChain,
  WhyNow,
  InvalidationList,
} from './NarrativeTerminal';

const STATUS = {
  intact: { label: 'Intact', className: 'pill-intact' },
  weakening: { label: 'Weakening', className: 'pill-weakening' },
  broken: { label: 'Broken', className: 'pill-broken' },
  watch: { label: 'Watch', className: 'pill-watch' },
  opportunity: { label: 'Opportunity', className: 'pill-opportunity' },
};

const STAGE = {
  early: { label: 'Early', className: 'pill-opportunity' },
  forming: { label: 'Forming', className: 'pill-watch' },
  crowded: { label: 'Crowded', className: 'pill-broken' },
};

const LAYER_ORDER = ['actionable', 'watch'];
const RISK_LAYER_KEYS = ['existential', 'root_cause', 'causal_chain'];
const LAYER_TITLES = {
  existential: 'Existential risks',
  root_cause: 'Root causes',
  causal_chain: 'Causal chain',
  actionable: 'Actionable now',
  watch: 'Weak signals',
};

const CONVICTION_STATUSES = new Set(['intact', 'opportunity']);
const CONVICTION_SIDES = new Set(['long', 'trim']);

function buildPageSummary(brief, research = {}) {
  const convictionScores = new Map();
  const watchTickers = new Set();

  const addConviction = (ticker, score = 0) => {
    if (!ticker) return;
    watchTickers.delete(ticker);
    convictionScores.set(ticker, Math.max(convictionScores.get(ticker) || 0, score));
  };

  const addWatch = (ticker) => {
    if (!ticker || convictionScores.has(ticker)) return;
    watchTickers.add(ticker);
  };

  for (const position of brief?.positions || []) {
    const score = research[position.ticker]?.conviction || 0;
    if (CONVICTION_STATUSES.has(position.status)) {
      addConviction(position.ticker, score);
    } else {
      addWatch(position.ticker);
    }
  }

  for (const opportunity of brief?.opportunities || []) {
    for (const stock of opportunity.stocks || []) {
      if (CONVICTION_SIDES.has(stock.side)) {
        addConviction(stock.ticker, research[stock.ticker]?.conviction || 50);
      } else {
        addWatch(stock.ticker);
      }
    }
  }

  for (const item of brief?.signal_layers?.actionable || []) {
    if (item.type === 'position' && item.ticker) {
      addConviction(item.ticker, research[item.ticker]?.conviction || 0);
    }
  }

  for (const item of brief?.signal_layers?.watch || []) {
    if (item.type === 'position' && item.ticker) {
      addWatch(item.ticker);
    }
  }

  const conviction = [...convictionScores.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([ticker]) => ticker);

  const watch = [...watchTickers];

  return { conviction, watch };
}

export function PageSummaryStrip({ brief, research, onSelectTicker, embedded = false }) {
  const { conviction, watch } = buildPageSummary(brief, research);
  if (!conviction.length && !watch.length) return null;

  const renderNames = (tickers) =>
    tickers.map((ticker) => (
      <button
        key={ticker}
        type="button"
        className="page-summary-name"
        onClick={() => onSelectTicker?.(ticker)}
      >
        {ticker}
      </button>
    ));

  return (
    <div className={`page-summary-strip ${embedded ? 'page-summary-strip-embedded' : ''}`}>
      {conviction.length > 0 && (
        <div className="page-summary-group">
          <span className="page-summary-label">Conviction</span>
          <div className="page-summary-names">{renderNames(conviction)}</div>
        </div>
      )}
      {watch.length > 0 && (
        <div className="page-summary-group">
          <span className="page-summary-label">Watch</span>
          <div className="page-summary-names">{renderNames(watch)}</div>
        </div>
      )}
    </div>
  );
}

function Pill({ config }) {
  if (!config) return null;
  return <span className={`research-pill ${config.className}`}>{config.label}</span>;
}

function SourcePopup({ source, onClose }) {
  return (
    <div className="source-popup" onClick={(e) => e.stopPropagation()} role="dialog">
      <div className="source-popup-header">
        <p className="source-popup-label">SOURCE — {source.label}</p>
        <button type="button" className="panel-close" onClick={onClose} aria-label="Close">
          ×
        </button>
      </div>
      <p className="source-popup-quote">&ldquo;{source.quote}&rdquo;</p>
    </div>
  );
}

function PositionCard({
  ticker,
  name,
  status,
  status_change,
  thesis,
  updated,
  source,
  action,
  why_now,
  invalidation,
  hierarchy,
  confidence_evolution,
  onSelect,
}) {
  const [open, setOpen] = useState(false);
  const s = STATUS[status] || STATUS.watch;

  return (
    <div
      className={`research-card ${open ? 'source-open' : ''}`}
      onClick={() => onSelect?.(ticker)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onSelect?.(ticker);
      }}
      role="button"
      tabIndex={0}
    >
      <div className="research-card-header">
        <div className="research-card-titles">
          <span className="research-ticker">{ticker}</span>
          <span className="research-name">{name}</span>
        </div>
        <div className="pill-stack">
          <Pill config={s} />
          {status_change?.label && (
            <span className={`status-change status-change-${status_change.direction}`}>
              {status_change.label}
            </span>
          )}
        </div>
      </div>
      <WhyNow text={why_now} />
      {action && <p className="position-action-line">{action}</p>}
      {confidence_evolution?.label && (
        <p className="confidence-evolution">{confidence_evolution.label}</p>
      )}
      <p className="research-thesis-line">{thesis}</p>
      <InvalidationList items={invalidation} />
      <div className="research-card-footer">
        <span className="research-updated">Updated {updated}</span>
        <button
          type="button"
          className="proof-btn"
          onClick={(e) => {
            e.stopPropagation();
            setOpen(!open);
          }}
        >
          {open ? 'Hide proof' : 'See proof'}
        </button>
      </div>
      {open && source && <SourcePopup source={source} onClose={() => setOpen(false)} />}
    </div>
  );
}

function formatPrice(price) {
  if (price == null || Number.isNaN(price)) return '—';
  return price >= 1000 ? `$${price.toFixed(0)}` : `$${price.toFixed(2)}`;
}

function formatChange(pct) {
  if (pct == null || Number.isNaN(pct)) return null;
  const sign = pct >= 0 ? '+' : '';
  return `${sign}${pct.toFixed(2)}%`;
}

const SIDE_LABEL = {
  long: 'Long',
  short: 'Short',
  trim: 'Trim',
  watch: 'Watch',
};

function OpportunityStockRow({ stock, onSelect }) {
  const change = formatChange(stock.change_pct);
  const changeClass =
    stock.change_pct == null ? '' : stock.change_pct >= 0 ? 'positive' : 'negative';

  return (
    <button
      type="button"
      className="opp-stock-row"
      onClick={() => onSelect?.(stock.ticker)}
    >
      <div className="opp-stock-main">
        <span className="opp-stock-ticker">{stock.ticker}</span>
        <span className="opp-stock-name">{stock.name}</span>
      </div>
      <div className="opp-stock-meta">
        <span className={`opp-stock-side side-${stock.side || 'watch'}`}>
          {SIDE_LABEL[stock.side] || stock.side}
        </span>
        <span className="opp-stock-price">{formatPrice(stock.price)}</span>
        {change && <span className={`opp-stock-change ${changeClass}`}>{change}</span>}
      </div>
    </button>
  );
}

function OpportunityCard({
  theme,
  ticker,
  action,
  stage,
  why_now,
  source,
  hierarchy,
  stocks,
  top_mover,
  onSelectTicker,
}) {
  const [open, setOpen] = useState(false);
  const s = STAGE[stage] || STAGE.early;
  const title = theme || ticker;

  return (
    <div
      className={`research-card opp-card ${open ? 'source-open' : ''}`}
    >
      <div className="research-card-header">
        <span className="research-ticker opp-theme-title">{title}</span>
        <div className="pill-stack">
          <Pill config={s} />
        </div>
      </div>
      <p className="opp-action-primary">{action}</p>
      {stocks?.length > 0 && (
        <div className="opp-stocks-list">
          <p className="opp-stocks-label">Yahoo Finance movers to enter</p>
          {stocks.map((stock) => (
            <OpportunityStockRow
              key={stock.ticker}
              stock={stock}
              onSelect={onSelectTicker}
            />
          ))}
        </div>
      )}
      {top_mover?.change_pct != null && (
        <p className="opp-top-mover">
          Top mover: {top_mover.ticker}{' '}
          {formatChange(top_mover.change_pct)}
        </p>
      )}
      <WhyNow text={why_now} />
      <div className="research-card-footer research-card-footer-end">
        <button type="button" className="proof-btn" onClick={() => setOpen(!open)}>
          {open ? 'Hide proof' : 'See proof'}
        </button>
      </div>
      {open && source && <SourcePopup source={source} onClose={() => setOpen(false)} />}
    </div>
  );
}

function MacroRiskRow({
  label,
  severity,
  why_now,
  source,
  flagged_label,
  hierarchy,
  invalidation,
}) {
  const [open, setOpen] = useState(false);
  const isCritical = severity === 'critical';

  return (
    <div className="macro-risk-row">
      <div className="macro-risk-main">
        <span className={`macro-dot ${isCritical ? 'critical' : 'warning'}`} />
        <div className="macro-risk-body">
          <div className="macro-risk-header">
            <span className="macro-label">{label}</span>
            {flagged_label && <span className="macro-flagged">Flagged {flagged_label}</span>}
          </div>
          <WhyNow text={why_now} />
          <InvalidationList items={invalidation} />
        </div>
        <button type="button" className="proof-btn" onClick={() => setOpen(!open)}>
          {open ? 'Hide proof' : 'See proof'}
        </button>
      </div>
      {open && source && (
        <div className="macro-source-wrap">
          <SourcePopup source={source} onClose={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

function SignalLayerContent({ items, primaryNarrativeId }) {
  if (!items?.length) {
    return <p className="research-empty layer-empty">Nothing in this layer yet.</p>;
  }

  const macros = items.filter((i) => i.type === 'macro');
  const narratives = items.filter(
    (i) => i.type === 'narrative' && i.id !== primaryNarrativeId
  );

  return (
    <>
      {narratives.map((n) => (
        <div key={n.id} className="narrative-compact">
          <p className="narrative-compact-title">{n.title}</p>
          <WhyNow text={n.why_now} />
          <span className={`confidence-trend trend-${n.confidence_trend}`}>
            {n.confidence}% {n.confidence_trend}
          </span>
        </div>
      ))}

      {macros.length > 0 && (
        <div className="macro-risks-panel">
          {macros.map((r, i) => (
            <MacroRiskRow key={`${r.label}-${i}`} {...r} />
          ))}
        </div>
      )}
    </>
  );
}

function CombinedRiskSection({ signalLayers, primaryNarrativeId, causalChain }) {
  const layerHasContent = (key) => {
    if (key === 'causal_chain') return (causalChain?.length ?? 0) > 0;
    const items = signalLayers?.[key] || [];
    return items.some(
      (i) =>
        i.type === 'macro' ||
        (i.type === 'narrative' && i.id !== primaryNarrativeId)
    );
  };

  const available = RISK_LAYER_KEYS.filter(layerHasContent);
  const [activeTab, setActiveTab] = useState(() => available[0] || 'existential');

  const displayTab =
    activeTab === 'causal_chain' && layerHasContent('causal_chain')
      ? 'causal_chain'
      : layerHasContent(activeTab)
        ? activeTab
        : (available[0] || activeTab);
  const activeItems = signalLayers?.[displayTab] || [];

  if (!available.length) return null;

  return (
    <section className="signal-layer combined-risk-section">
      <div className="research-section-header">
        <div className="layer-toggle-row">
          {RISK_LAYER_KEYS.map((key) => (
            <button
              key={key}
              type="button"
              className={`layer-toggle ${displayTab === key ? 'active' : ''}`}
              onClick={() => setActiveTab(key)}
            >
              {LAYER_TITLES[key]}
            </button>
          ))}
        </div>
      </div>

      {displayTab === 'causal_chain' ? (
        <CausalChain chain={causalChain} embedded />
      ) : (
        <SignalLayerContent items={activeItems} primaryNarrativeId={primaryNarrativeId} />
      )}
    </section>
  );
}

function SignalLayerSection({ layerKey, items, primaryNarrativeId }) {
  if (!items?.length) return null;

  const macros = items.filter((i) => i.type === 'macro');
  const narratives = items.filter(
    (i) => i.type === 'narrative' && i.id !== primaryNarrativeId
  );
  const hasContent = narratives.length > 0 || macros.length > 0;
  if (!hasContent) return null;

  return (
    <section className="signal-layer">
      <div className="research-section-header">
        <p className="research-section-title">{LAYER_TITLES[layerKey]}</p>
      </div>

      <SignalLayerContent items={items} primaryNarrativeId={primaryNarrativeId} />
    </section>
  );
}

function ResearchBriefBlock({ header, pageBrief, research, onSelectTicker }) {
  const hasBrief = header?.summary || header?.date;
  const { conviction, watch } = buildPageSummary(pageBrief || {}, research);
  const hasSummaryStrip = conviction.length > 0 || watch.length > 0;

  if (!hasBrief && !hasSummaryStrip) return null;

  return (
    <div className="research-brief-header">
      {header?.date && (
        <div className="brief-meta">
          <span>{header.date}</span>
        </div>
      )}
      {header?.summary && <p className="brief-summary">{header.summary}</p>}
      <PageSummaryStrip
        brief={pageBrief}
        research={research}
        onSelectTicker={onSelectTicker}
        embedded
      />
    </div>
  );
}

function PositionsSection({ positions, onSelectTicker }) {
  if (!positions?.length) return null;

  return (
    <section className="research-positions-section">
      <div className="research-section-header">
        <p className="research-section-title">Your positions</p>
        <p className="research-section-subtitle">
          Thesis status from latest research — click a ticker for full detail
        </p>
      </div>
      <div className="research-grid">
        {positions.map((p) => (
          <PositionCard key={p.ticker} {...p} onSelect={onSelectTicker} />
        ))}
      </div>
    </section>
  );
}

function OpportunitiesSection({ opportunities, onSelectTicker }) {
  if (!opportunities?.length) return null;

  return (
    <section className="opportunities-section">
      <div className="research-section-header">
        <p className="research-section-title">Opportunities</p>
        <p className="research-section-subtitle">Not in your portfolio yet · live Yahoo Finance quotes</p>
      </div>
      <div className="research-grid opportunities-grid">
        {opportunities.map((o, i) => (
          <OpportunityCard
            key={o.id || `${o.theme || o.ticker}-${i}`}
            {...o}
            onSelectTicker={onSelectTicker}
          />
        ))}
      </div>
    </section>
  );
}

export default function ResearchHome({ brief, research = {}, onSelectTicker }) {
  const data = brief || {
    brief: { date: '', sources: [], summary: '' },
    narrative_engine: {},
    signal_layers: {},
    positions: [],
    opportunities: [],
    macro_risks: [],
  };

  const {
    brief: headerBrief,
    narrative_engine,
    signal_layers,
    opportunities,
    positions,
  } = data;
  const primary = narrative_engine?.primary_narrative;

  return (
    <div className="research-home analyst-terminal">
      <ResearchBriefBlock
        header={headerBrief}
        pageBrief={data}
        research={research}
        onSelectTicker={onSelectTicker}
      />

      <NarrativeHero narrative={primary} />

      <OpportunitiesSection opportunities={opportunities} onSelectTicker={onSelectTicker} />

      <CombinedRiskSection
        signalLayers={signal_layers}
        primaryNarrativeId={primary?.id}
        causalChain={narrative_engine?.causal_chain}
      />

      {LAYER_ORDER.map((layerKey) => (
        <SignalLayerSection
          key={layerKey}
          layerKey={layerKey}
          items={signal_layers?.[layerKey]}
          primaryNarrativeId={primary?.id}
        />
      ))}

      <PositionsSection positions={positions} onSelectTicker={onSelectTicker} />

      {!primary && !headerBrief?.summary && !positions?.length && (
        <p className="research-empty">
          Drop a research transcript to activate the narrative engine.
        </p>
      )}
    </div>
  );
}
