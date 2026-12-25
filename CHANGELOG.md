# Changelog

All notable changes to OpenRun are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- intervals.icu (experimental): the next 7 days go to your calendar there, and from it to COROS, Suunto, Wahoo, Amazfit or Huawei watches. *Settings › Data*.
- Miles, feet, pounds and °F: *Settings › App › Units* (per account; on by default for new accounts in the United States). Activity splits and race strategy go mile by mile, also on the watch, and the coach and notifications follow. Repeats keep their metres and kilometres, as on a track (#27).
- Cross-training: swap any run for bike, elliptical, swimming or deep-water running (and back), add easy sessions on days without running when creating a plan, or use it while an injury keeps you from running. Rides and swims synced that day complete the session.
- When a plan ends, OpenRun shows the result and prepares the next one from your current volume, with recovery weeks first after a race.
- Perceived effort: rate each run 1–10 in Today or in the activity. If several sessions feel harder than expected, OpenRun proposes four lighter days; paces don't change.
- Pain tracking: say what hurts and how much, and the plan lightens or stops running. Afterwards it brings running back step by step with run–walk sessions, and restores the plan when the pain is gone.
- Offline copy: Today, Plan, Activities and Races open without a connection with the last data seen on that device. Changes still need a connection, and the copy is deleted when signing in or out.

### Performance
- The first download is less than half (263 → 116 KB compressed): pages and charts load when needed, and built files are cached for good.
- Pages show the last data at once and refresh it in the background. The font is served by OpenRun instead of Google Fonts.

### Changed
- Phone layout: Today shows the session, then how you are (with the check-in) and then the week, and the reasons behind the score are folded. Plan starts at the current week, with past weeks one tap away. Settings is split into Account, Data, Training, App and Admin. Activities are grouped by month with totals, 15 at a time.
- **Activities** is now its own section (it was the last tab of Progress), with 3 or 12 months of history and totals for distance, time and elevation gain. Each row shows distance, time, pace, climb and heart rate.
- Every activity opens with a summary: distance, time, average pace, elevation gain and loss, average/max HR and cadence. The elevation profile comes right after the map.
- Plain language instead of jargon: intensity words instead of Z1–Z6, *Fitness / Fatigue / Freshness / Load vs usual* instead of CTL / ATL / TSB / ACWR (with a one-line explanation), *How you are today* with advice instead of raw HRV numbers, and the plan header shows the estimated goal time instead of VDOT.
- Today: on rest days the next workout is shown; the week strip shows the km of each day; *Send to watch* is hidden for past or completed workouts.
- Mobile: Activities takes the Coach slot in the bottom bar; the coach is one tap away in the top bar.

### Changed
- Backend dependencies are managed with uv (`backend/pyproject.toml` + `uv.lock`); `requirements.txt` is gone. `run.sh` still needs only Python and Node.
- The PostgreSQL driver is included and CI runs the tests on SQLite and PostgreSQL.

### Fixed
- Garmin: sessions of past days that were not done, and those left behind by earlier plans, are taken off Garmin Connect every morning; skipping a session removes it at once. Done sessions stay, and only workouts created by OpenRun are touched.
- PostgreSQL: the first invited user could not register.
- Garmin: the session survives restarts. Tokens that Garmin renews are now saved, a failed sign-in keeps the previous session, and *Settings › Data* tells a rejected session from a temporary failure, with buttons to retry, reconnect or disconnect. By @mjtimblin (#32).
- Garmin: after a failed connection OpenRun waits before asking again, instead of trying on every page load; if Garmin is limiting requests, it waits for every user of the server. Error messages no longer show internal details.
- Activity maps show again instead of OpenStreetMap's *Access blocked* notice: map requests now say which site they come from (only the domain, never the page). By @mjtimblin (#30).
- Half-marathon plans on a low weekly volume build the long run toward 16 km instead of stopping around 10 km, still within +10% per run.
- A new plan replaces every pending session of the old one (also the changed ones), removes them from the Garmin calendar and keeps the tune-up races already added.
- Today showed *Week 0/11* with no phase when there were workouts before the plan's first week.

## [0.2.0] - 2026-10-29

### Added
- English and Spanish: the whole app (interface, workout titles and descriptions, notifications, analysis, race strategy and the AI coach's answers) follows each user's language, chosen in *Settings › Appearance and language* or taken from the browser. `OPENRUN_LANG` sets the default.
- Ko-fi donations: *Support OpenRun* in Settings, the GitHub Sponsor button and a section in the README.
- CI checks that every interface and server string has a Spanish translation.
- Demo mode (`OPENRUN_DEMO=1`): *Try the demo* on the sign-in screen opens a shared account with a generated half-marathon plan, ~10 months of runs with maps and charts, post-run analysis, wellness data and races; Garmin, the AI coach and account changes are off and the data is rebuilt daily.

### Changed
- Code, AI prompts and tool descriptions are in English; the daily routine log uses English step names.

### Fixed
- The sign-in prompt follows the browser language.
- Race strategy: the elevation axis fits the course (profiles no longer look flat) and the course chip is translated.

### Docs
- Screenshots and a link to the live demo in the README.

## [0.1.0] - 2026-10-29

First public release.

### Added
- Evidence-based training plans (5K, 10K, half, marathon, general fitness): periodisation, Daniels VDOT paces, ~80/20 intensity, capped progression with recovery weeks, taper, strength and mobility sessions.
- Garmin integration: activities, HRV, sleep and resting HR in; structured workouts with pace targets out to the Garmin Connect calendar; only changed workouts are pushed.
- File uploads (`.fit`, `.gpx`, `.tcx`) and full Strava/Garmin history imports, with maps, charts and splits for uploaded runs.
- Readiness score 0–100 (HRV, sleep, resting HR, training load and a daily check-in) with a proposal to soften today's session and an explanation from the coach.
- Plan adaptation: missed key sessions rescheduled without stacking hard days, late runs credited to the missed session, return-to-running after a break with re-paced workouts.
- Post-run analysis per interval and automatic pace recalibration; heat adjustment from the weather forecast.
- Race planning: A/B/C races fitted into the plan, race-day strategy with per-km pacing on the course profile, forecast heat and fuelling, race workout on the watch.
- Records, race predictions, training load (TRIMP, CTL/ATL, ACWR) and a weekly review.
- AI coach with tools on the athlete's data: in-app (Anthropic, NVIDIA, Gemini, Groq, OpenRouter, OpenAI, Ollama) or through the MCP server (Claude Desktop, Gemini CLI), with per-user daily limits.
- Multi-user accounts with invitation links, per-user data isolation, guided onboarding and personal API tokens for the MCP server.
- Installable web app with push notifications; drag and drop to move sessions.
- Self-hosting: Docker image for amd64/arm64, Docker Compose, `.env` configuration, deep health check, daily database snapshots, uptime workflow with optional ntfy alerts.

[Unreleased]: https://github.com/mandel2000/openrun/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/mandel2000/openrun/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mandel2000/openrun/releases/tag/v0.1.0
