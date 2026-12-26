// The poker table renderer, shared by the live tables and the hand replayer.
//
// It draws a "view": a plain description of the table from one player's point of view.
// Positions are computed in JS (seats spread evenly along the rail for any seat count and
// any aspect ratio) and every size derives from one CSS unit (--u), so the same code
// serves a phone in portrait and a wide desktop screen.
import { h, icon, compact, hue } from './dom.js';
import { card, bendCard } from './cards.js';
import { play } from './sound.js';

const TAGS = { fold: 'Fold', check: 'Check', call: 'Call', bet: 'Bet', raise: 'Raise', allin: 'All-in', sb: 'SB', bb: 'BB' };

function superellipse(t, rx, ry, n) {
  const c = Math.cos(t), s = Math.sin(t);
  return [Math.sign(c) * Math.abs(c) ** (2 / n) * rx, Math.sign(s) * Math.abs(s) ** (2 / n) * ry];
}

// Parameters t for `count` points evenly spaced by arc length, starting at the bottom centre
// and going clockwise on screen.
function evenParams(count, rx, ry, n) {
  const steps = 720;
  const pts = [];
  let length = 0;
  let prev = superellipse(Math.PI / 2, rx, ry, n);
  for (let i = 1; i <= steps; i++) {
    const t = Math.PI / 2 + (i / steps) * 2 * Math.PI;
    const p = superellipse(t, rx, ry, n);
    length += Math.hypot(p[0] - prev[0], p[1] - prev[1]);
    pts.push([t, length]);
    prev = p;
  }
  const out = [Math.PI / 2];
  let j = 0;
  for (let k = 1; k < count; k++) {
    const target = (k / count) * length;
    while (pts[j][1] < target) j++;
    out.push(pts[j][0]);
  }
  return out;
}

// Boxes are given by their centre, in px from the centre of the table.
const box = (x, y, w, h, weight = 1) => ({ x, y, w, h, weight });
const overlap = (a, b) => Math.max(0, (a.w + b.w) / 2 - Math.abs(a.x - b.x)) * Math.max(0, (a.h + b.h) / 2 - Math.abs(a.y - b.y)) * b.weight;
const hiddenBy = (a, boxes) => boxes.reduce((sum, b) => sum + overlap(a, b), 0);

// Moves to try for a bet that covers something, in units of --u, the shortest first.
const NUDGES = [];
for (let x = -13; x <= 13; x++) for (let y = -10; y <= 10; y++) NUDGES.push([x, y, Math.hypot(x, y)]);
NUDGES.sort((a, b) => a[2] - b[2]);

// What a player takes up around the seat's position: tag, avatar, face-down cards and name plate
// (for the hero: tag, cards and plate). Follows the sizes in table.css, where small text stops
// shrinking with the table. Weight 2: would hide the figures of the bet or of the stack.
function seatBoxes([x, y], hero, u, portrait) {
  const tagH = 1.7 * Math.max(10, 1.3 * u), tagW = 4.6 * Math.max(10, 1.3 * u);
  if (hero) {
    const cardsH = (portrait ? 10.5 : 9.6) * 1.4 * u - 2.2 * u;
    const plateH = 1.5 * u + 1.25 * Math.max(11, 1.5 * u) + 1.2 * Math.max(14, 2.1 * u);
    const top = y - (cardsH + plateH) / 2;
    return [box(x, y, 21.6 * u, cardsH + plateH, 2), box(x, top - 0.4 * u - tagH / 2, tagW, tagH, 2)];
  }
  const stackFont = Math.max(11.5, 1.65 * u);
  const plateH = 1.05 * u + 1.25 * Math.max(10, 1.4 * u) + 1.2 * stackFont;
  const plateW = Math.min(13 * u, Math.max(10.5 * u, 2.2 * u + 4.2 * stackFont));
  const top = y - (5.7 * u + plateH) / 2;
  return [
    box(x, top + 3.7 * u, 7.4 * u, 7.4 * u),
    box(x, top + 5.7 * u + plateH / 2, plateW, plateH, 2),
    box(x, top - 2.6 * u + tagH / 2, tagW, tagH),
    box(x + (x > 1 ? -4 : 4) * u, top + 1.8 * u, 5.7 * u, 5.4 * u, 0.3),
  ];
}

export class TableView {
  constructor(root, { onSeat, format } = {}) {
    this.onSeat = onSeat || (() => {});
    this.format = format || compact;
    this.view = null;
    this.seats = [];
    this.board = [];
    this.geo = null;
    this.sidePots = 0;

    this.felt = h('div', { class: 'tv-felt' }, h('div', { class: 'tv-felt-in' }, h('div', { class: 'tv-mark' }, icon('logo'), h('span', null, 'NABLA POKER'))));
    this.potEl = h('div', { class: 'tv-pot num', hidden: true });
    this.boardEl = h('div', { class: 'tv-board' });
    this.sideEl = h('div', { class: 'tv-side num' });
    this.msgEl = h('div', { class: 'tv-msg' });
    this.center = h('div', { class: 'tv-center' }, this.potEl, this.boardEl, this.sideEl, this.msgEl);
    this.dealer = h('div', { class: 'tv-dealer', hidden: true }, 'D');
    this.fx = h('div', { class: 'tv-fx' });
    this.el = h('div', { class: 'tv' }, this.felt, this.center, this.dealer, this.fx);
    root.append(this.el);

    this.resizer = new ResizeObserver(() => this.layout());
    this.resizer.observe(this.el);
    this._tick = this._tick.bind(this);
    this.raf = requestAnimationFrame(this._tick);
  }

  destroy() {
    this.resizer.disconnect();
    cancelAnimationFrame(this.raf);
    clearTimeout(this.peekTimer);
    this.el.remove();
  }

  // ---------------------------------------------------------------- geometry

  layout() {
    const W = this.el.clientWidth, H = this.el.clientHeight;
    if (!W || !H) return;
    const count = this.view ? this.view.maxSeats : 6;
    const portrait = H > W * 1.08;
    // Room needed outside the rail: opponents' cards and tags above, the hero's cards and plate below.
    const above = portrait ? 8.8 : 7.6, below = 10.4;
    let fw, fh, u;
    if (portrait) {
      fw = Math.min(W * 0.74, 470);
      u = fw / 46;
      fh = Math.min(H - (above + below) * u, fw * 2.3);
    } else {
      fw = Math.min(W * 0.84, H * 1.95 / (1 + (above + below) * 0.0195), 1180);
      fh = fw / 1.95;
      u = fw / 100;
    }
    const cx = W / 2;
    const cy = (H - fh - (above + below) * u) / 2 + above * u + fh / 2;
    this.el.style.setProperty('--u', `${u}px`);
    this.el.classList.toggle('portrait', portrait);
    Object.assign(this.felt.style, { left: `${cx - fw / 2}px`, top: `${cy - fh / 2}px`, width: `${fw}px`, height: `${fh}px` });

    const n = portrait ? 3.4 : 2.9;
    const rx = fw / 2 + 0.2 * u, ry = fh / 2 + 0.6 * u;
    const ts = evenParams(count, rx, ry, n);
    const inset = portrait ? 9.3 * u : 12 * u;
    const boardH = (portrait ? 7.25 : 8.6) * u * 1.4;
    const seatsXY = ts.map((t) => superellipse(t, rx, ry, n));
    const bets = ts.map((t, k) => {
      const [bx, by] = superellipse(t, rx - inset, ry - inset * (portrait ? 1.25 : 0.92), n);
      return [bx, k === 0 ? by - (portrait ? 6.6 : 4.2) * u : by];   // clear the hero's cards
    });
    // On a phone the middle is too small for the usual places: the pot goes below the board, which leaves
    // the space above it to the bets of the players at the top, the board slides to the height where
    // everything fits best, and a bet that would cover something moves aside.
    const tight = portrait || u < 6.5;
    let boardY = -1.8 * u;
    if (tight) {
      const players = seatsXY.flatMap((p, k) => seatBoxes(p, k === 0, u, portrait));
      const sides = seatsXY.filter(([sx]) => Math.abs(sx) > fw * 0.3).map(([, sy]) => sy);
      const table = { u, fw, boardH, portrait, players, bets, seatsXY };
      let best = Infinity, places = bets;
      for (let y = -11; y <= 6; y++) {
        const fit = this._fitBets(y * u, table);
        // furthest from the players on the long sides, and close to the middle
        const gap = Math.min(20, ...sides.map((sy) => Math.abs(sy - y * u) / u)) - Math.abs(y + 2) * 0.15;
        const cost = fit.cost - gap * 0.01;
        if (cost < best) { best = cost; boardY = y * u; places = fit.places; }
      }
      // side pots come up during a hand: the bets make room for them, the board stays where it is
      if (this.sidePots) places = this._fitBets(boardY, table, this.sidePots).places;
      places.forEach((p, k) => { bets[k] = p; });
    }
    const slots = ts.map((t, k) => {
      const [sx, sy] = seatsXY[k];
      const [bx, by] = bets[k];
      // dealer button: beside the name plate, on the side facing the middle of the table
      const inward = sx > 1 ? -1 : 1;
      const dx = k === 0 ? -(portrait ? 12.8 : 12.2) * u : inward * 8.5 * u;
      const dy = k === 0 ? 0.5 * u : 3.7 * u;
      return { x: cx + sx, y: cy + sy, bx: cx + bx, by: cy + by, dx: cx + sx + dx, dy: cy + sy + dy, side: sx < -1 ? 'l' : sx > 1 ? 'r' : 'c', top: sy < 0 };
    });
    this.geo = { cx, cy, u, portrait, slots, potX: cx, potY: cy + boardY + (boardH / 2 + 3.2 * u) * (tight ? 1 : -1) };
    this.el.classList.toggle('tight', tight);
    Object.assign(this.center.style, { left: `${cx}px`, top: `${cy + boardY}px` });
    this._place();
  }

  // Places the bets around a board at height `boardY`. The cost counts what is still covered, in bets.
  _fitBets(boardY, { u, fw, boardH, portrait, players, bets, seatsXY }, sidePots = 0) {
    const betFont = Math.max(11.5, 1.6 * u), potFont = Math.max(13, 2 * u);
    const w = 6.5 * betFont, h = 1.9 * betFont, potH = 1.5 * potFont + 1.1 * u;
    const board = box(0, boardY, (portrait ? 38.5 : 45.8) * u, boardH);
    const pot = box(0, boardY + boardH / 2 + 1.1 * u + potH / 2, 7.2 * potFont, potH);
    const taken = [...players, board, pot];
    if (sidePots) {
      const sideFont = Math.max(10, 1.35 * u), sideH = 2 * sideFont;
      taken.push(box(0, pot.y + potH / 2 + 0.6 * u + sideH / 2, sidePots * 8.5 * sideFont, sideH));
    }
    let cost = (hiddenBy(board, players) + hiddenBy(pot, players)) / (w * h);
    const places = [];
    // the bets in the middle have the least choice
    const order = bets.map((_, k) => k).sort((a, b) => Math.abs(bets[a][0]) - Math.abs(bets[b][0]));
    for (const k of order) {
      let best = Infinity, place = null, left = 0;
      for (const [dx, dy, far] of NUDGES) {
        if (far * 0.03 >= best) break;
        const bet = box(bets[k][0] + dx * u, bets[k][1] + dy * u, w, h);
        // on the felt, and nearer to its own player than to any other
        const near = ([x, y]) => Math.hypot(bet.x - x, bet.y - y);
        if (far && (Math.abs(bet.x) + w / 2 > fw / 2 || seatsXY.some((p, i) => i !== k && near(p) < near(seatsXY[k])))) continue;
        const over = hiddenBy(bet, taken) / (w * h);
        if (over + far * 0.03 < best) { best = over + far * 0.03; place = bet; left = over; }
      }
      places[k] = [place.x, place.y];
      taken.push(place);
      cost += left + (best - left) * 0.3;
    }
    return { cost, places };
  }

  slotOf(seat) {
    const v = this.view;
    const hero = v.hero == null ? 0 : v.hero;
    return this.geo.slots[(seat - hero + v.maxSeats) % v.maxSeats];
  }

  _place() {
    if (!this.geo || !this.view) return;
    this.seats.forEach((s, i) => {
      const g = this.slotOf(i);
      s.el.style.left = `${g.x}px`;
      s.el.style.top = `${g.y}px`;
      s.el.dataset.side = g.side;
      s.el.classList.toggle('top', g.top);
      s.bet.style.left = `${g.bx}px`;
      s.bet.style.top = `${g.by}px`;
    });
    const b = this.view.button;
    this.dealer.hidden = b == null;
    if (b != null) {
      const g = this.slotOf(b);
      this.dealer.style.left = `${g.dx}px`;
      this.dealer.style.top = `${g.dy}px`;
    }
  }

  // ---------------------------------------------------------------- rendering

  _ensureSeats(count) {
    if (this.seats.length === count) return;
    for (const s of this.seats) { s.el.remove(); s.bet.remove(); }
    this.seats = [];
    for (let i = 0; i < count; i++) {
      const s = {
        el: h('div', { class: 'tv-seat', onclick: (e) => this.onSeat(i, s.el, e) }),
        bet: h('div', { class: 'tv-bet num', hidden: true }),
        hole: h('div', { class: 'tv-hole' }),
        av: h('div', { class: 'tv-av avatar' }),
        name: h('div', { class: 'nm' }),
        stack: h('div', { class: 'stk num' }),
        tag: h('div', { class: 'tv-tag', hidden: true }),
        eq: h('div', { class: 'tv-eq num', hidden: true }),
        clock: h('div', { class: 'tv-clock num', hidden: true }),
        sig: {},
      };
      // Discreet mode: touching our own face-down cards lifts their corner.
      s.hole.addEventListener('pointerdown', (e) => { if (s.el.classList.contains('covered')) { e.preventDefault(); this._peek(i, true); } });
      for (const type of ['pointerup', 'pointercancel', 'pointerleave']) s.hole.addEventListener(type, () => this._peek(i, false));
      s.hole.addEventListener('click', (e) => { if (s.el.classList.contains('covered')) e.stopPropagation(); });
      s.hole.addEventListener('contextmenu', (e) => { if (s.el.classList.contains('covered')) e.preventDefault(); });
      s.plate = h('div', { class: 'tv-plate' }, s.name, s.stack);
      this.el.insertBefore(s.el, this.dealer);
      this.el.insertBefore(s.bet, this.dealer);
      this.seats.push(s);
    }
    this.layout();
  }

  setView(view, ev) {
    const prev = this.view;
    const reseated = !prev || prev.maxSeats !== view.maxSeats || prev.hero !== view.hero;
    this.view = view;
    this._ensureSeats(view.maxSeats);
    if (reseated) this.layout();
    const newHand = !prev || prev.handNo !== view.handNo;

    view.seats.forEach((p, i) => this._seat(this.seats[i], p, i, view, ev, newHand));
    this._board(view, newHand);
    this._pot(view, prev);
    const sidePots = view.pots && view.pots.length > 1 ? view.pots.length : 0;
    if (sidePots !== this.sidePots) { this.sidePots = sidePots; this.layout(); }
    this._place();
    this.timer = view.timer ? { seat: view.timer.seat, end: performance.now() + view.timer.remaining, total: view.timer.total } : null;
    if (ev) this._effects(ev, prev, view);
  }

  _seat(s, p, i, view, ev, newHand) {
    const el = s.el;
    if (!p) {
      const sig = `empty:${view.canSit}:${view.emptyLabel}`;
      if (s.sig.kind !== sig) {
        s.sig = { kind: sig };
        el.className = `tv-seat empty ${view.canSit ? 'can-sit' : ''}`;
        el.replaceChildren(h('div', { class: 'tv-open' }, view.canSit ? icon('plus') : null,
          h('span', null, view.canSit ? (view.emptyLabel || 'Sit') : 'Empty')));
      }
      s.bet.hidden = true;
      return;
    }
    if (s.sig.kind !== 'player') {
      s.sig = { kind: 'player' };
      el.replaceChildren(s.hole, s.av, s.plate, s.tag, s.eq, s.clock);
    }
    if (s.sig.name !== p.name || s.sig.bot !== p.bot) {
      s.sig.name = p.name; s.sig.bot = p.bot;
      s.av.style.setProperty('--hue', hue(p.name));
      s.av.replaceChildren(p.bot ? icon('bot') : p.name.slice(0, 1));
    }
    // In discreet mode our cards lie face down until everybody may see them, and so does what names them.
    const covered = !!(view.discreet && p.isMe && p.cards && !p.shown);
    if (!covered || newHand) this._peek(i, false, true);
    const peeking = covered && this.peek === i;
    s.covered = covered;
    s.hint = p.hint;
    s.plain = p.name;
    this._label(s, peeking);
    const acting = view.toAct === i;
    const winner = p.win > 0;
    el.className = ['tv-seat', p.isMe && 'me', p.inHand && p.folded && 'folded', acting && 'acting', winner && 'winner',
      (p.sittingOut || !p.inHand) && !p.isMe && 'idle', p.away && 'away', p.leaving && 'leaving', p.gone && 'gone', p.allIn && !p.folded && 'allin',
      p.cards && p.cards[0] !== '??' && !p.isMe && 'shown', covered && 'covered', peeking && 'peek'].filter(Boolean).join(' ');

    const stack = p.sittingOut && !p.inHand ? 'Sitting out' : p.stack === 0 && p.inHand && !winner ? 'All-in' : this.format(p.stack);
    if (s.sig.stack !== stack) { s.sig.stack = stack; s.stack.textContent = stack; }

    // hole cards
    const best = p.best || [];
    const dimLosers = view.over && view.highlight;
    const cardSig = p.cards ? p.cards.join('') + (p.folded ? 'f' : '') + (dimLosers ? `|${best.join('')}|${winner}` : '') + (covered ? '#' : '') : '';
    if (s.sig.cards !== cardSig || newHand) {
      const before = newHand ? '' : (s.sig.cards || '');
      s.sig.cards = cardSig;
      const anim = !p.cards ? '' : !before ? 'deal' : ((before.startsWith('??') && p.cards[0] !== '??') || (before.endsWith('#') && !covered)) ? 'flip' : '';
      const g = this.geo && this.slotOf(i);
      s.hole.replaceChildren(...(p.cards || []).map((c, k) => {
        const hl = dimLosers && winner && best.includes(c);
        // a face-down card of ours can bend; no dimming on it, a filter would flatten the bend
        const cardEl = covered ? bendCard(c, anim)
          : card(c, [anim, hl && 'hl', ((dimLosers && c !== '??' && !hl) || (p.folded && !p.isMe)) && 'dim'].filter(Boolean).join(' '));
        // a finished deal animation still holds the card's opacity, which keeps the bend flat
        if (covered && anim) cardEl.addEventListener('animationend', () => cardEl.classList.remove(anim), { once: true });
        cardEl.style.animationDelay = `${(anim === 'deal' ? 0.05 * (this._dealOrder(i, view)) : 0) + k * 0.07}s`;
        if (anim === 'deal' && g) {
          cardEl.style.setProperty('--fx', `${this.geo.cx - g.x}px`);
          cardEl.style.setProperty('--fy', `${this.geo.cy - g.y}px`);
        }
        return cardEl;
      }));
    }

    // last action / hand name tag
    let tag = '', tagCls = '';
    if (winner && p.handName) { tag = p.handName.split(',')[0]; tagCls = 'win'; }
    else if (p.handName && view.over) { tag = p.handName.split(',')[0]; tagCls = 'name'; }
    else if (p.inHand && p.last) { tag = TAGS[p.last] || p.last; tagCls = p.last; }
    if (s.sig.tag !== tag + tagCls) {
      s.sig.tag = tag + tagCls;
      s.tag.hidden = !tag;
      s.tag.textContent = tag;
      s.tag.className = `tv-tag ${tagCls}`;
    }
    const eq = p.equity != null && !view.over ? `${Math.round(p.equity * 100)}%` : '';
    if (s.sig.eq !== eq) { s.sig.eq = eq; s.eq.hidden = !eq; s.eq.textContent = eq; }

    const bet = p.bet > 0 ? this.format(p.bet) : '';
    if (s.sig.bet !== bet) {
      s.sig.bet = bet;
      s.bet.hidden = !bet;
      s.bet.replaceChildren(h('i', { class: 'chip-ico' }), bet);
      if (bet) { s.bet.classList.remove('pop'); void s.bet.offsetWidth; s.bet.classList.add('pop'); }
    }
  }

  _label(s, peeking) {
    const hint = s.hint && (!s.covered || peeking) ? s.hint.split(',')[0] : '';
    const label = hint || s.plain;
    if (s.sig.label === label) return;
    s.sig.label = label;
    s.name.textContent = label;
    s.name.classList.toggle('hint', !!hint);
  }

  // The corner stays up while the cards are touched and a moment longer, so that a short tap is enough
  // and the finger is out of the way.
  _peek(seat, on, now) {
    const s = this.seats[seat];
    if (on) {
      clearTimeout(this.peekTimer);
      this.peek = seat;
      s.el.classList.add('peek');
      this._label(s, true);
    } else if (this.peek === seat) {
      clearTimeout(this.peekTimer);
      const drop = () => { this.peek = null; s.el.classList.remove('peek'); this._label(s, false); };
      if (now) drop(); else this.peekTimer = setTimeout(drop, 1200);
    }
  }

  _dealOrder(seat, view) {
    const b = view.button == null ? 0 : view.button;
    return (seat - b - 1 + view.maxSeats) % view.maxSeats;
  }

  _board(view, newHand) {
    const cards = view.board || [];
    const same = !newHand && this.board.length <= cards.length && this.board.every((c, i) => c === cards[i]);
    const from = same ? this.board.length : 0;
    const hl = view.over && view.highlight ? new Set(view.highlight) : null;
    const hlSig = hl ? [...hl].join('') : '';
    if (same && from === cards.length && this.boardHl === hlSig && this.boardEl.children.length) return;
    this.boardHl = hlSig;
    const els = [];
    for (let i = 0; i < 5; i++) {
      if (i < cards.length) {
        const fresh = i >= from;
        const el = card(cards[i], [fresh && 'flip', hl && (hl.has(cards[i]) ? 'hl' : 'dim')].filter(Boolean).join(' '));
        if (fresh) el.style.animationDelay = `${(i - from) * 0.12}s`;
        els.push(el);
      } else els.push(card(null));
    }
    this.boardEl.replaceChildren(...els);
    if (cards.length > from && from >= 0 && !newHand) play('card');
    this.board = [...cards];
  }

  _pot(view, prev) {
    const total = view.total || 0;
    this.potEl.hidden = !total;
    if (total) {
      this.potEl.replaceChildren(h('span', null, view.over ? 'Pot' : 'Pot'), this.format(total));
      if (prev && prev.total < total) { this.potEl.classList.remove('bump'); void this.potEl.offsetWidth; this.potEl.classList.add('bump'); }
    }
    const pots = view.pots || [];
    this.sideEl.replaceChildren(...(pots.length > 1 ? pots.map((p, i) => h('span', null, h('i', { class: 'chip-ico' }), `${i ? `Side ${i}` : 'Main'} ${this.format(p.amount)}`)) : []));
    const msg = view.message || '';
    if (this.msgEl.textContent !== msg) this.msgEl.textContent = msg;
    this.msgEl.hidden = !msg;
  }

  // ---------------------------------------------------------------- effects

  _fly(x0, y0, x1, y1, delay = 0, count = 1) {
    for (let k = 0; k < count; k++) {
      const chip = h('i', { class: 'chip-ico tv-chipfly' });
      this.fx.append(chip);
      const jx = (Math.random() - 0.5) * 14, jy = (Math.random() - 0.5) * 14;
      chip.animate([
        { transform: `translate(${x0 + jx}px, ${y0 + jy}px) scale(1)`, opacity: 1 },
        { transform: `translate(${x1}px, ${y1}px) scale(.8)`, opacity: 1, offset: 0.9 },
        { transform: `translate(${x1}px, ${y1}px) scale(.5)`, opacity: 0 },
      ], { duration: 520, delay: delay + k * 45, easing: 'cubic-bezier(.4,0,.2,1)', fill: 'both' }).onfinish = () => chip.remove();
    }
  }

  _effects(ev, prev, view) {
    const g = this.geo;
    if (!g) return;
    if (ev.k === 'collect' && prev) {
      prev.seats.forEach((p, i) => {
        if (p && p.bet > 0) { const s = this.slotOf(i); this._fly(s.bx, s.by, g.potX, g.potY, 0, 3); }
      });
      play('chips');
    } else if (ev.k === 'win') {
      const seats = [...new Set((ev.wins || []).map((w) => w.seat))];
      seats.forEach((seat) => {
        const s = this.slotOf(seat);
        this._fly(g.potX, g.potY, s.x, s.y, 150, 7);
        const p = view.seats[seat];
        if (p && p.win) {
          const el = h('div', { class: 'tv-wonfx num' }, `+${this.format(p.win)}`);
          this.seats[seat].el.append(el);
          setTimeout(() => el.remove(), 2600);
        }
      });
      const mine = view.hero != null && seats.includes(view.hero) && view.seats[view.hero] && view.seats[view.hero].isMe;
      play(mine ? 'win' : 'chips');
    } else if (ev.k === 'action') {
      play(ev.act === 'fold' ? 'fold' : ev.act === 'check' ? 'check' : 'bet');
      const s = this.seats[ev.seat];
      if (s) { s.tag.classList.remove('pop'); void s.tag.offsetWidth; s.tag.classList.add('pop'); }
    } else if (ev.k === 'deal') play('deal');
    else if (ev.k === 'post') play('bet');
    else if (ev.k === 'reveal' || ev.k === 'showdown') play('card');
  }

  bubble(seat, text) {
    const s = this.seats[seat];
    if (!s || s.sig.kind !== 'player') return;
    const old = s.el.querySelector('.tv-bubble');
    if (old) old.remove();
    const el = h('div', { class: 'tv-bubble' }, text);
    s.el.append(el);
    setTimeout(() => el.remove(), 4200);
  }

  _tick() {
    this.raf = requestAnimationFrame(this._tick);
    const t = this.timer;
    if (this._timedSeat != null && (!t || t.seat !== this._timedSeat)) {
      const old = this.seats[this._timedSeat];
      if (old) { old.el.style.removeProperty('--p'); old.clock.hidden = true; }
      this._timedSeat = null;
    }
    if (!t || !this.seats[t.seat]) return;
    const left = Math.max(0, t.end - performance.now());
    const s = this.seats[t.seat];
    s.el.style.setProperty('--p', Math.min(1, left / t.total).toFixed(4));
    s.el.style.setProperty('--tc', left < 5000 ? 'var(--red)' : left < t.total / 2 ? 'var(--gold)' : 'var(--accent)');
    const secs = String(Math.ceil(left / 1000));
    if (s.clock.textContent !== secs) s.clock.textContent = secs;
    s.clock.hidden = false;
    this._timedSeat = t.seat;
  }
}
