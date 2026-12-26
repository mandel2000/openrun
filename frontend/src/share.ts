import { dist, elev, imperial, U, UNIT_M } from './units'
import { fmtDate, fmtPace, fmtTime, zoneLevel, type Analysis } from './api'
import type { Detail } from './components/ActivityDetail'
import { locale, t } from './i18n'
import { smooth } from './streams'

// Shareable pictures of a run (Strava, stories…), drawn on a canvas in the browser: nothing is
// uploaded anywhere. Every design works on a 1080 px wide canvas.
export type Design = 'summary' | 'map' | 'reps' | 'splits' | 'charts'
export type Format = 'post' | 'story'
export type ShareData = { title: string; detail: Detail; analysis: Analysis | null }
export type ShareOptions = { design: Design; format: Format; hideEnds: boolean; hr: boolean; rests: boolean }

type Ctx = CanvasRenderingContext2D
type Box = { x: number; y: number; w: number; h: number }
type LatLon = [number, number]
type Row = { label: string; pace: number; hr: number | null; color: string }

const W = 1080
const M = 72 // side margin
const HIDE_M = 200 // metres hidden around each end of the route
const C = { bg: '#0B0D10', panel: '#1C2027', text: '#F2F4F7', text2: '#B8BFCA', muted: '#8B93A0', accent: '#2DD4BF', hr: '#FF6B6B', ele: '#9AA3AF' }
const ZONE = ['#9AA3AF', '#7DB9E8', '#3CB371', '#F2C230', '#F28C28', '#E5484D', '#A23CD6']
const HARD = new Set(['marathon', 'half', 'threshold', 'ten_k', 'five_k', 'interval', 'repetition'])

const font = (size: number, weight = 700) => `${weight} ${size}px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif`
const num = (v: number, digits = 0) => v.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits })

/* ---------- data ---------- */

type Segment = { kind: 'rep' | 'rest' | 'easy'; step: number | null; type: string; m: number; s: number; pace: number; hr: number | null; zone: string | null; run: boolean }

/** The whole session in order: easy blocks, fast repeats and recoveries. [] when it had no repeats
 * (automatic 1 km laps don't count). */
export function segmentsOf(a: Analysis | null): Segment[] {
  const segs: Segment[] = []
  for (const l of a?.laps ?? []) {
    const isRest = l.type === 'REST' || l.type === 'RECOVERY' || l.kind === 'recovery' || l.kind === 'rest'
    const s = isRest ? l.elapsed_s ?? l.duration_s : l.duration_s
    if (s < 5 && l.distance_m < 30) continue // leftover lap from pressing stop
    const prev = segs[segs.length - 1]
    if (prev && l.step != null && prev.step === l.step) { // automatic laps inside one step
      prev.hr = prev.hr && l.avg_hr ? (prev.hr * prev.s + l.avg_hr * s) / (prev.s + s) : prev.hr ?? l.avg_hr
      prev.m += l.distance_m
      prev.s += s
    } else segs.push({ kind: isRest ? 'rest' : 'easy', step: l.step, type: l.type, m: l.distance_m, s, pace: 0, hr: l.avg_hr, zone: l.zone, run: l.kind === 'run' })
  }
  for (const x of segs) x.pace = x.m >= 20 ? x.s / (x.m / 1000) : Infinity
  const moving = segs.filter((x) => x.kind !== 'rest' && x.pace < Infinity)
  const planned = moving.filter((x) => x.run && x.zone && HARD.has(x.zone))
  // without a plan, a repeat is an active lap with a recovery next to it
  const free = segs.filter((x, i) => moving.includes(x) && (x.type === 'ACTIVE' || x.type === 'INTERVAL') && !(x.zone && !HARD.has(x.zone))
    && (segs[i - 1]?.kind === 'rest' || segs[i + 1]?.kind === 'rest'))
  const reps = planned.length > 1 ? planned : free
  if (reps.length < 2) return []
  for (const x of reps) x.kind = 'rep'
  return segs
}

const fmtSecs = (s: number) => (s < 60 ? `${s}″` : s % 60 ? fmtTime(s) : `${s / 60}′`)
const fmtMetres = (m: number) => (imperial && m === 1600 ? '1 mi' : m >= 1000 ? `${num(m / 1000, m % 1000 ? 1 : 0)} km` : `${m} m`)

/** Size of a repeat as it was planned, "20″" or "1 km", or null when they are not alike. */
function repSize(reps: Segment[]): string | null {
  // round value shared by every rep and how far off they are; the closest of time and distance wins
  const alike = (v: number[], step: number, slack: number) => {
    const near = Math.max(1, Math.round(v.reduce((x, y) => x + y, 0) / v.length / step)) * step
    return { near, off: Math.max(...v.map((x) => Math.max(0, Math.abs(x - near) - slack) / near)) }
  }
  const secs = reps.map((r) => r.s)
  const time = alike(secs, Math.min(...secs) < 60 ? 5 : 15, 1), dist = alike(reps.map((r) => r.m), 100, 0)
  if (Math.min(time.off, dist.off) > 0.02) return null
  return dist.off <= time.off ? fmtMetres(dist.near) : fmtSecs(time.near)
}

/** "6 × 1 km", "8 × 1′", "7 reps" or "3 blocks", from what the repeats have in common. */
function repsHeading(reps: Segment[]): string {
  const n = reps.length
  if (new Set(reps.map((r) => r.zone)).size > 1) return t('{n} blocks', { n }) // progression runs and mixed sessions
  const size = repSize(reps)
  return size ? `${n} × ${size}` : t('{n} reps', { n })
}

export function availableDesigns(d: ShareData): Design[] {
  const s = d.detail.streams
  const out: Design[] = ['summary']
  if (d.detail.coords.length > 1) out.push('map')
  if (segmentsOf(d.analysis).length) out.push('reps')
  if (d.detail.splits.length > 1) out.push('splits')
  if (s.d?.length && s.speed?.length) out.push('charts')
  return out
}

function metres(a: LatLon, b: LatLon) {
  return Math.hypot(a[0] - b[0], (a[1] - b[1]) * Math.cos((a[0] * Math.PI) / 180)) * 111320
}

/** Route in pieces, without anything within `HIDE_M` of the start or finish (also when it passes by
 * again halfway), so a home address is not given away. */
export function hideRouteEnds(c: LatLon[]): LatLon[][] {
  const out: LatLon[][] = []
  let cur: LatLon[] = []
  for (const p of c) {
    if (metres(p, c[0]) > HIDE_M && metres(p, c[c.length - 1]) > HIDE_M) cur.push(p)
    else if (cur.length) { out.push(cur); cur = [] }
  }
  if (cur.length) out.push(cur)
  return out.filter((x) => x.length > 1)
}

/* ---------- drawing helpers ---------- */

function text(ctx: Ctx, s: string, x: number, y: number, size: number, color: string, weight = 700, align: CanvasTextAlign = 'left') {
  ctx.font = font(size, weight)
  ctx.fillStyle = color
  ctx.textAlign = align
  ctx.fillText(s, x, y)
  return ctx.measureText(s).width
}

/** Value with a smaller unit; the whole shrinks to fit `max`. */
function valueUnit(ctx: Ctx, v: string, unit: string, x: number, y: number, size: number, max: number, color = C.text) {
  const width = (k: number) => {
    ctx.font = font(size * k)
    const a = ctx.measureText(v).width
    ctx.font = font(size * k * 0.5, 600)
    return a + (unit ? size * k * 0.14 + ctx.measureText(unit).width : 0)
  }
  const k = Math.min(1, max / width(1))
  const w = text(ctx, v, x, y, size * k, color)
  if (unit) text(ctx, unit, x + w + size * k * 0.14, y, size * k * 0.5, C.text2, 600)
}

function wrap(ctx: Ctx, s: string, max: number, lines: number): string[] {
  const out: string[] = []
  let cur = ''
  const words = s.split(/\s+/)
  for (let i = 0; i < words.length; i++) {
    const next = cur ? `${cur} ${words[i]}` : words[i]
    if (!cur || ctx.measureText(next).width <= max) { cur = next; continue }
    out.push(cur)
    cur = words[i]
    if (out.length === lines - 1) { cur = words.slice(i).join(' '); break }
  }
  out.push(cur)
  return out.map((l) => {
    if (ctx.measureText(l).width <= max) return l
    while (l && ctx.measureText(`${l}…`).width > max) l = l.slice(0, -1)
    return `${l.trimEnd()}…`
  })
}

function rounded(ctx: Ctx, b: Box, r: number, color: string) {
  ctx.beginPath()
  ctx.roundRect(b.x, b.y, b.w, b.h, Math.min(r, b.w / 2, b.h / 2))
  ctx.fillStyle = color
  ctx.fill()
}

function header(ctx: Ctx, d: ShareData, y: number): number {
  const a = d.detail.activity
  // Garmin's brand rules: shared images name the source of the data next to the title
  const garmin = a.source === 'garmin' || a.external_id?.startsWith('garmin:')
  if (a.date) text(ctx, fmtDate(a.date, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) + (garmin ? ` · Garmin${a.device ? ` ${a.device}` : ''}` : ''), M, y + 30, 32, C.text2, 600)
  ctx.font = font(56)
  const lines = wrap(ctx, d.title, W - 2 * M, 2)
  lines.forEach((l, i) => text(ctx, l, M, y + 104 + i * 66, 56, C.text))
  return y + 104 + (lines.length - 1) * 66 + 24
}

function footer(ctx: Ctx, bottom: number) {
  const s = 44, y = bottom - s, k = s / 512
  rounded(ctx, { x: M, y, w: s, h: s }, 10, '#0E9F8E')
  ctx.beginPath()
  ctx.roundRect(M + 112 * k, y + 152 * k, 288 * k, 208 * k, 104 * k)
  ctx.strokeStyle = '#fff'
  ctx.lineWidth = 36 * k
  ctx.stroke()
  ctx.beginPath()
  ctx.arc(M + 356 * k, y + 196 * k, 34 * k, 0, Math.PI * 2)
  ctx.fillStyle = '#fff'
  ctx.fill()
  text(ctx, 'OpenRun', M + s + 16, bottom - 11, 32, C.text, 700)
}

type Stat = [label: string, value: string, unit: string]

function stats(d: ShareData, o: ShareOptions, distance: boolean): Stat[] {
  const a = d.detail.activity
  const out: Stat[] = []
  if (distance && a.distance_m) out.push([t('Distance'), num(dist(a.distance_m / 1000, 2), 2), U.km])
  if (a.duration_s) out.push([t('Time'), fmtTime(a.duration_s), ''])
  if (a.distance_m && a.duration_s) out.push([t('Avg pace'), fmtPace(a.duration_s / (a.distance_m / 1000)), `/${U.km}`])
  if (a.elevation_gain != null) out.push([t('Elevation gain'), num(elev(a.elevation_gain)), U.m])
  if (o.hr && a.avg_hr) out.push([t('Avg HR'), num(a.avg_hr), t('bpm')])
  if (a.avg_cadence) out.push([t('Cadence'), num(a.avg_cadence), t('spm')])
  return out
}

function statGrid(ctx: Ctx, items: Stat[], x: number, y: number, w: number, cols: number, size: number) {
  const cell = w / cols
  items.forEach(([label, v, unit], i) => {
    const cx = x + (i % cols) * cell, cy = y + Math.floor(i / cols) * size * 2.3
    text(ctx, label, cx, cy + 28, 28, C.text2, 600)
    valueUnit(ctx, v, unit, cx, cy + 28 + size * 1.1, size, cell - 24)
  })
}

function strokeRoute(ctx: Ctx, lines: [number, number][][], width: number, casing: string | null) {
  ctx.beginPath()
  for (const pts of lines) pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
  ctx.lineJoin = ctx.lineCap = 'round'
  if (casing) { ctx.strokeStyle = casing; ctx.lineWidth = width + 8; ctx.stroke() }
  ctx.strokeStyle = C.accent
  ctx.lineWidth = width
  ctx.stroke()
}

/* Web Mercator, in units of the whole world */
const mercX = (lon: number) => (lon + 180) / 360
const mercY = (lat: number) => (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2

/** Scale and offset that centre the route in `b`. `px` is the width of the world in pixels. */
function fit(route: LatLon[][], b: Box, maxPx = Infinity) {
  const coords = route.flat()
  const xs = coords.map((c) => mercX(c[1])), ys = coords.map((c) => mercY(c[0]))
  const min = (v: number[]) => v.reduce((a, x) => Math.min(a, x), Infinity), max = (v: number[]) => v.reduce((a, x) => Math.max(a, x), -Infinity)
  const x0 = min(xs), x1 = max(xs), y0 = min(ys), y1 = max(ys)
  const px = Math.min(b.w / Math.max(x1 - x0, 1e-9), b.h / Math.max(y1 - y0, 1e-9), maxPx)
  const ox = b.x + b.w / 2 - ((x0 + x1) / 2) * px, oy = b.y + b.h / 2 - ((y0 + y1) / 2) * px
  return { px, ox, oy, lines: route.map((l) => l.map((c): [number, number] => [mercX(c[1]) * px + ox, mercY(c[0]) * px + oy])) }
}

/* ---------- designs ---------- */

function drawSummary(ctx: Ctx, d: ShareData, o: ShareOptions, area: Box, route: LatLon[][]) {
  const y = header(ctx, d, area.y)
  const a = d.detail.activity
  const bottom = area.y + area.h
  if (a.distance_m) valueUnit(ctx, num(dist(a.distance_m / 1000, 2), 2), U.km, M - 8, y + 220, 240, W - 2 * M)
  const items = stats(d, o, !a.distance_m)
  const rows = Math.ceil(items.length / 3)
  const gridY = bottom - rows * 72 * 2.3 + 40
  statGrid(ctx, items, M, gridY, W - 2 * M, 3, 72)
  const mid = { x: M + 20, y: y + 290, w: W - 2 * M - 40, h: gridY - y - 350 }
  if (route.length) strokeRoute(ctx, fit(route, mid).lines, 12, null)
  else {
    const p = paceSeries(d)
    if (p) areaChart(ctx, p.x, p.y, mid, C.accent, true)
  }
}

function drawMapOverlay(ctx: Ctx, d: ShareData, o: ShareOptions, H: number, area: Box) {
  const shade = (y0: number, y1: number, from: number, to: number) => {
    const g = ctx.createLinearGradient(0, y0, 0, y1)
    g.addColorStop(0, `rgba(11,13,16,${from})`)
    g.addColorStop(1, `rgba(11,13,16,${to})`)
    ctx.fillStyle = g
    ctx.fillRect(0, y0, W, y1 - y0)
  }
  shade(0, area.y + 270, 0.95, 0)
  const top = area.y + area.h - 190
  shade(top - 160, top, 0, 0.93)
  ctx.fillStyle = 'rgba(11,13,16,.93)'
  ctx.fillRect(0, top, W, H - top)
  header(ctx, d, area.y)
  statGrid(ctx, stats(d, o, true).slice(0, 4), M, top + 20, W - 2 * M, 4, 62)
}

/** Dark version of the map: light greys become dark blue greys (canvas filters don't exist in Safari). */
function darken(ctx: Ctx, w: number, h: number) {
  const img = ctx.getImageData(0, 0, w, h), p = img.data
  for (let i = 0; i < p.length; i += 4) {
    const l = 255 - (0.3 * p[i] + 0.59 * p[i + 1] + 0.11 * p[i + 2]) // inverted lightness
    const v = Math.min(255, 20 + l * 0.95)
    p[i] = v * 0.9
    p[i + 1] = v * 0.97
    p[i + 2] = v * 1.06
  }
  ctx.putImageData(img, 0, 0)
}

const loadTile = (url: string) => new Promise<HTMLImageElement | null>((done) => {
  const img = new Image()
  const timer = setTimeout(() => done(null), 8000)
  img.crossOrigin = 'anonymous'
  img.referrerPolicy = 'strict-origin-when-cross-origin' // OpenStreetMap asks apps to identify themselves
  img.onload = () => { clearTimeout(timer); done(img) }
  img.onerror = () => { clearTimeout(timer); done(null) }
  img.src = url
})

/** Base map and route. Returns false when no map tile could be loaded. */
async function drawMap(ctx: Ctx, route: LatLon[][], H: number, area: Box): Promise<boolean> {
  const b = { x: M, y: area.y + 230, w: W - 2 * M, h: area.h - 230 - 270 }
  const f = fit(route, b, 256 * 2 ** 17)
  const z = Math.max(1, Math.floor(Math.log2(f.px / 256))) // round down: fewer tiles, readable labels
  const n = 2 ** z, size = f.px / n
  const jobs: Promise<{ img: HTMLImageElement | null; x: number; y: number }>[] = []
  for (let ty = Math.max(0, Math.floor(-f.oy / size)); ty < n && ty * size + f.oy < H; ty++)
    for (let tx = Math.max(0, Math.floor(-f.ox / size)); tx < n && tx * size + f.ox < W; tx++)
      jobs.push(loadTile(`https://tile.openstreetmap.org/${z}/${tx}/${ty}.png`).then((img) => ({ img, x: tx * size + f.ox, y: ty * size + f.oy })))
  const tiles = await Promise.all(jobs)
  ctx.fillStyle = '#F2EFE9' // OSM land colour, also behind a missing tile
  ctx.fillRect(0, 0, W, H)
  for (const { img, x, y } of tiles) if (img) ctx.drawImage(img, Math.floor(x), Math.floor(y), Math.ceil(size) + 1, Math.ceil(size) + 1)
  darken(ctx, W, H)
  strokeRoute(ctx, f.lines, 11, 'rgba(11,13,16,.75)')
  return tiles.some((x) => x.img)
}

/** Rows of label, pace bar, pace and heart rate; two columns when there are many. */
function drawRows(ctx: Ctx, rows: Row[], b: Box, showHr: boolean, head: string) {
  const slowest = Math.max(...rows.map((r) => (r.pace < Infinity ? r.pace : 0)))
  const cols = b.h / rows.length < 46 ? 2 : 1
  const per = Math.ceil(rows.length / cols), gap = 56
  const w = (b.w - gap * (cols - 1)) / cols
  const h = Math.min(104, (b.h - 44) / per)
  let size = Math.min(40, h * 0.62)
  const hr = showHr && rows.some((r) => r.hr)
  const best = Math.min(...rows.map((r) => r.pace))
  const measure = () => {
    ctx.font = font(size)
    const labelW = Math.max(...rows.map((r) => ctx.measureText(r.label).width), 40) + 24
    const paceW = ctx.measureText('00:00').width + 20, hrW = hr ? ctx.measureText('000').width + 28 : 0
    return { labelW, paceW, hrW, track: w - labelW - paceW - hrW }
  }
  let m = measure()
  const bars = m.track >= 70 // long sessions: no room for bars, a colour mark next to the label instead
  while (!bars && m.track < 20 && size > 16) { size -= 1; m = measure() }
  const { labelW, hrW, track } = m
  for (let c = 0; c < cols; c++) {
    const x = b.x + c * (w + gap)
    text(ctx, head, x, b.y + 26, 26, C.text2, 600)
    text(ctx, t('Pace'), x + w - hrW, b.y + 26, 26, C.text2, 600, 'right')
    if (hr) text(ctx, t('HR'), x + w, b.y + 26, 26, C.text2, 600, 'right')
  }
  rows.forEach((r, i) => {
    const x = b.x + Math.floor(i / per) * (w + gap), y = b.y + 44 + (i % per) * h
    const base = y + h / 2 + size * 0.36
    // fixed scale (10 % slower = bar 30 % shorter), so even reps look even
    // …and plain speed when easy running or walking is on the list too
    const share = slowest > best * 1.3 ? Math.max(0.04, best / r.pace) : Math.max(0.12, 1 - 3 * (1 - best / r.pace))
    text(ctx, r.label, bars ? x : x + 20, base, size, C.text2, 600)
    if (bars) rounded(ctx, { x: x + labelW, y: y + h * 0.19, w: Math.max(8, track * share), h: h * 0.62 }, 8, r.color)
    else rounded(ctx, { x, y: y + h * 0.15, w: 8, h: h * 0.7 }, 4, r.color)
    text(ctx, r.pace < 1200 ? fmtPace(r.pace) : '–', x + w - hrW, base, size, C.text, 700, 'right')
    if (hr && r.hr) text(ctx, num(r.hr), x + w, base, size, C.hr, 600, 'right')
  })
}

function drawReps(ctx: Ctx, d: ShareData, o: ShareOptions, area: Box) {
  const y = header(ctx, d, area.y)
  const segs = segmentsOf(d.analysis), reps = segs.filter((r) => r.kind === 'rep')
  const metres = reps.reduce((s, r) => s + r.m, 0), secs = reps.reduce((s, r) => s + r.s, 0)
  const withHr = reps.filter((r) => r.hr)
  valueUnit(ctx, repsHeading(reps), '', M - 4, y + 130, 130, W - 2 * M, C.accent)
  const items: Stat[] = [[t('Avg pace'), fmtPace(secs / (metres / 1000)), `/${U.km}`], [t('Fastest'), fmtPace(Math.min(...reps.map((r) => r.pace))), `/${U.km}`]]
  if (o.hr && withHr.length) items.push([t('Avg HR'), num(withHr.reduce((s, r) => s + r.hr!, 0) / withHr.length), t('bpm')])
  else items.push([t('Fast distance'), num(dist(metres / 1000), 1), U.km])
  statGrid(ctx, items, M, y + 170, W - 2 * M, 3, 64)
  const top = y + 340
  const size = repSize(reps)
  const label = (r: Segment) => {
    if (r.kind === 'rest') return `${t('Rest')} ${fmtSecs(Math.max(5, Math.round(r.s / 5) * 5))}`
    if (r.kind === 'rep') return `${reps.indexOf(r) + 1} · ${size ?? repSize([r]) ?? (r.m >= 1000 ? `${num(r.m / 1000, 2)} km` : fmtSecs(Math.round(r.s)))}`
    const name = r.type === 'WARMUP' ? t('Warm-up') : r.type === 'COOLDOWN' ? t('Cool-down') : t('Easy')
    return `${name} ${r.m >= 950 ? `${num(dist(r.m / 1000), 1)} ${U.km}` : fmtMetres(Math.round(r.m / 10) * 10)}`
  }
  drawRows(ctx, segs.filter((r) => o.rests || r.kind !== 'rest').map((r) => ({
    label: label(r), pace: r.pace, hr: r.hr, color: r.kind === 'rest' ? '#3A414D' : r.zone ? ZONE[zoneLevel(r.zone)] : r.kind === 'rep' ? C.accent : ZONE[2],
  })), { x: M, y: top, w: W - 2 * M, h: area.y + area.h - top }, o.hr, t('Part'))
}

function drawSplits(ctx: Ctx, d: ShareData, o: ShareOptions, area: Box) {
  const y = header(ctx, d, area.y)
  statGrid(ctx, stats(d, o, true).slice(0, 3), M, y + 20, W - 2 * M, 3, 72)
  const top = y + 205
  const rows = d.detail.splits.filter((s) => s.pace_s && s.distance_m >= 100)
  const full = rows.filter((s) => s.distance_m >= 0.95 * UNIT_M)
  const best = Math.min(...(full.length ? full : rows).map((s) => s.pace_s!))
  drawRows(ctx, rows.map((s) => ({
    label: s.distance_m < 0.95 * UNIT_M ? num(s.distance_m / UNIT_M, 2) : `${s.km}`, pace: s.pace_s!, hr: s.hr,
    color: s.pace_s === best ? C.accent : '#1B7F74',
  })), { x: M, y: top, w: W - 2 * M, h: area.y + area.h - top }, o.hr, U.km)
}

type Series = { x: number[]; y: (number | null)[] }

function paceSeries(d: ShareData): Series | null {
  const s = d.detail.streams
  if (!s.d?.length || !s.speed?.length) return null
  // plotted as speed so faster is higher; axis labels are paces
  return { x: s.d.map((v) => v ?? 0), y: smooth(s.speed, 6).map((v) => (v && v > 1.2 ? v : null)) }
}

/** Filled line chart; returns the drawn range. */
function areaChart(ctx: Ctx, x: number[], y: (number | null)[], b: Box, color: string, fill: boolean): [number, number] {
  const vals = y.filter((v): v is number => v != null)
  const lo = vals.reduce((a, v) => Math.min(a, v), Infinity), hi = vals.reduce((a, v) => Math.max(a, v), -Infinity)
  const end = x.reduce((a, v) => Math.max(a, v), 1)
  const pts = x.flatMap((v, i): [number, number][] => (y[i] == null ? [] : [[b.x + (v / end) * b.w, b.y + b.h - ((y[i]! - lo) / Math.max(hi - lo, 1e-6)) * b.h * 0.92]]))
  if (pts.length < 2) return [lo, hi]
  const path = () => { ctx.beginPath(); pts.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py))) }
  if (fill) {
    path()
    ctx.lineTo(pts[pts.length - 1][0], b.y + b.h)
    ctx.lineTo(pts[0][0], b.y + b.h)
    ctx.closePath()
    ctx.globalAlpha = 0.18
    ctx.fillStyle = color
    ctx.fill()
    ctx.globalAlpha = 1
  }
  path()
  ctx.strokeStyle = color
  ctx.lineWidth = 5
  ctx.lineJoin = 'round'
  ctx.stroke()
  return [lo, hi]
}

function drawCharts(ctx: Ctx, d: ShareData, o: ShareOptions, area: Box) {
  const y = header(ctx, d, area.y)
  const s = d.detail.streams, a = d.detail.activity
  statGrid(ctx, stats(d, o, true).slice(0, 3), M, y + 20, W - 2 * M, 3, 72)
  const pace = paceSeries(d)
  const panels: { label: string; note: string; y: (number | null)[]; color: string; fmt: (v: number) => string }[] = []
  if (pace) panels.push({ label: t('Pace'), note: a.distance_m && a.duration_s ? `${fmtPace(a.duration_s / (a.distance_m / 1000))} /${U.km}` : '', y: pace.y, color: C.accent, fmt: (v) => fmtPace(1000 / v) })
  if (o.hr && s.hr?.some(Boolean)) panels.push({ label: t('Heart rate'), note: a.avg_hr ? `${num(a.avg_hr)} ${t('bpm')}` : '', y: s.hr.map((v) => v || null), color: C.hr, fmt: (v) => num(v) })
  if (s.ele?.some((v) => v != null)) panels.push({ label: t('Elevation'), note: a.elevation_gain != null ? `↑ ${num(elev(a.elevation_gain))} ${U.m}` : '', y: s.ele, color: C.ele, fmt: (v) => `${num(elev(v))} ${U.m}` })
  const x = s.d!.map((v) => v ?? 0), end = x.reduce((m, v) => Math.max(m, v), 0) / UNIT_M
  const top = y + 215, axis = 44, h = (area.y + area.h - top - axis) / panels.length
  const left = M + 110, w = W - M - left
  panels.forEach((p, i) => {
    const py = top + i * h
    text(ctx, p.label, M, py + 30, 30, C.text, 600)
    text(ctx, p.note, W - M, py + 30, 30, p.color, 700, 'right')
    const box = { x: left, y: py + 48, w, h: h - 72 }
    const [lo, hi] = areaChart(ctx, x, p.y, box, p.color, true)
    text(ctx, p.fmt(hi), left - 16, box.y + box.h * 0.08 + 14, 24, C.muted, 600, 'right')
    text(ctx, p.fmt(lo), left - 16, box.y + box.h, 24, C.muted, 600, 'right')
  })
  const step = [1, 2, 5, 10, 20].find((v) => end / v <= 8) ?? 50
  for (let k = step; k <= end; k += step) text(ctx, `${k}`, left + (k / end) * w, area.y + area.h - 8, 24, C.muted, 600, 'center')
  text(ctx, U.km, left - 16, area.y + area.h - 8, 24, C.muted, 600, 'right')
}

/** Draws the picture. `mapMissing` is true when the base map could not be downloaded. */
export async function renderShare(d: ShareData, o: ShareOptions): Promise<{ blob: Blob; mapMissing: boolean }> {
  const H = o.format === 'story' ? 1920 : 1350
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d', { willReadFrequently: o.design === 'map' })
  if (!ctx) throw new Error(t('This browser cannot create the image.'))
  ctx.fillStyle = C.bg
  ctx.fillRect(0, 0, W, H)
  // stories are covered by the app's own buttons at the top and bottom
  const pad = o.format === 'story' ? 220 : 64
  const bottom = H - pad
  const area: Box = { x: M, y: pad, w: W - 2 * M, h: bottom - 44 - 44 - pad } // above the footer
  const { coords } = d.detail
  const route = o.hideEnds ? hideRouteEnds(coords) : coords.length > 1 ? [coords] : []
  let mapMissing = false
  if (o.design === 'map') {
    if (!route.length) throw new Error(t('The route is too short to hide its start and finish.'))
    mapMissing = !(await drawMap(ctx, route, H, area))
    drawMapOverlay(ctx, d, o, H, area)
    if (!mapMissing) text(ctx, '© OpenStreetMap contributors', W - M, bottom - 12, 24, C.text2, 500, 'right')
  } else if (o.design === 'reps') drawReps(ctx, d, o, area)
  else if (o.design === 'splits') drawSplits(ctx, d, o, area)
  else if (o.design === 'charts') drawCharts(ctx, d, o, area)
  else drawSummary(ctx, d, o, area, route)
  footer(ctx, bottom)
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/png'))
  if (!blob) throw new Error(t('This browser cannot create the image.'))
  return { blob, mapMissing }
}
