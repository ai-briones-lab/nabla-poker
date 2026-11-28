import { h, icon, mount, chips, timeAgo, signed } from '../dom.js';
import { api } from '../api.js';
import { store } from '../store.js';
import { authDialog } from '../ui.js';
import { miniCards } from '../cards.js';

export async function loadDatasets() {
  return (await api.get('/api/datasets')).datasets;
}

export function datasetSeg(datasets, current, onPick) {
  if (datasets.length < 2) return null;
  return h('div', { class: 'seg' }, datasets.map((d) => h('button', { class: d.id === current ? 'on' : '', onclick: () => onPick(d.id) },
    d.live ? 'My hands' : `${d.name} library`)));
}

export function loginGate(root, text) {
  mount(root, h('div', { class: 'empty card-panel' }, h('h3', null, 'Log in to continue'), text,
    h('div', null, h('button', { class: 'btn primary', onclick: () => authDialog('login', () => location.reload()) }, 'Log in'))));
}

export default function hands(root, { query }) {
  if (!store.user) return loginGate(root, 'Your hand history is saved automatically for every hand you play.');
  let ds = query.get('ds') || sessionStorage.getItem('op.ds') || 'live';
  let q = '';
  let page = 1;
  let rows = [];
  let total = 0;
  let datasets = [];
  let alive = true;
  const head = h('div', { class: 'section-head' });
  const list = h('div', { class: 'hand-list card-panel' });
  const more = h('div', { style: { textAlign: 'center', marginTop: '16px' } });
  const search = h('input', { class: 'input', placeholder: 'Search player, table, AKs, BTN…', value: q,
    oninput: debounce(() => { q = search.value; page = 1; load(true); }, 250) });
  mount(root, head, h('div', { class: 'search-row' }, icon('search'), search), list, more);

  function row(r) {
    const profit = r.profit_bb;
    return h('a', { class: 'hand-row', href: `#/hands/${ds}/${r.id}` },
      h('div', { class: 'hr-cards' }, r.cards ? miniCards(r.cards) : h('span', { class: 'muted' }, '— —')),
      h('div', { class: 'hr-main' },
        h('div', { class: 'hr-top' }, r.position && h('span', { class: 'pill' }, r.position), h('b', null, r.table_name),
          h('span', { class: 'muted' }, `${r.number_players} players`)),
        h('div', { class: 'hr-board' }, r.board ? miniCards(r.board) : h('span', { class: 'muted' }, 'No flop'),
          h('span', { class: 'muted num' }, `Pot ${Math.round((r.pot / r.big_blind) * 10) / 10} BB`))),
      h('div', { class: 'hr-res' },
        profit == null ? h('span', { class: 'muted' }, '–') : h('b', { class: `num ${profit > 0 ? 'pos' : profit < 0 ? 'neg' : 'muted'}` }, `${signed(profit)} BB`),
        h('span', { class: 'muted' }, timeAgo(r.date_time))));
  }

  async function load(reset) {
    if (reset) { rows = []; mount(list, h('div', { class: 'spinner' })); }
    try {
      const res = await api.get(`/api/hands?ds=${ds}&page=${page}${q ? `&q=${encodeURIComponent(q)}` : ''}`);
      if (!alive) return;
      rows = rows.concat(res.hands);
      total = res.total;
    } catch (err) { if (!alive) return; rows = []; total = 0; }
    draw();
  }

  function draw() {
    mount(head, h('div', null, h('h2', null, 'Hand history'), h('p', { class: 'muted num' }, `${chips(total)} hands`)),
      datasetSeg(datasets, ds, (id) => { ds = id; sessionStorage.setItem('op.ds', id); page = 1; load(true); }));
    if (!rows.length) {
      mount(list, h('div', { class: 'empty' }, h('h3', null, q ? 'Nothing matches your search' : 'No hands yet'),
        q ? 'Try a player name, a table or a hand like AKs.' : 'Play a few hands and they will show up here, ready to be replayed.',
        !q && h('div', null, h('a', { class: 'btn primary', href: '#/' }, 'Find a table'))));
    } else mount(list, rows.map(row));
    mount(more, rows.length < total && h('button', { class: 'btn', onclick: () => { page++; load(false); } }, 'Load more'));
  }

  loadDatasets().then((d) => { datasets = d; if (!d.some((x) => x.id === ds)) ds = 'live'; load(true); });
  return () => { alive = false; };
}

function debounce(fn, ms) {
  let t;
  return () => { clearTimeout(t); t = setTimeout(fn, ms); };
}
