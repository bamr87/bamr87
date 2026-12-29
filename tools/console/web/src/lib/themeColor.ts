// The theme's colours for what is drawn on a canvas or by WebGL, which read no CSS variable: a role resolved to a
// hex through a probe inside the drawing's own box, so the colour scheme in force there decides.

/** Resolve many colours, then call `done` to take the probe away. */
export function colorReader(host: HTMLElement): {
  hex: (css: string, fallback: string) => string;
  done: () => void;
} {
  const probe = document.createElement('span');
  probe.style.display = 'none';
  host.appendChild(probe);
  const ctx = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext(
    '2d',
    { willReadFrequently: true }
  );
  return {
    hex: (css, fallback) => {
      probe.style.color = css;
      const seen = getComputedStyle(probe).color;
      if (!ctx || !seen) return fallback;
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = seen;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      return a ? `#${[r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('')}` : fallback;
    },
    done: () => probe.remove(),
  };
}

const linear = (hex: string): number[] =>
  [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
const luminance = (hex: string): number => {
  const [r, g, b] = linear(hex);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
/** WCAG contrast of two `#rrggbb` colours, 1 to 21. */
export const contrast = (a: string, b: string): number => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
/** Whichever of two inks reads better on `fill`. */
export const inkOn = (fill: string, light = '#ffffff', dark = '#101418'): string =>
  contrast(fill, light) >= contrast(fill, dark) ? light : dark;
