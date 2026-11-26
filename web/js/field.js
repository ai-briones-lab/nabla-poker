// The hero's flow field: particles tracing the streamlines of v = (∂ψ/∂y, −∂ψ/∂x).
// A velocity built from a stream function ψ has no divergence, so the particles never bunch up.

const STOPS = [[123, 125, 255], [77, 214, 255], [93, 242, 193], [243, 232, 107]];
const SHADES = 14;
const PALETTE = Array.from({ length: SHADES }, (_, i) => {
  const t = (i / (SHADES - 1)) * (STOPS.length - 1);
  const a = STOPS[Math.floor(t)], b = STOPS[Math.min(STOPS.length - 1, Math.floor(t) + 1)], f = t % 1;
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(',')})`;
});
const SCALE = 1 / 240;   // spatial frequency of the eddies, per pixel
const SPEED = 190;
const CORE = 70;         // radius of the vortex under the pointer

export function flowField(canvas) {
  const ctx = canvas.getContext('2d');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const pointer = { x: 0, y: 0, strength: 0, target: 0 };
  let w = 0, h = 0, time = Math.random() * 100, parts = [], frame = 0, onScreen = true;

  const psi = (x, y) => {
    const dx = x - pointer.x, dy = y - pointer.y;
    return Math.sin(x * SCALE + time * 0.13) * Math.cos(y * SCALE * 1.3 - time * 0.1)
      + 0.6 * Math.sin((x + y) * SCALE * 0.7 + time * 0.06)
      + 0.5 * Math.cos((x * 0.6 - y) * SCALE * 1.7 - time * 0.08)
      + pointer.strength * 0.5 * Math.log(dx * dx + dy * dy + CORE * CORE);
  };

  const spawn = (p = {}) => {
    p.x = Math.random() * w; p.y = Math.random() * h; p.life = 80 + Math.random() * 260;
    return p;
  };

  function resize() {
    const box = canvas.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio || 1, 2);
    if (!box.width || (box.width === w && box.height === h)) return;
    w = box.width; h = box.height;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineWidth = 1.3; ctx.lineCap = 'round';
    parts = Array.from({ length: Math.round(Math.min(1300, (w * h) / 950)) }, () => spawn());
    if (still) for (let i = 0; i < 160; i++) step(0.03);
  }

  function step(fade) {
    time += 0.016;
    pointer.strength += (pointer.target - pointer.strength) * 0.06;
    ctx.globalCompositeOperation = 'destination-out';
    ctx.fillStyle = `rgba(0,0,0,${fade})`;
    ctx.fillRect(0, 0, w, h);
    ctx.globalCompositeOperation = 'lighter';
    const paths = PALETTE.map(() => new Path2D());
    for (const p of parts) {
      const vx = (psi(p.x, p.y + 1) - psi(p.x, p.y - 1)) * 0.5 * SPEED;
      const vy = -(psi(p.x + 1, p.y) - psi(p.x - 1, p.y)) * 0.5 * SPEED;
      const x = p.x + vx, y = p.y + vy;
      const shade = paths[Math.min(SHADES - 1, Math.floor(Math.hypot(vx, vy) * 4.2))];
      shade.moveTo(p.x, p.y); shade.lineTo(x, y);
      p.x = x; p.y = y;
      if (--p.life < 0 || x < -20 || y < -20 || x > w + 20 || y > h + 20) spawn(p);
    }
    ctx.globalAlpha = 0.62;
    paths.forEach((path, i) => { ctx.strokeStyle = PALETTE[i]; ctx.stroke(path); });
    ctx.globalAlpha = 1;
  }

  function loop() {
    frame = 0;
    if (!onScreen || document.hidden || still) return;
    step(0.055);
    frame = requestAnimationFrame(loop);
  }
  const wake = () => { if (!frame) loop(); };

  const move = (e) => {
    const box = canvas.getBoundingClientRect();
    pointer.x = e.clientX - box.left; pointer.y = e.clientY - box.top;
    pointer.target = pointer.y < h ? 1 : 0;
  };
  const leave = () => { pointer.target = 0; };
  const sizes = new ResizeObserver(resize);
  const sight = new IntersectionObserver(([entry]) => { onScreen = entry.isIntersecting; wake(); });
  sizes.observe(canvas); sight.observe(canvas);
  addEventListener('pointermove', move, { passive: true });
  addEventListener('pointerleave', leave);
  document.addEventListener('visibilitychange', wake);
  resize(); wake();

  return () => {
    cancelAnimationFrame(frame);
    sizes.disconnect(); sight.disconnect();
    removeEventListener('pointermove', move);
    removeEventListener('pointerleave', leave);
    document.removeEventListener('visibilitychange', wake);
  };
}
