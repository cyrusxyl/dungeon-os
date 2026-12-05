// The triangles of the GL base layer (see docs/design/atlas.md, "GL base layer"). Pure maths: no DOM, so a check can run it.
// It uses the geometry of lib/iso.ts, so a cell lands on the same pixels as in the 2D view.

import { CUT_H, HH, HW, hides, isCut, isFloor, isWall, WALL_H, cellTop, wallHeight, type Geometry } from './iso.ts'

/** Floats of one vertex: x, y (logical px), u, v, z (pattern coordinates and height), dim, tint, ao, kind. */
export const STRIDE = 9
export const KIND = { floor: 0, top: 1, left: 2, right: 3 } as const
/** `tint`: 0 plain, 1 hazard, 2 door gap. */
export const TINT = { none: 0, hazard: 1, door: 2 } as const

export interface Mesh {
  /** Triangles, `STRIDE` floats a vertex. */
  data: number[]
  vertices: number
}

export interface MeshOptions {
  /** A cell the party has seen but cannot see now. */
  dim?: (x: number, y: number) => boolean
}

type V = { x: number; y: number; u: number; v: number; z: number; ao: number }

/** Push a quad a-b-c-d (in order around it) as two triangles. */
function quad(out: number[], dim: number, tint: number, kind: number, a: V, b: V, c: V, d: V): void {
  for (const p of [a, b, c, a, c, d]) out.push(p.x, p.y, p.u, p.v, p.z, dim, tint, p.ao, kind)
}

/** Walls around a corner of the grid, 0 to 1: the floor there is darker, as in a corner of a room. */
export function cornerAO(grid: string[], x: number, y: number): number {
  let walls = 0
  for (const [dx, dy] of [[-1, -1], [0, -1], [-1, 0], [0, 0]]) if (isWall(grid[y + dy]?.[x + dx])) walls++
  return walls / 4
}

/**
 * The base (floor and the walls that stand behind everything) and the rims (the cut walls, low blocks in front of floor).
 * Order is painter's order, as in `buildBase`: floors first, then walls from back to front.
 */
export function meshOf(g: Geometry, grid: string[], opts: MeshOptions = {}): { base: Mesh; rims: Mesh } {
  const base: number[] = []
  const rims: number[] = []
  const walls: { x: number; y: number }[] = []
  for (let y = 0; y < g.h; y++) {
    for (let x = 0; x < g.w; x++) {
      const c = grid[y]?.[x]
      if (isFloor(c)) {
        const [px, py] = cellTop(g, x, y)
        const ao = (cx: number, cy: number) => cornerAO(grid, cx, cy)
        quad(
          base,
          opts.dim?.(x, y) ? 1 : 0,
          c === '~' ? TINT.hazard : c === 'd' ? TINT.door : TINT.none,
          KIND.floor,
          { x: px, y: py, u: x, v: y, z: 0, ao: ao(x, y) },
          { x: px + HW, y: py + HH, u: x + 1, v: y, z: 0, ao: ao(x + 1, y) },
          { x: px, y: py + 2 * HH, u: x + 1, v: y + 1, z: 0, ao: ao(x + 1, y + 1) },
          { x: px - HW, y: py + HH, u: x, v: y + 1, z: 0, ao: ao(x, y + 1) },
        )
      } else if (isWall(c)) {
        walls.push({ x, y })
      }
    }
  }
  for (const { x, y } of walls.sort((a, b) => a.x + a.y - (b.x + b.y))) {
    const cut = isCut(grid, x, y)
    const h = cut ? CUT_H : WALL_H
    const [px, py] = cellTop(g, x, y)
    const dim = opts.dim?.(x, y) ? 1 : 0
    const out = cut ? rims : base
    const foot = cut ? 0.2 : 0.35 // how much darker the foot of a face is
    // The left face stands on the edge between the left and bottom corners; the right face on the bottom and right corners.
    if (!hides(grid, x, y + 1, h)) {
      quad(
        out,
        dim,
        TINT.none,
        KIND.left,
        { x: px - HW, y: py + HH, u: x, v: 0, z: 0, ao: foot },
        { x: px, y: py + 2 * HH, u: x + 1, v: 0, z: 0, ao: foot },
        { x: px, y: py + 2 * HH - h, u: x + 1, v: h, z: h, ao: 0 },
        { x: px - HW, y: py + HH - h, u: x, v: h, z: h, ao: 0 },
      )
    }
    if (!hides(grid, x + 1, y, h)) {
      quad(
        out,
        dim,
        TINT.none,
        KIND.right,
        { x: px, y: py + 2 * HH, u: y + 7, v: 0, z: 0, ao: foot },
        { x: px + HW, y: py + HH, u: y + 8, v: 0, z: 0, ao: foot },
        { x: px + HW, y: py + HH - h, u: y + 8, v: h, z: h, ao: 0 },
        { x: px, y: py + 2 * HH - h, u: y + 7, v: h, z: h, ao: 0 },
      )
    }
    quad(
      out,
      dim,
      TINT.none,
      KIND.top,
      { x: px, y: py - h, u: x, v: y, z: h, ao: 0 },
      { x: px + HW, y: py + HH - h, u: x + 1, v: y, z: h, ao: 0 },
      { x: px, y: py + 2 * HH - h, u: x + 1, v: y + 1, z: h, ao: 0 },
      { x: px - HW, y: py + HH - h, u: x, v: y + 1, z: h, ao: 0 },
    )
  }
  return { base: { data: base, vertices: base.length / STRIDE }, rims: { data: rims, vertices: rims.length / STRIDE } }
}

/** The outline of a cut wall block in logical px: the clip path that picks one rim out of the rim layer. */
export function rimOutline(g: Geometry, grid: string[], x: number, y: number): [number, number][] {
  const h = wallHeight(grid, x, y)
  const [px, py] = cellTop(g, x, y)
  return [[px, py - h], [px + HW, py + HH - h], [px + HW, py + HH], [px, py + 2 * HH], [px - HW, py + HH], [px - HW, py + HH - h]]
}
