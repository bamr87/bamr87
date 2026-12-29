// The Space map's drawing: Apache ECharts' treemap (Apache-2.0), which lays out, culls, truncates and animates a few
// thousand nested tiles on one canvas. This file hands it the tiles (spaceView.ts), the theme's colours and a click.
// Going down a folder is the page's own address, not the library's zoom, so Back works and a view can be linked.
// A canvas has no keyboard path: the folder list beside it (SpaceParts.tsx) is this drawing's twin. Only the treemap,
// its tooltip and the canvas renderer are loaded, in a chunk that loads with the drawing.
import { useEffect, useRef, useState } from 'react';
import { useComputedColorScheme } from '@mantine/core';
import { useReducedMotion } from '@mantine/hooks';
import { TreemapChart } from 'echarts/charts';
import { TooltipComponent } from 'echarts/components';
import { init, use, type EChartsType } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { colorReader, inkOn } from '../lib/themeColor';
import classes from './Space.module.css';
import type { Tile } from './spaceView';

use([TreemapChart, TooltipComponent, CanvasRenderer]);

const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

/** Lines of plain text: a file's name is never markup. */
function tip(lines: string[]): HTMLElement {
  const box = document.createElement('div');
  lines.forEach((text, i) => {
    const line = box.appendChild(document.createElement('div'));
    line.textContent = text;
    line.className = i ? classes.tipMore : classes.tipName;
  });
  return box;
}

// In square pixels: a name needs about 56 by 44 to say anything, and a folder about 68 by 68 to show what is in it.
const NAMED = 2400;
const OPENED = 4600;

/** A tile as ECharts reads it, its colour role resolved and its name in the ink that reads on that colour. A tile too
 *  small for its name has none: one letter of it is noise, and the tooltip has the whole path. */
function paint(
  t: Tile,
  fill: (role: string) => string,
  picked: string,
  ink: string,
  perUnit: number
): object {
  const color = fill(t.color);
  return {
    id: t.id,
    name: t.name,
    value: t.value,
    tile: t,
    // A border is a folder's margin around what it holds; on a file it would only eat the tile.
    itemStyle: {
      color,
      ...(t.folder
        ? {}
        : t.path === picked
          ? { borderColor: ink, borderWidth: 3 }
          : { borderWidth: 0 }),
    },
    label: { show: t.value * perUnit >= NAMED, color: inkOn(color) },
    ...(t.children?.length
      ? { children: t.children.map((c) => paint(c, fill, picked, ink, perUnit)) }
      : {}),
  };
}

export default function SpaceTreemap({
  data,
  label,
  picked = '',
  onPick,
}: {
  data: Tile[];
  label: string;
  picked?: string;
  onPick: (t: Tile) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<EChartsType | null>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const still = useReducedMotion(false, { getInitialValueInEffect: false });
  const scheme = useComputedColorScheme('light');
  const [area, setArea] = useState(0); // to the nearest tenth, so dragging a window does not redraw at every pixel

  useEffect(() => {
    const el = box.current!;
    const c = init(el, null, { renderer: 'canvas' });
    chart.current = c;
    c.on('click', (e) => {
      const t = (e.data as { tile?: Tile } | undefined)?.tile;
      if (t) pick.current(t);
    });
    const seen = new ResizeObserver(() => {
      c.resize();
      setArea(Number((el.clientWidth * el.clientHeight).toPrecision(1)));
    });
    seen.observe(el);
    return () => {
      seen.disconnect();
      c.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const el = box.current!;
    const { hex, done } = colorReader(el);
    const known = new Map<string, string>();
    const fill = (role: string): string => {
      const hit = known.get(role);
      if (hit) return hit;
      const made = hex(role, '#8b95a0');
      known.set(role, made);
      return made;
    };
    const [ink, ink2, surface, panel, grid] = [
      hex('var(--ink)', '#20262c'),
      hex('var(--ink-2)', '#4b5560'),
      hex('var(--surface)', '#ffffff'),
      hex('var(--panel)', '#e8ecf0'),
      hex('var(--grid)', '#d4dae0'),
    ];
    const perUnit =
      area /
      Math.max(
        1,
        data.reduce((n, t) => n + t.value, 0)
      );
    const group = (height: number, bold: number) => ({
      upperLabel: {
        show: true,
        height,
        color: ink,
        fontFamily: FONT,
        fontSize: height > 18 ? 12 : 11,
        fontWeight: bold,
        overflow: 'truncate' as const,
        padding: [0, 4],
      },
      itemStyle: { borderColor: panel, borderWidth: 2, gapWidth: 1 },
    });
    chart.current?.setOption(
      {
        textStyle: { fontFamily: FONT },
        tooltip: {
          confine: true,
          backgroundColor: surface,
          borderColor: grid,
          textStyle: { color: ink, fontSize: 12 },
          extraCssText: 'max-width:340px;white-space:normal;overflow-wrap:anywhere;',
          formatter: (e: { data?: { tile?: Tile } }) => (e.data?.tile ? tip(e.data.tile.tip) : ''),
        },
        series: [
          {
            type: 'treemap',
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
            roam: false,
            nodeClick: false,
            breadcrumb: { show: false },
            animation: !still,
            animationDurationUpdate: 450,
            visibleMin: 24,
            childrenVisibleMin: OPENED,
            label: { show: true, fontFamily: FONT, fontSize: 11, overflow: 'truncate', padding: 3 },
            itemStyle: { borderColor: surface, borderWidth: 0, gapWidth: 1 },
            emphasis: { itemStyle: { borderColor: ink2 }, upperLabel: { show: true, color: ink } },
            levels: [
              { itemStyle: { borderWidth: 0, gapWidth: 4, borderColor: surface } },
              group(22, 600),
              group(17, 500),
              group(16, 400),
              { itemStyle: { borderColor: grid, borderWidth: 1, gapWidth: 1 } },
            ],
            data: data.map((t) => paint(t, fill, picked, ink, perUnit)),
          },
        ],
      },
      { replaceMerge: ['series'] }
    );
    done();
  }, [data, picked, scheme, still, area]);

  return <div ref={box} className={classes.map} role="img" aria-label={label} data-space-map />;
}
