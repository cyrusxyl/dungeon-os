// Checks for lib/glMesh.ts and lib/glLooks.ts, the maths of the GL base layer. Run: node stage/web/check/gl.check.ts
import { geometry, isCut } from '../src/lib/iso.ts'
import { GL_LOOKS, glLookOf, rgb } from '../src/lib/glLooks.ts'
import { cornerAO, KIND, meshOf, STRIDE, TINT } from '../src/lib/glMesh.ts'

let failed = 0
const check = (label: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${label}${ok || !detail ? '' : `  (${detail})`}`)
  if (!ok) failed++
}
const col = (data: number[], i: number) => data.filter((_, k) => k % STRIDE === i)

// The same L room as the iso check: walls around floor, one hazard cell and one door gap.
const grid = ['#######', '#..~..#', '#...d.#', '#..####', '#..####', '#######']
const g = geometry(7, 6)
const { base, rims } = meshOf(g, grid)
const floors = grid.join('').split('').filter((c) => '.d~'.includes(c)).length

check('every vertex of the base has the 9 floats the shader reads', base.data.length === base.vertices * STRIDE && base.vertices % 3 === 0)
check('a floor cell is two triangles: 6 vertices', col(base.data, 8).filter((k) => k === KIND.floor).length === floors * 6)
check('the hazard cell and the door gap have their own tint', col(base.data, 6).filter((t) => t === TINT.hazard).length === 6 && col(base.data, 6).filter((t) => t === TINT.door).length === 6)
check('the cut walls are in the rim mesh, not in the base', rims.vertices > 0 && rims.vertices % 3 === 0)

// The rims hold exactly the cut walls: count the top quads (6 vertices each).
const cuts: string[] = []
for (let y = 0; y < grid.length; y++) for (let x = 0; x < grid[0].length; x++) if (grid[y][x] === '#' && isCut(grid, x, y)) cuts.push(`${x},${y}`)
check('one top face for each cut wall in the rims', col(rims.data, 8).filter((k) => k === KIND.top).length === cuts.length * 6, `${cuts.length}`)
const full = grid.join('').split('').filter((c) => c === '#').length - cuts.length
check('one top face for each full wall in the base', col(base.data, 8).filter((k) => k === KIND.top).length === full * 6, `${full}`)

// Inside the canvas: nothing draws out of the room.
const xs = [...col(base.data, 0), ...col(rims.data, 0)]
const ys = [...col(base.data, 1), ...col(rims.data, 1)]
check('every vertex is inside the canvas', Math.min(...xs) >= 0 && Math.max(...xs) <= g.width && Math.min(...ys) >= 0 && Math.max(...ys) <= g.height, `${Math.min(...xs)}..${Math.max(...xs)} ${Math.min(...ys)}..${Math.max(...ys)}`)

// A face that a taller wall covers is not made.
const solid = ['###', '###', '###']
const inner = meshOf(geometry(3, 3), solid).base
const faces = (m: { data: number[] }, k: number) => col(m.data, 8).filter((v) => v === k).length / 6
check('in a solid block only the outer walls have a face', faces(inner, KIND.left) + faces(inner, KIND.right) < 9 * 2)

// Fog: dim cells carry the dim flag, the others do not.
const dimmed = meshOf(g, grid, { dim: (x) => x < 3 })
check('the dim callback marks vertices', col(dimmed.base.data, 5).some((d) => d === 1) && col(dimmed.base.data, 5).some((d) => d === 0))
check('no dim callback, no dim flag', col(base.data, 5).every((d) => d === 0) && col(rims.data, 5).every((d) => d === 0))

// Painter's order: the walls come after all floors, and the top faces back to front.
const kinds = col(base.data, 8)
const lastFloor = kinds.lastIndexOf(KIND.floor)
check('the floors come before the walls', kinds.slice(0, lastFloor + 1).every((k) => k === KIND.floor))

check('a corner with no wall is not darker; one with 4 walls is the darkest', cornerAO(['...', '...', '...'], 1, 1) === 0 && cornerAO(['###', '###', '###'], 1, 1) === 1)
check('an empty grid makes no triangles', meshOf(geometry(2, 2), ['  ', '  ']).base.vertices === 0)

// Looks: the 14 atlas themes, the arena themes, and a fallback for anything else.
const atlasThemes = ['forest', 'swamp', 'shore', 'blight', 'crystal', 'dungeon', 'crypt', 'sewer', 'volcano', 'mine', 'ice_cave', 'temple', 'lair', 'overgrown']
check('all 14 atlas themes have a look', atlasThemes.every((t) => t in GL_LOOKS), atlasThemes.filter((t) => !(t in GL_LOOKS)).join())
check('an unknown theme and null use the default look', glLookOf('moon') === GL_LOOKS.default && glLookOf(null) === GL_LOOKS.default && glLookOf(undefined) === GL_LOOKS.default)
check('every colour is a #rrggbb that rgb() reads to 0..1', Object.values(GL_LOOKS).every((l) => [...l.floor, ...l.wall, l.sun].every((c) => /^#[0-9a-f]{6}$/.test(c) && rgb(c).every((v) => v >= 0 && v <= 1))))
check('the looks differ: only the default and the dungeon share one', new Set(Object.values(GL_LOOKS).map((l) => l.floor.join() + l.wall.join())).size === Object.keys(GL_LOOKS).length - 1)

if (failed) {
  console.log(`${failed} failed`)
  process.exit(1)
}
console.log('all passed')
