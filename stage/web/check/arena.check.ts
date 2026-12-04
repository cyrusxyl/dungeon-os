// Checks for lib/arena.ts. Run: node stage/web/check/arena.check.ts (Node 22.18+ strips the types).
import { holdUnits } from '../src/lib/arena.ts'
import type { ArenaView } from '../src/lib/arena.ts'

let failed = 0
const check = (label: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${label}${ok || !detail ? '' : `  (${detail})`}`)
  if (!ok) failed++
}

const unit = (id: string, x: number, y: number, hp: number) => ({ id, x, y, hp, health: 'healthy', down: false })
const view = (current: string, units: ReturnType<typeof unit>[]) => ({ current, units }) as unknown as ArenaView

const before = view('guard', [unit('guard', 2, 2, 11), unit('jeff', 3, 2, 12)])
const fresh = view('jeff', [unit('guard', 2, 2, 11), unit('jeff', 6, 2, 5)])
const held = holdUnits(fresh, before)!
const jeff = held.units.find((u) => u.id === 'jeff')!
check('while a roll plays, a unit stays on its old cell and keeps its HP', jeff.x === 3 && jeff.y === 2 && jeff.hp === 12)
check('the turn is not held', held.current === 'jeff')
check('with no roll (before is fresh) the view is as it is', holdUnits(fresh, fresh) === fresh && holdUnits(null, before) === null)

if (failed) {
  console.log(`${failed} failed`)
  process.exit(1)
}
console.log('all passed')
