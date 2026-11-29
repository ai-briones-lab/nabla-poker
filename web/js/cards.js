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

// A face-down card that can bend: a chain of thin strips and a flat end, each hinged on the one before, with the back on top
// and the face underneath. Turning the first strips (CSS, `.pb-strip.curl`) rolls the near left corner back over the card and
// shows the index, the way a player looks at cards on a table. Lengths are in card widths.
const BEND = { phi: 24, flap: 0.86, strips: 18, curved: 6, total: 168 };

export function bendCard(code, cls = '') {
  const face = card(code);
  const el = h('div', { class: `pcard facedown ${code[1]} ${cls}` });
  const cw = (k) => `calc(var(--cw) * ${k.toFixed(4)})`;
  const rad = BEND.phi * Math.PI / 180;
  const L = 3.3;                                                        // side of the square frame the strips live in
  const low = L / 2 + 0.5 * Math.sin(rad) + 0.7 * Math.cos(rad);        // lowest point of the card in that frame
  const fold = low - BEND.flap, step = BEND.flap / BEND.strips;
  const width = Math.cos(rad) + 1.4 * Math.sin(rad) + 0.1, sx = (L - width) / 2;
  const bender = h('div', { class: 'pb-frame', style: { left: cw((1 - L) / 2), top: cw((1.4 - L) / 2), width: cw(L), height: cw(L), transform: `rotate(${BEND.phi}deg)` } });
  let parent = bender, y0 = 0, turned = 0;
  for (let j = -1; j <= BEND.curved; j++) {
    const rigid = j < 0, pad = rigid ? 0 : 0.6;
    const height = rigid ? fold : j < BEND.curved ? step : step * (BEND.strips - BEND.curved);   // the end beyond the curve is one flat piece                         // strips overlap a little so that no seam shows
    const side = (name) => {
      const picture = name === 'pb-back' ? h('i', { class: 'cover' })
        : h('i', { class: 'pface' }, h('span', { class: 'pb-idx' }, face.querySelector('.rk').cloneNode(true), face.querySelector('.st').cloneNode(true)));
      Object.assign(picture.style, { left: cw((L - 1) / 2), top: cw((L - 1.4) / 2), width: cw(1), height: cw(1.4) });
      const pos = h('i', { class: 'pb-pos', style: { left: cw(-sx), top: `calc(${cw(-y0)} + ${pad}px)`, width: cw(L), height: cw(L), transform: `rotate(${-BEND.phi}deg)` } }, picture);
      return h('i', { class: name, style: { top: `${-pad}px`, bottom: `${-pad}px` } }, name === 'pb-back' ? pos : h('i', { class: 'pb-flip' }, pos));
    };
    const curl = !rigid && j < BEND.curved;
    if (curl) turned += BEND.total / BEND.curved;
    const seg = h('i', { class: `pb-strip ${curl ? 'curl' : ''}`, style: { top: rigid ? '0' : j === 0 ? cw(fold) : cw(step), left: rigid ? cw(sx) : '0', width: cw(width), height: cw(height) } },
      side('pb-back'), rigid ? null : side('pb-face'));
    if (!rigid) {
      // the lit side darkens as it turns away, the face is in shadow near the bend
      seg.style.setProperty('--bb', (1 - 0.45 * Math.sin(Math.min(turned, 90) * Math.PI / 180)).toFixed(3));
      seg.style.setProperty('--fb', (0.72 + 0.28 * Math.min(1, j / BEND.curved)).toFixed(3));
    }
    parent.append(seg);
    parent = seg;
    y0 += height;
  }
  el.style.setProperty('--turn', `${(BEND.total / BEND.curved).toFixed(2)}deg`);
  el.append(bender);
  return el;
}

export function miniCards(codes) {
  const list = typeof codes === 'string' ? codes.split(' ').filter(Boolean) : (codes || []);
  return h('span', { class: 'mini-cards' }, list.map((c) => card(c)));
}
