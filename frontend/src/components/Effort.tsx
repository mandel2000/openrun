import { dist, U } from '../units'
import { useState } from 'react'
import { api, useApi } from '../api'
import { Banner } from '../ui'
import { t } from '../i18n'

// Perceived effort of a run (1-10, Foster's session RPE). Several sessions above the expected effort
// make the app propose a few lighter days; paces never change because of it.
type View = {
  ask: { id: number; date: string; name?: string; km: number } | null
  proposal: { id: number; n: number; reason: string } | null
  changed?: number
}
const WORDS = [t('Very easy'), t('Easy'), t('Comfortable'), t('Somewhat hard'), t('Tiring'), t('Tiring'), t('Very hard'), t('Very hard'), t('Almost all-out'), t('All-out')]

export function TenScale({ label, value, from = 1, words, onPick, disabled }: { label: string; value?: number | null; from?: number; words: [string, string]; onPick: (n: number) => void; disabled?: boolean }) {
  return (
    <div role="radiogroup" aria-label={label}>
      <div className="scale scale-10" style={{ ['--n' as string]: 11 - from }}>
        {Array.from({ length: 11 - from }, (_, i) => i + from).map((n) => (
          <button key={n} type="button" role="radio" aria-checked={value === n} disabled={disabled} className={`scale-btn${value === n ? ' on' : ''}`} onClick={() => onPick(n)}><b>{n}</b></button>
        ))}
      </div>
      <div className="row spread small muted" style={{ marginTop: 4 }}><span>{words[0]}</span><span>{words[1]}</span></div>
    </div>
  )
}

export function EffortScale({ activityId, value, onSaved }: { activityId: number; value?: number | null; onSaved?: (v: View) => void }) {
  const [v, setV] = useState(value ?? null)
  const [err, setErr] = useState<string | null>(null)
  const save = async (rpe: number) => {
    const prev = v
    setV(rpe)
    setErr(null)
    try { onSaved?.(await api.post<View>(`/api/activities/${activityId}/effort`, { rpe })) } catch (e) { setV(prev); setErr((e as Error).message) }
  }
  return (
    <div>
      <div className="row spread" style={{ marginBottom: 6 }}>
        <span className="micro">{t('How hard did it feel?')}</span>
        {v && <span className="small"><b>{v}/10</b> · {WORDS[v - 1]}</span>}
      </div>
      <TenScale label={t('How hard did it feel?')} value={v} words={[t('Very easy'), t('All-out')]} onPick={save} />
      {err && <div className="err small">{err}</div>}
    </div>
  )
}

export function EffortCard({ onChanged }: { onChanged: () => void }) {
  const { data, setData } = useApi<View>('/api/effort')
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (!data || (!data.ask && !data.proposal && !msg)) return null
  const answer = async (accept: boolean) => {
    setBusy(true)
    try {
      const r = await api.post<View>('/api/effort/proposal', { accept })
      setData(r)
      if (accept) { setMsg(t('Done: {n} sessions made lighter. Your paces stay the same.', { n: r.changed ?? 0 })); onChanged() }
    } catch (e) { setMsg(`Error: ${(e as Error).message}`) } finally { setBusy(false) }
  }
  return (
    <div className="card">
      {data.ask && (
        <>
          <div className="small text-2" style={{ marginBottom: 8 }}>{data.ask.name || t('Running')} · {dist(data.ask.km)} {U.km}</div>
          <EffortScale key={data.ask.id} activityId={data.ask.id} onSaved={(r) => { setData(r); if (!r.proposal) setMsg(t('Saved. It helps to adjust your plan.')) }} />
        </>
      )}
      {data.proposal && (
        <div className="proposal" style={data.ask ? undefined : { marginTop: 0 }}>
          <div className="small">{data.proposal.reason}</div>
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => answer(true)}>{t('Lighten 4 days')}</button>
            <button className="btn btn-sm" disabled={busy} onClick={() => answer(false)}>{t('Keep the plan')}</button>
          </div>
        </div>
      )}
      {msg && <div style={{ marginTop: data.ask || data.proposal ? 10 : 0 }}><Banner tone={msg.startsWith('Error') ? 'bad' : 'ok'}>{msg}</Banner></div>}
    </div>
  )
}
