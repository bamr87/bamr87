// The columns a grid shows at each page width, as the custom properties Layout.module.css reads. A size the
// caller leaves out keeps the one below it, as Mantine's responsive props do.
const SIZES = ['base', 'xs', 'sm', 'md', 'lg', 'xl'] as const;

export type Cols = number | Partial<Record<(typeof SIZES)[number], number>>;

export function colsVars(cols: Cols): Record<string, string> {
  const given = typeof cols === 'number' ? { base: cols } : cols;
  let last = 1;
  return Object.fromEntries(SIZES.map((s) => {
    last = given[s] ?? last;
    return [`--cols-${s}`, String(last)];
  }));
}
