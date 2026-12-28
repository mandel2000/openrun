import { dist, imperial, localizeUnits, perUnit, U } from './units'
import { useCallback, useEffect, useState } from 'react'
import { getLang, locale, t } from './i18n'

export type GStatus = {
  connected: boolean
  state?: 'disconnected' | 'connected' | 'reconnect_required' | 'unavailable'
  name?: string
  needs_mfa?: boolean
  error?: string
  last_sync?: string | null
  connector?: boolean // this server connects through Garmin's own page
  official?: boolean // this user is connected (or would connect) that way
  not_allowed?: ('activities' | 'health' | 'workouts')[]
  workouts?: { sent: number; pending: number; failed: number }
}

export type Step = {
  kind: 'warmup' | 'run' | 'recovery' | 'rest' | 'cooldown' | 'repeat'
  duration_type: 'distance' | 'time' | 'open'
  duration_value: number
  zone?: string | null
  pace_slow?: number | null
  pace_fast?: number | null
  hr_low?: number | null
  hr_high?: number | null
  repeat?: number
  steps?: Step[]
  note?: string
}

export type Workout = {
  id: number
  date: string
  week: number
  status: 'planned' | 'done' | 'skipped' | 'modified'
  activity_id?: number | null
  extra?: boolean
  race_id?: number
  garmin_workout_id?: string | null
  note?: string | null
  type: string
  title: string
  description: string
  steps: Step[]
  intensity: 'rest' | 'low' | 'moderate' | 'high'
  phase: string
  distance_km: number
  duration_min: number
  sport: 'running' | 'strength' | CrossSport
  exercises?: { name: string; sets: number; reps: string; rest_s: number; cue: string; load?: string }[]
  swapped_from?: string
}

export type CrossSport = 'bike' | 'elliptical' | 'swim' | 'aqua'
export const CROSS_LABEL: Record<CrossSport, string> = { bike: t('Bike'), elliptical: t('Elliptical'), swim: t('Swim'), aqua: t('Deep-water running') }
export const isCross = (sport: string): sport is CrossSport => sport in CROSS_LABEL
export const sportIcon = (sport: string) => (sport === 'strength' ? 'dumbbell' : sport === 'bike' || sport === 'elliptical' ? 'bike' : sport === 'swim' || sport === 'aqua' ? 'waves' : 'activity')

export type PlanWeek = {
  index: number
  start: string
  end: string
  done_km: number
  phase: string
  target_km: number
  planned_km: number
  vdot: number
  is_recovery: boolean
  low_intensity_pct: number
  workouts: Workout[]
}

export type PaceRange = { slow: number; fast: number; slow_fmt: string; fast_fmt: string }
export type Prediction = { seconds: number; time: string; pace: string }

export type Plan = {
  id: number
  name: string
  goal: string
  start_date: string
  race_date: string | null
  goal_time: string | null
  level?: string
  effort?: Effort
  vdot_start: number
  vdot_goal: number | null
  paces_start: Record<string, PaceRange | number>
  predictions_start: Record<string, Prediction>
  predictions_end: Record<string, Prediction>
  warnings: string[]
  weeks: PlanWeek[]
  days_per_week?: number
  run_days?: number[]
  long_run_day?: number
  strength_days?: number[] | null
  cross_days?: number[] | null
  cross_sport?: CrossSport | null
  max_weekly_km?: number | null
  hills?: boolean
}

export type Readiness = {
  status: 'green' | 'amber' | 'red' | 'unknown'
  reasons: string[]
  hrv_7d: number | null
  hrv_baseline: number | null
  swc_low: number | null
  swc_high: number | null
  score?: number | null
  components?: { key: string; label: string; score: number; value: string }[] | null
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: { 'Accept-Language': getLang() } }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { 'Accept-Language': getLang(), 'Content-Type': 'application/json' }
  }
  let r: Response
  try {
    r = await fetch(url, init)
    // the server is saturated and did nothing yet: try again a little later, not everyone at once
    for (let n = 0; n < 3 && r.status === 503 && method === 'GET' && r.headers.has('Retry-After'); n++) {
      await new Promise((ok) => setTimeout(ok, (1 + Math.random() * 2) * 1000 * (n + 1)))
      r = await fetch(url, init)
    }
  } catch {
    window.dispatchEvent(new CustomEvent('openrun:offline', { detail: true }))
    throw new Error(t('No connection. Try again when you are online.'))
  }
  // the service worker marks the answers it takes from the offline copy
  window.dispatchEvent(new CustomEvent('openrun:offline', { detail: r.headers.has('X-OpenRun-Offline') }))
  if (r.status === 401 && !url.startsWith('/api/auth')) window.dispatchEvent(new Event('openrun:auth'))
  if (!r.ok) {
    let msg = r.statusText
    try {
      msg = (await r.json()).detail ?? msg
    } catch {
      /* not json */
    }
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return localizeUnits(await r.json() as T)
}

// Last answer of each GET in this session: pages show it at once and refresh it in the background.
const seen = new Map<string, unknown>()
const flying = new Map<string, Promise<unknown>>()

/** Forget everything (another account signs in, or the session ended). */
export const clearCache = () => { seen.clear(); flying.clear() }
window.addEventListener('openrun:auth', clearCache)

function get<T>(u: string): Promise<T> {
  const same = flying.get(u) // two components asking for the same thing at once share one request
  if (same) return same as Promise<T>
  const p: Promise<T> = req<T>('GET', u)
    .then((d) => { if (flying.get(u) === p) seen.set(u, d); return d })
    .finally(() => { if (flying.get(u) === p) flying.delete(u) })
  flying.set(u, p)
  return p
}

/** Changes: a GET that left before this must not be shared with (or saved for) one made after it. */
async function send<T>(method: string, u: string, b?: unknown): Promise<T> {
  flying.clear()
  try { return await req<T>(method, u, b) } finally { flying.clear() }
}

export const api = {
  get,
  post: <T,>(u: string, b?: unknown) => send<T>('POST', u, b ?? {}),
  put: <T,>(u: string, b?: unknown) => send<T>('PUT', u, b),
  del: <T,>(u: string) => send<T>('DELETE', u),
}

/** How much a plan (or a swapped session) asks for. Paces are the same in the three modes. */
export type Effort = 'easy' | 'medium' | 'demanding'
export const EFFORT_LABEL: Record<Effort, string> = { easy: t('Gentle'), medium: t('Medium'), demanding: t('Demanding') }
export const EFFORTS = Object.entries(EFFORT_LABEL) as [Effort, string][]

/** Seconds per km → "5:30" per km or per mile; the suffix is `/${U.km}`. */
export const fmtPace = (s?: number | null) => {
  if (!s) return ''
  const r = Math.round(perUnit(s))
  return `${Math.floor(r / 60)}:${String(r % 60).padStart(2, '0')}`
}

export const ZONE_LABEL: Record<string, string> = {
  recovery: t('Recovery'), easy: t('Easy'), long: t('Long'), marathon: t('Marathon'), half: t('Half'),
  threshold: t('Threshold'), ten_k: '10K', five_k: '5K', interval: t('Intervals (I)'), repetition: t('Repetitions (R)'),
}

export const iso = (d: Date) => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000)
  return z.toISOString().slice(0, 10)
}

export const DAY_NAMES = [t('Mon'), t('Tue'), t('Wed'), t('Thu'), t('Fri'), t('Sat'), t('Sun')]

export const PHASE_LABEL: Record<string, string> = { base: t('Base'), build: t('Build'), peak: t('Peak'), taper: t('Taper'), race: t('Race'), recovery: t('Recovery') }
export const STATUS_LABEL: Record<string, string> = { planned: t('Planned'), done: t('Done'), skipped: t('Skipped'), modified: t('Adjusted') }
export const DIST_LABEL: Record<string, string> = { '1k': '1K', mile: t('Mile'), '5k': '5K', '10k': '10K', half: t('Half marathon'), marathon: t('Marathon') }

// Intensity zone tokens (index 0..6) per pace zone / workout type
const ZONE_LEVEL: Record<string, number> = {
  recovery: 1, easy: 2, long: 2, marathon: 3, half: 3, threshold: 4, ten_k: 4, five_k: 5, interval: 5, repetition: 6,
}
export const zoneLevel = (zone?: string | null) => (zone ? ZONE_LEVEL[zone] ?? 2 : 0)
export const zoneVar = (lvl: number) => `var(--z${lvl})`
// plain words for the intensity levels (instead of Z1…Z6)
export const LEVEL_LABEL = [t('Strength'), t('Very easy'), t('Easy'), t('Steady'), t('Hard'), t('Very hard'), t('Sprint')]
export const levelLabel = (lvl: number) => LEVEL_LABEL[lvl] ?? ''
const TYPE_LEVEL: Record<string, number> = {
  recovery: 1, easy: 2, long: 2, strides: 2, shakeout: 1, progression: 3, hills: 5, fartlek: 4, tempo: 4, threshold: 4, cruise: 4,
  vo2max: 5, intervals: 5, reps: 6, repetition: 6, race_pace: 4, race: 5, strength: 0,
}
export const workoutLevel = (w: Pick<Workout, 'type' | 'intensity' | 'sport'>) =>
  w.sport === 'strength' ? 0 : TYPE_LEVEL[w.type] ?? ({ low: 2, moderate: 4, high: 5, rest: 0 }[w.intensity] ?? 2)

export const fmtDate = (d: string, o: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' }) =>
  new Date(d + 'T12:00').toLocaleDateString(locale(), o)
export const fmtDur = (min: number) => {
  const m = Math.round(min)
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}′` : `${m}′`
}
export const daysBetween = (a: string, b: string) => Math.round((new Date(b + 'T12:00').getTime() - new Date(a + 'T12:00').getTime()) / 86400000)
export const addDays = (d: string, n: number) => iso(new Date(new Date(d + 'T12:00').getTime() + n * 86400000))
export const garminActivityUrl = (externalId?: string | null) =>
  externalId?.startsWith('garmin:') ? `https://connect.garmin.com/modern/activity/${externalId.slice(7)}` : null

export function useApi<T>(url: string | null) {
  const [got, setGot] = useState<{ url: string | null; data: T | null }>({ url: null, data: null })
  const saved = url ? (seen.get(url) as T | undefined) : undefined
  const data = got.url === url ? got.data : saved ?? got.data // another url: its last answer, else what was shown
  const setData = useCallback((d: T | null) => setGot({ url, data: d }), [url])
  const [loading, setLoading] = useState(!!url && !seen.has(url))
  const [error, setError] = useState<string | null>(null)
  const [nonce, setNonce] = useState(0)
  useEffect(() => {
    if (!url) return
    let live = true
    api.get<T>(url)
      .then((d) => { if (live) { setGot({ url, data: d }); setError(null) } })
      .catch((e) => { if (live) setError(e.message) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [url, nonce])
  const reload = useCallback(() => { setLoading(true); setNonce((n) => n + 1) }, [])
  return { data, loading, error, reload, setData }
}

export type Race = {
  id: number; name: string; date: string; distance_m: number | null; priority: 'A' | 'B' | 'C'; location: string | null
  url: string | null; source: string; external_id: string | null; goal_time_s: number | null; result_time_s: number | null
  notes: string | null; days_to_go: number; has_course?: boolean; strategy_target_s?: number | null
}
export const fmtTime = (s?: number | null) => {
  if (!s) return '–'
  const r = Math.round(s), h = Math.floor(r / 3600), m = Math.floor((r % 3600) / 60), sec = r % 60
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}` : `${m}:${String(sec).padStart(2, '0')}`
}
export const fmtKm = (m?: number | null) => (m ? `${+dist(m / 1000).toFixed(imperial || m % 1000 ? 1 : 0)} ${U.km}` : '')

export type LapRow = {
  i: number; type: string; step: number | null; distance_m: number; duration_s: number; elapsed_s?: number; pace: number | null
  avg_hr: number | null; max_hr: number | null; compliance: number | null; zone: string | null; kind: string | null
  target: [number, number] | null; status: 'ok' | 'fast' | 'slow' | null; dev_pct: number | null
}
export type Analysis = {
  laps: LapRow[]; n_work: number; verdict: 'too_easy' | 'too_hard' | 'on_target' | null; notes: string[]
  on_target_pct?: number; avg_dev_pct?: number; work_hr?: number | null; planned_id: number | null; planned_title: string | null
}
export const VERDICT: Record<string, [string, string]> = {
  too_easy: [t('Easier than planned'), 'chip-good'], on_target: [t('On target'), 'chip-accent'], too_hard: [t('Harder than planned'), 'chip-warn'],
}
export type Weather = { available?: false; temp: number; dew: number; rh: number; hour: number; pct: number; sum_f: number; too_hot: boolean; date: string }
