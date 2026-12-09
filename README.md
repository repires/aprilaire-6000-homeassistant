# AprilAire 6003 local and cloud integrations for Home Assistant

This repository provides a local `aprilaire` override and an `aprilaire_cloud` fork for AprilAire 6003 zoned systems. It targets **Home Assistant 2026.11.1 or newer**. Cloud thermostat support is experimental and restricted to evidenced contracts.

## Choosing an integration

| Integration | Supported use |
|---|---|
| Local TCP (`aprilaire`, version 1.5.0) | The networked primary thermostat (and, with the Zone 2 option, the second zone of a two-zone 6003), IAQ/equipment telemetry, a fan-mode select, Heat Blast when its state is readable, leaving/return-air sensors when installed, and reported zone count. |
| Cloud (`aprilaire_cloud`, billda 0.4.1 `main` plus the zone range lock, version 0.4.1.1) | Reported PZ1/SZ2/SZ3 zones. Setpoint writes on 6003/6003_GS use Celsius wire values and a 0.5°C grid; 8920W/8920W_GS retain their confirmed single-zone Fahrenheit-display contract and whole-Fahrenheit grid. Unknown contracts remain read-only. Existing supported dehumidifier behavior is retained. |

The tested 6003 serves Zone 2 locally on a second connection (see [Zone 2 through a second connection](#zone-2-through-a-second-connection)). Three-zone or larger systems are untested. Cloud SZ2 writes were previously reported on one two-zone 6003 installation; other configurations require their own validation.

Don't point other local clients at the thermostat: it has one connection slot per zone, and the integration uses one (or, with Zone 2 on, both). The custom local component overrides HA's built-in `aprilaire` integration. Keep one automation owner for each controlled setting to avoid local/cloud automations competing. Fan mode is a request; ventilation, humidification and other zones can keep the blower running. There is a fan-mode **select**, not a standalone `fan` entity.

## Installation

Back up any existing custom component directories, then copy the desired folders from `custom_components/` into HA's `/config/custom_components/`. Restart Home Assistant to import the new Python modules. Add/reconfigure the local integration with its actual host and port (typically 7000 for the tested 6003); use a DHCP reservation or stable hostname. Automatic subnet scanning is not performed.

For cloud setup, use an AprilAire Healthy Air (`aprilaire.io`) account. A successful HTTP PATCH means accepted, not necessarily applied: delayed writes are reconciled through WebSocket and bounded REST checks. A write that remains unconfirmed is logged. Preserve HA configuration/backups as credentials are stored in config-entry data.

## Optional secondary-zone range policy

Each supported 6003 secondary zone has its own temperature range-lock switch. New switches default **off**; existing switch IDs and saved on/off states are preserved. The default range is **18–23°C**. Change the bounds in the cloud integration's options; the range must span at least 2°C and bounds must be on the 0.5°C grid.

This is a reactive HA policy, not a physical keypad lock or an authorization boundary. Enforcement requires HA, cloud connectivity, manage access and an available device. Corrections are coalesced, limited to one attempt per zone per minute, and canceled on unload/disable. Only active single-mode setpoints are clamped; auto pairs retain at least the conservative 3°F separation. A failed correction is exposed in the switch's `last_error` attribute and retried only on a later update after the cooldown. If the switch entity is disabled, its saved policy is not activated on startup.

The range currently shares configured bounds within one cloud config entry; enablement and correction tasks are independent per device and zone. SZ2 does not inherently mean Basement. Entity registry IDs are preserved when display names change.

## Zone 2 through a second connection

A two-zone 6003 accepts two connections on port 7000. Each new connection takes the lowest free slot: slot 1 answers as Zone 1, slot 2 as Zone 2, with that zone's own identification (model 25 and its name on the tested unit), setpoints, mode and indoor sensors. A third connection is refused. A connection keeps its zone until it closes.

- Turn it on in the local integration's options: **Settings → Devices & services → AprilAire → Configure → Zone 2 (second connection)**. The entry reloads, opens the second connection after Zone 1 is ready, and adds a device named after the zone (for example "Basement", linked via the thermostat) with a climate entity and indoor temperature and humidity sensors. Shared equipment (humidifier, fresh air, Heat Blast, LAT, zone count) stays on the thermostat device.
- Each connection's zone is taken from the model it reports (28 = Zone 1, anything else = Zone 2), not from which client opened it. If both connections drop together and come back in the other order, the integration swaps them, so writes always go out on the connection that serves the zone.
- With Zone 2 on, both slots are in use: any other local client (a diagnostic probe, a second Home Assistant) is refused.
- If a stale connection holds slot 1 when Home Assistant starts, Zone 1's connection answers as Zone 2; setup is then not ready and retries until the stale socket closes.
- The cloud integration shows local Zone 2 changes late (minutes) or only after its own refresh; changes made through the cloud reach the local entities within about 10 seconds.

## Outdoor temperature from Home Assistant

With the installer setting **Outdoor Temperature Sensor = Automation**, the thermostat takes its outdoor temperature from the local connection instead of a wired sensor. That enables Humidifier Mode Automatic, the High/Low Vent Temperature limits and "HVAC Fan with Vent: Yes with High & Low limits".

- Action: `aprilaire.set_outdoor_temperature` (`temperature` in °C, optional `config_entry_id`). It writes over the integration's own connection, reads the value back, and raises if the thermostat refuses it (the setting is not Automation).
- The thermostat drops a written value after 10 minutes, and when the installer menu closes. It then shows "lost outdoor automation" on the screen and the AprilAire app sends "Outdoor temperature fault" for each zone.
- [`docs/examples/aprilaire_outdoor_temperature.yaml`](docs/examples/aprilaire_outdoor_temperature.yaml) is a package that sends `weather.forecast_home`'s temperature every 2 minutes, on start and when the weather updates. Copy it to `/config/packages/`.
- Before turning Automation off again, disable that automation; otherwise every run logs an error.

## Development and validation

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/pytest -q
.venv/bin/ruff check custom_components tests
.venv/bin/ruff format --check custom_components tests
```

Offline tests disable Internet/LAN sockets and use fake transports or synthetic device payloads. They exercise frame reassembly/CRC/NACKs, reconnect initialization and cleanup, model gates, units/grids, deadband, range policies, availability/fallback and WebSocket failures. They do not establish support for every hardware/firmware combination.

`tools/probe_*.py` are historical active probing scripts: they disable a HA entry and open a thermostat connection. Do not import them as tests or run them alongside the integration. `tools/aprilaire_6003_probe_sample.json` contains synthetic payloads derived from observations; identifiers were replaced and the original CRC-validity claims removed. It is not an original wire capture.

## Research and upstream work

- [Implementation review and ranked findings](docs/IMPLEMENTATION_REVIEW_2026-11-15.md)
- [Observed protocol reference](docs/PROTOCOL_6000_ZONING.md)
- [Current upstream contribution guide](docs/UPSTREAM_CONTRIBUTION_GUIDE.md)

Since 1.4.0 the local component uses pyaprilaire 0.10.1's own `AprilaireClient`; the 0.9.1 compatibility adapter (`protocol.py`) was removed because 0.10.1 contains its 6003 decoding, name fallback, receive resync and task cleanup. The component adds only Home Assistant behavior on top: the 6003 sensor fallback, catch-up polling for zone count and Heat Blast, Heat Blast read-back confirmation, late entity creation and (1.5.0) the Zone 2 connection router. Prefer upstream/core adoption as equivalent behavior reaches stable releases.
