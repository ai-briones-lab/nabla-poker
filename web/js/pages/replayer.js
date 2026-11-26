import { h, icon, mount, compact, money } from '../dom.js';
import { api } from '../api.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { TableView } from '../tableview.js';
import { buildFrames } from '../replay.js';
import { navigate } from '../app.js';

export default function replayer(root, { params }) {
  const [ds, id] = params;
  let frames = [];
  let at = 0;
  let timer = null;
  let doc = null;
  let revealAll = ds !== 'live';
  let bbSize = 1;

  const title = h('div', { class: 't-title' }, h('b', null, 'Replayer'), h('span', null, 'Loading…'));
  const stage = h('div', { style: { flex: '1', minHeight: '0', display: 'flex' } });
  const caption = h('div', { class: 'rp-caption' });
  const scrub = h('input', { type: 'range', min: 0, max: 0, value: 0, 'aria-label': 'Step', oninput: () => { stop(); go(+scrub.value, false); } });
  const playBtn = h('button', { class: 'btn primary icon-only', onclick: () => (timer ? stop() : start()), 'aria-label': 'Play' }, icon('play'));
  const revealBtn = h('button', { class: 'btn sm', onclick: () => { revealAll = !revealAll; rebuild(); } });
  const ctl = (name, fn, label) => h('button', { class: 'btn icon-only', onclick: () => { stop(); fn(); }, 'aria-label': label }, icon(name));
  const bar = h('div', { class: 'actionbar rp-bar' },
    caption,
    h('div', { class: 'rp-scrub' }, scrub),
    h('div', { class: 'rp-controls' },
      ctl('first', () => go(0, false), 'First'), ctl('prev', () => go(at - 1, false), 'Previous'), playBtn,
      ctl('next', () => go(at + 1, true), 'Next'), ctl('last', () => go(frames.length - 1, false), 'Last')));

  mount(root,
    h('header', { class: 't-top' },
      h('a', { class: 'btn sm icon-only', href: '#/hands', 'aria-label': 'Back' }, icon('back')), title, revealBtn,
      h('button', { class: 'btn sm icon-only', title: 'Download hand (OHH)', onclick: download, 'aria-label': 'Download' }, icon('cards'))),
    h('div', { class: 't-body' }, h('div', { class: 't-main' }, stage, bar)));

  const fmt = (n) => (store.settings.showBB ? `${Math.round((n / bbSize) * 10) / 10} BB` : compact(n));
  const tv = new TableView(stage, { format: fmt });
  tv.el.style.flex = '1';

  function go(i, animate) {
    if (!frames.length) return;
    at = Math.max(0, Math.min(frames.length - 1, i));
    const f = frames[at];
    tv.setView(f, animate ? f.ev : null);
    scrub.value = at;
    scrub.style.setProperty('--fill', `${frames.length > 1 ? (at / (frames.length - 1)) * 100 : 100}%`);
    mount(caption, h('span', { class: 'pill' }, f.street || ''), h('b', null, f.caption), h('span', { class: 'muted num' }, `${at + 1} / ${frames.length}`));
    if (at === frames.length - 1) stop();
  }
  function start() {
    if (at >= frames.length - 1) go(0, false);
    mount(playBtn, icon('pause'));
    timer = setInterval(() => go(at + 1, true), 1100);
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    mount(playBtn, icon('play'));
  }
  function rebuild() {
    frames = buildFrames(doc, { revealAll });
    scrub.max = frames.length - 1;
    revealBtn.textContent = revealAll ? 'Hide cards' : 'Reveal cards';
    go(Math.min(at, frames.length - 1), false);
  }
  function download() {
    if (!doc) return;
    const blob = new Blob([JSON.stringify({ ohh: doc.ohh }, null, 1)], { type: 'application/json' });
    const a = h('a', { href: URL.createObjectURL(blob), download: `hand-${doc.ohh.game_number}.ohh.json` });
    a.click();
    URL.revokeObjectURL(a.href);
  }
  function onKey(e) {
    if (e.key === 'ArrowRight') { stop(); go(at + 1, true); }
    else if (e.key === 'ArrowLeft') { stop(); go(at - 1, false); }
    else if (e.key === ' ') { e.preventDefault(); timer ? stop() : start(); }
  }
  document.addEventListener('keydown', onKey);

  api.get(`/api/hands/${ds}/${id}`).then((res) => {
    doc = res;
    const o = res.ohh;
    bbSize = Number(o.big_blind_amount) || 1;
    const hasHidden = o.rounds.some((r) => r.actions.some((a) => a.action === 'Dealt Cards' && a.cards && a.player_id !== o.hero_player_id));
    revealBtn.hidden = !hasHidden;
    mount(title, h('b', null, o.table_name), h('span', { class: 'num' }, `Hand ${o.game_number} · ${money(Number(o.small_blind_amount))}/${money(bbSize)} · ${new Date(o.start_date_utc).toLocaleString()}`));
    rebuild();
  }).catch((err) => { toast(err.message, 'error'); navigate('#/hands'); });

  return () => { stop(); tv.destroy(); document.removeEventListener('keydown', onKey); };
}
