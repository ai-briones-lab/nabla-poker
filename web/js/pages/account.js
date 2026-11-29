import { h, icon, mount, money, avatar } from '../dom.js';
import { api } from '../api.js';
import { store } from '../store.js';
import { modal, modalHead, toast, authDialog } from '../ui.js';
import { logout } from '../app.js';

const FELTS = [['field', '#1d8394'], ['emerald', '#23936c'], ['blue', '#2d76b8'], ['crimson', '#a8324a'], ['violet', '#6d4fc4'], ['graphite', '#4b5563']];

function settingsBody(onChange) {
  const box = h('div', { class: 'settings' });
  const draw = () => {
    const toggle = (key, label, hint) => h('label', { class: 'switch' },
      h('span', null, h('b', null, label), hint && h('div', { class: 'muted', style: { fontSize: '13px' } }, hint)),
      h('input', { type: 'checkbox', checked: store.settings[key], onchange: (e) => { store.set(key, e.target.checked); if (onChange) onChange(); } }));
    mount(box,
      toggle('sound', 'Sound effects'),
      toggle('fourColor', 'Four-colour deck', 'Blue diamonds and green clubs'),
      toggle('showBB', 'Show amounts in big blinds'),
      toggle('discreet', 'Discreet mode', 'Your cards stay face down; touch them to lift a corner'),
      h('div', { class: 'switch', style: { cursor: 'default' } }, h('b', null, 'Table felt'),
        h('div', { class: 'felt-picker' }, FELTS.map(([key, color]) => h('button', {
          type: 'button', class: store.settings.felt === key ? 'on' : '', style: { background: color }, 'aria-label': key,
          onclick: () => { store.set('felt', key); draw(); if (onChange) onChange(); },
        })))));
  };
  draw();
  return box;
}

export function settingsDialog(onChange) {
  modal((close) => [modalHead('Settings', null, close), h('div', { style: { marginTop: '10px' } }, settingsBody(onChange))]);
}

function passwordDialog() {
  modal((close) => {
    const error = h('div', { class: 'error' });
    const form = h('form', {
      onsubmit: async (e) => {
        e.preventDefault();
        const f = new FormData(form);
        try {
          await api.post('/api/password', { current: f.get('current'), new: f.get('new') });
          close();
          toast('Password changed', 'ok');
        } catch (err) { error.textContent = err.message; }
      },
    },
      h('label', { class: 'field' }, h('span', null, 'Current password'), h('input', { class: 'input', type: 'password', name: 'current', required: true, autocomplete: 'current-password' })),
      h('label', { class: 'field' }, h('span', null, 'New password'), h('input', { class: 'input', type: 'password', name: 'new', required: true, minLength: 6, autocomplete: 'new-password' })),
      error, h('button', { class: 'btn primary block' }, 'Change password'));
    return [modalHead('Change password', 'Other devices will be logged out.', close), form];
  });
}

export default function account(root) {
  const draw = () => {
    const user = store.user;
    if (!user) {
      return mount(root, h('div', { class: 'empty card-panel' }, h('h3', null, 'You are not logged in'), 'Log in to play, review your hands and track your statistics.',
        h('div', { style: { display: 'flex', gap: '10px', justifyContent: 'center' } },
          h('button', { class: 'btn primary', onclick: () => authDialog('login') }, 'Log in'),
          h('button', { class: 'btn', onclick: () => authDialog('register') }, 'Create account'))),
        h('div', { class: 'card-panel acc-card' }, h('h3', null, 'Settings'), settingsBody()));
    }
    mount(root,
      h('div', { class: 'acc-grid' },
        h('div', { class: 'card-panel acc-card acc-profile' },
          avatar(user.username, { class: 'big' }),
          h('div', null, h('h2', null, user.username), h('p', { class: 'muted' }, user.is_admin ? 'Administrator' : 'Player')),
          h('div', { class: 'acc-chips' },
            h('div', null, h('span', null, 'Bankroll'), h('b', { class: 'num' }, h('i', { class: 'chip-ico' }), money(user.chips))),
            h('div', null, h('span', null, 'On tables'), h('b', { class: 'num' }, money(user.on_tables)))),
          user.can_refill
            ? h('button', { class: 'btn gold block', onclick: async () => {
              try { const r = await api.post('/api/refill'); store.setUser(r.user); toast('Bankroll refilled!', 'ok'); } catch (err) { toast(err.message, 'error'); }
            } }, icon('gift'), 'Get free nabla dollars')
            : h('p', { class: 'muted', style: { fontSize: '13px' } }, `Run out of nabla dollars? A free refill unlocks when you drop below ${money(2000)}.`),
          h('div', { class: 'row2' },
            h('button', { class: 'btn', onclick: passwordDialog }, icon('key'), 'Password'),
            h('button', { class: 'btn danger', onclick: logout }, icon('logout'), 'Log out'))),
        h('div', { class: 'card-panel acc-card' }, h('h3', null, 'Settings'), settingsBody())));
  };
  draw();
  const off = store.subscribe(draw);
  store.refresh().catch(() => {});
  return off;
}
