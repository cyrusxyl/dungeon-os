import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { Button } from '@/components/ui/8bit/button'
import { Hand } from '@/components/Hand'
import { CombatStatus } from '@/components/Status'
import { WalkPad } from '@/components/WalkPad'
import { holdUnits, type Ability, type ArenaUnit, type ArenaView as View, type Cell, type Preview } from '@/lib/arena'
import { useHand, useSkin } from '@/lib/hand'
import { onRollDone, useHeld, useRolling } from '@/lib/rolling'
import { buildBase, byDepth, diamond, facing, frameAt, geometry, groundCentre, pick as pickCell, roomCentre, S, unitDepth, type Base, type Facing, type Geometry, type Style } from '@/lib/iso'
import { buildBaseGL } from '@/lib/glBase'
import { type PropsInfo, usePropsInfo } from '@/lib/propAtlas'
import { setDock } from '@/lib/dock'
import { reducedMotion, usePrefs } from '@/lib/prefs'
import { blockMap, fadedBlocks, isBlock } from '@/lib/blockMap'
import { blockThing } from '@/lib/blocks'
import { propThing, sceneBase, sceneStyle, type Thing } from '@/lib/roomDraw'
import { BAND_FILL, type PartyChar } from '@/lib/party'
import { deviceHeaders, postJson, type StageState, useFitScale, useJson } from '@/lib/stage'
import { T, useImages, variant, type ImageLoader } from '@/lib/tiles'


/** What a unit looked like last time: where it stood, which way it faces, and the last picture that loaded for that way. */
type Seen = { x: number; y: number; face: Facing; img?: HTMLImageElement }

const WALK = 'rgba(95, 168, 224, 0.16)'
const WALK_EDGE = 'rgba(95, 168, 224, 0.55)'
const AIM_OK = 'rgba(224, 90, 60, 0.28)'
const AIM_NO = 'rgba(120, 120, 120, 0.22)'

const inside = (view: View, x: number, y: number) => x >= 0 && y >= 0 && x < view.w && y < view.h
const seenNow = (view: View, x: number, y: number) => !view.visible || view.visible[y]?.[x] === '1'

/** The part of the room that does not move: floor and back walls. It is rebuilt only when the room or the fog changes. */
function baseFor(prev: { sig: string; base: Base } | null, view: View, g: Geometry, image: ImageLoader, props: PropsInfo | undefined, atlas: HTMLImageElement | undefined, gl: boolean): { sig: string; base: Base } {
  const scene = view.room
  const tiles = image(scene ? `/asset/arena/${view.id}/room.png` : `/asset/arena/${view.id}.png`)
  const hazard = image(`/asset/icon/${view.hazard}.png`)
  const sig = [view.id, view.theme ?? '', view.grid.join('|'), view.visible?.join('|') ?? '', tiles ? 1 : 0, hazard ? 1 : 0, scene && props && atlas ? 1 : 0, gl ? 1 : 0].join('#')
  if (prev?.sig === sig) return prev
  const tex = (col: number, row: number) => (tiles ? { img: tiles, sx: col * T, sy: row * T } : undefined)
  const extra: Partial<Style> = {
    floorOver: (_x, _y, c) => (c === 'd' ? tex(1, 2) : c === '~' && hazard ? { img: hazard, sx: 0, sy: 0 } : undefined),
    dim: view.visible ? (x, y) => view.grid[y][x] !== ' ' && view.visible![y][x] === '0' : undefined,
  }
  if (gl && !scene) {
    const dim = extra.dim
    const base = buildBaseGL(g, view.grid, { theme: view.theme, hazard: view.hazard, dim, coarse: window.matchMedia('(pointer: coarse)').matches })
    if (base) return { sig, base }
  }
  if (scene) return { sig, base: sceneBase(scene, view.grid, g, sceneStyle(scene, tiles, extra), props, atlas) }
  const style: Style = {
    floor: (x, y) => tex(view.tiles.pattern ? (x % 2) + (y % 2) * 2 : variant(x, y, view.tiles.floors), 1),
    wall: (x, y) => tex(variant(x, y, view.tiles.walls), 0),
    ...extra,
  }
  return { sig, base: buildBase(g, view.grid, style) }
}

function unitFace(seen: Map<string, Seen>, u: ArenaUnit): Seen {
  const was = seen.get(u.id)
  if (!was) return { x: u.x, y: u.y, face: 'down' }
  if (was.x === u.x && was.y === u.y) return was
  return { ...was, x: u.x, y: u.y, face: facing(u.x - was.x, u.y - was.y) }
}

/** The ring under the feet: green for the party's side, yellow for a faction at peace with it (and for a bystander), red for an enemy. */
const RING = { party: '#5fd08a', neutral: '#e8c14a', hostile: '#ef6a5a' } as const

function ring(ctx: CanvasRenderingContext2D, cx: number, cy: number, color: string) {
  ctx.fillStyle = color
  ctx.globalAlpha = 0.75
  ctx.strokeStyle = '#0008'
  ctx.lineWidth = 1
  ctx.beginPath()
  ctx.ellipse(cx, cy, 15, 6, 0, 0, Math.PI * 2)
  ctx.fill()
  ctx.stroke()
  ctx.globalAlpha = 1
}

/** An actor of the scene that takes no part in the fight. */
function drawBystander(ctx: CanvasRenderingContext2D, g: Geometry, b: { id: string; x: number; y: number }, image: ImageLoader) {
  const [cx, cy] = groundCentre(g, b.x, b.y)
  ctx.setTransform(S, 0, 0, S, 0, 0)
  ring(ctx, cx, cy, RING.neutral)
  const img = image(`/asset/actor/${encodeURIComponent(b.id)}/full.png?d=down`)
  if (img) {
    const [fx, fy] = frameAt(g, b.x, b.y, img.width, img.height)
    ctx.drawImage(img, fx, fy)
  }
}

function drawUnit(ctx: CanvasRenderingContext2D, g: Geometry, u: ArenaUnit, image: ImageLoader, seen: Map<string, Seen>) {
  const now = unitFace(seen, u)
  const url = (f: Facing) => `/asset/actor/${encodeURIComponent(u.id)}/full.png?d=${f}`
  const img = image(url(now.face)) ?? now.img // while a new facing loads, keep the last picture
  seen.set(u.id, { ...now, img: img ?? now.img })
  const [cx, cy] = groundCentre(g, u.x, u.y)
  ctx.setTransform(S, 0, 0, S, 0, 0)
  if (!u.down) ring(ctx, cx, cy, RING[u.team])
  ctx.globalAlpha = u.down ? 0.35 : 1
  if (img) {
    const [fx, fy] = frameAt(g, u.x, u.y, img.width, img.height)
    ctx.drawImage(img, fx, fy)
  } else {
    ctx.fillStyle = u.pc ? '#5fa8e0' : '#e5534f'
    ctx.beginPath()
    ctx.ellipse(cx, cy - 10, 9, 12, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = '#000'
    ctx.font = 'bold 12px sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText(u.name.charAt(0), cx, cy - 6)
  }
  ctx.globalAlpha = 1
}

/** Health bar and intent label, drawn after all sprites so that a unit in front never covers them. */
function drawMarks(ctx: CanvasRenderingContext2D, g: Geometry, u: ArenaUnit, seen: Map<string, Seen>) {
  const [cx, cy] = groundCentre(g, u.x, u.y)
  ctx.setTransform(S, 0, 0, S, 0, 0)
  if (u.intent && !u.down) {
    const top = cy - Math.max(40, (seen.get(u.id)?.img?.height ?? 64) - 8) - 2
    const text = u.intent.text
    ctx.font = '8px sans-serif'
    ctx.textAlign = 'center'
    const w = Math.min(ctx.measureText(text).width + 6, T * 3)
    ctx.fillStyle = u.intent.kind === 'dm' ? 'rgba(20,50,90,0.85)' : 'rgba(60,10,10,0.85)'
    ctx.fillRect(cx - w / 2, top - 10, w, 10)
    ctx.fillStyle = u.intent.kind === 'move' ? '#c9a96e' : '#ffd6d3'
    ctx.fillText(text, cx, top - 2, T * 3 - 6)
  }
  const fill = u.hp ? (u.hp.current / (u.hp.max || 1)) * 100 : BAND_FILL[u.health]
  ctx.fillStyle = '#000'
  ctx.fillRect(cx - 13, cy + 7, 26, 4)
  ctx.fillStyle = RING[u.team]
  ctx.fillRect(cx - 12, cy + 8, Math.round((24 * fill) / 100), 2)
  // One chip for each condition (prone, hidden, dodging...), under the bar, so the table sees it without opening a list.
  u.conditions.forEach((name, i) => {
    ctx.fillStyle = CHIP
    ctx.fillRect(cx - 13 + i * 10, cy + 13, 9, 9)
    ctx.fillStyle = '#000'
    ctx.font = 'bold 8px sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText(CONDITION_MARK[name] ?? name.charAt(0).toUpperCase(), cx - 13 + i * 10 + 4.5, cy + 20)
  })
}

function draw(
  ctx: CanvasRenderingContext2D,
  view: View,
  g: Geometry,
  base: Base,
  hover: Cell | null,
  focus: Cell | null,
  image: ImageLoader,
  aim: Preview | null,
  props: PropsInfo | undefined,
  atlas: HTMLImageElement | undefined,
  seen: Map<string, Seen>,
) {
  ctx.imageSmoothingEnabled = false
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.drawImage(base.canvas, 0, 0)

  // Overlays lie on the floor: range, aim area, the creatures an aim covers, the hover and the turn.
  if (!aim) for (const [x, y] of view.walk) diamond(ctx, g, x, y, WALK, WALK_EDGE)
  if (aim) for (const [x, y] of aim.cells) diamond(ctx, g, x, y, aim.ok ? AIM_OK : AIM_NO, aim.ok ? 'rgba(224, 90, 60, 0.7)' : undefined)
  if (aim) for (const u of view.units) if (aim.units.includes(u.id)) diamond(ctx, g, u.x, u.y, undefined, '#ffd24a', 2)
  const current = view.units.find((u) => u.id === view.current)
  if (current) diamond(ctx, g, current.x, current.y, undefined, '#c9a96e', 2)
  if (hover) diamond(ctx, g, hover[0], hover[1], undefined, '#fff', 1)
  if (focus) diamond(ctx, g, focus[0], focus[1], 'rgba(255, 210, 74, 0.25)', '#ffd24a', 3) // the target the player points at in the list
  ctx.setTransform(S, 0, 0, S, 0, 0)
  ctx.fillStyle = '#7fb2d6'
  for (const item of view.items) {
    const [cx, cy] = groundCentre(g, item.x, item.y)
    ctx.beginPath()
    ctx.ellipse(cx, cy, 5, 3, 0, 0, Math.PI * 2)
    ctx.fill()
    if (item.dropped) {
      // A thrown weapon: the tile is marked and named, so the party can find it.
      diamond(ctx, g, item.x, item.y, 'rgba(255, 210, 74, 0.2)', '#ffd24a', 2)
      ctx.setTransform(S, 0, 0, S, 0, 0)
      ctx.font = 'bold 9px sans-serif'
      ctx.textAlign = 'center'
      ctx.lineWidth = 3
      ctx.strokeStyle = '#000'
      ctx.strokeText(item.name, cx, cy - 20)
      ctx.fillStyle = '#ffd24a'
      ctx.fillText(item.name, cx, cy - 20)
      ctx.fillStyle = '#7fb2d6'
    }
  }

  const centre = roomCentre(view.grid)
  // Flat props, the low walls, props and creatures, back to front.
  const things: Thing[] = base.rims.map((r) => ({ depth: r.depth, draw: () => r.draw(ctx) }))
  if (view.room) {
    // Blocks of the room: a block in front of a creature fades, so the creature shows through.
    const blocks = blockMap(view.props)
    const faded = fadedBlocks(blocks, [...view.units.filter((u) => !u.down), ...(view.bystanders ?? [])].map((u) => [u.x, u.y]))
    const sheet = image(`/asset/arena/${view.id}/room.png`)
    const room = { grid: view.grid, sheet: view.room.sheet, blocks_look: view.room.blocks_look }
    for (const p of view.props) if (isBlock(p.kind)) things.push(blockThing(ctx, g, room, sheet, p, blocks, faded, !seenNow(view, p.x, p.y)))
  }
  if (props && atlas) {
    for (const p of view.props) {
      const thing = propThing(ctx, g, props, atlas, p, centre, !seenNow(view, p.x, p.y))
      if (thing) things.push(thing)
    }
  }
  for (const u of view.units) things.push({ depth: unitDepth(u.x, u.y), draw: () => drawUnit(ctx, g, u, image, seen) })
  for (const b of view.bystanders ?? []) things.push({ depth: unitDepth(b.x, b.y), draw: () => drawBystander(ctx, g, b, image) })
  for (const t of byDepth(things)) t.draw()
  for (const u of view.units) drawMarks(ctx, g, u, seen)
}

/** The seconds left to answer a reaction question, counted down on this screen. The server decides when the time is up. */
function Countdown({ from }: { from: number | null }) {
  const [left, setLeft] = useState(from)
  useEffect(() => {
    if (from === null) return
    const id = window.setInterval(() => setLeft((n) => (n === null ? n : Math.max(0, n - 1))), 1000)
    return () => window.clearInterval(id)
  }, [from])
  return left === null ? null : <> ({left})</>
}

const MIN_SCALE = 0.75

/** A creature walking: the cells it crosses, and when it set off. */
type Walk = { path: Cell[]; t0: number }
const STEP_MS = 190 // a straight step; a diagonal one takes 1.4 times as long, as it costs 7 ft against 5

const stepMs = (a: Cell, b: Cell) => (a[0] !== b[0] && a[1] !== b[1] ? STEP_MS * 1.4 : STEP_MS)

/** Where a walking creature is at `now` (fractions of a cell), and whether it has arrived. */
/** The blow of an attack, played when its roll window closes: the attacker lunges, the target flashes, the damage (or "Miss") floats up. */
interface Blow {
  from: string
  to: string
  text: string
  miss: boolean
  t0: number
}
const CHIP = '#ffb347'
const CONDITION_MARK: Record<string, string> = { prone: 'P', hidden: 'H', dodging: 'D', disengaged: 'E', dashing: '»', helping: '+' }
const NOTE_MS = 10000 // a refusal stays long enough to read
const LUNGE_MS = 250
const BLOW_MS = 1000

/** The attacker, leaning toward the target for a moment. */
function lunge(blow: Blow, view: View, now: number): { id: string; at: Cell } | null {
  const t = (now - blow.t0) / LUNGE_MS
  const a = view.units.find((u) => u.id === blow.from)
  const b = view.units.find((u) => u.id === blow.to)
  if (!a || !b || t >= 1 || reducedMotion()) return null
  const k = 0.4 * Math.sin(Math.PI * t)
  return { id: a.id, at: [a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k] }
}

/** The flash on the target and the number that rises from it. Drawn over the board. */
function drawBlow(ctx: CanvasRenderingContext2D, g: Geometry, view: View, blow: Blow, now: number) {
  const t = now - blow.t0
  const u = view.units.find((x) => x.id === blow.to)
  if (!u || t < LUNGE_MS / 2) return
  const age = (t - LUNGE_MS / 2) / (BLOW_MS - LUNGE_MS / 2)
  if (!blow.miss && age < 0.35) diamond(ctx, g, u.x, u.y, `rgba(229, 83, 79, ${0.55 * (1 - age / 0.35)})`)
  const [cx, cy] = groundCentre(g, u.x, u.y)
  ctx.setTransform(S, 0, 0, S, 0, 0)
  ctx.globalAlpha = Math.min(1, 2 * (1 - age))
  ctx.font = 'bold 14px sans-serif'
  ctx.textAlign = 'center'
  ctx.lineWidth = 3
  ctx.strokeStyle = '#000'
  const y = cy - 40 - 22 * age
  ctx.strokeText(blow.text, cx, y)
  ctx.fillStyle = blow.miss ? '#d8d8d8' : '#ff6b5e'
  ctx.fillText(blow.text, cx, y)
  ctx.globalAlpha = 1
}

function walkAt(w: Walk, now: number): { at: Cell; done: boolean } {
  let t = now - w.t0
  for (let i = 0; i + 1 < w.path.length; i++) {
    const ms = stepMs(w.path[i], w.path[i + 1])
    if (t < ms) {
      const k = t / ms
      return { at: [w.path[i][0] + (w.path[i + 1][0] - w.path[i][0]) * k, w.path[i][1] + (w.path[i + 1][1] - w.path[i][1]) * k], done: false }
    }
    t -= ms
  }
  return { at: w.path[w.path.length - 1], done: true }
}

/**
 * The board of a fight. The server owns the rules: a click on a blue cell walks, a click on a creature attacks with the
 * weapon that reaches it. A refusal comes back as words ("The goblin is 25 ft away"), which show over the board.
 */
export function ArenaView({ state, arenaId, actingAs, mine, status, onEnd }: { state: StageState; arenaId: string; actingAs: string | null; mine: string[]; status?: PartyChar | null; onEnd?: () => void }) {
  const box = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const fresh = useJson<View>(`/api/arena/${encodeURIComponent(arenaId)}`, state.versions?.[`arena:${arenaId}`] ?? 0)
  // The roll window shows the dice first: cells, HP and who is down stay as they were until it closes (an opportunity attack comes before the walk).
  const before = useHeld(fresh, useRolling(state.rolls))
  const view = useMemo(() => holdUnits(fresh, before), [fresh, before])
  const g = geometry(view?.w ?? 16, view?.h ?? 10)
  const fit = useFitScale(box, g.width, g.height)
  const scale = Math.max(fit, MIN_SCALE) // a small screen scrolls the board a little rather than shrinking it to nothing
  const prefs = usePrefs()
  const walks = useRef(new Map<string, Walk>())
  const placed = useRef(new Map<string, Cell>())
  const blows = useRef<Blow[]>([])
  const [blowTick, setBlowTick] = useState(0)
  const frame = useRef(0)
  const [image, tick] = useImages()
  const props = usePropsInfo()
  const atlas = props ? image(props.atlas) : undefined
  const base = useRef<{ sig: string; base: Base } | null>(null)
  const seen = useRef(new Map<string, Seen>())
  const [hover, setHover] = useState<[number, number] | null>(null)
  const [focusId, setFocusId] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const busy = useRef(false)
  const canWalk = Boolean(view && actingAs && view.current === actingAs && !view.pending)
  const version = state.versions?.[`arena:${arenaId}`] ?? 0
  const { hand, error: handError } = useHand(canWalk ? actingAs : null, version)
  const [skin, flipSkin] = useSkin()
  const [picked, setPicked] = useState<string | null>(null)
  const [ask, setAsk] = useState<{ path: string; body: Record<string, unknown>; why: string } | null>(null)
  const [aim, setAim] = useState<Preview | null>(null)
  // The ability is read from the fresh hand, so its targets and reasons never go stale.
  const selected: Ability | null = hand?.abilities.find((ab) => ab.id === picked && !ab.why) ?? null
  const aimed = selected?.needs === 'aim' ? selected : null
  const focusUnit = selected?.needs === 'target' ? view?.units.find((u) => u.id === focusId) : undefined
  const focus: Cell | null = focusUnit ? [focusUnit.x, focusUnit.y] : null
  const aimedId = aimed?.id ?? null

  // An attack plays on the board when its roll window closes.
  useEffect(
    () =>
      onRollDone((roll) => {
        const d = roll.detail
        if (!d?.attacker || !d.rolls[0]) return
        const attacker = d.attacker
        const at = performance.now()
        if (d.kind === 'attack' && d.defender) {
          const miss = d.rolls[0].outcome === 'miss' || d.rolls[0].outcome === 'fumble'
          blows.current.push({ from: attacker, to: d.defender, text: miss ? 'Miss' : String((d.damage ?? []).reduce((n, x) => n + x.total, 0)), miss, t0: at })
        } else {
          // A shove or an area spell: the same lunge and floating word for each creature it touched.
          for (const [to, text] of Object.entries(d.blows ?? {})) blows.current.push({ from: attacker, to, text, miss: text === 'Holds' || text === 'Saved', t0: at })
        }
        setBlowTick((n) => n + 1)
      }),
    [],
  )
  // Units walk cell by cell: a new position starts a walk along the cells the server says it crossed (else straight there).
  useEffect(() => {
    if (!view) return
    const now = performance.now()
    for (const u of view.units) {
      const prev = placed.current.get(u.id)
      placed.current.set(u.id, [u.x, u.y])
      if (!prev || (prev[0] === u.x && prev[1] === u.y) || reducedMotion()) continue
      const trail = view.trails?.[u.id] ?? []
      const from = trail.findLastIndex((c) => c[0] === prev[0] && c[1] === prev[1])
      const path: Cell[] = from >= 0 && trail.length - from > 1 && trail.length - from <= 40 ? trail.slice(from) : [prev, [u.x, u.y]]
      walks.current.set(u.id, { path, t0: now })
    }
  }, [view])
  useEffect(() => {
    const ctx = canvas.current?.getContext('2d')
    if (!ctx || !view) return
    cancelAnimationFrame(frame.current)
    const paint = (now: number) => {
      const moving = new Map<string, Cell>()
      for (const [id, w] of walks.current) {
        const { at, done } = walkAt(w, now)
        if (done) walks.current.delete(id)
        else moving.set(id, at)
      }
      blows.current = blows.current.filter((b) => now - b.t0 < BLOW_MS)
      for (const b of blows.current) {
        const l = lunge(b, view, now)
        if (l && !moving.has(l.id)) moving.set(l.id, l.at)
      }
      const shown = moving.size ? { ...view, units: view.units.map((u) => (moving.has(u.id) ? { ...u, x: moving.get(u.id)![0], y: moving.get(u.id)![1] } : u)) } : view
      base.current = baseFor(base.current, view, g, image, props, atlas, prefs.gl)
      draw(ctx, shown, g, base.current.base, hover, focus, image, aimed ? aim : null, props, atlas, seen.current)
      for (const b of blows.current) drawBlow(ctx, g, view, b, now)
      // The camera follows the creature whose turn it is while it walks.
      const follow = view.current && walks.current.has(view.current) ? moving.get(view.current) : undefined
      const el = box.current
      if (follow && el) {
        const [cx, cy] = groundCentre(g, follow[0], follow[1])
        el.scrollTo({ left: cx * scale - el.clientWidth / 2, top: cy * scale - el.clientHeight / 2, behavior: 'instant' })
      }
      if (walks.current.size || blows.current.length) frame.current = requestAnimationFrame(paint)
    }
    paint(performance.now())
    return () => cancelAnimationFrame(frame.current)
  }, [view, hover, focus, blowTick, image, tick, aim, aimed, props, atlas, scale, prefs.gl]) // eslint-disable-line react-hooks/exhaustive-deps
  // The board may be bigger than the screen: bring the creature whose turn it is into the middle.
  const turnKey = `${view?.id}:${view?.current}:${view?.round}`
  useEffect(() => {
    const el = box.current
    const u = view?.units.find((x) => x.id === view.current)
    if (!el || !u) return
    const [cx, cy] = groundCentre(g, u.x, u.y)
    el.scrollTo({ left: cx * scale - el.clientWidth / 2, top: cy * scale - el.clientHeight / 2, behavior: 'smooth' })
  }, [turnKey, scale]) // eslint-disable-line react-hooks/exhaustive-deps
  // The roll window draws in this strip, under the board.
  const dockRef = useCallback((el: HTMLDivElement | null) => setDock(el), [])
  useEffect(() => {
    if (!aimedId || !hover || !actingAs) return
    let live = true
    fetch('/api/arena/preview', { method: 'POST', headers: { 'Content-Type': 'application/json', ...deviceHeaders() }, body: JSON.stringify({ who: actingAs, ability: aimedId, aim: hover }) })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((p: Preview | null) => live && setAim(p && { ...p, at: hover }))
    return () => {
      live = false
    }
  }, [aimedId, hover, actingAs])
  useEffect(() => {
    if (!note) return
    const id = window.setTimeout(() => setNote(''), NOTE_MS)
    return () => window.clearTimeout(id)
  }, [note])

  if (!view) {
    // The same elements as the board below, so that `box` keeps its element (and its size observer) when the board arrives.
    return (
      <div className="flex h-full w-full flex-col">
        <div ref={box} className="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden" />
      </div>
    )
  }

  /** The cell under the pointer, or null off the room. */
  const cellAt = (e: React.MouseEvent<HTMLCanvasElement>): Cell | null => {
    const rect = e.currentTarget.getBoundingClientRect()
    const [x, y] = pickCell(g, ((e.clientX - rect.left) / rect.width) * g.width, ((e.clientY - rect.top) / rect.height) * g.height)
    return inside(view, x, y) ? [x, y] : null
  }
  /** A request to the board. An attack that starts a fight with a bystander, or breaks a peace, comes back as a question (409, `confirm`):
   *  it is asked, and sent again with `confirm` when the player agrees. */
  const call = async (path: string, body: Record<string, unknown>) => {
    if (busy.current) return
    busy.current = true
    try {
      const res = await postJson(path, body)
      if (res.status === 409) {
        const asked = (await res.clone().json().catch(() => null)) as { error?: string; confirm?: boolean } | null
        if (asked?.confirm) return setAsk({ path, body, why: asked.error ?? 'This starts a fight.' })
      }
      if (!res.ok) setNote(((await res.json().catch(() => null)) as { error?: string } | null)?.error ?? 'The board refused that.')
    } finally {
      busy.current = false
    }
  }
  const act = async (ab: Ability, target?: string, amount?: number, at?: Cell) => {
    if (!actingAs) return
    await call('/api/arena/act', { who: actingAs, ability: ab.id, target, amount, aim: at })
    setPicked(null)
  }
  const improvise = async (text: string, object?: string) => {
    if (!actingAs) return
    await call('/api/arena/improvise', { who: actingAs, text, object })
    setPicked(null)
  }
  const pick = (ab: Ability) => {
    if (ab.why) return setNote(ab.why)
    if (ab.needs === 'none') act(ab)
    else setPicked(ab.id)
  }
  const click = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!canWalk || !actingAs) return
    const cell = cellAt(e)
    if (!cell) return
    const [x, y] = cell
    if (aimed) {
      // Look before the cast: the first tap on a cell (a phone has no hover) shows what it covers; a tap on the same cell casts.
      if (aim?.at?.[0] === x && aim.at[1] === y && aim.ok) return act(aimed, undefined, undefined, [x, y])
      setHover([x, y])
      return setNote(aim?.at?.[0] === x && aim.at[1] === y ? (aim.why ?? 'You cannot aim there.') : 'Tap the same cell again to cast.')
    }
    const foe = view.units.find((u) => u.team !== 'party' && !u.down && u.x === x && u.y === y) ?? view.bystanders?.find((b) => b.x === x && b.y === y)
    if (foe && selected?.needs === 'target') act(selected, foe.id)
    else if (foe) call('/api/arena/attack', { who: actingAs, target: foe.id })
    else if (view.walk.some(([wx, wy]) => wx === x && wy === y)) call('/api/arena/move', { who: actingAs, to: [x, y] })
    else setNote('You cannot walk there this turn.')
  }
  const asked = view.pending && mine.includes(view.pending.who) ? view.pending : null
  const name = (id: string) => view.units.find((u) => u.id === id)?.name ?? id
  const me = view.units.find((u) => u.id === actingAs)
  const mover = canWalk ? '' : `${name(view.current ?? '')} `

  return (
    <div className="flex h-full w-full min-w-0 flex-col">
      <div className="relative min-h-0 flex-1">
      <div ref={box} className="absolute inset-0 flex overflow-auto">
        <canvas
          ref={canvas}
          width={g.width * S}
          height={g.height * S}
          onClick={click}
          data-geom={`${g.ox},${g.oy},${g.width},${g.height}`}
          onMouseMove={(e) => {
            const cell = cellAt(e)
            setHover((prev) => (prev?.[0] === cell?.[0] && prev?.[1] === cell?.[1] ? prev : cell)) // one redraw per cell crossed
          }}
          onMouseLeave={() => setHover(null)}
          aria-label="The board of the fight. Click a blue cell to walk. Click a creature to attack it."
          className={`pixelated m-auto shrink-0 ${canWalk ? 'cursor-pointer' : 'cursor-default'}`}
          style={{ width: g.width * scale, height: g.height * scale }}
        />
      </div>
        <div className="pointer-events-none absolute top-2 left-2 flex flex-col gap-1">
          <span className="pixel-font bg-black/60 px-2 py-1 text-[10px] text-[var(--gold)]">
            {view.walk.length ? `${mover}${view.feet_left} ft left` : `Round ${view.round}`}
          </span>
          {note && <span className="pixel-font bg-black/70 px-2 py-1 text-[8px] text-[var(--bad)]">{note}</span>}
        </div>
        {ask && (
          <div role="alertdialog" className="absolute inset-x-2 bottom-2 flex flex-wrap items-center justify-center gap-2 border-2 border-[var(--border)] bg-black/90 p-2">
            <span className="text-sm">{ask.why}</span>
            <Button size="sm" onClick={() => { const { path, body } = ask; setAsk(null); void call(path, { ...body, confirm: true }) }} className="text-[10px]">
              Attack anyway
            </Button>
            <Button size="sm" variant="outline" onClick={() => setAsk(null)} className="text-[10px]">
              Cancel
            </Button>
          </div>
        )}
        {view.pending && (
          <div className="absolute inset-x-2 bottom-2 flex flex-wrap items-center justify-center gap-2 border-2 border-[var(--border)] bg-black/80 p-2">
            {asked ? (
              <>
                <span className="text-sm">{name(asked.against)} leaves your reach. Take an opportunity attack?</span>
                <Button size="sm" onClick={() => call('/api/arena/react', { take: true })} className="text-[10px]">
                  Attack
                </Button>
                <Button size="sm" variant="outline" onClick={() => call('/api/arena/react', { take: false })} className="text-[10px]">
                  Skip<Countdown key={view.pending?.seconds_left} from={view.pending?.seconds_left ?? null} />
                </Button>
              </>
            ) : (
              <span className="text-sm text-[var(--dim)]">{name(view.pending.who)} decides on a reaction attack…</span>
            )}
          </div>
        )}
        {canWalk && prefs.pad && me && <WalkPad at={[me.x, me.y]} walk={view.walk} onStep={(to) => call('/api/arena/move', { who: actingAs, to })} />}
      </div>
      {/* The panel under the board holds the status and the hand. A roll draws over it (the dock), so the board never changes size. */}
      <div className="relative h-[15rem] shrink-0 overflow-hidden border-t-2 border-[var(--border)]">
        <div className="flex h-full flex-col [&>*]:h-full [&>*]:max-h-full">
          {hand && canWalk ? (
            <Hand key={hand.who} hand={hand} skin={skin} onSkin={flipSkin} status={status} onEnd={onEnd} selected={selected} onPick={pick} objects={view.props.filter((p) => p.kind !== 'item' && !isBlock(p.kind)).map((p) => ({ id: p.id, name: p.kind.replace(/_/g, ' ') }))} onTarget={act} onFocus={setFocusId} onImprovise={improvise} onCancel={() => setPicked(null)} />
          ) : (
            <div className="flex flex-col gap-2 overflow-y-auto bg-black/85 p-2 text-xs">
              {status && <CombatStatus c={status} />}
              {canWalk && handError ? (
                <p className="text-sm text-[var(--bad)]">Your actions did not load. {handError} Type what you do to the DM.</p>
              ) : (
                <p className="text-sm text-[var(--dim)]">{view.current ? `${name(view.current)} acts…` : 'Waiting…'}</p>
              )}
            </div>
          )}
        </div>
        <div ref={dockRef} className="absolute inset-0 z-10 overflow-hidden empty:hidden" />
      </div>
    </div>
  )
}
