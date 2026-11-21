/* The Harness Console kept its colour mode under `console_theme` until
   2026-11-20. The fleet app shell keeps it under `theme`, its default key and
   the zer0 theme's, which the shell's pre-paint snippet reads next
   (index.html). This carries a returning operator's choice over once and drops
   the old key; a choice already stored under `theme` (shared by every page of
   this origin) wins. A file, not an inline script: the console's policy is
   script-src 'self'. */
(function () {
  try {
    var store = window.localStorage;
    var old = store.getItem('console_theme');
    if (old === null) return;
    if (store.getItem('theme') === null && (old === 'light' || old === 'dark' || old === 'auto')) {
      store.setItem('theme', old);
    }
    store.removeItem('console_theme');
  } catch (e) {
    /* Storage is blocked (a sandboxed frame, a privacy mode): there is nothing to carry over. */
  }
})();
