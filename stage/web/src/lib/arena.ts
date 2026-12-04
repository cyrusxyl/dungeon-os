// The board of a fight: what GET /api/arena/<id> returns (stage/board.py `view`).
import type { Health } from '@/lib/party'
import type { SceneRoom } from '@/lib/scene'

export type Cell = [number, number]

export interface ArenaUnit {
  id: string
  name: string
  x: number
  y: number
  pc: boolean
  /** Whose side it is on: the party (green), a faction at peace with it (yellow), or hostile (red). */
  team: 'party' | 'neutral' | 'hostile'
  down: boolean
  health: Health
  conditions: string[]
  /** Only a player character shows numbers. */
  hp?: { current: number; max: number }
  /** What a creature will do on its turn (a creature the stage plays; the DM's creatures say "DM decides"). */
  intent?: { kind: string; text: string }
}

export interface ArenaView {
  id: string
  w: number
  h: number
  /** The shape of the room: `rect`, `l`, `ring`, `cave` and the others (stage/rooms.py). */
  shape: string
  /** A fight in the room of a scene keeps that room (its sheet, its wall decor); null in a room the stage made. */
  room: SceneRoom | null
  /** `#` wall, `.` floor, `d` door gap, `~` hazard, `-` outside the room (never drawn), ` ` a cell never seen (dim or dark light). */
  grid: string[]
  /** The cells in sight now (`1`), in dim or dark light; null in a lit room. */
  visible: string[] | null
  light: 'lit' | 'dim' | 'dark'
  hazard: 'lava' | 'water'
  tiles: { walls: number; floors: number; pattern: boolean }
  props: { id: string; kind: string; x: number; y: number }[]
  items: { id: string; name: string; x: number; y: number }[]
  units: ArenaUnit[]
  /** Actors of the scene that take no part in the fight: drawn, they block their cell; an attack draws them in. */
  bystanders: { id: string; name: string; x: number; y: number }[]
  current: string | null
  round: number
  /** Where the character whose turn it is can walk now. */
  walk: Cell[]
  feet_left: number
  /** The cells each creature crossed on its last walks, newest last: the board walks it along them. */
  trails?: Record<string, Cell[]>
  /** A player is asked whether to take a reaction attack. */
  pending: { who: string; against: string; seconds_left: number | null } | null
  settings: { reaction_seconds: number; round_summary: boolean }
}

/** One thing a character can do now: GET /api/arena/hand (stage/hand.py `listing`). `why` is the reason it is off, or null. */
export interface Ability {
  id: string
  name: string
  cost: 'action' | 'bonus' | 'reaction' | 'free'
  kind: string
  icon: string
  text: string
  stat: string
  why: string | null
  /** What the player must give: a target from the list, a cell for an area, words for the DM (Improvise), or nothing. */
  needs: 'target' | 'aim' | 'text' | 'none'
  targets?: { id: string; name: string; dist_ft?: number; ok: boolean; why: string | null; odds?: string }[]
  shape?: { type: string; size_ft: number; range_ft: number }
  /** `item` for a row of the inventory (the Items drawer), `board` for an object on a tile. */
  source?: string
  qty?: number
  /** Points the player picks (Lay on Hands): the most they may give. The target list is then shown with a number field. */
  amount?: number
}

export interface HandView {
  who: string
  abilities: Ability[]
  turn: { action: boolean; bonus: boolean; reaction: boolean }
  feet_left: number | null
  current: string | null
}

/** The cells and creatures an area would cover: POST /api/arena/preview. */
export interface Preview {
  ok: boolean
  why: string | null
  cells: Cell[]
  units: string[]
  /** The cell this preview was asked for (set by the browser). */
  at?: Cell
}

export interface ReactionHold {
  defender: string
  at?: Cell
}

const sameCell = (a: Cell, b: Cell) => a[0] === b[0] && a[1] === b[1]

/**
 * The board view while rolls and reaction blows play: HP and downed state wait for the roll window (`before`),
 * and a mover taking a reaction attack waits at the cell it was leaving (`at`) until the roll window and blow finish.
 */
export function heldView(fresh: ArenaView, before: ArenaView | null | undefined, reacts: ReactionHold[]): ArenaView {
  const holdHp = Boolean(before && before !== fresh)
  if (!holdHp && !reacts.length) return fresh
  const firstHold = new Map<string, ReactionHold>()
  for (const r of reacts) if (!firstHold.has(r.defender)) firstHold.set(r.defender, r)
  return {
    ...fresh,
    walk: reacts.length ? [] : fresh.walk,
    units: fresh.units.map((u) => {
      const b = holdHp ? before!.units.find((x) => x.id === u.id) : undefined
      const h = firstHold.get(u.id)
      let x = u.x
      let y = u.y
      if (h) {
        if (h.at) {
          const trail = fresh.trails?.[u.id]
          if (sameCell([u.x, u.y], h.at) || trail?.some((c) => sameCell(c, h.at!))) {
            ;[x, y] = h.at
          }
        } else if (b) {
          x = b.x
          y = b.y
        }
      }
      return b ? { ...u, x, y, hp: b.hp, health: b.health, down: b.down } : h ? { ...u, x, y } : u
    }),
  }
}

/** The cells a walk animation crosses from `prev` to `next`, sliced out of the server's trail when present. */
export function trailSegment(trail: Cell[] | undefined, prev: Cell, next: Cell, held = false): Cell[] {
  if (!trail?.length) return [prev, next]
  const from = trail.findLastIndex((c) => sameCell(c, prev))
  if (from < 0) return [prev, next]
  const to = !held && sameCell(trail[trail.length - 1], next)
    ? trail.length - 1
    : trail.findIndex((c, idx) => idx > from && sameCell(c, next))
  return to > from && to - from <= 40 ? trail.slice(from, to + 1) : [prev, next]
}
