import { describe, expect, it } from "vitest";
import { compact, COLUMNS, place, rearrange, type Move } from "./dashboards";

const box = (x: number, y: number, w: number, h: number) => ({ x, y, w, h });
const overlaps = (tiles: ReturnType<typeof box>[]) =>
  tiles.some((a, i) => tiles.some((b, j) => i < j && a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h));

it("fills a row before it starts the next one", () => {
  const tiles = [box(0, 0, 3, 4)];
  expect(place(tiles, { w: 3, h: 4 })).toEqual(box(3, 0, 3, 4));
  expect(place([box(0, 0, 12, 2)], { w: 6, h: 6 })).toEqual(box(0, 2, 6, 6));
});

it("closes gaps", () => {
  expect(compact([box(0, 5, 6, 3), box(0, 20, 6, 3)])).toEqual([box(0, 0, 6, 3), box(0, 3, 6, 3)]);
});

describe("rearrange", () => {
  const tiles = [box(0, 0, 6, 4), box(6, 0, 6, 4), box(0, 4, 12, 5)];

  it("swaps with the chart above and below", () => {
    expect(rearrange(tiles, 2, "up")[2]!.y).toBe(0);
    expect(rearrange(tiles, 0, "down")).toMatchObject([{ y: 5 }, { y: 5 }, { y: 0 }]);
    expect(rearrange(tiles, 2, "down")).toEqual(tiles);
  });

  it("stays inside the grid", () => {
    expect(rearrange(tiles, 0, "left")[0]!.x).toBe(0);
    expect(rearrange(tiles, 1, "right")[1]!.x).toBe(6);
    expect(rearrange(tiles, 2, "wider")[2]!.w).toBe(COLUMNS);
    expect(rearrange([box(0, 0, 2, 2)], 0, "narrower")[0]).toEqual(box(0, 0, 2, 2));
    expect(rearrange([box(0, 0, 2, 2)], 0, "shorter")[0]).toEqual(box(0, 0, 2, 2));
  });

  it("never lets charts overlap, whatever is pressed", () => {
    const moves: Move[] = ["left", "right", "up", "down", "wider", "narrower", "taller", "shorter"];
    let state = [box(0, 0, 3, 4), box(3, 0, 3, 4), box(6, 0, 6, 4), box(0, 4, 6, 6), box(6, 4, 6, 6)];
    for (let step = 0; step < 400; step++) {
      state = rearrange(state, (step * 7) % state.length, moves[(step * 5 + Math.floor(step / 9)) % moves.length]!);
      expect(overlaps(state)).toBe(false);
      expect(state.every((t) => t.x >= 0 && t.x + t.w <= COLUMNS && t.y >= 0 && t.w >= 2 && t.h >= 2)).toBe(true);
    }
  });
});
