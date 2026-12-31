# Auto-Garden server

[Database setup](DATABASE.md) covers SQLite, an existing MariaDB service and the bundled database example. SQLite is the default. The database screen shows the active engine and retention.

The dashboard starts empty and only shows readings received from paired controllers. One Pico can manage an area, or boards sharing an area name appear together. Version 1 supports the [Pico Thermostat](/sickprodigy/Raspberry-Pi-Pico-Thermostat) temperature and equipment model. The older main.py in this repository predates the signed API.

## Start on Debian

Use a private location for garden.json. The container runs as UID 10001 and needs read access to this file. Here is one way to generate a random password on a host with Docker. The configuration stays outside the image. The command refuses to overwrite an existing file.

```sh
umask 077
python3 -c 'import json,secrets; json.dump({"password":secrets.token_urlsafe(32),"channels":{}},open("garden.json","x"))'
setfacl -m u:10001:r garden.json
mkdir -p data
setfacl -m u:10001:rwx data
docker compose build --builder server-isolated dashboard
docker compose up -d --no-build dashboard
docker compose ps
```

For a file created as mode 0600 by a different UID, grant UID 10001 read access **before starting** with `setfacl -m u:10001:r garden.json` or use an equivalent restricted host ACL. The compose file accepts GARDEN_CONFIG for an alternative path. Other Docker hosts can select their own builder.

Open <http://127.0.0.1:8187/> on Debian and sign in as admin with the generated password. For a remote browser, forward the port through SSH or use a trusted TLS reverse proxy. The dashboard uses HTTP Basic authentication. Keep it on loopback without TLS. GARDEN_PORT changes the host port. The service uses the existing Docker bridge and the local data directory for SQLite. Protect that directory and backups because they include pairing keys. Run one instance per database. Stop with `docker compose down` to retain history.

## Pair and monitor

1. Follow AUTO-GARDEN.md in the thermostat repository. Use a unique 32-byte key on each Pico. Start read-only on an isolated network. The Pico's original HTTP interface remains unauthenticated. Signed API requests and responses are not encrypted.
2. Choose **Add controller** and enter a name, area, private IPv4 address and 64-character hex key. Wait for the first successful poll. A wrong key, unreachable board or unsupported firmware leaves the entry awaiting contact. Use **Edit** to update an address or rotate a key without losing history. Revoke the previous key on the Pico as well.
3. Select a reading to inspect its graph. History offers 1 hour, 6 hours, 24 hours and 7 days. CSV uses UTC and Fahrenheit. The display can switch units. Settings forms use Fahrenheit. Choose Forever, Days or Calendar months for history and alarms under Database settings. Removing a controller deletes its server records.
4. Set inside temperature limits under **Controllers**. The server polls in parallel, waits 15 seconds between rounds and stores distinct samples. It marks a controller offline after 90 seconds without contact and treats samples older than 120 seconds as stale. Graphs leave gaps for outages over 120 seconds. A stale sample cannot clear an active temperature alarm.
5. Timed holds are available only when explicitly enabled on a reachable board in automatic mode. The server checks the current targets and duration again before submitting. The Pico decides whether to accept a hold. Continue editing schedules locally. There are no direct equipment switches.

## Alarm delivery

The local alarm log requires no provider. Configure any subset of these channels in garden.json, retaining the generated password. Replace placeholders privately. Restart the service after changing configuration. If the file was replaced, recreate the dashboard container with `docker compose up -d --no-build --force-recreate dashboard`.

```json
{
  "password": "<generated password>",
  "channels": {
    "discord": {"url": "https://discord.com/api/webhooks/<id>/<token>"},
    "email": {"host":"smtp.example.org","port":465,"username":"<user>","password":"<mail password>","from":"garden@example.org","to":"owner@example.org"},
    "sms": {"url":"https://gateway.example.org/send","token":"<gateway token>","to":"<destination>"}
  }
}
```

Email uses SMTP over TLS. Omit username and password for a trusted relay without login. SMS requires an HTTPS gateway accepting a Bearer token and a JSON POST with to and message fields. It can be self-hosted. SMS service and carrier fees are external. HTTP success means gateway acceptance. No delivery receipt is inferred.

Each threshold crossing, stale sensor, outage and recovery generates one event per state change. Deliveries run separately with up to five attempts. A crash between sending and recording acceptance can cause a duplicate. Server outages prevent polling and messaging. Short events between polls can be missed. Keep equipment protections and critical alarms local.

## Verification

Install requirements.txt in a Python 3.12 virtual environment. Run `python -m unittest discover -s tests`. The loopback integration test uses the adjacent Raspberry-Pi-Pico-Thermostat checkout when available. For browser tests start `PYTHONPATH=. python tests/browser_server.py` then run `node tests/dashboard.cjs` with Playwright and Chromium installed. CHROME can select a browser executable. Test fixtures never run in the service.

Run `python3 -m server.benchmark DEVICE_IP > readings.csv` for the physical board trial. Follow the thermostat bench guide for baseline comparison and acceptance checks.

## Controller permissions and planning

A successful signed response binds the device entry to its board identifier. An unexpected identity cannot replace it, even after an address change. Older firmware without an identifier can still report readings but cannot receive holds. Control permission starts off. After bench validation, enable it on the board and select **Allow holds** for that controller. **Revoke holds** blocks subsequent server requests. Rotate the device key to revoke a previously shared credential. Changing the address or key also resets the server permission. This permission covers the signed API only. Keep the original local interface isolated.

Under **Controllers → Plan**, check pin assignments and prepare up to four default schedule periods for a controller. Save checks pin conflicts and ranges. Reopen the plan to export a credential-free JSON fragment. Merge it into the private device configuration only after comparing against actual hardware. The editor does not write GPIO or schedule changes to live boards. It cannot determine available heap for untested combinations. Current roles cover the thermostat profiles. Generic irrigation control is not implemented.

## Optional LAN discovery

Manual pairing requires no discovery service. For passive discovery, set GARDEN_LAN_IP to the private IPv4 address on the Docker host and start with `docker compose -f compose.yaml -f compose.discovery.yaml up -d --no-build dashboard`. Configure the same address as `garden_announce` on the Pico. Allow UDP 9818 only from the controller network. The server keeps up to 32 candidates for 150 seconds. It never scans addresses. Announcements expose board IDs and can be spoofed. Verify the ID and address before selecting Review. Enter the unique pairing key. A signed status response must match the selected ID. If the same board moves, edit its original entry.

## Rules

Choose **Controllers → Rules** to configure one rule per reported sensor. Set a direction, threshold, hysteresis and cooldown. Temperature values use °F. Humidity uses percentage points. Preview evaluates the latest stored sample without changing any state. Choose local logging or delivery through configured channels.

A rule triggers at its threshold. An above rule recovers at threshold minus hysteresis. A below rule recovers at threshold plus hysteresis. Cooldown runs from the last trigger. Latches and timestamps survive a restart. A missing, stale or faulted sample leaves the latch unchanged. Automatic-only rules also pause during a hold or emergency override. Events appear under Alarms. Editing a rule resets its latch. Rules never send relay commands, queue actions for disconnected devices or depend on another controller to maintain local equipment protection.

To repeat the host-only signed HTTP burst, run `GARDEN_TEST_READS=1000 python -m unittest discover -s tests -p test_pair.py` with both repositories side by side. This uses loopback sockets and a fixed test sensor. It cannot measure Pico heap, radio reliability or equipment timing. The physical benchmark CSV includes response body size and, with diagnostics enabled, boot free and allocated heap, sampled request low, maximum control gap and idle heap after collection.

## Health policy

Set optional integer `offline_seconds` and `stale_seconds` values in garden.json to change the 90 and 120 second defaults. Each accepts 30 through 86400 seconds. Controller contact age and sensor sample age are independent. The same cutoffs apply to graphs, rules, status and alarms. The controller view shows firmware family, API version and optional commanded runtime counters. Filter service due generates one alarm until a local reset.

## Isolated staging

For a temporary local stack use separate private host paths. Prepare `./stage/data` and `./stage/garden.json` with the same permissions as above. Keep notifications disabled in the staging configuration. Existing installations must migrate their data before switching Compose definitions. See [Database setup](DATABASE.md).

```sh
export COMPOSE_PROJECT_NAME=auto-garden-stage COMPOSE_FILE=compose.yaml:compose.stage.yaml
docker compose build --builder server-isolated dashboard
docker compose up -d --no-build --wait dashboard
```

Override the two paths with GARDEN_STAGE_DATA and GARDEN_STAGE_CONFIG. The example binds to loopback and disables automatic restart.

## Firmware compatibility and update policy

Controllers shows the firmware identifier and the API version observed at the last compatible contact. A signed unsupported API version displays a warning until the next compatible poll or server restart. Poll failures block changes. Historical samples and enrollment remain intact.

There is no remote installer. Before any future installation, require operator approval for the exact board and artifact, verify its publisher and digest against a trusted release manifest, and check the hardware profile and API version. Keep a private copy of the complete board configuration and last working firmware for rollback. A portable settings export intentionally omits credentials. Test with equipment disconnected. After interruption, leave outputs disconnected, restore the previous firmware and matching configuration over USB, and verify local control and signed identity before enabling controls. Never retry a pending hold after recovery.

### Relay plans and history

Open a controller’s Plan editor to map GPIOs, available channels and active levels. Circuit labels are installation notes. They never establish circuit capacity, isolation or breaker state. Assign each physical load to exactly one controller. The editor validates assignments within one board and cannot detect shared wiring between boards.

Lighting windows use weekdays 0–6 (Monday through Sunday) followed by local start and end times, one window per line. For example, `01234 22:00 06:00` starts Monday through Friday and continues overnight. Each ventilation rule uses one threshold, a band and two minimum intervals. Exported JSON is a draft for review. Keep calibration, credentials and device-specific safety settings on the Pico. Never replace a private configuration with a draft.

History includes sampled output commands. A transition can occur between polls. The charts show the controller's request without confirming actual load operation. Offline samples are never inferred. A controller continues its saved local rules without waiting for a server action.

Use **Add area** to plan a space before pairing devices. Areas remain after the last controller moves or is removed. Only empty areas can be removed. For a short local alarm that cleared between polls, the server records a single event when the latest incident changes. This feature retains only the most recent incident from the current boot.

### Optional environmental readings

The Pico can report light (`lux`), pressure (`pressure_hpa`), CO₂ (`co2_ppm`), recent motion (`motion`), supplemental temperatures (`bme280_f`, `sht31_f`) and humidity (`humidity_bme280`, `humidity_sht31`). Select a reading for history or CSV. Temperature display units do not change the units of the other readings. Temperature rules and exports use Fahrenheit. For a motion notification choose **At or above**, threshold 1 and hysteresis 1. The Pico holds recent motion for 30 seconds and a slower poll may miss it. Rules can record or notify. They do not command relays.

Enable each sensor locally as described in PROFILES.md in the [thermostat repository](/sickprodigy/Raspberry-Pi-Pico-Thermostat). The server pin editor saves draft assignments only.

## Push versus polling trial

Track [issue 41](/sickprodigy/Auto-Garden/issues/41). Use the matching
`experiment/push-telemetry` thermostat worktree. Use a separate test project,
private garden.json and writable data directory as described above. Keep
the live dashboard and its data separate. The default bind remains loopback.
For an isolated trusted LAN, set GARDEN_BIND to the test server's private
IPv4 address and GARDEN_PORT to an unused port such as 8188 in the trial
checkout's private .env. HTTP is unencrypted. Use a single dashboard process.

```sh
docker compose -p garden-push-trial build --builder server-isolated dashboard
docker compose -p garden-push-trial up -d --no-build --wait dashboard
```

In Controllers use the Pico IPv4 address for polling. Edit that same entry to
`push:abcdef1234567890` using the actual lowercase board ID from the Pico.
Changing the address resets hold permission. The Pico must also switch
transports. Use the same unique key for the same board. The dashboard
skips polling push entries. A signed bootstrap gets a one-use token.
Each authenticated report returns a fresh token. After a lost reply or
restart the next report refreshes the token and the Pico resends current
status. Bootstrap and replayed reports never update last contact.
The dashboard shows Delayed after 60 seconds and uses the configured
offline threshold (default 90 seconds). Offline alerts run on the worker cycle.

Only timed holds can be queued. Requests expire after 60 seconds or on server
restart. A changed schedule mode, duration or target cancels delivery.
Revoking permission cancels unsent requests. Once sent, verify the next
reported mode and targets before retrying. A lost reply can leave delivery
uncertain. No offline history is buffered.

For the host comparison run the following from this checkout with dependencies
installed and the adjacent thermostat worktree present. Check for skipped tests.

```sh
PYTHONPATH=tests GARDEN_TEST_READS=1000 python3 -B -m unittest -v test_pair test_server.Test.test_push
```

The host run uses simulated readings and heap. See AUTO-GARDEN.md in the
thermostat repository for the physical trial.
