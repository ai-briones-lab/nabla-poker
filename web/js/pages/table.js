// A live poker table.
import { h, icon, mount, chips, money, compact, avatar } from '../dom.js';
import { api, Socket } from '../api.js';
import { store } from '../store.js';
import { modal, modalHead, menu, toast, authDialog, confirmDialog } from '../ui.js';
import { TableView } from '../tableview.js';
import { miniCards } from '../cards.js';
import { play } from '../sound.js';
import { navigate } from '../app.js';
import { settingsDialog } from './account.js';

const VERBS = { fold: 'folds', check: 'checks', call: 'calls', bet: 'bets', raise: 'raises to' };
const EMOJIS = ['👍', '😂', '😮', '😭', '🔥', 'gg', 'nh'];

export default function tablePage(root, { params, query }) {
  const tableId = +params[0];
  let s = null;                 // latest state from the server
  let pre = null;               // queued pre-action: 'checkfold' | 'check'
  let sizing = null;            // { key, value } of the bet slider while it is our turn
  let wasMyTurn = false;
  let panelOpen = innerWidth > 1180;
  let panelTab = 'chat';
  let unread = 0;
  let autoSit = query.get('sit') === '1';
  let logHand = null;
  const feed = { chat: [], log: [] };

  const fmt = (n) => (store.settings.showBB && s ? `${Math.round((n / s.bb) * 10) / 10} BB` : compact(n));

  // ---------------------------------------------------------------- skeleton

  const title = h('div', { class: 't-title' });
  const chatBadge = h('span', { class: 'badge', hidden: true });
  // One tap hides our cards from the neighbour: the same switch as "Discreet mode" in the settings.
  const discreetBtn = h('button', { class: 'btn sm icon-only t-discreet', onclick: () => { store.set('discreet', !store.settings.discreet); drawDiscreet(); if (s) tv.setView(toView(s)); } });
  function drawDiscreet() {
    const on = store.settings.discreet;
    discreetBtn.classList.toggle('on', on);
    discreetBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    discreetBtn.setAttribute('aria-label', on ? 'Discreet mode is on: show my cards' : 'Discreet mode: hide my cards');
    discreetBtn.title = on ? 'Discreet mode is on' : 'Discreet mode: hide my cards';
    discreetBtn.replaceChildren(icon(on ? 'eyeoff' : 'eye'));
  }
  drawDiscreet();
  const offline = h('div', { class: 'toast error t-offline', hidden: true }, 'Reconnecting…');
  const stage = h('div', { style: { flex: '1', minHeight: '0', display: 'flex' } });
  const bar = h('div', { class: 'actionbar' });
  let clockSecs = null;
  const feedEl = h('div', { class: 't-feed' });
  const tabSeg = h('div', { class: 'seg' });
  const chatInput = h('input', { class: 'input', placeholder: 'Say something…', maxLength: 200, autocomplete: 'off' });
  const chatForm = h('form', { class: 't-chat-form', onsubmit: (e) => { e.preventDefault(); say(chatInput.value); chatInput.value = ''; } },
    chatInput, h('button', { class: 'btn primary icon-only', 'aria-label': 'Send' }, icon('send')));
  const emojiRow = h('div', { class: 't-emojis' }, EMOJIS.map((e) => h('button', { type: 'button', onclick: () => say(e) }, e)));
  const side = h('aside', { class: 't-side', hidden: !panelOpen },
    h('div', { class: 't-side-head' }, tabSeg, h('button', { class: 'btn ghost sm icon-only', onclick: () => togglePanel(false), 'aria-label': 'Close' }, icon('close'))),
    feedEl, emojiRow, chatForm);

  mount(root,
    h('header', { class: 't-top' },
      h('a', { class: 'btn sm icon-only', href: '#/', 'aria-label': 'Back to the lobby' }, icon('back')),
      title,
      discreetBtn,
      h('button', { class: 'btn sm icon-only', onclick: () => togglePanel(), 'aria-label': 'Chat' }, icon('chat'), chatBadge),
      h('button', { class: 'btn sm icon-only', onclick: (e) => tableMenu(e.currentTarget), 'aria-label': 'Table menu' }, icon('menu'))),
    offline,
    h('div', { class: 't-body' }, h('div', { class: 't-main' }, stage, bar), side));

  const tv = new TableView(stage, { onSeat: seatClicked, format: fmt });
  tv.el.style.flex = '1';

  const socket = new Socket(`/ws/table/${tableId}`, {
    onStatus: (up) => { offline.hidden = up; },
    onMessage: onMessage,
  });
  const send = (obj) => socket.send(obj);

  // ---------------------------------------------------------------- server messages

  function onMessage(msg) {
    if (msg.t === 'hello') {
      feed.chat = msg.chat.map(chatNode);
      update(msg.s, null);
      drawFeed();
      if (autoSit) { autoSit = false; quickSit(); }
    } else if (msg.t === 'state') update(msg.s, msg.ev);
    else if (msg.t === 'chat') {
      feed.chat.push(chatNode(msg));
      if (msg.seat != null && !msg.system) tv.bubble(msg.seat, msg.text);
      if ((!panelOpen || panelTab !== 'chat') && !msg.system) { unread++; drawBadge(); }
      drawFeed();
    } else if (msg.t === 'error') toast(msg.msg, 'error');
    else if (msg.t === 'left') { toast(`You left the table with ${money(msg.chips)}`); store.refresh(); }
    else if (msg.t === 'closed') { toast('This table was closed'); navigate('#/'); }
  }

  function update(state, ev) {
    const prev = s;
    s = state;
    if (s.me) store.setChips(s.me.bankroll);
    if (!prev || prev.name !== s.name) {
      mount(title, h('b', null, s.name), h('span', { class: 'num' }, `No-Limit Hold'em · ${money(s.sb)} / ${money(s.bb)}`));
      document.title = `${s.name} · Nabla Poker`;
    }
    if (ev) logEvent(ev);
    tv.setView(toView(s), ev);

    const legal = s.me && s.me.legal;
    if (legal && !wasMyTurn) {
      if (pre && (legal.can_check || pre === 'checkfold')) {
        send({ a: 'act', action: legal.can_check ? 'check' : 'fold' });
        pre = null;
      } else {
        pre = null;
        play('turn');
        if (navigator.vibrate) navigator.vibrate(60);
        if (document.hidden) document.title = '▶ Your turn! · Nabla Poker';
      }
    }
    if (!legal && document.title.startsWith('▶')) document.title = `${s.name} · Nabla Poker`;
    wasMyTurn = !!legal;
    if (prev && s.hand && (!prev.hand || prev.hand.no !== s.hand.no)) pre = null;
    drawBar();
    drawClock();
  }

  function toView(st) {
    const hand = st.hand;
    const mySeat = st.me ? st.me.seat : null;
    const seats = st.seats.map((p) => p && {
      name: p.name, stack: p.stack, bet: p.bet || 0, cards: p.cards || null, folded: !!p.folded, allIn: !!p.all_in,
      sittingOut: p.sitting_out, away: p.away, leaving: p.leaving, bot: p.bot, inHand: p.in_hand, last: p.last, win: p.win || 0,
      handName: p.hand_name, best: p.best, equity: p.equity, isMe: p.seat === mySeat, gone: p.gone,
      shown: !!p.hand_name || !!(hand && hand.runout && !p.folded),
      hint: p.seat === mySeat && hand && !hand.over && !p.folded ? st.me.hint : null,
    });
    const highlight = hand && hand.over ? seats.flatMap((p) => (p && p.win && p.best ? p.best : [])) : [];
    const ready = st.seats.filter((p) => p && !p.sitting_out).length;
    return {
      maxSeats: st.max_seats, hero: mySeat, seats, handNo: hand ? hand.no : 0,
      board: hand ? hand.board : [], pots: hand ? hand.pots : [], total: hand ? hand.total : 0,
      button: hand ? hand.button : null, toAct: hand ? hand.to_act : null, timer: st.timer, over: hand ? hand.over : false,
      highlight: highlight.length ? highlight : null,
      canSit: mySeat == null, emptyLabel: 'Sit', discreet: store.settings.discreet,
      message: hand ? '' : ready < 2 ? 'Waiting for players…' : 'Next hand starting…',
    };
  }

  // ---------------------------------------------------------------- action bar

  function mySeat() { return s && s.me && s.me.seat != null ? s.seats[s.me.seat] : null; }

  function drawBar() {
    const me = s.me;
    const seat = mySeat();
    const legal = me && me.legal;
    const hintEl = null;

    if (legal) return drawActions(legal, seat, hintEl);
    sizing = null;
    const info = h('div', { class: 'ab-info' });
    if (!store.user) {
      info.append(h('button', { class: 'btn primary lg', onclick: () => authDialog('login', () => location.reload()) }, 'Log in to play'));
    } else if (!seat) {
      info.append(s.seats.some((p) => !p) ? 'Pick an open seat to join the table' : 'The table is full — you are watching');
    } else if (seat.sitting_out) {
      if (seat.stack + (me.pending_topup || 0) <= 0) info.append(h('span', null, 'You are out of nabla dollars'), h('button', { class: 'btn gold', onclick: topUpDialog }, icon('coins'), 'Top up'));
      else info.append(h('span', null, 'You are sitting out'), h('button', { class: 'btn primary', onclick: () => send({ a: 'sitout', value: false }) }, "I'm back"));
    } else if (s.hand && !s.hand.over && seat.in_hand && !seat.folded && !seat.all_in) {
      const toCall = Math.max(0, s.hand.current_bet - seat.bet);
      const toggle = (key, label) => h('button', { class: `ab-check ${pre === key ? 'on' : ''}`, onclick: () => { pre = pre === key ? null : key; drawBar(); } }, h('i'), label);
      info.append(toggle('checkfold', toCall > 0 ? 'Fold' : 'Check / Fold'));
      if (toCall === 0) info.append(toggle('check', 'Check'));
    } else if (s.hand && s.hand.over && seat.in_hand && seat.cards && !seat.hand_name && seat.cards[0] !== '??' && !shownToAll(seat)) {
      info.append(h('button', { class: 'btn', onclick: () => send({ a: 'show' }) }, icon('eye'), 'Show my cards'));
    } else if (!s.hand) {
      const others = s.seats.filter((p) => p && p.seat !== seat.seat).length;
      info.append(h('span', null, others ? 'Waiting for the next hand…' : 'You are alone at the table'));
      if (!others && s.allow_bots) info.append(h('button', { class: 'btn', onclick: () => addBot() }, icon('bot'), 'Invite a bot'));
    } else {
      info.append(seat.all_in && !seat.folded ? 'You are all-in. Good luck!' : seat.in_hand ? 'Waiting for the next hand…' : 'You will be dealt in next hand');
    }
    mount(bar, hintEl, info);
  }

  // Our own cards are always visible to us; `shown` is only known through hand_name once tabled.
  function shownToAll(seat) { return !!seat.hand_name || (s.hand && s.hand.runout); }

  function drawActions(legal, seat, hintEl) {
    const hand = s.hand;
    const act = (action, amount) => { send({ a: 'act', action, amount }); sizing = null; mount(bar, h('div', { class: 'ab-info' })); };
    const row = h('div', { class: 'ab-row' });
    row.append(h('button', { class: 'ab-btn fold', onclick: () => act('fold') }, 'Fold'));
    if (legal.can_check) row.append(h('button', { class: 'ab-btn call', onclick: () => act('check') }, 'Check'));
    else {
      const allIn = legal.to_call >= seat.stack;
      row.append(h('button', { class: `ab-btn ${allIn && !legal.can_raise ? 'allin' : 'call'}`, onclick: () => act('call') },
        allIn ? 'Call all-in' : 'Call', h('small', { class: 'num' }, fmt(legal.to_call))));
    }
    if (!legal.can_raise) return mount(bar, hintEl, row);

    const key = `${hand.no}:${hand.street}:${legal.min_to}:${legal.max_to}`;
    if (!sizing || sizing.key !== key) sizing = { key, value: legal.min_to };
    const target = seat.bet + legal.to_call;
    const potTo = (f) => clamp(target + Math.round(f * (hand.total + legal.to_call)));
    const clamp = (v) => Math.max(legal.min_to, Math.min(legal.max_to, Math.round(v)));
    const unopened = hand.street === 'preflop' && hand.current_bet <= s.bb;
    const presets = unopened
      ? [['2.5x', clamp(2.5 * s.bb)], ['3x', clamp(3 * s.bb)], ['4x', clamp(4 * s.bb)]]
      : [['33%', potTo(1 / 3)], ['50%', potTo(0.5)], ['75%', potTo(0.75)], ['Pot', potTo(1)]];
    presets.push(['Max', legal.max_to]);

    const step = Math.max(1, s.sb);
    const range = h('input', { type: 'range', min: legal.min_to, max: legal.max_to, step, 'aria-label': 'Bet size' });
    const amount = h('input', { class: 'amount num', type: 'number', inputMode: 'numeric', min: legal.min_to, max: legal.max_to });
    const raiseBtn = h('button', { class: 'ab-btn raise', onclick: () => act(legal.is_bet ? 'bet' : 'raise', sizing.value) });
    const set = (v, from) => {
      sizing.value = clamp(v);
      if (from !== 'range') range.value = sizing.value;
      if (from !== 'amount') amount.value = sizing.value;
      range.style.setProperty('--fill', `${legal.max_to === legal.min_to ? 100 : ((sizing.value - legal.min_to) / (legal.max_to - legal.min_to)) * 100}%`);
      const allIn = sizing.value >= legal.max_to;
      raiseBtn.className = `ab-btn ${allIn ? 'allin' : 'raise'}`;
      mount(raiseBtn, allIn ? 'All-in' : legal.is_bet ? 'Bet' : 'Raise to', h('small', { class: 'num' }, fmt(sizing.value)));
    };
    range.oninput = () => set(+range.value >= legal.max_to - step ? legal.max_to : +range.value, 'range');
    amount.onchange = () => set(+amount.value || legal.min_to);
    amount.onfocus = () => amount.select();
    set(sizing.value);
    row.append(raiseBtn);
    mount(bar, hintEl,
      h('div', { class: 'ab-size' },
        h('div', { class: 'presets' }, presets.map(([label, v]) => h('button', { type: 'button', onclick: () => set(v) }, label))),
        h('div', { class: 'ab-slider' }, range, amount)),
      row);
  }

  // Audible warning for the last seconds of our own turn; the countdown itself is drawn on the seat.
  function drawClock() {
    const t = tv.timer;
    if (!(s && s.me && s.me.legal && t && t.seat === s.me.seat)) { clockSecs = null; return; }
    const secs = Math.ceil(Math.max(0, t.end - performance.now()) / 1000);
    if (secs === clockSecs) return;
    const first = clockSecs == null;
    clockSecs = secs;
    if (!first && secs <= 5 && secs > 0) {
      play('tick');
      if (secs === 5 && navigator.vibrate) navigator.vibrate([40, 60, 40]);
    }
  }
  const clockTimer = setInterval(drawClock, 200);

  function onKey(e) {
    if (e.target.matches('input, textarea, select') || e.metaKey || e.ctrlKey || !s || !s.me || !s.me.legal) return;
    const legal = s.me.legal;
    const key = e.key.toLowerCase();
    if (key === 'f') send({ a: 'act', action: 'fold' });
    else if (key === 'c') send({ a: 'act', action: legal.can_check ? 'check' : 'call' });
    else if (key === 'r' && legal.can_raise && sizing) send({ a: 'act', action: 'raise', amount: sizing.value });
  }
  document.addEventListener('keydown', onKey);

  // ---------------------------------------------------------------- seats

  function seatClicked(index, el) {
    const p = s.seats[index];
    if (!p) {
      if (!store.user) return authDialog('login', () => location.reload());
      if (s.me.seat == null) return buyInDialog(index);
      if (s.allow_bots) menu(el, [{ label: 'Invite a bot to this seat', icon: 'bot', onClick: () => send({ a: 'addbot', seat: index }) }]);
      return;
    }
    if (p.gone) return;
    playerDialog(p);
  }

  function quickSit() {
    if (!store.user || s.me.seat != null) return;
    const free = s.seats.map((p, i) => (p ? -1 : i)).filter((i) => i >= 0);
    if (!free.length) return toast('This table is full', 'error');
    buyInDialog(free[Math.floor(Math.random() * free.length)]);
  }

  function addBot() {
    const free = s.seats.findIndex((p) => !p);
    if (free >= 0) send({ a: 'addbot', seat: free });
  }

  function amountDialog({ titleText, sub, min, max, value, confirm, onConfirm }) {
    modal((close) => {
      const out = h('div', { class: 'buyin-amount num' });
      const range = h('input', { type: 'range', min, max, step: Math.max(1, s.bb), value });
      const sync = () => {
        out.textContent = money(+range.value);
        range.style.setProperty('--fill', `${max === min ? 100 : ((range.value - min) / (max - min)) * 100}%`);
      };
      range.oninput = sync;
      sync();
      const quick = [['Min', min], ['100 BB', 100 * s.bb], ['Max', max]].filter(([, v]) => v >= min && v <= max);
      return [
        modalHead(titleText, sub, close),
        h('div', { class: 'stack' }, out, range,
          h('div', { class: 'buyin-range num' }, h('span', null, money(min)), h('span', null, `${Math.round(range.value / s.bb)} BB`), h('span', null, money(max))),
          h('div', { class: 'seg', style: { justifySelf: 'center' } }, quick.map(([label, v]) => h('button', { type: 'button', onclick: () => { range.value = v; sync(); } }, label))),
          h('button', { class: 'btn primary lg block', onclick: () => { onConfirm(+range.value); close(); } }, confirm)),
      ];
    });
  }

  function brokeDialog(need) {
    modal((close) => [
      modalHead('Not enough nabla dollars', `You need at least ${money(need)} for this table and have ${money(s.me.bankroll)}.`, close),
      h('div', { class: 'stack' },
        h('button', { class: 'btn gold lg block', onclick: async () => {
          try { const r = await api.post('/api/refill'); store.setUser(r.user); toast('Bankroll refilled!', 'ok'); close(); } catch (err) { toast(err.message, 'error'); }
        } }, icon('gift'), 'Get free nabla dollars'),
        h('a', { class: 'btn block', href: '#/', onclick: close }, 'Find a smaller table')),
    ]);
  }

  function buyInDialog(seat) {
    const bank = s.me.bankroll;
    if (bank < s.min_buy_in) return brokeDialog(s.min_buy_in);
    const max = Math.min(s.max_buy_in, bank);
    amountDialog({
      titleText: 'Take a seat', sub: `${s.name} · blinds ${money(s.sb)}/${money(s.bb)} · your bankroll ${money(bank)}`,
      min: s.min_buy_in, max, value: Math.min(max, Math.max(s.min_buy_in, 100 * s.bb)), confirm: 'Sit down',
      onConfirm: (v) => send({ a: 'sit', seat, buy_in: v }),
    });
  }

  function topUpDialog() {
    const seat = mySeat();
    const room = s.max_buy_in - seat.stack - (s.me.pending_topup || 0);
    const max = Math.min(room, s.me.bankroll);
    if (room <= 0) return toast('You already have the maximum buy-in', 'error');
    if (max <= 0) return brokeDialog(s.bb);
    amountDialog({
      titleText: 'Top up', sub: `You can add up to ${money(max)}. During a hand it arrives when the hand ends.`,
      min: Math.min(max, s.bb), max, value: max, confirm: 'Top up', onConfirm: (v) => send({ a: 'topup', amount: v }),
    });
  }

  // Still holding cards in the hand being played: leaving now would fold them.
  function liveInHand(p) { return !!(s.hand && !s.hand.over && p.in_hand && !p.folded); }

  function playerDialog(p) {
    const isMe = s.me && s.me.seat === p.seat;
    const live = liveInHand(p);
    const canManage = s.me && (s.me.seat != null || (store.user && (store.user.id === s.owner_id || store.user.is_admin)));
    modal((close) => {
      const stats = h('div', { class: 'quick-stats' }, ['Hands', 'VPIP', 'PFR', 'AF'].map((k) => h('div', null, h('b', { class: 'num' }, '–'), h('span', null, k))));
      if (store.user) {
        api.get(`/api/stats?ds=live&name=${encodeURIComponent(p.name)}`).then((r) => {
          const m = r.summary;
          const values = [chips(m.hands), m.vpip == null ? '–' : `${m.vpip}%`, m.pfr == null ? '–' : `${m.pfr}%`, m.af == null ? '–' : m.af];
          [...stats.children].forEach((el, i) => { el.firstChild.textContent = values[i]; });
        }).catch(() => {});
      }
      return [
        h('div', { class: 'modal-head' },
          h('div', { style: { display: 'flex', gap: '14px', alignItems: 'center' } }, avatar(p.name, { bot: p.bot, class: 'big' }),
            h('div', null, h('h2', null, p.name), h('p', { class: 'sub num' }, p.bot ? 'Computer player' : isMe ? 'That is you' : 'Player', ` · ${money(p.stack)}`))),
          h('button', { class: 'btn ghost sm icon-only', onclick: close, 'aria-label': 'Close' }, icon('close'))),
        h('div', { class: 'stack' }, stats,
          isMe && h('div', { class: 'row' },
            h('button', { class: 'btn gold', onclick: () => { close(); topUpDialog(); } }, icon('coins'), 'Top up'),
            h('button', { class: 'btn', onclick: () => { send({ a: 'sitout', value: !p.sitting_out }); close(); } }, p.sitting_out ? "I'm back" : 'Sit out')),
          isMe && live && h('button', { class: 'btn block', onclick: () => { send({ a: 'stand', after_hand: !p.leaving }); close(); } },
            icon(p.leaving ? 'back' : 'clock'), p.leaving ? 'Stay at the table' : 'Leave after this hand'),
          isMe && h('button', { class: 'btn danger block', onclick: () => { close(); leave(); } }, icon('logout'), live ? 'Leave now' : 'Leave the table'),
          p.bot && canManage && (p.leaving
            ? h('button', { class: 'btn block', onclick: () => { send({ a: 'kickbot', seat: p.seat, after_hand: false }); close(); } }, icon('back'), 'Keep this bot')
            : h('button', { class: 'btn danger block', onclick: () => { send({ a: 'kickbot', seat: p.seat }); close(); } },
              icon(live ? 'clock' : 'trash'), live ? 'Remove after this hand' : 'Remove this bot')),
          store.user && !p.bot && h('a', { class: 'btn block', href: `#/stats?player=${encodeURIComponent(p.name)}`, onclick: close }, icon('chart'), 'Full statistics')),
      ];
    });
  }

  async function leave() {
    const seat = mySeat();
    if (!seat) return navigate('#/');
    if (liveInHand(seat) && !(await confirmDialog('Leave the table?', 'Your hand will be folded.', 'Leave', true))) return;
    send({ a: 'stand' });
  }

  function tableMenu(anchor) {
    const seat = mySeat();
    const owner = store.user && (store.user.id === s.owner_id || store.user.is_admin);
    menu(anchor, [
      seat && { label: seat.sitting_out ? "I'm back" : 'Sit out next hand', icon: 'clock', onClick: () => send({ a: 'sitout', value: !seat.sitting_out }) },
      seat && { label: 'Top up', icon: 'coins', onClick: topUpDialog },
      s.allow_bots && seat && s.seats.some((p) => !p) && { label: 'Invite a bot', icon: 'bot', onClick: addBot },
      { label: 'Copy invite link', icon: 'users', onClick: () => navigator.clipboard.writeText(location.href.split('?')[0]).then(() => toast('Link copied', 'ok'), () => toast(location.href)) },
      { label: 'Settings', icon: 'gear', onClick: () => settingsDialog(() => { tv.setView(toView(s)); drawBar(); drawDiscreet(); }) },
      'sep',
      seat && liveInHand(seat) && { label: seat.leaving ? 'Stay at the table' : 'Leave after this hand', icon: seat.leaving ? 'back' : 'clock', onClick: () => send({ a: 'stand', after_hand: !seat.leaving }) },
      seat && { label: liveInHand(seat) ? 'Leave now' : 'Leave the table', icon: 'logout', danger: true, onClick: leave },
      owner && { label: 'Delete this table', icon: 'trash', danger: true, onClick: async () => {
        if (!(await confirmDialog('Delete this table?', 'Everybody gets their nabla dollars back.', 'Delete', true))) return;
        try { await api.del(`/api/tables/${tableId}`); } catch (err) { toast(err.message, 'error'); }
      } },
    ]);
  }

  // ---------------------------------------------------------------- chat & hand log

  function say(text) {
    if (!text.trim()) return;
    if (!store.user) return authDialog('login', () => location.reload());
    send({ a: 'chat', text });
  }

  function chatNode(msg) {
    return msg.system ? h('div', { class: 'sys' }, msg.text) : h('div', { class: 'msg' }, h('b', null, msg.name), msg.text);
  }

  function logLine(...parts) { feed.log.push(h('div', { class: 'log' }, parts)); }

  function logEvent(ev) {
    const name = (seat) => h('b', null, s.seats[seat] ? s.seats[seat].name : `Seat ${seat + 1}`);
    if (s.hand && logHand !== s.hand.no) {
      logHand = s.hand.no;
      feed.log.push(h('div', { class: 'log head' }, `Hand #${s.hand.no}`));
    }
    if (ev.k === 'post') logLine(name(ev.seat), ` posts the ${ev.blind === 'sb' ? 'small' : 'big'} blind ${money(ev.amount)}`);
    else if (ev.k === 'action') {
      logLine(name(ev.seat), ` ${VERBS[ev.act]}`, ev.act === 'call' || ev.act === 'bet' ? ` ${money(ev.act === 'call' ? ev.amount : ev.to)}` : ev.act === 'raise' ? ` ${money(ev.to)}` : '', ev.all_in ? ' (all-in)' : '');
    } else if (ev.k === 'street') logLine(`${ev.street[0].toUpperCase()}${ev.street.slice(1)}  `, miniCards(ev.cards));
    else if (ev.k === 'refund') logLine(`Uncalled bet of ${money(ev.amount)} returned to `, name(ev.seat));
    else if (ev.k === 'reveal' || ev.k === 'showdown' || ev.k === 'show') {
      for (const seat of (ev.seats || ev.shows || [ev.seat])) {
        const p = s.seats[seat];
        if (p && p.cards) logLine(name(seat), ' shows  ', miniCards(p.cards), p.hand_name ? `  ${p.hand_name}` : '');
      }
    } else if (ev.k === 'win') {
      for (const w of ev.wins) logLine(name(w.seat), ` wins ${money(w.amount)}`, w.hand_name ? ` with ${w.hand_name}` : '');
    } else return;
    if (feed.log.length > 300) feed.log.splice(0, 100);
    if (panelOpen && panelTab === 'log') drawFeed();
  }

  function drawBadge() {
    chatBadge.hidden = !unread;
    chatBadge.textContent = unread > 9 ? '9+' : unread;
  }

  function drawFeed() {
    mount(tabSeg, [['chat', 'Chat'], ['log', 'Hand log']].map(([key, label]) => h('button', { class: panelTab === key ? 'on' : '', onclick: () => { panelTab = key; if (key === 'chat') { unread = 0; drawBadge(); } drawFeed(); } }, label)));
    const items = feed[panelTab];
    mount(feedEl, items.length ? items : h('div', { class: 'sys' }, panelTab === 'chat' ? 'No messages yet. Say hi!' : 'The hand log appears here.'));
    emojiRow.hidden = chatForm.hidden = panelTab !== 'chat';
    feedEl.scrollTop = feedEl.scrollHeight;
  }

  function togglePanel(open = !panelOpen) {
    panelOpen = open;
    side.hidden = !open;
    if (open && panelTab === 'chat') { unread = 0; drawBadge(); }
    drawFeed();
  }
  drawFeed();

  return () => {
    socket.close();
    clearInterval(clockTimer);
    tv.destroy();
    document.removeEventListener('keydown', onKey);
    document.title = 'Nabla Poker';
  };
}
