# Connector API

A connector is a separate service that links OpenRun to a provider whose official API needs a key that can't be shared, such as Garmin's. OpenRun only knows the small neutral API on this page; the provider's formats, keys and tokens stay in the connector.

It is optional. Without it, Garmin works as described in [integrations.md](integrations.md#garmin). OpenRun's own connector for Garmin is not public, because its keys and documentation are personal to each approved developer: with your own approval you can write one against this page.

## Turning it on

```
OPENRUN_CONNECTOR_URL=http://connector:8100
OPENRUN_CONNECTOR_KEY=<32+ characters, the same on both sides>
```

*Settings › Data* then shows **Connect with Garmin**, which opens Garmin's page, and OpenRun no longer accepts Garmin passwords. People with a saved session keep it until they connect again; at that point the session is deleted and their upcoming workouts are sent again.

Every request carries `Authorization: Bearer <key>`, in both directions. Users are identified by an opaque string that OpenRun creates (up to 64 characters).

## What the connector offers

| Request | |
|---|---|
| `POST /v1/links` `{user}` | → `{url}`: page where the user authorizes |
| `POST /v1/links/confirm` `{user, ticket}` | Finishes the link. `410` if the ticket is unknown, used, expired or from another user; `409` if the account is linked to somebody else |
| `GET /v1/users/{user}` | → `{connected, allowed: {activities, health, workouts}, workouts: {sent, pending, failed}}` |
| `DELETE /v1/users/{user}` | Unlinks and takes the upcoming workouts off the calendar |
| `PUT /v1/users/{user}/workouts/{ref}` `{date, workout}` | Creates or replaces a workout. It answers at once and sends it when it can |
| `DELETE /v1/users/{user}/workouts/{ref}` | Removes it. Unknown refs are not an error |
| `GET /v1/users/{user}/workouts` | → `[{ref, date, error}]` |

After the user authorizes, the connector sends the browser to `<OpenRun>/?garmin_ticket=<ticket>#ajustes/datos`, or `?garmin_error=denied` / `expired`. The ticket alone links nothing: OpenRun confirms it with the account that is signed in, so a link started by somebody else is useless.

### Workouts

```json
{"name": "OR 01-05 Intervals", "description": "…", "steps": [
  {"kind": "warmup", "seconds": 600, "note": "Guide pace 5:40-6:20/km"},
  {"kind": "repeat", "times": 5, "steps": [
    {"kind": "run", "metres": 1000, "pace": {"slow": 250, "fast": 240}},
    {"kind": "recovery", "seconds": 90}]},
  {"kind": "cooldown"}]}
```

`kind`: `warmup`, `run`, `recovery`, `rest`, `cooldown` or `repeat`. A step lasts `seconds` or `metres`, or until the lap button. Targets are `pace` (seconds per km) or `hr` (`{low, high}`); without one the watch must not alert.

## What OpenRun offers

`POST /api/connector/events` with `{user, event}`:

| `event.type` | Fields |
|---|---|
| `activity` | `id`, `start` (local time, ISO), `name`, `sport` (`running` or another word), `distance_m`, `duration_s`, `avg_hr`, `max_hr`, `elevation_gain`, `avg_cadence` (steps/min, both feet), `start_lat`, `start_lon`, `device`, `streams` (lists of equal length: `t` seconds of timer, `d` metres, `hr`, `speed` m/s, `ele`, `cad`, `lat`, `lon`, `power`), `laps` (start of each lap, on the `t` clock) |
| `wellness` | `date` and any of `hrv_rmssd`, `rest_hr`, `sleep_score`, `sleep_hours`, `stress`, `vo2max` |
| `disconnected` | `reason`: `revoked` or `expired` |

Only `type`, `id` and `start` (activities) and `date` (wellness) are required. Events may be repeated, and an activity sent again updates the first. OpenRun works out best efforts, laps and the comparison with the plan.

Answers: `200` stored; `401` wrong key; `410` the user no longer exists here, so unlink them; `422` it can't be read, don't send it again; anything else, keep it and try later, in order.
