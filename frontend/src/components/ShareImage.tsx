import { useEffect, useMemo, useState } from 'react'
import { api, type Analysis } from '../api'
import { t } from '../i18n'
import { availableDesigns, renderShare, segmentsOf, type Design, type Format, type ShareData } from '../share'
import { Banner, Icon, Segmented, Skeleton } from '../ui'
import type { Detail } from './ActivityDetail'

const LABEL: Record<Design, string> = { summary: t('Summary'), map: t('Map'), reps: t('Reps'), splits: t('Km by km'), charts: t('Charts') }

type Result = { key: string; file?: File; url?: string; mapMissing?: boolean; error?: string }

export default function ShareImage({ activityId, title, laps, onBack }: { activityId: number; title: string; laps: boolean; onBack: () => void }) {
  const [data, setData] = useState<ShareData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [design, setDesign] = useState<Design>('summary')
  const [format, setFormat] = useState<Format>('post')
  const [hideEnds, setHideEnds] = useState(true)
  const [hr, setHr] = useState(true)
  const [rests, setRests] = useState(true)
  const [res, setRes] = useState<Result | null>(null)

  useEffect(() => {
    let live = true
    Promise.all([
      api.get<Detail>(`/api/activities/${activityId}/detail`),
      laps ? api.get<Analysis>(`/api/activities/${activityId}/analysis`).catch(() => null) : null, // no laps: no reps design
    ]).then(([detail, analysis]) => { if (live) setData({ title, detail, analysis }) }, (e) => { if (live) setErr((e as Error).message) })
    return () => { live = false }
  }, [activityId, title, laps])

  const key = `${design}-${format}-${hideEnds}-${hr}-${rests}`
  // The file is ready before "Share" is tapped: phones only open the share menu right after a tap.
  useEffect(() => {
    if (!data) return
    let live = true, url: string | undefined
    renderShare(data, { design, format, hideEnds, hr, rests }).then(({ blob, mapMissing }) => {
      if (!live) return
      url = URL.createObjectURL(blob)
      const file = new File([blob], `openrun-${data.detail.activity.date ?? activityId}-${design}.png`, { type: 'image/png' })
      setRes({ key, file, url, mapMissing })
    }).catch((e) => { if (live) setRes({ key, error: (e as Error).message }) })
    return () => { live = false; if (url) URL.revokeObjectURL(url) }
  }, [data, design, format, hideEnds, hr, rests, key, activityId])

  const designs = useMemo(() => (data ? availableDesigns(data) : []), [data])
  const ready = res?.key === key ? res : null
  const file = ready?.file
  const canShare = !!file && !!navigator.canShare?.({ files: [file] })

  const share = async () => {
    if (!file) return
    try { await navigator.share({ files: [file] }) } catch (e) {
      if ((e as Error).name !== 'AbortError') setErr((e as Error).message)
    }
  }

  const back = <button className="btn btn-ghost btn-sm" style={{ alignSelf: 'flex-start' }} onClick={onBack}><Icon name="chevronRight" size={16} className="flip" />{t('Back')}</button>
  if (!data) return <div className="stack">{back}{err ? <Banner tone="bad">{err}</Banner> : <Skeleton h={360} />}</div>
  const hasRests = segmentsOf(data.analysis).some((s) => s.kind === 'rest')
  const hasRoute = data.detail.coords.length > 1
  const showsRoute = hasRoute && (design === 'map' || design === 'summary')
  return (
    <div className="stack">
      {back}
      <div className="share-designs" role="group" aria-label={t('Design')}>
        {designs.map((d) => <button key={d} type="button" className="btn btn-sm" aria-pressed={d === design} onClick={() => setDesign(d)}>{LABEL[d]}</button>)}
      </div>
      <div className={`share-preview ${format}`}>
        {ready?.url ? <img src={ready.url} alt={t('Preview: {design}', { design: LABEL[design] })} /> : ready?.error ? <Banner tone="bad">{ready.error}</Banner> : <Skeleton h={360} />}
      </div>
      {ready?.mapMissing && <Banner>{t('The map could not be downloaded: only the route is shown.')}</Banner>}
      <Segmented label={t('Format')} value={format} onChange={setFormat} options={[['post', t('Post (4:5)')], ['story', t('Story (9:16)')]]} />
      {showsRoute && (
        <label className="share-opt"><input type="checkbox" checked={hideEnds} onChange={(e) => setHideEnds(e.target.checked)} />
          <span>{t('Hide start and finish')}<br /><span className="small muted">{t('Removes 200 m around each end, so your home doesn\'t show.')}</span></span></label>
      )}
      {design === 'reps' && hasRests && <label className="share-opt"><input type="checkbox" checked={rests} onChange={(e) => setRests(e.target.checked)} /><span>{t('Show recoveries')}</span></label>}
      {!!data.detail.activity.avg_hr && <label className="share-opt"><input type="checkbox" checked={hr} onChange={(e) => setHr(e.target.checked)} /><span>{t('Show heart rate')}</span></label>}
      {err && <Banner tone="bad">{err}</Banner>}
      <div className="actions">
        {canShare && <button className="btn btn-primary" onClick={share}><Icon name="share" size={18} />{t('Share')}</button>}
        {file && ready?.url
          ? <a className={`btn ${canShare ? '' : 'btn-primary'}`} href={ready.url} download={file.name}><Icon name="download" size={18} />{t('Save image')}</a>
          : <button className="btn" disabled><Icon name="download" size={18} />{t('Save image')}</button>}
      </div>
    </div>
  )
}
