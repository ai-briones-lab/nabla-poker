// HTTP and websocket access to the server.

async function request(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    credentials: 'same-origin',
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const err = new Error((data && data.error) || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

export const api = {
  get: (url) => request('GET', url),
  post: (url, body) => request('POST', url, body || {}),
  del: (url) => request('DELETE', url),
};

// A websocket that reconnects with backoff and keeps the connection alive through proxies.
export class Socket {
  constructor(path, { onMessage, onStatus }) {
    this.path = path;
    this.onMessage = onMessage;
    this.onStatus = onStatus || (() => {});
    this.closed = false;
    this.retry = 0;
    this.open();
    this._visible = () => {
      if (document.visibilityState === 'visible' && (!this.ws || this.ws.readyState > 1)) this.open();
    };
    document.addEventListener('visibilitychange', this._visible);
  }

  open() {
    if (this.closed) return;
    clearTimeout(this.timer);
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = this.ws = new WebSocket(`${proto}://${location.host}${this.path}`);
    ws.onopen = () => {
      this.retry = 0;
      this.onStatus(true);
      clearInterval(this.pinger);
      this.pinger = setInterval(() => this.send({ a: 'ping' }), 25000);
    };
    ws.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.t !== 'pong') this.onMessage(msg);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      clearInterval(this.pinger);
      if (this.closed) return;
      this.onStatus(false);
      this.timer = setTimeout(() => this.open(), Math.min(8000, 400 * 2 ** this.retry++));
    };
  }

  send(obj) {
    if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(obj));
  }

  close() {
    this.closed = true;
    clearTimeout(this.timer);
    clearInterval(this.pinger);
    document.removeEventListener('visibilitychange', this._visible);
    if (this.ws) this.ws.close();
  }
}
