/*! fleet-shell v0.1.0 | fleet-shell-mode.js | sha256:e4b9bf7807a211484067abc5658155a291d724e4269be48d81c2bbe2b8c8d32c | generated from shell/ in bamr87/bamr87.github.io: change the source, not this file */
/* The pre-paint snippet (UPS-FE-06): sets data-theme and data-bs-theme on <html> before the first
   paint, from data-color-mode-default / -key / -lock and localStorage. Details: shell/README.md. */
(function () {
  var root = document.documentElement;
  var mode = root.getAttribute("data-color-mode-default");
  if (mode !== "light" && mode !== "dark") mode = "auto";
  if (root.getAttribute("data-color-mode-lock") === "true") {
    if (mode === "auto") mode = "dark";
  } else {
    try {
      var stored = window.localStorage.getItem(root.getAttribute("data-color-mode-key") || "theme");
      if (stored === "light" || stored === "dark" || stored === "auto") mode = stored;
    } catch (e) {
      /* Storage is blocked (a sandboxed frame, a privacy mode): the default stands. */
    }
  }
  var dark = false;
  try {
    dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  } catch (e) {
    /* No matchMedia: treat the system as light. */
  }
  root.setAttribute("data-theme", mode);
  root.setAttribute("data-bs-theme", mode === "auto" ? (dark ? "dark" : "light") : mode);
  root.setAttribute("data-fleet-shell-js", "");
  window.setTimeout(function () {
    if (!(window.customElements && window.customElements.get("fleet-shell"))) {
      root.removeAttribute("data-fleet-shell-js");
    }
  }, 5000);
})();
