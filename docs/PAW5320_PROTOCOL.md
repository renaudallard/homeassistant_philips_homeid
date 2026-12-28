# PAW5320 Pet Feeder: HomeID Pet REST and Tuya Feed Now

The Philips Smart Feeder with Camera (PAW5320) is supported by the HomeID app
from version 8.23.0. It is not a FUSION device and has no AWS IoT thing: the
app keeps schedules, events and settings on the HomeID pet backend described
here, and talks to the feeder itself over Tuya. This integration reads the
REST backend and sends feed now over Tuya, as the app does; live video and
pictures are out of scope.

Sources: the integration's own checks against a real PAW5320, read only apart
from two feed now presses (noted as *live* below), the maintainer's check of
`GET homes` with and without a token, and the MIT-licensed
[`petsseries`](https://github.com/AboveColin/petsseries) client (v1.2.0) for
request and event shapes. `petsseries` is a reference, not a dependency.

## Authentication

- Base URL: `https://petseries.production.nbx.iot.versuni.com/api/`
- `Authorization: Bearer <access token>`, where the token is the same HomeID
  OIDC access token used for the HomeID appliance list. `GET homes` answers
  200 with it and 401 without it.
- HomeID refresh tokens are single use: refreshing returns a new one and
  retires the old. Exactly one owner per config entry may spend it. In the
  integration that is `FeederTokenOwner` (`feeder_api.py`): one per entry,
  kept in `hass.data` so setup retries and reloads share its lock, cached
  access token, in-flight refresh and back-off. The rotated token is written to
  the config entry before the new access token is used. A refresh that
  finishes after a reauth stored a newer login is discarded rather than
  written over it, and when the older token was refused, that does not ask
  for another login. The config flow only uses the access token from the
  login itself and never refreshes.
- The access token is cached until a minute before `expires_in`. A request
  that gets 401/403 on a token older than five minutes refreshes once and retries
  once; a 401 on a younger token is reported without spending another refresh.

## Requests

The REST transport reads with `GET` and writes only the meal changes the app
makes (see Schedules), with `POST`, `PATCH` and `DELETE`; it refuses any
other method. A write is confirmed by any 2xx, as in the app, and its reply
is not read. Only fixed paths under `/api/homes` on the fixed host are requested. URLs in
responses (`url`, `mealUrl`, `Location`, media links) are never followed and
redirects are refused (`allow_redirects=False`). A reply is read up to 4 MiB
and, if gzip encoded, inflated by the integration to at most 4 MiB for all
its members together, since aiohttp sets no limit on a whole reply; other
encodings are refused. The body is decoded and parsed as `response.json()`
on HA's session does it: in the charset aiohttp's `get_encoding()` takes
from the header, UTF-8 when there is none or Python does not know it, and
with HA's JSON loader, so `NaN`, `Infinity` and nesting deeper than 1024
are refused. Errors are replaced, keeping the original neither as cause
nor as context, because aiohttp errors carry the request URL, JSON errors
the reply and the token endpoint's errors server text. Lists use the
envelope `{"item": [...]}`.

| Purpose | Request |
|---|---|
| Homes | `GET /api/homes` → `id`, `timeZone` (IANA name) |
| Devices of a home | `GET /api/homes/{home}/devices` → `id`, `vendorId`, `productCtn`, `name` |
| Meals of a home | `GET /api/homes/{home}/meals` |
| Events | `GET /api/homes/{home}/events?from=…&to=…&types=…&types=…&deviceIds=…`, one UTC day per request |
| Desiccant timer | `GET /api/homes/{home}/devices/{device}/desiccant-timer` |
| Desiccant reset | `POST /api/homes/{home}/devices/{device}/desiccant-timer` |
| Camera | `GET /api/homes/{home}/modes/home/devices` |
| Camera on or off | `PATCH /api/homes/{home}/modes/home/devices/{device}` |
| New meal | `POST /api/homes/{home}/meals` |
| Edit, enable or disable a meal | `PATCH /api/homes/{home}/meals/{meal}` |
| Delete a meal | `DELETE /api/homes/{home}/meals/{meal}` |

## Identity

Two different identifiers exist, and neither substitutes for the other:

| Name | Where | Meaning |
|---|---|---|
| vendor ID | HomeID appliance `externalDeviceId`; pet registry `vendorId` | Tuya device ID |
| Philips ID | pet registry `id`; meal and event `deviceId` | pet backend's own device ID |

- Discovery (config flow, read only): the HomeID appliance list has no IoT
  thing for the feeder. The integration then looks for a pet registry device
  whose `vendorId` equals the appliance's `externalDeviceId` exactly and whose
  `productCtn` model is `PAW5320`. Names and ID prefixes never count. Two
  matches are an error, not a guess. A home whose devices cannot be read is
  skipped when the feeder is found in another; with no match anywhere its
  error is raised, since the answer is then unknown. *Live:* discovery of a
  PAW5320.
- Meals belong to the feeder when `deviceId` equals its Philips ID.
- Events: the integration asks only for this feeder's events
  (`deviceIds` = its Philips ID) and takes an event as the feeder's when its
  `deviceId` is the Philips ID, as the HomeID app 8.23.0 does. The app's event
  model also has `deviceVendorId` but never reads it; *live* `meal_dispensed`
  events carry both `deviceVendorId` and `deviceExternalId`, each equal to
  the vendor ID. Neither is used.
  Events naming another device or none are skipped.

## Schedules

Meal fields: `id`, `deviceId`, `name`, `portionAmount` (older rows: `amount`),
`feedTime` (older rows: `time`), `repeatDays`, `enabled`. *Live:* reading.
The HomeID app 8.23.0 reads `amount` and `time`; both spellings are accepted.

- `feedTime` is `HH:MM` in the home's IANA `timeZone`, or `HH:MMZ` for UTC.
  Weekdays are 1 = Monday … 7 = Sunday, in the same zone as the time. Disabled
  meals and meals with no repeat days are kept, never dropped or rewritten.
- The app's home model has no `timeZone`: it shows meal times in the phone's
  zone, and its onboarding stores that zone on the home with `PATCH
  homes/{home}`. *Live:* the home carried it. When it is missing, the
  integration uses the Home Assistant time zone instead.
- Calendar occurrences are predictions: nonexistent local times in a DST gap
  are skipped, a repeated hour uses its first instant. What the feeder itself
  does at DST changes is unknown.
- Meals are changed as the HomeID app 8.23.0 changes them, not as
  `petsseries` does (`feedTime`, `portionAmount`):
  - a new meal is `POST …/meals` and an edit `PATCH …/meals/{meal}`, both
    with `name`, `time` (`HH:mm`, local, never with `Z`), `amount`,
    `deviceId` (the Philips ID) and `repeatDays` (1 = Monday … 7 = Sunday).
    The app reads the new meal's ID from `Location`; the integration reads
    the meals again instead.
  - enabling or disabling is a `PATCH` of the same path with
    `{"enabled": bool}`, and deleting is a `DELETE` of it.
  - the app's editor keeps the amount within 1 to 20 portions, and a 409 is
    its `MealTimeConflictException`: another meal is already at that time.
- Every value is checked before anything is sent. A write is sent once; it is
  sent again only when the backend refused the token (401/403), so it was not
  acted on. aiohttp itself resends a `DELETE` once after a dropped
  connection, never a `POST` or `PATCH`, and that can only delete the same
  meal. After every write, also one that failed or timed out, the meals are
  read again, since the change may still have been applied.
- *Live* on a tester's PAW5320 with build b85c662: a test meal of 1 portion,
  a few days ahead, was added, its time edited, then disabled, enabled again
  and deleted, and the meals were read back after each change. The edit kept
  its name, weekday, portions and enabled state, and the other meals stayed
  as they were. A 409 has not been tried.

## History and status events

Event fields used: `id`, `type`, `time` (ISO 8601 with offset), `deviceId`,
and for `meal_dispensed` also `mealName`, `mealAmount`, `source`. An event
whose `time` is not ISO 8601 with an offset is skipped, as in the app. `url`, `mealUrl`, thumbnails and `metadata` are ignored.

- Events are read one UTC day per request, as the app's activity log reads
  one local day with only `from`, `to` and `deviceIds`. The app never sends
  `clustered` or `after` there, and `size` only for the 3 latest events on
  its dashboard; the integration sends none of them. *Live:* a longer window
  returns only its newest events. Over 12 to 18 November single days gave 30
  events together, while longer windows lost the oldest, by a number that
  changed with the window's end. Days that have not begun are not asked
  for. A day is kept once it ended 15 minutes ago, leaving time for a late
  event, and read again after 6 hours, so an update reads only today
  again.
- History requests only `types=meal_dispensed`, at most 31 days per call
  (the history calendar splits up to 93 days). Nothing is synthesised from
  schedules or commands. `mealAmount` has no documented unit and is shown as
  a plain number; after a feed now of 1 and of 2 portions it was 1 and 2,
  nothing was weighed.
- Status requests `food_level_low`, `food_outlet_stuck`, `device_online` and
  `device_offline`, one `types` parameter each as the app's Retrofit client
  encodes a list (the app itself never filters by type), over the last 7
  days, separately from history so that a status event that cannot be
  attributed does not hide the feeding history. The integration keeps
  the latest time per type. A status event needs an `id`, as in the app,
  where the field is required. These are one-shot reports: no event says that
  food was refilled or an outlet cleared, so no healthy state is inferred and
  the alerts are timestamps. Connectivity is whichever of `device_online` /
  `device_offline` came last, unknown if neither occurred in the window.
- Event entities fire once for each `meal_dispensed`, `food_level_low` or
  `food_outlet_stuck` event, by `id`, that appears after the entity's first
  successful read; no extra request is made for them. Events already there
  at that read do not fire. `device_online` and `device_offline` get no
  event entity until a PAW5320 is seen to send them, nor do the app's
  `meal_upcoming`, `meal_enabled` and `filter_replacement_due`.

## Desiccant timer

`GET …/devices/{Philips ID}/desiccant-timer` returns `expiryDate` and
`lastReplacedDate`, both ISO dates (`YYYY-MM-DD`), as the HomeID app 8.23.0
reads them. The integration follows the app: a 404, or an `expiryDate` that
is missing or not an ISO date, means no timer and the sensor is unknown; a
`lastReplacedDate` that is not an ISO date is left out. `expiryDate` is
reported as **Desiccant replacement due** and `lastReplacedDate` as its
`last_replaced` attribute. The device settings
(`…/devices/{Philips ID}/settings`) hold only `feeder_voice_audio_id` in the
app and are not read.

The app resets the timer from its desiccant bag screen with `POST` on the
same path and `{"lastReplacedDate": "YYYY-MM-DD"}`, the day picked there.
The integration's button sends today in the home's time zone (Home
Assistant's when HomeID gives none) and reads the timer again afterwards.
A home zone that is not an IANA name is refused before anything is sent,
as it is for the meals.

## Camera switch

The app's only use of `…/modes/home/devices` is the camera switch. `GET`
returns `{"item": [{"id", "name", "settings": {"device_active": {"category",
"value"}}}]}`, one row per device of the home with `id` the Philips ID; the
app takes the first row of the feeder and reads `device_active.value` as
camera on, a missing or null value as off. It needs an `id` and a
`settings` map in every row, each entry null or a `{category, value}`
object with `value` a boolean or null, reads `id`, `name` and `category` as
text (a number is taken as its text), and fails on anything else; so does
the integration. With no row for the feeder the app shows no camera
switch, and the integration's switch is unavailable. It writes
`PATCH …/modes/home/devices/{Philips ID}` with
`{"settings": {"device_active": {"value": true}}}`, `false` to turn the
camera off. The app shows the switch for its camera models, PAW5320,
PAW5321 and PAW7310, to the home's owner while the feeder is connected.

The other settings on the app's screen are Tuya data points, not kept by
this backend; see [Settings data points](#settings-data-points-tuya).

## Feed now (Tuya)

The app feeds through the Tuya (ThingClips) SDK it bundles, not through the
pet backend. The integration signs the same requests itself (`tuya_api.py`,
on hashlib, hmac and cryptography), so nothing extra is installed.

- Login, as `TuyaAuthClientImpl`: `thing.m.user.third.login` with
  `countryCode`, `accessToken` = the HomeID OIDC id token, `type` `jwt` and
  `extraInfo` `{"platform":"PhilipsDA"}`. The app's `countryCode` is the
  `dialCode` of the HomeID space chosen in it, `31` if none. The integration
  takes the space of `/.well-known/tenant/oneka` whose `countryCode` is Home
  Assistant's country, and `31` otherwise. The id token comes from the same
  refresh as the access token, through `FeederTokenOwner`, so the refresh
  token is still spent once; a refresh returns a new id token valid for an
  hour.
- Transport: form POSTs to `https://a1.tuyaeu.com/api.json`, then to the
  login reply's `domain.mobileApiUrl` when that is one of Tuya's regional
  hosts (no other host is accepted, redirects are refused). `sign` is
  HMAC-SHA256 over the sorted signed parameters, `postData` is AES-GCM sealed
  with a key derived from the request ID and the session's `ecode`, and the
  reply comes back sealed the same way. A reply is read up to 1 MiB and,
  if gzip encoded, inflated by the integration to at most 1 MiB for all its
  members together, not by aiohttp, whose older releases inflate without a
  limit; other encodings are refused. Tuya was seen answering with no
  `Content-Encoding`. The sealed payload may itself be gzip; the app inflates
  it with `GZIPInputStream`, which stops at bytes after a member that do not
  start a whole gzip header. The integration does the same, except that a
  header damaged past its first three bytes is refused. The app identity
  used for signing (app ID and secret from the APK manifest, app key and
  certificate hash from `petsseries`) is the same in every copy of the
  HomeID app.
- Feed: `thing.m.device.dp.publish` with `devId` = `gwId` = the vendor ID and
  `dps` `{"201": n}`. `n` is 1 to 20, the range `QuickFeedApiImpl` clamps to;
  201 is the data point of a feeder with camera
  (`SingleContainerDispenseSerializer`). Feeders without camera use 101 and
  the dual container 236; neither model is supported here.
- Session: one per entry, made by the first poll that reads the settings
  data points or the first press, and kept in memory. A session made during
  development still answered after about 69 hours, and a second login did
  not end the first. `petsseries` reports a daily login cap
  (`USER_SESSION_LIMIT`), so the integration logs in again only when Tuya
  says the session is gone or the login named another dial code than Home
  Assistant's country has now, and a poll repeats a login at most once
  every 15 minutes, so one Tuya refuses is not repeated on every poll. A
  press is never held back.
- One press sends the feed once. Tuya answers a session it no longer knows
  with `USER_SESSION_LOSS`, or with a reply that opens with neither key, and
  the latter cannot be told from other unreadable replies: Tuya may have
  carried out the feed. So after either, the integration never sends the
  feed again. After `USER_SESSION_LOSS`, or `USER_SESSION_INVALID` which
  the Tuya SDK reads the same way, it drops the session, so the next
  press logs in again. After an unreadable reply it checks the session with
  a harmless read (`m.life.home.space.list`) and drops it only if that read
  fails too.
- Every opened reply seen live carries `success` and `status`: `true` and
  `ok` on a session read, `false` and `error` with `errorCode` and
  `errorMsg` on a refused publish. A reply that does not say `success: true`
  is not taken as done. A login and an accepted `dp.publish` both answered
  with the keys `result`, `status`, `success` and `t`, and the publish
  passed that check, so its `success` was `true`. The integration logs the
  key names of each reply at debug level.
- A publish that Tuya accepts says only that the cloud took the command;
  whether food came out shows in the history as `meal_dispensed`.
- *Live* on a tester's PAW5320 with build 090a418: a press of 1 portion,
  then one of 2 portions 90 seconds later in the same Home Assistant run.
  Each dispensed what was asked and showed as one `meal_dispensed` event
  with `source` `device`, 8 and 12 seconds after the press. The HomeID app
  on the phone stayed signed in. How many Tuya logins the two presses took
  was not seen.
- *Live* on the same feeder with build 6767ad8 and the debug log on: one
  press of 1 portion dispensed and showed as one `meal_dispensed` event
  with `source` `device` and `mealAmount` 1, about 9 seconds after the
  press. The log had one login reply and one publish reply.
- *Live* on the same build, with nothing restarted in between: a press of 1
  portion 33 hours after the previous one dispensed and showed as one
  `meal_dispensed` event. The log had a publish reply and no login reply,
  so the press went out on the kept session.
- *Live* with build ea5ef1b: a press of 1 portion dispensed, with one login
  reply and one publish reply in the log.
- *Live* with build 3891026, reads only: 12 to 15 November gave 15 events,
  as a 3 day window did on the earlier build, where a 31 day window holding
  those days gave 13. 13 November alone gave the same 13 events as before,
  and the schedule the same times.

## Settings data points (Tuya)

The app's motion sensitivity, high contrast mode and volume settings are
Tuya data points. It reads them from its SDK's device cache
(`getDeviceBean(devId).getDps()`), which the SDK fills from the home's
device list and keeps current from MQTT reports. The integration reads the
same list on each poll, on the feed's session:
`m.life.my.group.device.list`, API version 2.2, with `{"gid": n}`, where
`n` is the pet home's `vendorIds.tuya`, which the app reads as text (a
JSON number as its text) with Kotlin's `toLongOrNull`. The SDK parses the
reply's `result` as a list of `DeviceRespBean`, one per device, which holds
the data points in `dataPointInfo.dps`; its flat `dps` setter stores
nothing unless `dataPointInfo` is there. The integration keeps only
`dataPointInfo.dps` of the row whose `devId` is the vendor ID. The rows also carry each device's
local key, which is neither kept nor logged. The SDK sends this request
inside `thing.m.api.batch.invoke` with its other home requests; the
integration sends it alone, as `tuya-mobile` does.

| DP | Setting | Values |
|---|---|---|
| 106 | Motion detection sensitivity | `"0"` low, `"1"` medium, `"2"` high |
| 108 | Enable high contrast mode | `"0"` on (the app's `AUTO`), `"1"` off |
| 231 | Sound | an integer; the app shows 1 to 10 |

The app compares 106 and 108 by their text, so a number matches too, and
reads 231 as `Number.intValue()`. It reads any other value as none, then
shows motion sensitivity as low and high contrast mode as off; the
integration makes them unavailable instead. The PAW5320's volume converter shows `roundToInt(dp / 10)` kept
within 1 to 10, nothing for 0 or less, and writes ten times the level,
10 to 100. Writes are `thing.m.device.dp.publish` with one data point, as
the app's `TuyaDpsBridgeImpl` sends it: `{"106": "1"}`, `{"108": "0"}`,
`{"231": 70}`. A volume variant that also sends `"208": "1"` to play a test
sound has no caller in the app. Like feed now, a change is sent once and
never again. After a change Tuya confirmed, the app shows the new value at
once and ignores reports for 3 seconds; the integration shows it until the
next poll, without reading again at once.

The app shows motion sensitivity and high contrast mode only with the
camera switch, for the home's owner, and greys them out while the camera
is off; the integration makes them unavailable while the camera is off or
unknown. On the PAW5321 the app calls 108 night vision. Slow feed (238) and
automatic compartment switching (239) are shown only for PAW7310 models,
so a PAW5320 has neither.

## Verification status

| Area | Status |
|---|---|
| Discovery through the pet registry | live, read only |
| Reading meals, home time zone | live, read only |
| `meal_dispensed` history | live, read only |
| Adding, editing, enabling, disabling and deleting meals | live: a test meal added, its time edited, disabled, enabled and deleted (build b85c662); a 409 not tried; requests from the HomeID app 8.23.0 |
| `food_level_low`, `food_outlet_stuck` on a PAW5320 | live, read only |
| `device_online`, `device_offline` on a PAW5320 | **not observed live**: none in a 7 day window; types from `petsseries` |
| Desiccant timer response of a PAW5320 | live, read only: `expiryDate` and `lastReplacedDate`; not yet compared with the app screen |
| Camera read | live, read only: matched the app (build d9fcbe2) |
| Desiccant reset and camera switch | **not yet tried on a feeder**; requests from the HomeID app 8.23.0 |
| Why a long events window loses its oldest events | not established; single days, as the app reads them, gave a consistent set, and the integration reads single days since build 3891026 |
| `mealAmount` unit | not established; it equalled the portions in two feeds |
| Feeder behaviour at DST changes | not established |
| Tuya login, session reuse and lifetime with the integration's signer | live, maintainer account without a feeder |
| `dp.publish` signature and ownership check | live: `PERMISSION_DENIED` for a device not on the account |
| Reply wrapper `success`, `status` | live on a session read, a refused publish, a login and an accepted publish (build 6767ad8) |
| Feed now `{"201": n}` on a PAW5320 | live: 1 and 2 portions dispensed, one `meal_dispensed` each with `source` `device` (build 090a418) |
| Feed now on a session over a day old | live: a press 33 hours after the previous one, no new login (build 6767ad8) |
| Feed now on an expired session, failure paths | not established |
| Tuya home device list, read alone outside a batch | live on one account (build d9fcbe2); request from the HomeID app 8.23.0 and `tuya-mobile` |
| Motion sensitivity, high contrast mode and sound | read live, matched the app (build d9fcbe2); changing them **not yet tried on a feeder**; data points from the HomeID app 8.23.0 |

## Open questions

1. Does a PAW5320 emit `device_online` and `device_offline`, for example
   after a power cut?
2. What does the desiccant timer return for a PAW5320 that never had one
   set, a 404 or an empty object, and does `expiryDate` match the date shown
   in the app?
3. Are event lists paginated or capped for busy homes?
4. Does a HomeID account outside Tuya's EU region log in at the EU host, or
   is it moved to another one?
5. Which field names does the backend send back for a meal written with
   `time` and `amount`, and is a new meal enabled from the start?
