import { t } from '../i18n'

/** Garmin's brand rules: its data carries a visible "Garmin" next to the title of each view. */
export const isGarmin = (a?: { source?: string; external_id?: string } | null) => a?.source === 'garmin' || !!a?.external_id?.startsWith('garmin:')

export function GarminTag({ device }: { device?: string }) {
  return <span className="small muted garmin-tag">Garmin{device ? ` ${device}` : ''}</span>
}

/** For views computed from Garmin data together with other sources. */
export function GarminDerived() {
  return <p className="small muted" style={{ margin: 0 }}>{t('Insights derived in part from Garmin device-sourced data.')}</p>
}
