// The GL base layer: floor and walls of a room, drawn once with WebGL2 into the same `Base` that `buildBase` makes.
// Props and sprites stay in the depth-sorted `Thing` list. The cut walls come back as rims, as in `buildBase`.
// If WebGL is missing, lost, or too slow, `buildBaseGL` gives nothing and the caller draws the 2D base.
// See docs/design/atlas.md, "GL base layer".

import { isCut, S, wallDepth, type Base, type Geometry, type Rim } from './iso.ts'
import { glLookOf, HAZARD_COLORS, rgb, type GLLook } from './glLooks.ts'
import { meshOf, rimOutline, STRIDE, type Mesh } from './glMesh.ts'

/** A base that takes longer than this (ms) turns the GL base off for the rest of the session: that device is too slow. */
export const BUDGET_MS = 400

const VERT = `#version 300 es
in vec2 aPos; in vec3 aUvz; in vec4 aMat;
uniform vec2 uSize;
out vec3 vUvz; out vec4 vMat;
void main() {
  vUvz = aUvz; vMat = aMat;
  gl_Position = vec4(aPos.x / uSize.x * 2.0 - 1.0, 1.0 - aPos.y / uSize.y * 2.0, 0.0, 1.0);
}`

// vMat: x dim, y tint (0 plain, 1 hazard, 2 door), z ao, w kind (0 floor, 1 top, 2 left face, 3 right face).
const FRAG = `#version 300 es
precision highp float;
in vec3 vUvz; in vec4 vMat;
uniform vec3 uFloorA, uFloorB, uWallA, uWallB, uLight, uSun, uHazA, uHazB;
uniform float uPattern, uAmb;
out vec4 outColor;
float h21(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float vn(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y);
}
float fbm(vec2 p) { return 0.5 * vn(p) + 0.3 * vn(p * 2.1 + 3.7) + 0.2 * vn(p * 4.3 + 9.1); }
void main() {
  float kind = vMat.w;
  vec3 col;
  vec3 n = vec3(0.0, 0.0, 1.0);
  if (kind < 0.5) {
    vec2 p = vUvz.xy;
    col = mix(uFloorA, uFloorB, fbm(p * 3.0));
    if (uPattern < 0.5) {
      vec2 f = fract(p);
      float edge = min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y));
      col *= mix(0.74, 1.0, smoothstep(0.0, 0.07, edge)) * (0.92 + 0.16 * h21(floor(p)));
    } else {
      col *= 0.9 + 0.2 * vn(p * 9.0);
    }
    if (vMat.y > 1.5) col = mix(col, vec3(0.78, 0.68, 0.5), 0.4);
    if (vMat.y > 0.5 && vMat.y < 1.5) col = mix(uHazA, uHazB, fbm(p * 5.0 + vec2(0.0, 1.7)));
  } else {
    vec2 p = kind < 1.5 ? vUvz.xy : vec2(vUvz.x, vUvz.z);
    if (kind > 1.5) { n = kind < 2.5 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0); }
    if (uPattern < 0.5) {
      vec2 b = kind < 1.5 ? p * 3.0 : vec2(p.x * 3.0, p.y / 8.0);
      b.x += 0.5 * mod(floor(b.y), 2.0);
      vec2 f = fract(b);
      float mortar = clamp(step(f.x, 0.07) + step(f.y, 0.14), 0.0, 1.0);
      col = mix(uWallA, uWallB, h21(floor(b)));
      col = mix(col, col * 0.55, mortar);
    } else {
      col = mix(uWallA, uWallB, fbm(kind < 1.5 ? p * 4.0 : vec2(p.x * 3.0, p.y / 14.0)));
    }
    if (kind < 1.5) col *= 1.12;
  }
  float diff = max(dot(n, normalize(uLight)), 0.0);
  col *= (uAmb + (1.0 - uAmb) * diff) * uSun * (1.0 - vMat.z * 0.6);
  col = mix(col, vec3(8.0, 6.0, 14.0) / 255.0, 0.62 * vMat.x);
  outColor = vec4(col, 1.0);
}`

interface State {
  canvas: HTMLCanvasElement
  gl: WebGL2RenderingContext
  buffer: WebGLBuffer
  uniforms: Record<string, WebGLUniformLocation | null>
}

let state: State | null = null
let unsupported = false
let tooSlow = false

/** True when the GL base is on and may work: WebGL2 was not refused and the last base was fast enough. */
export const glWorks = (): boolean => !unsupported && !tooSlow

function compile(gl: WebGL2RenderingContext, type: number, src: string): WebGLShader | null {
  const s = gl.createShader(type)
  if (!s) return null
  gl.shaderSource(s, src)
  gl.compileShader(s)
  if (gl.getShaderParameter(s, gl.COMPILE_STATUS)) return s
  console.warn('GL base: shader did not compile', gl.getShaderInfoLog(s))
  return null
}

/** One context for the whole page: a browser allows only a few, and a remount must not make another. */
function open(make: () => HTMLCanvasElement): State | null {
  if (state && !state.gl.isContextLost()) return state
  state = null
  const canvas = make()
  const gl = canvas.getContext('webgl2', { antialias: true, alpha: true, premultipliedAlpha: true }) as WebGL2RenderingContext | null
  if (!gl) {
    unsupported = true
    return null
  }
  canvas.addEventListener('webglcontextlost', (e) => {
    e.preventDefault()
    state = null // the next base opens a new context; this one falls back to 2D
  })
  const vs = compile(gl, gl.VERTEX_SHADER, VERT)
  const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG)
  const prog = gl.createProgram()
  if (!vs || !fs || !prog) {
    unsupported = true
    return null
  }
  gl.attachShader(prog, vs)
  gl.attachShader(prog, fs)
  gl.linkProgram(prog)
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    console.warn('GL base: program did not link', gl.getProgramInfoLog(prog))
    unsupported = true
    return null
  }
  gl.useProgram(prog)
  const buffer = gl.createBuffer()
  if (!buffer) return null
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  const at = (name: string, size: number, offset: number) => {
    const loc = gl.getAttribLocation(prog, name)
    gl.enableVertexAttribArray(loc)
    gl.vertexAttribPointer(loc, size, gl.FLOAT, false, STRIDE * 4, offset * 4)
  }
  at('aPos', 2, 0)
  at('aUvz', 3, 2)
  at('aMat', 4, 5)
  const names = ['uSize', 'uFloorA', 'uFloorB', 'uWallA', 'uWallB', 'uLight', 'uSun', 'uHazA', 'uHazB', 'uPattern', 'uAmb']
  state = { canvas, gl, buffer, uniforms: Object.fromEntries(names.map((n) => [n, gl.getUniformLocation(prog, n)])) }
  return state
}

function paint(st: State, mesh: Mesh, g: Geometry, look: GLLook, hazard: 'lava' | 'water'): void {
  const { gl, uniforms: u } = st
  gl.viewport(0, 0, st.canvas.width, st.canvas.height)
  gl.clearColor(0, 0, 0, 0)
  gl.clear(gl.COLOR_BUFFER_BIT)
  if (!mesh.vertices) return
  gl.uniform2f(u.uSize, g.width, g.height)
  gl.uniform3fv(u.uFloorA, rgb(look.floor[0]))
  gl.uniform3fv(u.uFloorB, rgb(look.floor[1]))
  gl.uniform3fv(u.uWallA, rgb(look.wall[0]))
  gl.uniform3fv(u.uWallB, rgb(look.wall[1]))
  gl.uniform3fv(u.uLight, look.light)
  gl.uniform3fv(u.uSun, rgb(look.sun))
  gl.uniform3fv(u.uHazA, rgb(HAZARD_COLORS[hazard][0]))
  gl.uniform3fv(u.uHazB, rgb(HAZARD_COLORS[hazard][1]))
  gl.uniform1f(u.uPattern, look.pattern)
  gl.uniform1f(u.uAmb, look.amb)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(mesh.data), gl.STREAM_DRAW)
  gl.drawArrays(gl.TRIANGLES, 0, mesh.vertices)
}

export interface GLOptions {
  /** The site theme: it picks the look. */
  theme?: string | null
  hazard: 'lava' | 'water'
  dim?: (x: number, y: number) => boolean
  /** Draw at the logical size, not twice it (a phone). */
  coarse?: boolean
}

/** A copy of what the GL canvas shows, into a 2D canvas of the size of a `Base`. */
function copy(from: HTMLCanvasElement, to: HTMLCanvasElement): void {
  const ctx = to.getContext('2d')!
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(from, 0, 0, to.width, to.height)
}

/**
 * The base of a room drawn with WebGL, or null. Null means: use the 2D base. `make` is for a check.
 */
export function buildBaseGL(g: Geometry, grid: string[], opts: GLOptions, make = () => document.createElement('canvas')): Base | null {
  if (!glWorks()) return null
  const t0 = performance.now()
  const st = open(make)
  if (!st) return null
  const { base, rims } = meshOf(g, grid, { dim: opts.dim })
  const look = glLookOf(opts.theme)
  const scale = opts.coarse ? 1 : S
  st.canvas.width = g.width * scale
  st.canvas.height = g.height * scale
  const draw = (mesh: Mesh) => {
    const out = make()
    out.width = g.width * S
    out.height = g.height * S
    paint(st, mesh, g, look, opts.hazard)
    if (st.gl.isContextLost()) return null
    copy(st.canvas, out)
    return out
  }
  const canvas = draw(base)
  const layer = rims.vertices ? draw(rims) : null
  if (!canvas || (rims.vertices && !layer)) return null
  if (performance.now() - t0 > BUDGET_MS) tooSlow = true
  // One rim is the part of the rim layer inside the hexagon of its block, so the rims still draw in depth order with the units.
  const list: Rim[] = []
  if (layer) {
    for (let y = 0; y < g.h; y++) {
      for (let x = 0; x < g.w; x++) {
        if (grid[y]?.[x] !== '#' || !isCut(grid, x, y)) continue
        const poly = rimOutline(g, grid, x, y)
        list.push({
          x,
          y,
          depth: wallDepth(x, y, true),
          draw: (ctx) => {
            ctx.save()
            ctx.setTransform(1, 0, 0, 1, 0, 0)
            ctx.beginPath()
            poly.forEach(([px, py], k) => (k ? ctx.lineTo(px * S, py * S) : ctx.moveTo(px * S, py * S)))
            ctx.closePath()
            ctx.clip()
            ctx.drawImage(layer, 0, 0)
            ctx.restore()
          },
        })
      }
    }
  }
  return { canvas, rims: list }
}
