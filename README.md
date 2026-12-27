# Auto-Garden

Auto-Garden is a self-hosted dashboard and monitoring server for Raspberry Pi Pico W thermostats. It collects temperature and optional humidity readings, graphs their history and sends alerts. You can manage one controller or group several by growing area.

**[Set up the server](DASHBOARD.md)** · [Get the thermostat firmware](/sickprodigy/Raspberry-Pi-Pico-Thermostat)

## What runs where

| On the Auto-Garden server | On each Pico W |
| --- | --- |
| Compare readings and equipment status across controllers | Read sensors and switch heating and cooling locally |
| Store history in SQLite and export readings as CSV | Follow the local schedule and enforce equipment timers |
| Request a timed temperature hold | Check the request against local limits and resume the schedule when the hold expires |
| Send alarms and recovery notices | Continue controlling equipment when the server is unavailable |

Auto-Garden runs locally with Docker Compose. Monitoring works without a cloud account, Home Assistant, MQTT or Zigbee. External notifications use only the destinations you configure.

### Planning equipment by area

One Pico W can handle several equipment demands, or you can assign separate controllers to different areas. Today the thermostat supports heating, cooling, circulation and two humidity outputs. [Independent lighting and ventilation](/sickprodigy/Raspberry-Pi-Pico-Thermostat/issues/27) and [dashboard channel planning](/sickprodigy/Auto-Garden/issues/35) are planned. A circuit label in a plan cannot establish electrical capacity or isolation. See the [controller hardware notes](/sickprodigy/Raspberry-Pi-Pico-Thermostat/src/branch/main/README.md#planning-an-eight-channel-controller).

## Using the dashboard

- **Overview** shows temperatures, reading age and heating and cooling status for the selected area. A controller can be online while a sensor reading is stale.
- **Controllers** lets you pair a Pico, prepare hardware and schedule drafts, set sensor rules and manage timed hold permissions. See [controller planning](DASHBOARD.md#controller-permissions-and-planning) and [optional discovery](DASHBOARD.md#optional-lan-discovery).
- **History** charts the last hour, six hours, day or week. The server retains readings for 90 days and leaves gaps where samples are missing.
- **Alarms** records temperature alerts, stale readings, outages and recoveries. [Sensor rules](DASHBOARD.md#rules) support previews, hysteresis and cooldowns. Optional delivery channels include Discord, email and an HTTPS SMS gateway.

The server can only record events it observes. During an outage, the Pico continues running its local controls, but server history and notifications pause.

## Getting started

1. Follow the [Docker Compose setup guide](DASHBOARD.md#start-on-debian) to create a private configuration, build the service and sign in. The default address on the Docker host is <http://127.0.0.1:8187/>.
2. Enable the read-only API using the **AUTO-GARDEN.md** guide in [Raspberry Pi Pico Thermostat](/sickprodigy/Raspberry-Pi-Pico-Thermostat). Give each device its own pairing key.
3. Choose **Add controller** and enter the Pico's private IPv4 address, key, name and growing area. Use the same area name to group controllers. The dashboard starts empty and fills in as readings arrive.
4. Review [alarm delivery options](DASHBOARD.md#alarm-delivery). Leave remote holds disabled until you have verified the controller on your hardware.

## Repository layout

The [server](server/) handles polling, storage and notifications. The [dashboard](dashboard/) contains the browser interface. The [Compose file](compose.yaml) runs them together.

The root-level `main.py`, `Scripts/` and `config.json.Example` belong to the original standalone firmware. They predate the signed API. For a controller that pairs with this server, use [Raspberry Pi Pico Thermostat](/sickprodigy/Raspberry-Pi-Pico-Thermostat).

## License

MIT
