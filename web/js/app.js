// Application shell and hash router.
import { h, icon, mount, money, avatar } from './dom.js';
import { store, applySettings } from './store.js';
import { api } from './api.js';
import { authDialog, menu, toast } from './ui.js';

const routes = [
  [/^\/?$/, () => import('./pages/lobby.js'), 'lobby'],
  [/^\/table\/(\d+)$/, () => import('./pages/table.js'), 'table'],
  [/^\/hands$/, () => import('./pages/hands.js'), 'hands'],
  [/^\/hands\/([\w-]+)\/(\d+)$/, () => import('./pages/replayer.js'), 'replayer'],
  [/^\/stats$/, () => import('./pages/stats.js'), 'stats'],
  [/^\/account$/, () => import('./pages/account.js'), 'account'],
];
const NAV = [
  ['#/', 'lobby', 'home', 'Lobby'],
  ['#/hands', 'hands', 'cards', 'Hands'],
  ['#/stats', 'stats', 'chart', 'Stats'],
];
const IMMERSIVE = new Set(['table', 'replayer']);

const app = document.getElementById('app');
let cleanup = null;
let current = null;
let token = 0;

export function navigate(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

function parse() {
  const [path, query] = (location.hash.slice(1) || '/').split('?');
  return { path, query: new URLSearchParams(query || '') };
}

function shell(name, content) {
  const user = store.user;
  const userArea = user
    ? [
      h('a', { class: 'bankroll num', href: '#/account', title: 'Your bankroll' }, h('span', { class: 'chip-ico' }), money(user.chips)),
      h('button', { class: 'user-btn', 'aria-label': 'Account', onclick: (e) => userMenu(e.currentTarget) }, avatar(user.username)),
    ]
    : [
      h('button', { class: 'btn ghost sm', onclick: () => authDialog('login') }, 'Log in'),
      store.info.open_registration !== false && h('button', { class: 'btn primary sm', onclick: () => authDialog('register') }, 'Sign up'),
    ];
  const link = ([href, key, ico, label]) => h('a', { href, class: name === key ? 'active' : '' }, icon(ico), label);
  return [
    h('div', { class: 'backdrop' }),
    h('header', { class: 'topbar' },
      h('a', { class: 'brand', href: '#/' }, h('span', { class: 'brand-mark' }, icon('logo')), h('span', null, h('i', null, 'Nabla'), ' Poker')),
      h('nav', { class: 'nav' }, NAV.map(link)),
      userArea),
    content,
    h('nav', { class: 'tabbar' }, [...NAV, ['#/account', 'account', 'user', user ? 'Account' : 'Log in']].map(link)),
  ];
}

function userMenu(anchor) {
  menu(anchor, [
    { head: `Signed in as ${store.user.username}` },
    { label: 'Account & settings', icon: 'gear', onClick: () => navigate('#/account') },
    { label: 'My hands', icon: 'cards', onClick: () => navigate('#/hands') },
    'sep',
    { label: 'Log out', icon: 'logout', onClick: logout },
  ]);
}

export async function logout() {
  await api.post('/api/logout');
  store.setUser(null);
  toast('Logged out');
  navigate('#/');
}

async function render() {
  const { path, query } = parse();
  const mine = ++token;
  for (const [pattern, load, name] of routes) {
    const match = path.match(pattern);
    if (!match) continue;
    const page = await load();
    if (mine !== token) return;
    if (cleanup) cleanup();
    cleanup = null;
    current = name;
    document.body.classList.toggle('immersive', IMMERSIVE.has(name));
    const root = h('main', { class: `page page-${name}` });
    if (IMMERSIVE.has(name)) mount(app, root);
    else mount(app, shell(name, root));
    scrollTo(0, 0);
    cleanup = page.default(root, { params: match.slice(1), query }) || null;
    return;
  }
  navigate('#/');
}

// Keep the header (bankroll, login state) fresh without re-mounting the page.
store.subscribe(() => {
  if (!current || IMMERSIVE.has(current)) return;
  const main = app.querySelector('main.page');
  if (main) mount(app, shell(current, main));
});

applySettings();
addEventListener('hashchange', render);
store.refresh().catch(() => {}).finally(render);
