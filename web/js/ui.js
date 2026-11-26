// Toasts, modals, menus and the login dialog.
import { h, icon, mount } from './dom.js';
import { api } from './api.js';
import { store } from './store.js';

const overlays = () => document.getElementById('overlays');

export function toast(text, kind = '') {
  const el = h('div', { class: `toast ${kind}` }, text);
  document.getElementById('toasts').append(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 260); }, kind === 'error' ? 3600 : 2400);
}

export function modal(build, { wide = false, onClose } = {}) {
  const close = () => {
    document.removeEventListener('keydown', onKey);
    scrim.remove();
    if (onClose) onClose();
  };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  const box = h('div', { class: `modal ${wide ? 'wide' : ''}`, role: 'dialog', 'aria-modal': 'true' });
  const scrim = h('div', { class: 'scrim', onpointerdown: (e) => { if (e.target === scrim) close(); } }, box);
  mount(box, build(close));
  document.addEventListener('keydown', onKey);
  overlays().append(scrim);
  const focus = box.querySelector('[autofocus], input, select, button.primary');
  if (focus && matchMedia('(pointer: fine)').matches) focus.focus();
  return close;
}

export function modalHead(title, sub, close) {
  return h('div', { class: 'modal-head' },
    h('div', null, h('h2', null, title), sub && h('p', { class: 'sub' }, sub)),
    h('button', { class: 'btn ghost sm icon-only', onclick: close, 'aria-label': 'Close' }, icon('close')));
}

export function confirmDialog(title, text, okLabel = 'Confirm', danger = false) {
  return new Promise((resolve) => {
    let done = false;
    modal((close) => [
      modalHead(title, text, close),
      h('div', { class: 'actions', style: { marginTop: '22px' } },
        h('button', { class: 'btn ghost', onclick: close }, 'Cancel'),
        h('button', { class: `btn ${danger ? 'danger' : 'primary'}`, onclick: () => { done = true; close(); } }, okLabel)),
    ], { onClose: () => resolve(done) });
  });
}

// items: [{label, icon, onClick, danger}] | 'sep' | {head}
export function menu(anchor, items) {
  const el = h('div', { class: 'menu' });
  const close = () => {
    el.remove();
    document.removeEventListener('pointerdown', outside, true);
  };
  const outside = (e) => { if (!el.contains(e.target)) close(); };
  for (const item of items) {
    if (!item) continue;
    if (item === 'sep') el.append(h('div', { class: 'sep' }));
    else if (item.head) el.append(h('div', { class: 'head' }, item.head));
    else {
      el.append(h('button', { class: item.danger ? 'danger' : '', onclick: () => { close(); item.onClick(); } },
        item.icon && icon(item.icon), item.label));
    }
  }
  overlays().append(el);
  const r = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : anchor;
  const w = el.offsetWidth, hgt = el.offsetHeight;
  let left = Math.min(Math.max(8, r.right - w), innerWidth - w - 8);
  if (r.width < 4) left = Math.min(Math.max(8, r.left - w / 2), innerWidth - w - 8);
  let top = r.bottom + 8;
  if (top + hgt > innerHeight - 8) top = Math.max(8, r.top - hgt - 8);
  el.style.left = `${left}px`;
  el.style.top = `${top}px`;
  setTimeout(() => document.addEventListener('pointerdown', outside, true));
  return close;
}

export function authDialog(mode = 'login', onDone) {
  modal((close) => {
    const error = h('div', { class: 'error' });
    const submit = h('button', { class: 'btn primary lg block', type: 'submit' });
    const title = h('h2');
    const sub = h('p', { class: 'sub' });
    const toggle = h('button', { type: 'button', class: 'btn ghost block' });
    const emailField = h('label', { class: 'field' }, h('span', null, 'Email (optional)'),
      h('input', { class: 'input', name: 'email', type: 'email', autocomplete: 'email', placeholder: 'For account recovery' }));
    const form = h('form', {
      onsubmit: async (e) => {
        e.preventDefault();
        error.textContent = '';
        submit.disabled = true;
        const data = Object.fromEntries(new FormData(form));
        try {
          const res = await api.post(mode === 'login' ? '/api/login' : '/api/register', data);
          store.setUser(res.user);
          close();
          toast(mode === 'login' ? `Welcome back, ${res.user.username}` : `Welcome, ${res.user.username}! Here are ${res.user.chips.toLocaleString('en-US')} nabla dollars.`, 'ok');
          if (onDone) onDone(res.user);
        } catch (err) {
          error.textContent = err.message;
          submit.disabled = false;
        }
      },
    },
      h('label', { class: 'field' }, h('span', null, 'Username'),
        h('input', { class: 'input', name: 'username', required: true, autocomplete: 'username', autocapitalize: 'none',
          spellcheck: false, maxLength: 16, autofocus: true })),
      h('label', { class: 'field' }, h('span', null, 'Password'),
        h('input', { class: 'input', name: 'password', type: 'password', required: true, minLength: 6 })),
      emailField, error, submit, toggle);
    const render = () => {
      const login = mode === 'login';
      title.textContent = login ? 'Welcome back' : 'Create your account';
      sub.textContent = login ? 'Log in to take a seat.' : 'Free play-money poker. No rake, no ads.';
      submit.textContent = login ? 'Log in' : 'Create account';
      toggle.textContent = login ? 'New here? Create an account' : 'Already registered? Log in';
      emailField.hidden = login;
      form.password.autocomplete = login ? 'current-password' : 'new-password';
      toggle.hidden = !login && false || (login && store.info.open_registration === false);
    };
    toggle.onclick = () => { mode = mode === 'login' ? 'register' : 'login'; error.textContent = ''; render(); };
    render();
    return [h('div', { class: 'modal-head' }, h('div', null, title, sub),
      h('button', { class: 'btn ghost sm icon-only', onclick: close, 'aria-label': 'Close' }, icon('close'))), form];
  });
}

// Runs `fn` right away when logged in, otherwise after a successful login.
export function requireLogin(fn) {
  if (store.user) fn(store.user);
  else authDialog('login', fn);
}
