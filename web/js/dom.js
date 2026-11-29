// Tiny DOM helpers: no framework, no build step.

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'style' && typeof value === 'object') {
      for (const [k, v] of Object.entries(value)) k.startsWith('--') ? el.style.setProperty(k, v) : (el.style[k] = v);
    } else if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else if (key === 'html') el.innerHTML = value;
    else if (key in el && key !== 'list' && key !== 'form') el[key] = value;
    else el.setAttribute(key, value === true ? '' : value);
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

export function mount(el, ...children) {
  el.replaceChildren();
  return append(el, children);
}

const ICONS = {
  logo: '<path d="M3 5h18L12 21zM8.370 7.200h9.900L13.320 16z" fill="currentColor" fill-rule="evenodd" stroke="none"/>',
  home: '<path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/>',
  cards: '<rect x="3" y="6" width="11" height="15" rx="2"/><path d="m10 6 1-2.500a2 2 0 0 1 2.600-1.100l6 2.300a2 2 0 0 1 1.100 2.600L17.500 16"/>',
  chart: '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.600-7 8-7s8 3 8 7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  back: '<path d="m15 5-7 7 7 7"/>',
  chat: '<path d="M21 12a8 8 0 0 1-8 8H4l2-3.500A8 8 0 1 1 21 12z"/>',
  menu: '<circle cx="12" cy="5" r="1.300"/><circle cx="12" cy="12" r="1.300"/><circle cx="12" cy="19" r="1.300"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4"/><circle cx="12" cy="3" r="1"/><path d="M9 13v2M15 13v2"/>',
  sound: '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.500 8.500a5 5 0 0 1 0 7"/>',
  mute: '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="m17 9 5 6M22 9l-5 6"/>',
  logout: '<path d="M9 4H5v16h4"/><path d="M15 8l4 4-4 4"/><path d="M19 12H9"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9"/><path d="m16 7 3 3"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>',
  play: '<path d="M7 4v16l13-8z" fill="currentColor"/>',
  pause: '<path d="M7 4v16M17 4v16"/>',
  prev: '<path d="m14 6-7 6 7 6z" fill="currentColor"/><path d="M18 6v12"/>',
  next: '<path d="m10 6 7 6-7 6z" fill="currentColor"/><path d="M6 6v12"/>',
  first: '<path d="m19 6-9 6 9 6z" fill="currentColor"/><path d="M5 5v14"/>',
  last: '<path d="m5 6 9 6-9 6z" fill="currentColor"/><path d="M19 5v14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.500-3.500"/>',
  users: '<circle cx="9" cy="8" r="3.500"/><path d="M2 20c0-3.500 3-6 7-6s7 2.500 7 6"/><path d="M16 4.500a3.500 3.500 0 0 1 0 7"/><path d="M18 14c2.500.600 4 2.600 4 6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/>',
  trophy: '<path d="M8 4h8v6a4 4 0 0 1-8 0z"/><path d="M8 6H4c0 3 1.500 5 4 5M16 6h4c0 3-1.500 5-4 5"/><path d="M12 14v4M8 20h8"/>',
  eye: '<path d="M2 12s3.600-7 10-7 10 7 10 7-3.600 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  eyeoff: '<path d="M10.6 5.1A10.6 10.6 0 0 1 12 5c6.400 0 10 7 10 7a17.600 17.600 0 0 1-2.700 3.600M6.300 6.300C3.600 8.100 2 12 2 12s3.600 7 10 7a10.300 10.300 0 0 0 5.700-1.700"/><path d="M9.900 9.900a3 3 0 0 0 4.200 4.200M3 3l18 18"/>',
  gift: '<rect x="3" y="9" width="18" height="12" rx="2"/><path d="M12 9v12M3 13h18"/><path d="M12 9c-2-4-7-4-6-1 .500 1.500 3 1 6 1zM12 9c2-4 7-4 6-1-.500 1.500-3 1-6 1z"/>',
  send: '<path d="M4 12 20 4l-6 16-3-7z"/>',
  coins: '<ellipse cx="9" cy="7" rx="6" ry="3"/><path d="M3 7v5c0 1.700 2.700 3 6 3s6-1.300 6-3V7"/><path d="M9 15v2c0 1.700 2.700 3 6 3s6-1.300 6-3v-5c0-1.200-1.400-2.300-3.500-2.800"/>',
};

export function icon(name, cls = '') {
  const el = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  el.setAttribute('viewBox', '0 0 24 24');
  el.setAttribute('class', `icon ${cls}`);
  el.innerHTML = ICONS[name] || '';
  return el;
}

const nf = new Intl.NumberFormat('en-US');

export function chips(n) {
  return nf.format(Math.round(n));
}

// The play-money token is the nabla dollar, written with the differential operator.
export const NABLA = '\u2207';

export function money(n) {
  return NABLA + chips(n);
}

// Compact amounts for tight spots on the table: 12,500 -> ∇12.5K
export function compact(n) {
  const a = Math.abs(n);
  if (a >= 1e6) return NABLA + trim(n / 1e6) + 'M';
  if (a >= 1e4) return NABLA + trim(n / 1e3) + 'K';
  return NABLA + nf.format(n);
}

function trim(x) {
  return (Math.round(x * 100) / 100).toString();
}

export function bb(n, digits = 1) {
  const v = Math.round(n * 10 ** digits) / 10 ** digits;
  return `${v} BB`;
}

export function signed(n, digits = 1) {
  const v = Math.round(n * 10 ** digits) / 10 ** digits;
  return (v > 0 ? '+' : '') + nf.format(v);
}

export function hue(name) {
  let x = 7;
  for (const ch of String(name)) x = (x * 31 + ch.charCodeAt(0)) % 360;
  return x;
}

export function avatar(name, opts = {}) {
  return h('div', { class: `avatar ${opts.class || ''}`, style: { '--hue': hue(name) } },
    opts.bot ? icon('bot') : String(name).replace(/^Bot /, '').slice(0, 1));
}

export function timeAgo(dateStr) {
  const then = new Date(dateStr.replace(' ', 'T') + 'Z');
  const s = (Date.now() - then) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return then.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}
