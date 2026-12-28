import { useState } from 'react'
import { api, useApi } from '../api'
import { t } from '../i18n'

// One-off notice about an improvement; the server says who still has to see it.
export default function NewsCard({ hasPlan, go }: { hasPlan: boolean; go: (t: string) => void }) {
  const { data } = useApi<{ id: string | null }>('/api/news')
  const [closed, setClosed] = useState(false)
  if (closed || data?.id !== 'plans-2026-12') return null
  const close = () => { setClosed(true); api.put('/api/settings', { news_seen: data.id }).catch(() => {}) }
  return (
    <div className="card">
      <div className="micro">{t('New')}</div>
      <h3 style={{ marginTop: 4 }}>{t('Better training plans')}</h3>
      <p className="small text-2" style={{ marginTop: 6 }}>{t('We reworked how plans are made, based on published research: long runs that suit your race, better spread kilometres and a safer race week.')}</p>
      {hasPlan && <p className="small text-2" style={{ marginTop: 6 }}>{t('Your current plan stays as it is. If you want the improvements, create a new one: it replaces the sessions you have left, and your runs are kept.')}</p>}
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn btn-primary" onClick={() => { close(); go('plan') }}>{hasPlan ? t('Go to my plan') : t('Create plan')}</button>
        <button className="btn" onClick={close}>{t('Got it')}</button>
      </div>
    </div>
  )
}
