# Integrations

## Garmin

Garmin's official API is only for approved companies, so OpenRun uses [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) (mobile SSO login with MFA, auto-refreshed tokens). Tested with a Forerunner 265; any watch that syncs with Garmin Connect and supports structured workouts should work.

- **In**: activities (with laps and detailed series for maps and charts), overnight HRV, sleep, resting HR, Body Battery, Training Readiness, LTHR, VO₂max, Garmin's race predictions and personal records.
- **Out**: structured workouts (steps with pace targets in m/s) uploaded and scheduled in the Garmin Connect calendar; the watch downloads them on its next sync. Only new or changed workouts are pushed. Every morning, after the sync, sessions of past days that were not done are deleted from Garmin Connect (only those created by OpenRun, named `OR MM-DD …`; done ones stay). Easy-effort steps (easy, recovery and long-run pace, warm-ups and cool-downs) carry no target, so the watch doesn't beep on relaxed runs; their pace range goes in the step note as a guide. Intervals, tempo, race pace and fast finishes keep their pace alerts.
- **Connect**: *Settings › Data › Garmin Connect*, email and password (the password is not stored, only the session tokens). Each user connects their own account; tokens live in the data folder.
- It is an unofficial API: Garmin can change it without notice. Logging in from a datacenter IP can trigger extra verification; logging in at home and copying the tokens to the server avoids it ([self-hosting.md](self-hosting.md#moving-from-your-computer-to-a-server)).

- A server whose operator has access to Garmin's official API can use a [connector](connectors.md) instead. New data then arrives by itself, no password is typed in OpenRun, and OpenRun receives less: activities, HRV, sleep, resting HR, stress and VO₂max, but no Body Battery, Training Readiness, LTHR, race predictions, personal records or older history (import the files for that).

### Saved sessions and reconnect recovery

Only session tokens are persisted, never your Garmin password. Healthy saved sessions restore
without credentials or additional MFA after OpenRun restarts. The first user's session is
`/data/garmin/garmin_tokens.json` in Docker; additional users have separate
`/data/garmin/users/<id>/garmin_tokens.json` files. Directories are owner-only (`0700`) and
token files are `0600`. Treat token files like passwords; do not paste them into logs or issues.

In *Settings › Data › Garmin Connect*:

- **Disconnected** means there is no active connection or saved session. Connect normally.
- **Reconnect required** means Garmin rejected the saved session. Use **Reconnect** for a fresh login, then complete MFA if requested. The old saved session is
  retained until authentication and saving the replacement both succeed.
- **Temporarily unavailable** means restoration failed, not that your account is unpaired.
  Read the displayed reason. For network errors or throttling, wait and use **Retry** (OpenRun also tries again by itself: after a minute, or 30 if Garmin is limiting
  requests). For unreadable or malformed files, check the data volume and permissions;
  reconnect if needed. Failed restoration never deletes the saved session.
- **Disconnect** deliberately removes only your saved session and cancels pending MFA. It
  also works when restoration fails. If removal fails, the error remains visible: correct
  directory permissions and retry. A saved session left on disk can still restore after restart.

A connection is only reported successful after its tokens have been saved. A save error means
the replacement was not activated: fix storage permissions/free space and reconnect. Existing
connections remain intact on failed reconnect. A session that was already saved keeps working
on a read-only folder, but refreshed tokens can't be kept there. The indicator reports restoration state; it
does not continuously validate an already active Garmin session on every status check.

See [Docker storage troubleshooting](self-hosting.md#garmin-session-storage-troubleshooting).

## intervals.icu (COROS, Suunto, Wahoo, Amazfit, Huawei…) — experimental

[intervals.icu](https://intervals.icu) passes planned workouts on to many watch brands. OpenRun keeps the runs of the next 7 days in the user's calendar there; each workout goes as a `.fit` file with the same steps and targets as on Garmin (no pace alarm on easy running).

- **Connect**: in intervals.icu › *Settings*, link your watch and turn on *Upload planned workouts*; copy the API key under *Developer Settings* and paste it in *Settings › Data* in OpenRun. The key is stored in a file on the server (`$OPENRUN_DATA/intervals/`, readable only by the service), not in the database.
- **When**: seconds after a change in the plan and every morning. Changed sessions are replaced, past ones that were not done are deleted, done ones stay. Only events created by OpenRun are touched, and disconnecting removes the upcoming ones.
- Don't use it for a watch that already gets its workouts through the Garmin connection: they would arrive twice. Activities are not read from intervals.icu.
- Which brands accept planned workouts depends on intervals.icu. It has been tested against its documented API, not with a watch of each brand: reports are welcome.

## Any other watch, app or Strava

- **Upload runs** in *Progress › Activities › Upload activity*: `.fit`, `.gpx`, `.tcx` (also `.gz`) from any device or app. FIT and TCX use the device's distance; GPX distance is computed from the track with light smoothing. Uploaded runs get a map, pace/HR/elevation charts and km splits, match the planned session of that day (or of the previous two days) and feed records, load and predictions.
- **Import history** in *Settings › Import history*: a full Strava export (Strava › Settings › My Account › *Download or Delete Your Account* › *Request Archive*), a full Garmin export, or many files at once. Best efforts (1K, mile, 5K, 10K, half, marathon) are computed from each track; runs already present are skipped. Detailed series are kept for the last 12 months.
- A direct Strava connection is not included: new Strava API applications are limited to a single athlete until Strava reviews them.

## Heart-rate straps (e.g. Amazfit Helio Strap)

Zepp has no public API; the strap broadcasts the standard Bluetooth heart-rate profile (0x180D) with RR intervals.

- **While running**: pair it with your watch as an external HR sensor; its heart rate ends up in the watch's activity.
- **Morning HRV**: *Settings › Connect strap › Measure HRV* (Web Bluetooth, Chrome/Edge). RMSSD is computed on the server.
- **History**: import the Zepp data export (.zip or CSV) in *Settings*.

## Weather

[Open-Meteo](https://open-meteo.com) (no key needed): hourly forecast at your usual training hour (shown with the next sessions), the race-day forecast in the race strategy, and terrain elevation for courses without altitude. Location comes from *Settings* or your latest run.

## Maps

[OpenStreetMap](https://www.openstreetmap.org) tiles through [Leaflet](https://leafletjs.com).

## Race calendar

The coach and the Races page can search [Orycron Sport](https://www.orycronsport.com)'s calendar (races around Salamanca, Spain). It has no API: the public listing and event pages are read and cached for 12 h. Races can always be added by hand. Calendars for other regions are a welcome contribution: see `backend/app/integrations/orycron.py` for the shape a provider needs.
