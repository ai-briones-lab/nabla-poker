import { h, mount, chips, signed, avatar } from '../dom.js';
import { api } from '../api.js';
import { store } from '../store.js';
import { loadDatasets, datasetSeg, loginGate } from './hands.js';

const RANKS = 'AKQJT98765432';
const SIZES = [['all', 'All'], ['hu', 'Heads-up'], ['short', '3–6'], ['full', '7–9']];
const METRICS = [['vpip', 'VPIP'], ['pfr', 'PFR'], ['profit', 'Profit'], ['n', 'Dealt']];
const KPIS = [
  ['hands', 'Hands', (v) => chips(v)],
  ['vpip', 'VPIP', pct, 'Voluntarily put money in the pot'],
  ['pfr', 'PFR', pct, 'Raised before the flop'],
  ['three_bet', '3-Bet', pct, 'Re-raised a preflop raise'],
  ['af', 'Aggression', (v) => v, '(bets + raises) / calls after the flop'],
  ['wtsd', 'WTSD', pct, 'Went to showdown after seeing the flop'],
  ['wsd', 'W$SD', pct, 'Won money at showdown'],
  ['bb100', 'bb / 100', (v) => signed(v), 'Big blinds won per 100 hands'],
];
function pct(v) { return `${v}%`; }
const val = (v, f) => (v == null ? '–' : f(v));
const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs, ...kids) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  el.append(...kids);
  return el;
};

function profitChart(timeline) {
  const narrow = innerWidth < 760;
  const W = narrow ? 420 : 800, H = narrow ? 230 : 260, L = narrow ? 40 : 52, R = 14, T = 14, B = 28;
  const box = h('div', { class: 'chart' });
  if (timeline.length < 2) return mount(box, h('div', { class: 'empty' }, 'Not enough hands for a chart yet.'));
  const pts = [[0, 0], ...timeline];
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const xMax = Math.max(...xs);
  let yMin = Math.min(0, ...ys), yMax = Math.max(0, ...ys);
  const pad = (yMax - yMin || 1) * 0.08;
  yMin -= pad; yMax += pad;
  const X = (x) => L + (x / xMax) * (W - L - R);
  const Y = (y) => T + (1 - (y - yMin) / (yMax - yMin)) * (H - T - B);
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join('');
  const up = ys[ys.length - 1] >= 0;
  const color = up ? 'var(--pos)' : 'var(--red)';
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Cumulative winnings in big blinds' });
  root.append(svg('defs', null, svg('linearGradient', { id: 'pg', x1: 0, y1: 0, x2: 0, y2: 1 },
    svg('stop', { offset: 0, 'stop-color': color, 'stop-opacity': 0.28 }), svg('stop', { offset: 1, 'stop-color': color, 'stop-opacity': 0 }))));
  const span = yMax - yMin;
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000].find((s) => span / s <= 5) || 20000;
  for (let v = Math.ceil(yMin / step) * step; v <= yMax; v += step) {
    root.append(svg('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: v === 0 ? 'zero' : 'grid' }));
    const t = svg('text', { x: L - 8, y: Y(v) + 4, 'text-anchor': 'end', class: 'tick' }); t.textContent = chips(v);
    root.append(t);
  }
  for (const f of [0, 0.5, 1]) {
    const t = svg('text', { x: X(xMax * f), y: H - 8, 'text-anchor': f === 0 ? 'start' : f === 1 ? 'end' : 'middle', class: 'tick' });
    t.textContent = `${chips(Math.round(xMax * f))} hands`;
    root.append(t);
  }
  root.append(svg('path', { d: `${line}L${X(xMax)},${Y(0)}L${X(0)},${Y(0)}Z`, fill: 'url(#pg)' }),
    svg('path', { d: line, fill: 'none', stroke: color, 'stroke-width': 2.2, 'stroke-linejoin': 'round' }));
  const dot = svg('circle', { r: 4.5, fill: color, stroke: '#06071a', 'stroke-width': 2, visibility: 'hidden' });
  const guide = svg('line', { y1: T, y2: H - B, class: 'guide', visibility: 'hidden' });
  root.append(guide, dot);
  const tip = h('div', { class: 'chart-tip', hidden: true });
  const move = (e) => {
    const r = root.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * W;
    let best = pts[0];
    for (const p of pts) if (Math.abs(X(p[0]) - x) < Math.abs(X(best[0]) - x)) best = p;
    dot.setAttribute('cx', X(best[0])); dot.setAttribute('cy', Y(best[1])); dot.setAttribute('visibility', 'visible');
    guide.setAttribute('x1', X(best[0])); guide.setAttribute('x2', X(best[0])); guide.setAttribute('visibility', 'visible');
    tip.hidden = false;
    mount(tip, h('b', { class: best[1] >= 0 ? 'pos' : 'neg' }, `${signed(best[1])} BB`), h('span', null, `after ${chips(best[0])} hands`));
    tip.style.left = `${Math.min(Math.max((X(best[0]) / W) * 100, 12), 88)}%`;
  };
  root.addEventListener('pointermove', move);
  root.addEventListener('pointerleave', () => { tip.hidden = true; dot.setAttribute('visibility', 'hidden'); guide.setAttribute('visibility', 'hidden'); });
  return mount(box, root, tip);
}

function matrixGrid(matrix, metric) {
  const grid = h('div', { class: 'range-grid' });
  const profits = Object.values(matrix).map((c) => Math.abs(c.profit_bb / c.n));
  const pMax = Math.max(1, ...profits);
  const nMax = Math.max(1, ...Object.values(matrix).map((c) => c.n));
  for (let i = 0; i < 13; i++) {
    for (let j = 0; j < 13; j++) {
      const a = RANKS[Math.min(i, j)], b = RANKS[Math.max(i, j)];
      const name = i === j ? a + b : i < j ? `${a}${b}s` : `${a}${b}o`;
      const c = matrix[name];
      let text = '', bg = 'rgba(255,255,255,.035)';
      if (c) {
        if (metric === 'vpip' || metric === 'pfr') {
          const f = c[metric] / c.n;
          text = `${Math.round(f * 100)}`;
          bg = `rgba(77,214,255,${(0.08 + f * 0.7).toFixed(2)})`;
        } else if (metric === 'profit') {
          const v = c.profit_bb / c.n;
          text = signed(v, Math.abs(v) < 10 ? 1 : 0);
          bg = v >= 0 ? `rgba(46,230,166,${(0.08 + Math.min(1, v / pMax) * 0.75).toFixed(2)})` : `rgba(255,93,108,${(0.08 + Math.min(1, -v / pMax) * 0.75).toFixed(2)})`;
        } else {
          text = `${c.n}`;
          bg = `rgba(90,169,255,${(0.08 + (c.n / nMax) * 0.75).toFixed(2)})`;
        }
      }
      grid.append(h('div', { class: `rc ${i === j ? 'pair' : ''}`, style: { background: bg },
        title: c ? `${name}: dealt ${c.n}×, VPIP ${Math.round((c.vpip / c.n) * 100)}%, PFR ${Math.round((c.pfr / c.n) * 100)}%, ${signed(c.profit_bb)} BB total` : `${name}: no data` },
        h('b', null, name), h('span', { class: 'num' }, text)));
    }
  }
  return grid;
}

export default function stats(root, { query }) {
  if (!store.user) return loginGate(root, 'Statistics are computed from every hand you play.');
  let ds = query.get('ds') || sessionStorage.getItem('op.ds') || 'live';
  let player = query.get('player') || null;
  let size = 'all';
  let metric = 'vpip';
  let datasets = [];
  let players = [];
  let data = null;
  let error = null;
  let alive = true;
  const head = h('div', { class: 'section-head' });
  const body = h('div', { class: 'stats-body' });
  mount(root, head, body);

  async function loadPlayers() {
    mount(body, h('div', { class: 'spinner' }));
    players = (await api.get(`/api/players?ds=${ds}`)).players;
    const meta = datasets.find((d) => d.id === ds);
    if (!player || !players.some((p) => p.name === player)) {
      player = ds === 'live' ? store.user.username : (meta && meta.hero) || (players[0] && players[0].name);
    }
    await loadStats();
  }
  async function loadStats() {
    error = null;
    try { data = await api.get(`/api/stats?ds=${ds}&name=${encodeURIComponent(player)}&size=${size}`); }
    catch (err) { data = null; error = err.message; }
    if (alive) draw();
  }

  function draw() {
    mount(head, h('div', null, h('h2', null, 'Statistics'), h('p', { class: 'muted' }, ds === 'live' ? 'Hands played on this server' : 'Study library')),
      datasetSeg(datasets, ds, (id) => { ds = id; sessionStorage.setItem('op.ds', id); player = null; loadPlayers(); }));
    const picker = h('div', { class: 'stats-pick' },
      h('select', { class: 'input', onchange: (e) => { player = e.target.value; loadStats(); } },
        !players.some((p) => p.name === player) && h('option', { value: player, selected: true }, player),
        players.map((p) => h('option', { value: p.name, selected: p.name === player }, `${p.name} · ${chips(p.hands)} hands`))),
      h('div', { class: 'seg' }, SIZES.map(([k, l]) => h('button', { class: k === size ? 'on' : '', onclick: () => { size = k; loadStats(); } }, l))));
    const board = leaderboard();
    if (!data || !data.summary.hands) {
      return mount(body, picker, h('div', { class: 'empty card-panel' }, h('h3', null, 'No hands here yet'),
        error || 'Play some hands, or pick another player or table size.', ds === 'live' && h('div', null, h('a', { class: 'btn primary', href: '#/' }, 'Find a table'))), board);
    }
    const m = data.summary;
    mount(body, picker,
      h('div', { class: 'kpis' }, KPIS.map(([key, label, f, hint]) => h('div', { class: 'kpi card-panel', title: hint || '' },
        h('span', null, label), h('b', { class: `num ${key === 'bb100' && m[key] != null ? (m[key] >= 0 ? 'pos' : 'neg') : ''}` }, val(m[key], f))))),
      h('div', { class: 'card-panel stats-card' },
        h('div', { class: 'sc-head' }, h('h3', null, 'Winnings'), h('b', { class: `num ${m.profit_bb >= 0 ? 'pos' : 'neg'}` }, `${signed(m.profit_bb)} BB`)),
        profitChart(data.timeline)),
      h('div', { class: 'stats-two' },
        h('div', { class: 'card-panel stats-card' }, h('div', { class: 'sc-head' }, h('h3', null, 'By position')),
          h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
            h('thead', null, h('tr', null, ['Pos', 'Hands', 'VPIP', 'PFR', '3-Bet', 'bb/100'].map((t) => h('th', null, t)))),
            h('tbody', null, data.positions.map((p) => h('tr', null,
              h('td', null, h('span', { class: 'pill' }, p.position)), h('td', { class: 'num' }, chips(p.hands)),
              h('td', { class: 'num' }, h('div', { class: 'barcell' }, h('i', { style: { width: `${Math.min(100, p.vpip || 0)}%` } }), val(p.vpip, pct))),
              h('td', { class: 'num' }, val(p.pfr, pct)), h('td', { class: 'num' }, val(p.three_bet, pct)),
              h('td', { class: `num ${p.bb100 >= 0 ? 'pos' : 'neg'}` }, val(p.bb100, signed)))))))),
        h('div', { class: 'card-panel stats-card' },
          h('div', { class: 'sc-head' }, h('h3', null, 'Starting hands'),
            data.matrix && h('div', { class: 'seg' }, METRICS.map(([k, l]) => h('button', { class: k === metric ? 'on' : '', onclick: () => { metric = k; draw(); } }, l)))),
          data.matrix ? matrixGrid(data.matrix, metric)
            : h('div', { class: 'empty' }, 'Hole cards of other players are private.', h('br'), 'You can see this chart for your own hands.'))),
      board);
  }

  function leaderboard() {
    if (!players.length) return null;
    const hasBots = players.some((p) => p.is_bot);
    const sorted = [...players].filter((p) => p.hands >= 1 && (store.settings.leaderboardBots || !p.is_bot)).sort((a, b) => b.profit_bb - a.profit_bb).slice(0, 50);
    return h('div', { class: 'card-panel stats-card' }, h('div', { class: 'sc-head' }, h('h3', null, 'Leaderboard'), h('span', { class: 'muted' }, 'by total winnings'),
      hasBots && h('label', { class: 'check-inline' },
        h('input', { type: 'checkbox', checked: !store.settings.leaderboardBots, onchange: (e) => { store.set('leaderboardBots', !e.target.checked); draw(); } }), 'Hide bots')),
      h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['#', 'Player', 'Hands', 'VPIP', 'PFR', 'AF', 'bb/100', 'Won (BB)'].map((t) => h('th', null, t)))),
        h('tbody', null, sorted.map((p, i) => h('tr', { class: `click ${p.name === player ? 'sel' : ''}`, onclick: () => { player = p.name; scrollTo({ top: 0, behavior: 'smooth' }); loadStats(); } },
          h('td', { class: 'num muted' }, i + 1),
          h('td', null, h('div', { class: 'who' }, avatar(p.name, { bot: !!p.is_bot }), p.name)),
          h('td', { class: 'num' }, chips(p.hands)), h('td', { class: 'num' }, val(p.vpip, pct)), h('td', { class: 'num' }, val(p.pfr, pct)),
          h('td', { class: 'num' }, val(p.af, (v) => v)), h('td', { class: `num ${p.bb100 >= 0 ? 'pos' : 'neg'}` }, val(p.bb100, signed)),
          h('td', { class: `num ${p.profit_bb >= 0 ? 'pos' : 'neg'}` }, signed(p.profit_bb))))))));
  }

  loadDatasets().then((d) => { datasets = d; if (!d.some((x) => x.id === ds)) ds = 'live'; return loadPlayers(); }).catch(() => {});
  return () => { alive = false; };
}
