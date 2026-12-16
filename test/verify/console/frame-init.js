// Injected into the console's documents by the verify demo (test/verify/console.yml demo.frame_init),
// in the demo browser only, before the console's own scripts run.
//
// The console renders a chromeless page when it is framed (EMBEDDED = self !== top, read once while
// web/src/api/backend.ts evaluates), and its Desktop refuses to render in a frame. The demo stage frames
// it, so `self` reads as `top` until DOMContentLoaded — while the entry module evaluates — and is then
// restored. The console itself is unchanged; the test run (no frame) never loads this.
if (window !== window.top) {
  const me = window;
  Object.defineProperty(window, 'self', { value: window.top, configurable: true, writable: true });
  document.addEventListener('DOMContentLoaded', () => Object.defineProperty(window, 'self', { value: me, configurable: true, writable: true }), { once: true });
}
