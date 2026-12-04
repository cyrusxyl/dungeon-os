// The server folds the stage events (stage/state.py) and sends the whole
// state after each change; the client only renders it.
import { useEffect, useRef, useState } from 'react'

import { read, write } from '@/lib/local'

/** True when a key press belongs to whatever has focus: inputs, the console, and every button. */
export function focusOwnsKeys(e: KeyboardEvent): boolean {
  return Boolean((e.target as HTMLElement).closest?.('input, textarea, select, button, a, [role=button], .xterm'))
}

/** True when the focus is a place to type text: arrows and letters belong to it. */
export function focusTakesText(e: KeyboardEvent): boolean {
  return Boolean((e.target as HTMLElement).closest?.('input, textarea, select, [contenteditable], .xterm'))
}

/**
 * JSON from a URL, fetched again when `version` changes. Undefined while the
 * first fetch runs; null when the server has nothing (or no URL).
 */
export function useJson<T>(url: string | null, version: number | string = 0): T | null | undefined {
  const [data, setData] = useState<{ url: string; value: T | null }>()
  useEffect(() => {
    if (!url) return
    let live = true
    fetch(url)
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((value) => live && setData({ url, value }))
    return () => {
      live = false
    }
  }, [url, version])
  if (!url) return null
  return data?.url === url ? data.value : undefined
}

/** The largest whole-number scale at which a w x h picture fits the element. */
export function useIntegerScale(ref: React.RefObject<HTMLDivElement | null>, w: number, h: number): number {
  const [scale, setScale] = useState(2)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setScale(Math.max(1, Math.floor(Math.min(width / w, height / h))))
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref, w, h])
  return scale
}

/**
 * The scale at which a w x h picture fits the element: in half steps from 1 up, and in 5% steps below 1 (a room
 * in the isometric view is wider than a phone).
 */
export function useFitScale(ref: React.RefObject<HTMLDivElement | null>, w: number, h: number): number {
  const [scale, setScale] = useState(1)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      const fit = Math.min(width / w, height / h)
      setScale(fit >= 1 ? Math.floor(fit * 4) / 4 : Math.max(0.2, Math.floor(fit * 20) / 20))
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref, w, h])
  return scale
}

/** Display name from the actor file, e.g. "Sister Gareth"; the id until it loads. */
export function useActorName(id: string | undefined, version = 0): string {
  const data = useJson<{ name: string }>(id ? `/api/actor/${encodeURIComponent(id)}` : null, version)
  return data?.name ?? (id ? titleCase(id) : '')
}

export type Position = 'left' | 'center' | 'right' | 'far-left' | 'far-right'

/** The ring under an actor's feet: party and ally green, neutral yellow, hostile red. */
export type Side = 'party' | 'ally' | 'neutral' | 'bystander' | 'hostile'

export interface StoryLine {
  seq: number
  type: 'narrate' | 'say' | 'pc_say'
  text: string
  actor?: string
  emotion?: string
  mood?: string
}

export interface Notice {
  who: string
  lines: string[]
  id: number
}

/** One seat: a player at a character. `sid` is a public id for the device; the device token never leaves it. */
export interface Seat {
  who: string
  player: string
  sid: string
  away: boolean
  mode: 'skip' | 'companion' | 'roll'
}

export interface StageState {
  seq: number
  scene: string | null
  actors: Record<string, { position?: Position; emotion?: string; side?: Side; on?: string; cell?: [number, number]; facing?: 'down' | 'left' | 'right' | 'up'; walk?: string; down?: boolean }>
  log: StoryLine[]
  /** `who` set: the choices are for one player character (the server sends them to that player only). */
  choices: { options: string[]; seq: number; who?: string } | null
  dm: { status: 'starting' | 'busy' | 'idle' | 'waiting' | 'exited'; reason?: string; message?: string }
  dm_log: string[]
  versions: Record<string, number>
  rolls: Roll[]
  /** The DM asked a player character for a check or a save: the roll window waits for the player. */
  roll_request: RollRequest | null
  /** The roll failed and the character has inspiration: reroll or keep it. */
  reroll_offer: RerollOffer | null
  explore: string | null
  /** The id of the fight on a board (stage/arena.py), or null. The board replaces the scene and the site until the fight ends. */
  arena: string | null
  /** Combat settings the host can change during play: seconds to answer a reaction (0: no limit), and the DM's one beat for each round. */
  combat_settings: { reaction_seconds: number; round_summary: boolean }
  place: { map: string; place: string } | null
  creating: boolean
  party_mode: 'create' | 'premade'
  activity?: string[]
  /** The `sid` of the host's device, once there is one. */
  host: string | null
  seats: Seat[]
  /** The `sid` of each device that has the creator open. */
  creators: string[]
  /** The creator phase is the first party: only the host starts the adventure. */
  new_party: boolean
  /** The story line the players read now (the furthest of the seated devices); null until one reports. */
  shown_seq: number | null
  /** The log of rolls and combat lines, oldest first. */
  feed: { seq: number; text: string }[]
  /** What this device's characters gained or lost. `id` is unique, so a toast shows once. */
  notices: Notice[]
  /** Whispers from the DM to this device's characters. */
  private: { who: string; text: string; seq: number }[]
  /** The DM waits for answers: `who` is `all` or one character id. Names only, never the answers. */
  awaiting: { who: string; waiting: string[]; answered: string[] } | null}

/** One creature's roll in the roll window: the d20s, the tiles that add to it, and how it came out. */
export interface RollEntry {
  who: string
  name: string
  d20: number[]
  /** Index in `d20` of the die that counts. */
  kept: number
  mode: 'normal' | 'advantage' | 'disadvantage'
  mods: { label: string; value: number }[]
  bonus: { label: string; die: string; faces: number[]; value: number }[]
  total: number
  outcome: 'success' | 'fail' | 'hit' | 'miss' | 'crit' | 'fumble' | null
}

export interface RollDetail {
  kind: 'check' | 'save' | 'attack' | 'death'
  title: string
  subtitle: string
  /** Only when the players may see it (a hidden DC or a monster's AC is left out). */
  target?: { label: string; value: number }
  rolls: RollEntry[]
  /** An attack: who swung at whom (ids), so the board can show the blow when the window closes. */
  attacker?: string
  defender?: string
  /** A shove or an area spell: what floats over each creature it touched when the window closes (Pushed, Prone, Holds; a number, Saved), by id. */
  blows?: Record<string, string>
  damage?: { type: string; expr: string; faces: number[]; /** One entry per die type, so the tray can draw the right dice. Absent in old rolls. */ groups?: { die: string; faces: number[] }[]; total: number }[]
}

export interface RollRequest {
  who: string
  name: string
  kind: 'check' | 'save'
  title: string
  subtitle: string
  dc?: number
  hide?: boolean
  /** What the roll is for (Hide, Shove): the DM reads it with the result. */
  note?: string
  mods: { label: string; value: number }[]
  seq: number
}

/** A failed roll the server holds while the player decides whether to spend inspiration (the DM has not heard it yet). */
export interface RerollOffer {
  who: string
  what: string
  name?: string
  left: number
  seq: number
}

export interface Roll {
  expr: string
  total: number
  dice: { die: string; faces: number[] }[]
  /** Absent for a plain `uv run roll`: the window then shows only the dice. */
  detail?: RollDetail
  seq: number
}

/** This browser's private token. It tells the server which device asks; there is no password. */
let device: string | undefined
export function deviceId(): string {
  if (!device) {
    device = read('dungeon-device') ?? undefined
    if (!device) {
      device = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
      write('dungeon-device', device)
    }
  }
  return device
}

/** The header every request to the server carries, so it knows which device asks. */
export const deviceHeaders = () => ({ 'X-Device': deviceId() })

function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}${path}`
}

/** Live stage state from /ws, with automatic reconnect. */
export function useStage(onNoGame: () => void): { state: StageState | null; campaign: string; connected: boolean } {
  const [state, setState] = useState<StageState | null>(null)
  const [campaign, setCampaign] = useState('')
  const [connected, setConnected] = useState(false)
  const retry = useRef(0)

  useEffect(() => {
    let ws: WebSocket | null = null
    let closed = false
    let timer: number | undefined

    const connect = () => {
      ws = new WebSocket(wsUrl(`/ws?d=${deviceId()}`))
      ws.onopen = () => {
        retry.current = 0
        setConnected(true)
      }
      ws.onmessage = (msg) => {
        const data = JSON.parse(msg.data)
        if (data.kind === 'snapshot') {
          setState(data.state)
          setCampaign(data.campaign)
        }
      }
      ws.onclose = async () => {
        setConnected(false)
        if (closed) return
        // The game may have ended (quit from another tab): then go to the menu.
        try {
          const menu = await (await fetch('/api/menu')).json()
          if (!menu.game) return onNoGame()
        } catch {
          /* server restarting: retry below */
        }
        retry.current = Math.min(retry.current + 1, 6)
        timer = window.setTimeout(connect, 300 * 2 ** retry.current)
      }
    }
    connect()
    return () => {
      closed = true
      window.clearTimeout(timer)
      ws?.close()
    }
  }, [])

  return { state, campaign, connected }
}

export function wsPtyUrl(): string {
  return wsUrl(`/ws/pty?d=${deviceId()}`)
}

/** POST as JSON: the server refuses any other POST (see LocalOnly in stage/server.py). */
export function postJson(url: string, body: unknown = {}): Promise<Response> {
  return fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...deviceHeaders() },
    body: JSON.stringify(body),
  })
}

/** GET and parse the JSON reply. Null when the request fails or the reply is not ok. */
export async function getJson<T>(url: string): Promise<T | null> {
  try {
    const r = await fetch(url)
    return r.ok ? ((await r.json()) as T) : null
  } catch {
    return null
  }
}

/** A line for the DM. `choice`: a click on one of the DM's offered choices (never a spoken line). `asHost` is a host control (End session): the DM gets it untagged. */
export async function sendInput(text: string, opts: { who?: string; asHost?: boolean; whisper?: boolean; choice?: boolean } = {}): Promise<Response> {
  return postJson('/api/input', { text, who: opts.who, as_host: opts.asHost, whisper: opts.whisper, choice: opts.choice })
}

export function titleCase(id: string): string {
  return id
    .split('#')[0]
    .split(/[-_]/)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ')
}
