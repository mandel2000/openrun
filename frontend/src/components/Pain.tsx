import { useState } from 'react'
import { api, CROSS_LABEL, fmtDate, useApi, type CrossSport } from '../api'
import { Banner, Icon } from '../ui'
import { TenScale } from './Effort'
import { t } from '../i18n'

// Pain tracking: the app lightens or stops running and brings it back step by step
// (see backend training/feedback.py for the rules and their sources).
type View = {
  active: boolean; area: string; area_name: string; level: number; limp: boolean; days: number; since: string
  action: 'stop' | 'easy' | 'return' | 'watch'; asked_today: boolean; notes: string[]; changed?: number; cleared?: boolean
  next_return: { id: number; date: string; title: string } | null; race: { name: string; date: string } | null
}
const AREAS: [string, string][] = [['foot', t('Foot')], ['ankle', t('Ankle')], ['achilles', t('Achilles')], ['calf', t('Calf')], ['shin', t('Shin')], ['knee', t('Knee')],
  ['hamstring', t('Hamstring')], ['quad', t('Thigh')], ['hip', t('Hip / glute')], ['back', t('Lower back')], ['other', t('Other')]]
const STATE = { stop: t('No running'), easy: t('Easy running only'), return: t('Progressive return'), watch: t('Keeping an eye on it') }
const day = (d: string) => fmtDate(d, { weekday: 'long', day: 'numeric', month: 'short' })

export default function PainCard({ onChanged }: { onChanged: () => void }) {
  const { data, setData } = useApi<View>('/api/pain')
  const [open, setOpen] = useState(false)
  const [area, setArea] = useState<string | null>(null)
  const [level, setLevel] = useState<number | null>(null)
  const [limp, setLimp] = useState(false)
  const [cross, setCross] = useState<CrossSport | ''>('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  if (!data) return null
  const on = data.active
  const theArea = area ?? (on ? data.area : null)
  const form = open || (on && !data.asked_today)
  const stops = limp || (level != null && (level > 5 || (on && data.action === 'stop' && level > 2)))
  const send = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const r = await api.post<View>('/api/pain', { area: theArea, level, limp, cross: stops && cross ? cross : null })
      setData(r); setOpen(false); setLevel(null); setLimp(false); setArea(null)
      setMsg(r.cleared ? t('Great, no pain: back to your plan.') : r.changed ? t('Plan adjusted: {n} sessions changed.', { n: r.changed }) : null)
      onChanged()
    } catch (e) { setMsg(`Error: ${(e as Error).message}`) } finally { setBusy(false) }
  }
  if (!on && !form) return (
    <div className="pain-ask">
      <button className="btn btn-ghost btn-sm" onClick={() => { setMsg(null); setOpen(true) }}><Icon name="alert" size={16} />{t('Something hurts')}</button>
      {msg && <Banner tone={msg.startsWith('Error') ? 'bad' : 'ok'}>{msg}</Banner>}
    </div>
  )
  return (
    <div className="card">
      <div className="card-head">
        <span className="micro">{on ? `${t('Pain')}: ${data.area_name}` : t('What hurts?')}</span>
        {on ? <span className={`chip ${data.action === 'stop' ? 'chip-bad' : 'chip-warn'}`}>{STATE[data.action]}</span>
          : <button className="btn btn-ghost btn-icon btn-sm" aria-label={t('Close')} onClick={() => setOpen(false)}><Icon name="x" size={16} /></button>}
      </div>
      {on && (
        <div className="stack" style={{ gap: 8 }}>
          <div className="small muted">{t('{level}/10 at the last check · since {date}', { level: data.level, date: day(data.since) })}</div>
          {data.notes.map((n) => <p key={n} className="small text-2" style={{ marginBottom: 0 }}>{n}</p>)}
          {data.next_return && <div className="small"><b>{t('Next')}:</b> {data.next_return.title} · {day(data.next_return.date)}</div>}
          {data.race && <div className="small text-2">{t('{name} is on {date}. The race is still in your plan: only run it if you can train without pain before it.', { name: data.race.name, date: day(data.race.date) })}</div>}
        </div>
      )}
      {form ? (
        <div className="stack" style={{ gap: 12, marginTop: on ? 14 : 0 }}>
          {!on && (
            <div className="chips-pick" role="radiogroup" aria-label={t('What hurts?')}>
              {AREAS.map(([k, l]) => <button key={k} type="button" role="radio" aria-checked={theArea === k} className={`chip${theArea === k ? ' chip-accent' : ' chip-outline'}`} onClick={() => setArea(k)}>{l}</button>)}
            </div>
          )}
          <div>
            <div className="micro" style={{ marginBottom: 6 }}>{on && data.action === 'stop' ? t('How much does it hurt when walking today?') : on ? t('How is it today?') : t('How much does it hurt when running?')}</div>
            <TenScale label={t('Pain, 0 to 10')} from={0} value={level} words={[t('None'), t('Unbearable')]} onPick={setLevel} />
          </div>
          <label className="row small" style={{ gap: 8, flexWrap: 'nowrap' }}><input type="checkbox" checked={limp} onChange={(e) => setLimp(e.target.checked)} />{t('It makes me limp or changes how I run')}</label>
          {stops && (
            <label className="field">{t('Meanwhile, instead of running')}
              <select value={cross} onChange={(e) => setCross(e.target.value as CrossSport | '')}>
                <option value="">{t('Rest')}</option>
                {Object.entries(CROSS_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
          )}
          <div className="row">
            <button className="btn btn-primary btn-sm" disabled={busy || level == null || !theArea} onClick={send}>{on ? t('Update') : t('Adjust my plan')}</button>
            {on && open && data.asked_today && <button className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>{t('Cancel')}</button>}
          </div>
          {!on && <p className="small muted" style={{ margin: 0 }}>{t('This is general guidance, not a diagnosis. If you are worried, see a professional.')}</p>}
        </div>
      ) : <button className="btn btn-sm" style={{ marginTop: 12 }} onClick={() => setOpen(true)}>{t('It has changed')}</button>}
      {msg && <div style={{ marginTop: 10 }}><Banner tone={msg.startsWith('Error') ? 'bad' : 'ok'}>{msg}</Banner></div>}
    </div>
  )
}
