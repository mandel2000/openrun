# Changelog

All notable changes to OpenRun are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.0] - 2026-12-28

Training plans reworked with published research, a server ready for many more people, stronger security, and a privacy policy with explicit consent.

### Upgrade notes
- Set `OPENRUN_OPERATOR`, `OPENRUN_CONTACT` and `OPENRUN_HOSTING`: the new privacy policy shows them.
- Everyone has to accept sending data to the AI provider once, in the Coach tab. Until then the daily and weekly comments are written without AI. Servers using Ollama don't ask.
- GPS series are now stored compressed. An older version can't read the ones saved from now on, so back up the data folder before upgrading.

### Added
- Public privacy policy and terms of use at `/privacy` and `/terms`, in English and Spanish, listing the services this server really uses.
- Explicit consent before connecting Garmin and before any data goes to an outside AI provider; it can be withdrawn in *Settings › AI coach*.
- Connector API: a server with access to Garmin's official API can connect its users on Garmin's own page, without typing their password in OpenRun, through a separate service ([docs/connectors.md](docs/connectors.md)). Off unless configured.
- `OPENRUN_CHAT=0` turns off and hides the coach chat for everyone. The AI daily and weekly comments stay on, and saved messages are kept.
- A one-off notice in *Today* tells existing users that plans have improved; nobody's plan changes by itself.
- The watch model is shown next to activities when it is known.
- "Garmin" is shown next to the data that comes from Garmin, in the app and in shared images, as its brand guidelines ask.

### Changed
- Training plans reworked against published research ([docs/science.md](docs/science.md)). Plans already created don't change until you generate them again.
  - Long runs build toward a distance that suits the race (half: 16 km for beginners, 19–20 for the rest, a bit more in demanding mode) even on a modest weekly volume, always within the +10 % per run limit.
  - The kilometres planned are closer to the weekly target, with midweek runs that fit in a day.
  - Threshold and goal-pace work tends to grow through the plan, and 5K and 10K plans on few days include VO₂max work.
  - Demanding mode places fewer recovery weeks in short plans.
  - Race week keeps enough easy running, and never a hard or long run in the last two days (it could happen with some fixed running days).
  - A warning when there is no time to build a long enough long run.

### Fixed
- Creating a plan warns when its first week is far above what you really ran in the last 4 weeks.
- Docker instructions no longer point to an image that cannot be downloaded: Docker Compose builds it from your checkout (upgrade with `git pull && docker compose up -d --build`; `OPENRUN_VERSION` is gone), and *Settings › Coach* shows how to build it for the MCP server.
- The *Copy* button no longer covers the text in *Settings* on small screens.
- The server could stop answering for 30 seconds or more when a few people opened the app at the same moment: checking the session blocked everything else while the database was busy.
- Link checkers that ask with `HEAD` get an answer instead of an error.

### Performance
- Many more people at once: quick reads take turns instead of competing, and when the server is saturated it says so and the app tries again by itself.
- A weather, race calendar or AI outage no longer slows down the rest of the app.
- With a connector service, morning routines run up to 60 per minute instead of 2.
- One database backup per day instead of one per minute while routines run; copies never fill the disk and an interrupted one is never kept as good.
- GPS series take about a quarter of the space.

### Security
- Sign-in: wrong passwords are also counted per account, so guessing from thousands of addresses doesn't work; easy passwords are refused; the answer no longer reveals whether a username exists; hashes use stronger settings and are renewed on the next sign-in. A flood of sign-ins no longer slows down everyone else.
- *Settings › Your account › Sign out on my other devices*, and a notification when your password changes or a personal token is created. A reset link also cancels the personal token.
- Limits on requests per user and on upload sizes, with a new `OPENRUN_MAX_UPLOAD_MB`.
- Small archives that unpack into gigabytes are refused instead of taking the server down.
- Changes requested by other web pages are refused, a page can no longer pose as this computer to get in without a password when OpenRun runs at home, and a strict Content-Security-Policy is sent.
- Downloading a course by URL connects to the address that was checked.
- The client address is now the last one in `X-Forwarded-For`: it could be made up behind some proxies. If you have two proxies in front, everyone shares one limit.
- The API documentation pages are off on public servers, and `/api/health?deep=1` no longer shows error details.
- Dependencies and code are checked for vulnerabilities on every change and every week.

## [0.3.0] - 2026-12-25

A new plan generator with three effort modes, pain and effort tracking, cross-training, images to share and a much clearer app on the phone. The Garmin connection is quieter, tidier and more reliable.

### Upgrade notes
- Back up the data folder first, as with any upgrade. The database is updated on the first start.
- Your current plan stays as it is. Create a new one to use the new generator.
- On Garmin, the workouts of the next 7 days are sent again without pace alerts on easy running, and past sessions created by OpenRun that were not done are deleted from Garmin Connect.
- The *Heat adjustment* setting and `POST /api/heat/apply` are gone: workouts slowed for heat get their paces back.
- Installing without Docker: backend dependencies are managed with uv (`backend/pyproject.toml` + `uv.lock`) and `requirements.txt` is gone. `run.sh` still needs only Python and Node.

### Added

**Training plans**
- New plan generator: many more session formats without repeating them in nearby weeks, 1–7 running days on the weekdays you choose, an optional weekly km ceiling, "no hills nearby" and optional strength days (#21, #24, #25).
- Three effort modes, gentle, medium and demanding, when creating a plan or changing a session. They change volume, progression and the amount of hard work, never your paces or the safety limits (#40).
- Change any session for another one with the same purpose (#24).
- Cross-training: swap any run for bike, elliptical, swimming or deep-water running (and back), add easy sessions on days without running when creating a plan, or use it while an injury keeps you from running. Rides and swims synced that day complete the session (#52).
- When a plan ends, OpenRun shows the result and prepares the next one from your current volume, with recovery weeks first after a race (#52).
- Perceived effort: rate each run 1–10 in Today or in the activity. If several sessions feel harder than expected, OpenRun proposes four lighter days; paces don't change (#51).
- Pain tracking: say what hurts and how much, and the plan lightens or stops running. Afterwards it brings running back step by step with run–walk sessions, and restores the plan when the pain is gone (#51).

**Activities**
- Create an image of a run to share: summary, map, reps, km by km or charts, as a post or a story. The start and finish are hidden by default (#39).
- Every activity opens with a summary: distance, time, average pace, elevation gain and loss, average and maximum heart rate and cadence (#19).

**Watches and units**
- intervals.icu (experimental): the next 7 days go to your calendar there, and from it to COROS, Suunto, Wahoo, Amazfit or Huawei watches. *Settings › Data* (#54).
- Miles, feet, pounds and °F: *Settings › App › Units*. Splits and race strategy go mile by mile, also on the watch, and the coach and notifications follow (#27, #53).

**Accounts and self-hosting**
- One-time links to reset a forgotten password, a plain-language privacy notice, and *Download my data* and *Delete my account* in Settings (#20).
- A short tour of the app and instructions to install it on the phone (#20).
- Encrypted off-site backups to Backblaze B2, optional (#20).
- The PostgreSQL driver is included, and the tests run on SQLite and PostgreSQL (#28, #29).
- The running version is shown at the bottom of *Settings* and in `/api/health` (#55).

**Offline**
- Today, Plan, Activities and Races open without a connection with the last data seen on that device. Changes still need a connection, and the copy is deleted when signing in or out (#44).

### Changed
- Garmin: no pace alerts on easy, recovery and long runs, warm-ups or cool-downs. The pace goes in the step's note as a guide; intervals, tempo and race pace keep their alerts (#22).
- The long run is sized to the week and the goal, and varies from week to week; easy days differ in length and style (#24).
- Workouts are never slowed for heat. The forecast is still shown, as information (#26).
- **Activities** is its own section, with 3 or 12 months of history, monthly totals, and distance, time, pace, climb and heart rate in each row (#19, #48).
- Phone layout: Today shows the session, then how you are and then the week. Plan starts at the current week. Settings is split into Account, Data, Training, App and Admin. The coach is in the top bar (#19, #48).
- Plain language instead of jargon: intensity words instead of Z1–Z6, *Fitness / Fatigue / Freshness* instead of CTL / ATL / TSB, *How you are today* with advice, and the estimated goal time instead of VDOT (#19).

### Performance
- The first download is less than half (263 → 116 KB compressed), pages show the last data at once and refresh it in the background, and the font no longer comes from Google (#44).

### Fixed
- Garmin: the session survives restarts. Tokens that Garmin renews are now saved, a failed sign-in keeps the previous session, and *Settings › Data* tells a rejected session from a temporary failure, with buttons to retry, reconnect or disconnect. By @mjtimblin (#32).
- Garmin: after a failed connection OpenRun waits before asking again, instead of trying on every page load, and pauses syncing for 30 minutes if Garmin limits requests (#20, #32).
- Garmin: sessions of past days that were not done, and those left by earlier plans, are taken off Garmin Connect every morning; skipping a session removes it at once. Done sessions stay (#53).
- Activity maps show again instead of OpenStreetMap's *Access blocked* notice: map requests now say which site they come from (only the domain, never the page). By @mjtimblin (#30).
- Actual vs plan: laps are matched to the right step in sessions with repeats. Recoveries were taken as the reps, and automatic adjustments could slow your paces (#41).
- Race times written without seconds, like "49" or "1:40", are understood with the distance, and impossible ones give a clear error (#42).
- Half-marathon plans on a low weekly volume build the long run toward 16 km instead of stopping around 10 km, still within +10% per run (#43).
- A new plan replaces every pending session of the old one, removes them from the Garmin calendar and keeps the tune-up races already added (#43).
- Today showed *Week 0/11* with no phase when there were workouts before the plan's first week (#19).
- PostgreSQL: the first invited user could not register (#47).
- Buttons and titles that were cut off or covered on phones (#24, #54).

### Security
- Garmin error messages no longer show internal details (#32), and the folder with its tokens is readable only by the service (#20).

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

[Unreleased]: https://github.com/mandel2000/openrun/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/mandel2000/openrun/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/mandel2000/openrun/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/mandel2000/openrun/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mandel2000/openrun/releases/tag/v0.1.0
