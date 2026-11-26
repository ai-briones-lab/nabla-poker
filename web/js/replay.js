// Turns an Open Hand History document into a list of table views, one per step.
import { money } from './dom.js';

const ACTS = { Fold: 'fold', Check: 'check', Call: 'call', Bet: 'bet', Raise: 'raise' };
const num = (x) => Number(x) || 0;

export function buildFrames(doc, { revealAll = false } = {}) {
  const ohh = doc.ohh;
  const names = doc.showdown || {};
  const maxSeats = Math.max(ohh.table_size || 0, ...ohh.players.map((p) => p.seat));
  const byId = new Map(ohh.players.map((p) => [p.id, p]));
  const heroP = byId.get(ohh.hero_player_id);
  const seats = Array(maxSeats).fill(null);
  for (const p of ohh.players) {
    seats[p.seat - 1] = { id: p.id, name: p.name, stack: num(p.starting_stack), bet: 0, cards: null, folded: false, allIn: false,
      inHand: true, last: null, win: 0, isMe: heroP ? p.id === heroP.id : false, bot: /^Bot /.test(p.name) };
  }
  const state = { board: [], total: 0, toAct: null };
  const frames = [];
  const idx = (id) => byId.get(id).seat - 1;
  const snap = (caption, ev, extra = {}) => frames.push({
    maxSeats, hero: heroP ? heroP.seat - 1 : ohh.players[0].seat - 1, handNo: 1, button: ohh.dealer_seat - 1,
    seats: seats.map((p) => p && { ...p }), board: [...state.board], total: state.total, pots: [], toAct: null, timer: null,
    over: false, highlight: null, canSit: false, message: '', caption, ev, street: extra.street, ...extra,
  });

  let street = null;
  let started = false;
  for (const round of ohh.rounds) {
    if (round.street !== street && round.street !== 'Preflop') {
      street = round.street;
      for (const p of seats) if (p) { p.bet = 0; if (p.last !== 'fold' && p.last !== 'allin') p.last = null; }
      if (round.cards && round.cards.length) {
        state.board.push(...round.cards);
        snap(`${street}`, { k: 'street' }, { street });
      }
    } else street = round.street;

    for (const a of round.actions) {
      const p = seats[idx(a.player_id)];
      const amount = num(a.amount);
      const kind = a.action;
      if (kind === 'Dealt Cards') {
        p.cards = a.cards && a.cards.length ? a.cards : ['??', '??'];
        if (!revealAll && !p.isMe && a.cards) p.hidden = a.cards, p.cards = ['??', '??'];
        continue;
      }
      if (kind === 'Post SB' || kind === 'Post BB' || kind === 'Post Ante' || kind === 'Post Dead' || kind === 'Post Extra Blind' || kind === 'Straddle') {
        p.bet += amount; p.stack -= amount; state.total += amount;
        p.last = kind === 'Post SB' ? 'sb' : kind === 'Post BB' ? 'bb' : null;
        continue;
      }
      if (!started) {
        started = true;
        for (const q of seats) if (q && !q.cards) q.cards = ['??', '??'];
        snap('Cards are dealt', { k: 'deal' }, { street: 'Preflop' });
      }
      if (kind === 'Shows Cards') {
        p.cards = a.cards || p.hidden || p.cards;
        const n = names[p.id];
        if (n) p.handName = n.name;
        snap(`${p.name} shows${n ? ` ${n.name}` : ''}`, { k: 'showdown' }, { street });
      } else if (kind === 'Mucks Cards') {
        p.cards = null; p.folded = true;
        snap(`${p.name} mucks`, null, { street });
      } else if (ACTS[kind]) {
        const act = ACTS[kind];
        p.bet += amount; p.stack -= amount; state.total += amount;
        if (act === 'fold') { p.folded = true; p.cards = p.isMe || revealAll ? p.cards : null; }
        p.allIn = !!a.is_allin || (amount > 0 && p.stack <= 0);
        p.last = p.allIn ? 'allin' : act;
        const text = act === 'fold' ? 'folds' : act === 'check' ? 'checks' : act === 'call' ? `calls ${money(amount)}` : act === 'bet' ? `bets ${money(amount)}` : `raises to ${money(p.bet)}`;
        snap(`${p.name} ${text}${p.allIn ? ' (all-in)' : ''}`, { k: 'action', seat: idx(a.player_id), act }, { street });
      }
    }
  }
  if (!started) {
    for (const q of seats) if (q && !q.cards) q.cards = ['??', '??'];
    snap('Cards are dealt', { k: 'deal' }, { street: 'Preflop' });
  }

  // result
  const wins = [];
  const highlight = [];
  for (const p of seats) if (p) { p.bet = 0; if (p.last !== 'fold') p.last = null; }
  for (const pot of ohh.pots || []) {
    for (const w of pot.player_wins || []) {
      const p = seats[idx(w.player_id)];
      p.win += num(w.win_amount);
      wins.push({ seat: idx(w.player_id), amount: num(w.win_amount) });
    }
  }
  for (const src of ohh.players) {
    const p = seats[src.seat - 1];
    if (src.final_stack != null) p.stack = num(src.final_stack);
    const n = names[p.id];
    if (n && p.cards && p.cards[0] !== '??') { p.handName = n.name; if (p.win && n.best) { p.best = n.best; highlight.push(...n.best); } }
  }
  const winners = seats.filter((p) => p && p.win > 0);
  snap(winners.map((p) => `${p.name} wins ${money(p.win)}`).join(' · ') || 'Hand over', { k: 'win', wins },
    { over: true, highlight: highlight.length ? highlight : null, street: 'Result' });
  return frames;
}
