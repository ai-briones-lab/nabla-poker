// Shared client state: the logged-in user and the local preferences.
import { api } from './api.js';

const listeners = new Set();
const DEFAULTS = { sound: true, fourColor: false, showBB: false, felt: 'field', leaderboardBots: false, discreet: false };

function loadSettings() {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem('op.settings') || '{}') };
  } catch {
    return { ...DEFAULTS };
  }
}

export const store = {
  user: null,
  info: {},
  settings: loadSettings(),

  subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
  emit() {
    for (const fn of [...listeners]) fn();
  },
  setUser(user) {
    this.user = user;
    this.emit();
  },
  setChips(n) {
    if (this.user && this.user.chips !== n) {
      this.user = { ...this.user, chips: n };
      this.emit();
    }
  },
  set(key, value) {
    this.settings[key] = value;
    try { localStorage.setItem('op.settings', JSON.stringify(this.settings)); } catch { /* private mode */ }
    applySettings();
    this.emit();
  },
  async refresh() {
    const data = await api.get('/api/me');
    this.info = data;
    this.setUser(data.user);
    return data.user;
  },
};

export function applySettings() {
  document.documentElement.classList.toggle('four-color', store.settings.fourColor);
  document.documentElement.dataset.felt = store.settings.felt;
}
