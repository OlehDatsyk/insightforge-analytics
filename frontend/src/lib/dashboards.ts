import type { Chart, ChartSpec, Dashboard, DashboardFilters } from "~/api/types";

export type Tile = { chart: Chart; x: number; y: number; w: number; h: number };
export const COLUMNS = 12;

/** Width and height that suit a kind of chart. */
export const sizeFor = (type: ChartSpec["type"]) => (type === "kpi" ? { w: 3, h: 4 } : type === "table" ? { w: 6, h: 7 } : { w: 6, h: 6 });

/** The first free place from the top, so that small cards fill a row. */
export function place(tiles: Pick<Tile, "x" | "y" | "w" | "h">[], size: { w: number; h: number }) {
  const free = (x: number, y: number) => tiles.every((t) => x + size.w <= t.x || t.x + t.w <= x || y + size.h <= t.y || t.y + t.h <= y);
  for (let y = 0; ; y++) for (let x = 0; x + size.w <= COLUMNS; x++) if (free(x, y)) return { x, y, ...size };
}

export function toBody(dashboard: { name: string; description: string }, tiles: Tile[], filters: DashboardFilters) {
  return {
    name: dashboard.name,
    description: dashboard.description,
    filters,
    widgets: tiles.map(({ chart, x, y, w, h }) => ({ chart_id: chart.id, x, y, w, h })),
  };
}

export const addChart = (dashboard: Dashboard, chart: Chart) =>
  toBody(dashboard, [...dashboard.widgets, { chart, ...place(dashboard.widgets, sizeFor(chart.spec.type)) }], dashboard.filters);

type Box = { x: number; y: number; w: number; h: number };
const collide = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** Moves everything up as far as it goes. The chart that was just moved keeps its place, others make room. */
export function compact<T extends Box>(tiles: T[], moved = -1): T[] {
  const order = tiles.map((_, index) => index);
  order.sort((a, b) => tiles[a]!.y - tiles[b]!.y || Number(b === moved) - Number(a === moved) || tiles[a]!.x - tiles[b]!.x);
  const placed: T[] = [];
  const result = [...tiles];
  for (const index of order) {
    const tile = { ...tiles[index]! };
    while (placed.some((other) => collide(tile, other))) tile.y++;
    while (tile.y > 0 && !placed.some((other) => collide({ ...tile, y: tile.y - 1 }, other))) tile.y--;
    placed.push(tile);
    result[index] = tile;
  }
  return result;
}

export type Move = "left" | "right" | "up" | "down" | "wider" | "narrower" | "taller" | "shorter";

/** The same changes as with the mouse, for the keyboard. */
export function rearrange<T extends Box>(tiles: T[], index: number, move: Move): T[] {
  const tile = { ...tiles[index]! };
  const limit = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));
  const shares = (other: Box) => tile.x < other.x + other.w && other.x < tile.x + tile.w;
  const others = tiles.filter((_, i) => i !== index);
  if (move === "left" || move === "right") tile.x = limit(tile.x + (move === "left" ? -1 : 1), 0, COLUMNS - tile.w);
  if (move === "wider" || move === "narrower") tile.w = limit(tile.w + (move === "wider" ? 1 : -1), 2, COLUMNS - tile.x);
  if (move === "taller" || move === "shorter") tile.h = limit(tile.h + (move === "taller" ? 1 : -1), 2, 20);
  if (move === "up") tile.y = Math.max(0, ...others.filter((o) => shares(o) && o.y < tile.y).map((o) => o.y));
  if (move === "down") {
    const below = others.filter((o) => shares(o) && o.y >= tile.y + tile.h).sort((a, b) => a.y - b.y)[0];
    if (!below) return tiles;
    // The chart below takes the place, this one follows directly after it.
    const next = tiles.map((t) => (t === below ? { ...t, y: tile.y } : t));
    next[index] = { ...tile, y: tile.y + below.h };
    return compact(next, tiles.indexOf(below));
  }
  return compact(
    tiles.map((t, i) => (i === index ? tile : t)),
    index,
  );
}
