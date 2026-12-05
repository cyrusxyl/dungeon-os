// How the GL base layer paints a room, by site theme. Colours are hex; `pattern` 0 is laid stone (slab floor, brick wall),
// 1 is natural ground (noise). `light` points to the light; `sun` is its colour; `amb` is the share of light that is always there.

export interface GLLook {
  floor: [string, string]
  wall: [string, string]
  pattern: 0 | 1
  light: [number, number, number]
  sun: string
  amb: number
}

const WARM: [number, number, number] = [-0.45, 0.55, 0.7]
const MOON: [number, number, number] = [0.35, 0.45, 0.8]

export const GL_LOOKS: Record<string, GLLook> = {
  default: { floor: ['#5a5a64', '#6a6a74'], wall: ['#4a4a58', '#58586a'], pattern: 0, light: WARM, sun: '#ffe2b8', amb: 0.45 },
  forest: { floor: ['#4d7a34', '#5d8a3c'], wall: ['#2f5a2a', '#3c6d33'], pattern: 1, light: WARM, sun: '#fff1c8', amb: 0.5 },
  swamp: { floor: ['#3f5a3a', '#4c6a40'], wall: ['#2d4a2a', '#385a30'], pattern: 1, light: WARM, sun: '#e4f0c0', amb: 0.5 },
  shore: { floor: ['#c8b078', '#d6c08a'], wall: ['#b09a78', '#c4ad88'], pattern: 1, light: WARM, sun: '#fff4d8', amb: 0.5 },
  blight: { floor: ['#4a4640', '#5a544c'], wall: ['#2c2a30', '#3a363e'], pattern: 1, light: MOON, sun: '#b8c4ff', amb: 0.4 },
  crystal: { floor: ['#1a2a3a', '#22384a'], wall: ['#1e8a90', '#2aa0a8'], pattern: 1, light: MOON, sun: '#9ff0f0', amb: 0.5 },
  dungeon: { floor: ['#5a5a64', '#6a6a74'], wall: ['#4a4a58', '#58586a'], pattern: 0, light: WARM, sun: '#ffd9a0', amb: 0.42 },
  crypt: { floor: ['#4a4258', '#564c66'], wall: ['#3a3248', '#463c58'], pattern: 0, light: MOON, sun: '#c8b8ff', amb: 0.4 },
  sewer: { floor: ['#3e5a4a', '#4a6a56'], wall: ['#4a6a4e', '#587a5a'], pattern: 0, light: WARM, sun: '#d8f0c8', amb: 0.45 },
  volcano: { floor: ['#3a2a28', '#4a3430'], wall: ['#5a2a20', '#6c3424'], pattern: 1, light: WARM, sun: '#ff9a60', amb: 0.4 },
  mine: { floor: ['#6a5a44', '#7a6a50'], wall: ['#5a4a38', '#6a5842'], pattern: 1, light: WARM, sun: '#ffd098', amb: 0.42 },
  ice_cave: { floor: ['#6a8aa8', '#7a9ab8'], wall: ['#9ac0d8', '#b0d0e4'], pattern: 1, light: MOON, sun: '#d8f0ff', amb: 0.5 },
  temple: { floor: ['#b0a080', '#c0b090'], wall: ['#a89878', '#b8a888'], pattern: 0, light: WARM, sun: '#fff0cc', amb: 0.48 },
  lair: { floor: ['#3a4a2c', '#46562e'], wall: ['#5a4a2a', '#6a5832'], pattern: 1, light: WARM, sun: '#ffc888', amb: 0.4 },
  overgrown: { floor: ['#3a5a34', '#486a3c'], wall: ['#566a4a', '#64784e'], pattern: 0, light: WARM, sun: '#f0f0c0', amb: 0.46 },
}

export const glLookOf = (theme: string | null | undefined): GLLook => GL_LOOKS[theme ?? ''] ?? GL_LOOKS.default

export const HAZARD_COLORS: Record<'lava' | 'water', [string, string]> = {
  lava: ['#c43c10', '#ffa030'],
  water: ['#1f4f8a', '#4a8fc8'],
}

export function rgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16)
  return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]
}
