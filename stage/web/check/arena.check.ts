// Checks for lib/arena.ts (reaction holds and trail segments). Run: node stage/web/check/arena.check.ts
import { heldView, trailSegment, type ArenaView, type Cell } from '../src/lib/arena.ts'

let failed = 0
const check = (label: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${label}${ok || !detail ? '' : `  (${detail})`}`)
  if (!ok) failed++
}

const baseView = (x: number, y: number, hp: number, trail: Cell[] = [[3, 2]]): ArenaView => ({
  id: 'arena-1',
  w: 12,
  h: 8,
  shape: 'rect',
  room: null,
  grid: [],
  visible: null,
  light: 'lit',
  hazard: 'lava',
  tiles: { walls: 1, floors: 1, pattern: false },
  props: [],
  items: [],
  units: [
    { id: 'aragorn', name: 'Aragorn', x, y, pc: true, team: 'party', down: hp <= 0, health: hp > 0 ? 'unhurt' : 'down', conditions: [], hp: { current: hp, max: 20 } },
    { id: 'goblin#1', name: 'Goblin 1', x: 4, y: 3, pc: false, team: 'hostile', down: false, health: 'unhurt', conditions: [] },
  ],
  bystanders: [],
  current: 'aragorn',
  round: 1,
  walk: [[1, 4], [2, 4]],
  feet_left: 10,
  trails: { aragorn: trail },
  pending: null,
  settings: { reaction_seconds: 10, round_summary: true },
})

const before = baseView(3, 2, 20, [[3, 2]])
const fresh = baseView(1, 3, 14, [[3, 2], [3, 3], [2, 3], [1, 3]])

// 1. Reaction hold keeps the mover at `at` (and HP/down from `before`) while the roll window is open.
const duringRoll = heldView(fresh, before, [{ defender: 'aragorn', at: [3, 3] }])
const hero1 = duringRoll.units.find((u) => u.id === 'aragorn')!
check('during reaction roll: mover holds at provocation cell and keeps old HP, walk tiles hidden',
  hero1.x === 3 && hero1.y === 3 && hero1.hp?.current === 20 && !hero1.down && duringRoll.walk.length === 0)

// 2. After roll closes (`before === fresh`), HP updates, while blow animation still holds mover at [3, 3].
const duringBlow = heldView(fresh, fresh, [{ defender: 'aragorn', at: [3, 3] }])
const hero2 = duringBlow.units.find((u) => u.id === 'aragorn')!
check('during reaction blow: HP updates while mover remains at provocation cell',
  hero2.x === 3 && hero2.y === 3 && hero2.hp?.current === 14 && duringBlow.walk.length === 0)

// 3. After blow finishes, mover releases to final cell [1, 3] and walk tiles return.
const afterBlow = heldView(fresh, fresh, [])
const hero3 = afterBlow.units.find((u) => u.id === 'aragorn')!
check('after reaction blow: mover moves to final cell and walk tiles return',
  hero3.x === 1 && hero3.y === 3 && hero3.hp?.current === 14 && afterBlow.walk.length === 2)

// 4. Before fresh arrives (`fresh === before`, trail lacks [3, 3]), mover stays at [3, 2] instead of jumping without a trail.
const stale = heldView(before, before, [{ defender: 'aragorn', at: [3, 3] }])
const heroStale = stale.units.find((u) => u.id === 'aragorn')!
check('before fresh trail arrives: mover stays at old cell instead of jumping ahead of trail',
  heroStale.x === 3 && heroStale.y === 2)

// 5. Normal non-reaction attack (e.g. foe walks up then attacks): no reaction hold, attacker moves at once while HP waits.
const normalAttack = heldView(fresh, before, [])
const heroNormal = normalAttack.units.find((u) => u.id === 'aragorn')!
check('non-reaction attack: position is not held while HP stays held',
  heroNormal.x === 1 && heroNormal.y === 3 && heroNormal.hp?.current === 20)

// 6. Trail slicing: walks to provocation cell first, then walks remaining cells after release.
const trail: Cell[] = [[3, 2], [3, 3], [2, 3], [1, 3]]
const seg1 = trailSegment(trail, [3, 2], [3, 3], true)
const seg2 = trailSegment(trail, [3, 3], [1, 3], false)
check('trail slices cleanly at intermediate reaction cell then resumes to end',
  JSON.stringify(seg1) === '[[3,2],[3,3]]' && JSON.stringify(seg2) === '[[3,3],[2,3],[1,3]]',
  `${JSON.stringify(seg1)} | ${JSON.stringify(seg2)}`)

// 7. Loop trail returning to [3, 3]: intermediate hold stops at first [3, 3], release walks the rest.
const loopTrail: Cell[] = [[3, 2], [3, 3], [2, 3], [3, 3]]
const loop1 = trailSegment(loopTrail, [3, 2], [3, 3], true)
const loop2 = trailSegment(loopTrail, [3, 3], [3, 3], false)
check('loop trail with held=true stops at the first occurrence of the provocation cell',
  JSON.stringify(loop1) === '[[3,2],[3,3]]' && loop2.length === 2,
  `${JSON.stringify(loop1)} | ${JSON.stringify(loop2)}`)

console.log(failed ? `\n${failed} failed` : '\nall passed')
process.exit(failed ? 1 : 0)
