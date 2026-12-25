// Kilometres or miles. The API always speaks metric (metres, seconds per km, kg, °C); numbers are
// converted here, when they are shown or typed. Fixed for the page's lifetime, like the language.
// Repeats keep their metres and kilometres (6 × 1 km), as on a track.

export type Units = 'metric' | 'imperial'
const KEY = 'units'
const MILE = 1.609344

const saved = (): Units => {
  try { return localStorage.getItem(KEY) === 'imperial' ? 'imperial' : 'metric' } catch { return 'metric' }
}
let units: Units = saved()
export const getUnits = () => units
export const imperial = units === 'imperial'

/** Persist the units and reload, so everything already on screen is drawn again. */
export function setUnits(u: Units) {
  if (u === units) return
  units = u
  try { localStorage.setItem(KEY, u) } catch { return }
  window.location.reload()
}

/** First guess for a new account: miles only where people run in miles. */
export function guessUnits(): Units {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone ?? ''
  return navigator.language === 'en-US' && /^(America|US)\/|^Pacific\/Honolulu/.test(zone) ? 'imperial' : 'metric'
}

/** Unit names. */
export const U = imperial ? { km: 'mi', m: 'ft', kg: 'lb', deg: '°F' } : { km: 'km', m: 'm', kg: 'kg', deg: '°C' }
/** Metres in the unit used for distances: also the length of a split. */
export const UNIT_M = imperial ? MILE * 1000 : 1000

const round = (v: number, digits: number) => +v.toFixed(digits)
/** Kilometres → the user's unit. Metric values pass untouched. */
export const dist = (km: number, digits = 1) => (imperial ? round(km / MILE, digits) : km)
/** What the user typed as a distance → km. */
export const toKm = (v: number) => (imperial ? round(v * MILE, 3) : v)
/** Metres of climb or altitude. */
export const elev = (m: number) => (imperial ? Math.round(m / 0.3048) : m)
export const temp = (c: number) => (imperial ? c * 1.8 + 32 : c)
export const weight = (kg: number) => (imperial ? Math.round(kg / 0.45359237) : kg)
export const toKg = (v: number) => (imperial ? round(v * 0.45359237, 1) : v)
/** Seconds per km → seconds per unit. */
export const perUnit = (s: number) => (imperial ? s * MILE : s)

const clock = (s: number) => { const r = Math.round(s); return `${Math.floor(r / 60)}:${String(r % 60).padStart(2, '0')}` }
/** "5:30" per km, already written by the server. */
export const paceText = (s?: string | null) => (imperial && s ? s.replace(/(\d{1,2}):(\d\d)/g, (_, m, x) => clock((+m * 60 + +x) * MILE)) : s ?? '')

const PACE = /(\d{1,2}:\d\d(?:\s?[–-]\s?\d{1,2}:\d\d)?)(\s?)\/km\b/g
const DIST = /(×\s?)?(\d+(?:[.,]\d+)?)((?:\s?[–-]\s?)(\d+(?:[.,]\d+)?))?(\s?)km\b(?!\/h)/g
const conv = (n: string) => {
  const v = +n.replace(',', '.') / MILE
  const s = String(round(v, v >= 20 ? 0 : 1))
  return n.includes(',') ? s.replace('.', ',') : s
}

/** Rewrites the distances and paces inside a sentence: "8 km at 5:30/km" → "5 mi at 8:51/mi". */
export function unitText(s: string): string {
  if (!imperial) return s
  return s
    .replace(PACE, (_, p, sp) => `${paceText(p)}${sp}/mi`)
    .replace(DIST, (all, times, a, range, b, sp) => (times ? all : `${conv(a)}${range ? range.replace(b, conv(b)) : ''}${sp}mi`))
}

/** The same for the app's own labels, where the unit also appears alone: "Distance (km)". */
export function unitLabel(s: string): string {
  if (!imperial) return s
  return unitText(s)
    .replace(/\bkm([ -])by\1km\b/gi, (m, sep) => `${m[0] === 'K' ? 'Mile' : 'mile'}${sep}by${sep}mile`)
    .replace(/\bkm a km\b/gi, (m) => `${m[0] === 'K' ? 'Milla' : 'milla'} a milla`)
    .replace(/\{?\bkm\b/gi, (m) => (m[0] === '{' ? m : m[0] === 'K' ? 'Mi' : 'mi')) // {km} is a placeholder
    .replace(/\(kg\)/g, '(lb)').replace(/°C/g, '°F')
}

// Sentences the server writes in km. Names and chat messages are the user's own: left as they are.
const TEXT_KEYS = new Set(['title', 'description', 'note', 'notes', 'reason', 'reasons', 'warnings', 'changes', 'tips', 'fuel', 'from', 'to', 'summary', 'comment'])

/** Converts, in place, the sentences of an API answer. Numbers stay metric. */
export function localizeUnits<T>(x: T): T {
  if (!imperial || !x || typeof x !== 'object') return x
  const o = x as Record<string, unknown>
  for (const k of Object.keys(o)) {
    const v = o[k]
    if (TEXT_KEYS.has(k) && typeof v === 'string') { if (!v.startsWith('🏁')) o[k] = unitText(v) }
    else if (TEXT_KEYS.has(k) && Array.isArray(v)) o[k] = v.map((e) => (typeof e === 'string' ? unitText(e) : localizeUnits(e)))
    else if (v && typeof v === 'object' && k !== 'streams' && k !== 'coords') localizeUnits(v)
  }
  return x
}
