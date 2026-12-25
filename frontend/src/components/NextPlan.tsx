import { lazy, Suspense, useState } from 'react'
import { api, DIST_LABEL, fmtDate, useApi, type Plan } from '../api'
import { Icon, Sheet, Skeleton } from '../ui'
import { t } from '../i18n'

const PlanForm = lazy(() => import('../pages/PlanPage').then((m) => ({ default: m.PlanForm }))) // only when it is needed

// The plan is over: show the result and prepare the next one, with recovery weeks first after a race.
type Next = { over: false } | {
  over: true; name: string; goal: string; end: string; result: { time_s: number; time: string; activity_id: number } | null
  recovery_from: string | null; start_date: string; weekly_km: number | null; longest_km: number | null
  races: { id: number; name: string; date: string; distance_m: number }[]
}
const goalFor = (m: number) => (m <= 7500 ? '5k' : m <= 15500 ? '10k' : m <= 30000 ? 'half' : 'marathon')

export default function NextPlanCard({ onCreated }: { onCreated: () => void }) {
  const { data } = useApi<Next>('/api/plan/next')
  const [form, setForm] = useState<Record<string, unknown> | null>(null)
  const [busy, setBusy] = useState(false)
  if (!data?.over) return null
  const open = async (race?: { date: string; distance_m: number }) => {
    setBusy(true)
    const plan = await api.get<Plan | null>('/api/plan').catch(() => null)
    const { planPrefs } = await import('../pages/PlanPage')
    setBusy(false)
    setForm({
      ...planPrefs(plan), goal_time: '', start_date: data.start_date, recovery_from: data.recovery_from ?? '',
      ...(data.weekly_km ? { current_weekly_km: data.weekly_km } : {}), ...(data.longest_km ? { longest_recent_run_km: data.longest_km } : {}),
      ...(data.result ? { recent_race_distance: data.goal, recent_race_time: data.result.time } : {}),
      race_date: race?.date ?? '', goal: race ? goalFor(race.distance_m) : data.goal,
    })
  }
  return (
    <div className="card">
      <div className="micro">{t('Plan finished')}</div>
      <h2 style={{ marginTop: 4 }}>{data.result ? `${DIST_LABEL[data.goal] ?? data.goal}: ${data.result.time} 🎉` : data.name}</h2>
      <p className="text-2" style={{ margin: '6px 0 12px' }}>{data.recovery_from
        ? t('First recover, then build again. I can prepare both: easy weeks from {date} and your next plan right after.', { date: fmtDate(data.start_date, { weekday: 'long', day: 'numeric', month: 'long' }) })
        : t('Ready for the next one? I start from what you are running now.')}</p>
      <div className="stack" style={{ gap: 8 }}>
        {data.races.map((r) => (
          <button key={r.id} className="list-row next-up" disabled={busy} onClick={() => open(r)}>
            <Icon name="flag" size={18} />
            <div className="grow"><div className="title">{r.name}</div><div className="meta">{fmtDate(r.date, { day: 'numeric', month: 'long', year: 'numeric' })} · {(r.distance_m / 1000).toFixed(r.distance_m % 1000 ? 1 : 0)} km</div></div>
            <Icon name="chevronRight" size={16} />
          </button>
        ))}
        <div><button className="btn btn-primary" disabled={busy} onClick={() => open()}>{t('Prepare the next plan')}</button></div>
      </div>
      {form && <Sheet title={t('New plan')} onClose={() => setForm(null)}><Suspense fallback={<Skeleton h={320} />}><PlanForm bare initial={form} onCreated={() => { setForm(null); onCreated() }} /></Suspense></Sheet>}
    </div>
  )
}
