// The poker table renderer, shared by the live tables and the hand replayer.
//
// It draws a "view": a plain description of the table from one player's point of view.
// Positions are computed in JS (seats spread evenly along the rail for any seat count and
// any aspect ratio) and every size derives from one CSS unit (--u), so the same code
// serves a phone in portrait and a wide desktop screen.
import { h, icon, compact, hue } from './dom.js';
import { card } from './cards.js';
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

export class TableView {
  constructor(root, { onSeat, format } = {}) {
    this.onSeat = onSeat || (() => {});
    this.format = format || compact;
    this.view = null;
    this.seats = [];
    this.board = [];
    this.geo = null;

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
    // On a narrow table the board is as wide as the felt, so slide it to the height where it is
    // furthest from the players sitting on the long sides.
    let boardY = -1.8 * u;
    if (portrait) {
      const sides = seatsXY.filter(([sx]) => Math.abs(sx) > fw * 0.3).map(([, sy]) => sy);
      let best = -1;
      for (let y = -11; y <= 6; y += 0.5) {
        const gap = Math.min(99, ...sides.map((sy) => Math.abs(sy - y * u) / u)) - Math.abs(y + 2) * 0.15;
        if (gap > best) { best = gap; boardY = y * u; }
      }
    }
    const slots = ts.map((t, k) => {
      const [sx, sy] = seatsXY[k];
      let [bx, by] = superellipse(t, rx - inset, ry - inset * (portrait ? 1.25 : 0.92), n);
      if (k === 0) by -= (portrait ? 6.6 : 4.2) * u;   // clear the hero's cards
      if (portrait && Math.abs(by - boardY) < boardH / 2 + 2.6 * u && Math.abs(bx) > fw * 0.2) {
        by = boardY + Math.sign(by - boardY || 1) * (boardH / 2 + 2.6 * u);
      }
      // dealer button: beside the name plate, on the side facing the middle of the table
      const inward = sx > 1 ? -1 : 1;
      const dx = k === 0 ? -(portrait ? 12.8 : 12.2) * u : inward * 8.5 * u;
      const dy = k === 0 ? 0.5 * u : 3.7 * u;
      return { x: cx + sx, y: cy + sy, bx: cx + bx, by: cy + by, dx: cx + sx + dx, dy: cy + sy + dy, side: sx < -1 ? 'l' : sx > 1 ? 'r' : 'c', top: sy < 0 };
    });
    this.geo = { cx, cy, u, portrait, slots, potX: cx, potY: cy + boardY - boardH / 2 - 3.2 * u };
    Object.assign(this.center.style, { left: `${cx}px`, top: `${cy + boardY}px` });
    this._place();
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
        const cardEl = card(c, [anim, hl && 'hl', ((dimLosers && c !== '??' && !hl) || (p.folded && !p.isMe)) && 'dim'].filter(Boolean).join(' '));
        cardEl.style.animationDelay = `${(anim === 'deal' ? 0.05 * (this._dealOrder(i, view)) : 0) + k * 0.07}s`;
        if (anim === 'deal' && g) {
          cardEl.style.setProperty('--fx', `${this.geo.cx - g.x}px`);
          cardEl.style.setProperty('--fy', `${this.geo.cy - g.y}px`);
        }
        if (covered) {
          // Face down: the back, and the near end of the card, which bends up to show the index.
          const flap = h('i', { class: 'flap' }, cardEl.querySelector('.rk'), cardEl.querySelector('.st'));
          cardEl.classList.add('facedown');
          cardEl.replaceChildren(h('i', { class: 'cover' }), h('i', { class: 'lift' }, flap));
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
