import { h, icon, mount, chips, money, avatar } from '../dom.js';
import { api, Socket } from '../api.js';
import { store } from '../store.js';
import { modal, modalHead, toast, requireLogin, authDialog } from '../ui.js';
import { card } from '../cards.js';
import { navigate } from '../app.js';
import { flowField } from '../field.js';

const FILTERS = [['all', 'All tables'], ['hu', 'Heads-up'], ['six', '6-max'], ['full', 'Full ring']];
const STAKES = [[2, '1 / 2'], [10, '5 / 10'], [20, '10 / 20'], [50, '25 / 50'], [100, '50 / 100'], [200, '100 / 200'], [1000, '500 / 1,000']];

function miniFelt(table) {
  const n = table.max_seats;
  const taken = table.players.length;
  const dots = [];
  for (let i = 0; i < n; i++) {
    const a = Math.PI / 2 + (i * 2 * Math.PI) / n;
    dots.push(h('i', { class: i < taken ? 'on' : '', style: { left: `${50 + 46 * Math.cos(a)}%`, top: `${50 + 40 * Math.sin(a)}%` } }));
  }
  return h('div', { class: 'mini-felt' }, h('span', { class: 'num' }, `${taken}/${n}`), dots);
}

function tableCard(table) {
  const full = table.players.length >= table.max_seats;
  return h('a', { class: 'table-card card-panel', href: `#/table/${table.id}` },
    miniFelt(table),
    h('div', { class: 'tc-main' },
      h('div', { class: 'tc-title' }, h('h3', null, table.name),
        table.playing ? h('span', { class: 'pill live' }, 'Playing') : h('span', { class: 'pill' }, table.players.length ? 'Waiting' : 'Empty')),
      h('div', { class: 'tc-meta' },
        h('span', { class: 'stakes num' }, `${money(table.sb)} / ${money(table.bb)}`),
        h('span', null, "No-Limit Hold'em"),
        table.owner && h('span', null, `by ${table.owner}`)),
      h('div', { class: 'tc-foot' },
        h('div', { class: 'tc-avatars' },
          table.players.slice(0, 6).map((p) => avatar(p.name, { bot: p.bot })),
          table.players.length > 6 && h('span', { class: 'more' }, `+${table.players.length - 6}`),
          !table.players.length && h('span', { class: 'muted' }, 'Open seats')),
        h('span', { class: 'buyin num' }, h('span', { class: 'chip-ico' }), `${money(table.min_buy_in)} – ${money(table.max_buy_in)}`))),
    h('span', { class: `btn ${full ? '' : 'primary'} sm tc-join` }, full ? 'Watch' : 'Join'));
}

function createTableDialog() {
  modal((close) => {
    const error = h('div', { class: 'error' });
    let seats = 6;
    const seatSeg = h('div', { class: 'seg' }, [2, 4, 6, 8, 9].map((n) => h('button', {
      type: 'button', class: n === seats ? 'on' : '',
      onclick: (e) => { seats = n; for (const b of seatSeg.children) b.classList.toggle('on', b === e.currentTarget); },
    }, n === 2 ? 'Heads-up' : `${n}`)));
    const form = h('form', {
      onsubmit: async (e) => {
        e.preventDefault();
        const f = new FormData(form);
        try {
          const res = await api.post('/api/tables', {
            name: f.get('name'), max_players: seats, big_blind: +f.get('bb'), min_bb: +f.get('min_bb'),
            max_bb: +f.get('max_bb'), turn_time: +f.get('turn_time'), allow_bots: form.bots.checked,
          });
          close();
          navigate(`#/table/${res.id}`);
        } catch (err) { error.textContent = err.message; }
      },
    },
      h('label', { class: 'field' }, h('span', null, 'Table name'),
        h('input', { class: 'input', name: 'name', required: true, minLength: 3, maxLength: 24, autofocus: true,
          value: `${store.user.username}'s table`.slice(0, 24) })),
      h('div', { class: 'field' }, h('span', null, 'Seats'), seatSeg),
      h('div', { class: 'row' },
        h('label', { class: 'field' }, h('span', null, 'Blinds'),
          h('select', { class: 'input', name: 'bb' }, STAKES.map(([v, l]) => h('option', { value: v, selected: v === 20 }, l)))),
        h('label', { class: 'field' }, h('span', null, 'Turn timer'),
          h('select', { class: 'input', name: 'turn_time' }, [15, 25, 40, 60].map((v) => h('option', { value: v, selected: v === 25 }, `${v} seconds`))))),
      h('div', { class: 'row' },
        h('label', { class: 'field' }, h('span', null, 'Min buy-in'),
          h('select', { class: 'input', name: 'min_bb' }, [20, 40, 50, 100].map((v) => h('option', { value: v, selected: v === 40 }, `${v} BB`)))),
        h('label', { class: 'field' }, h('span', null, 'Max buy-in'),
          h('select', { class: 'input', name: 'max_bb' }, [100, 200, 300, 500].map((v) => h('option', { value: v, selected: v === 200 }, `${v} BB`))))),
      h('label', { class: 'switch' }, h('span', null, h('b', null, 'Allow bots'), h('div', { class: 'muted', style: { fontSize: '13px' } }, 'Fill empty seats with computer players')),
        h('input', { type: 'checkbox', name: 'bots', checked: true })),
      error,
      h('div', { class: 'actions' },
        h('button', { type: 'button', class: 'btn ghost', onclick: close }, 'Cancel'),
        h('button', { class: 'btn primary', type: 'submit' }, 'Create table')));
    return [modalHead('Create a table', 'Your table, your rules. Share the link with friends.', close), form];
  }, { wide: true });
}

export default function lobby(root) {
  let tables = null;
  let filter = 'all';
  const grid = h('div', { class: 'table-grid' });
  const counters = h('div', { class: 'lobby-counters' });
  const seg = h('div', { class: 'seg' });

  const matches = (t) => filter === 'all' || (filter === 'hu' && t.max_seats === 2)
    || (filter === 'six' && t.max_seats > 2 && t.max_seats <= 6) || (filter === 'full' && t.max_seats > 6);

  function quickSeat() {
    requireLogin((user) => {
      const options = (tables || []).filter((t) => t.players.length < t.max_seats && t.min_buy_in <= user.chips);
      if (!options.length) return toast('No open table fits your bankroll. Create one!', 'error');
      options.sort((a, b) => (b.players.length > 0) - (a.players.length > 0) || b.players.length - a.players.length || a.bb - b.bb);
      navigate(`#/table/${options[0].id}?sit=1`);
    });
  }

  function draw() {
    mount(seg, FILTERS.map(([key, label]) => h('button', { class: key === filter ? 'on' : '', onclick: () => { filter = key; draw(); } }, label)));
    if (!tables) return mount(grid, h('div', { class: 'spinner' }));
    const players = tables.reduce((n, t) => n + t.players.filter((p) => !p.bot).length, 0);
    const hands = tables.reduce((n, t) => n + t.hands_played, 0);
    mount(counters,
      h('div', null, h('b', { class: 'num' }, chips(players)), ' players seated'),
      h('div', null, h('b', { class: 'num' }, tables.length), ' tables'),
      h('div', null, h('b', { class: 'num' }, chips(hands)), ' hands dealt'));
    const shown = tables.filter(matches);
    mount(grid, shown.length ? shown.map(tableCard)
      : h('div', { class: 'empty' }, h('h3', null, 'No tables here yet'), 'Create one and invite your friends.'));
  }

  const canvas = h('canvas', { class: 'hero-field', 'aria-hidden': 'true' });
  mount(root,
    h('section', { class: 'hero' },
      canvas,
      h('div', { class: 'hero-text' },
        h('span', { class: 'pill gold' }, 'Free · Open source · ', h('i', null, '∇ · rake = 0')),
        h('h1', null, 'Follow the', h('br'), h('em', null, 'gradient.')),
        h('p', null, h('i', null, '∇'), " points where the stack grows fastest. Texas hold'em with your friends in the browser, played for nabla dollars: every hand saved, replayable and analysed."),
        h('div', { class: 'hero-cta' },
          h('button', { class: 'btn primary lg', onclick: quickSeat }, icon('bolt'), 'Quick seat'),
          h('button', { class: 'btn lg', onclick: () => requireLogin(createTableDialog) }, icon('plus'), 'Create table')),
        counters),
      h('div', { class: 'hero-art', 'aria-hidden': 'true' },
        h('div', { class: 'fan' }, ['Ts', 'Js', 'Qs', 'Ks', 'As'].map((c, i) => card(c, `f${i}`))),
        h('div', { class: 'hero-fig' }, h('b', null, '∇ · v = 0'), 'Fig. 1: a flow without divergence, like the pots here.'))),
    h('div', { class: 'section-head' }, h('h2', null, 'Tables'), seg),
    grid);
  draw();

  const socket = new Socket('/ws/lobby', { onMessage: (msg) => { if (msg.t === 'tables') { tables = msg.tables; draw(); } } });
  if (!store.user && !sessionStorage.getItem('op.seen')) sessionStorage.setItem('op.seen', '1');
  const stopField = flowField(canvas);
  return () => { socket.close(); stopField(); };
}
