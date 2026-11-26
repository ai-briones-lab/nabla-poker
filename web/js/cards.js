import { h } from './dom.js';

const NS = 'http://www.w3.org/2000/svg';

function suit(code, cls) {
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', cls);
  svg.setAttribute('viewBox', '0 0 24 24');
  const use = document.createElementNS(NS, 'use');
  use.setAttribute('href', `#suit-${code}`);
  svg.append(use);
  return svg;
}

// code: 'As', 'Td', '??' (face down) or null (empty slot)
export function card(code, cls = '') {
  if (!code) return h('div', { class: `pcard slot ${cls}` });
  if (code === '??' || code === 'back') return h('div', { class: `pcard back ${cls}` });
  const rank = code[0] === 'T' ? '10' : code[0];
  const s = code[1];
  const el = h('div', { class: `pcard ${s} ${cls}` }, h('span', { class: 'rk' }, rank), suit(s, 'st'), suit(s, 'bg'));
  el.dataset.card = code;
  return el;
}

export function miniCards(codes) {
  const list = typeof codes === 'string' ? codes.split(' ').filter(Boolean) : (codes || []);
  return h('span', { class: 'mini-cards' }, list.map((c) => card(c)));
}
