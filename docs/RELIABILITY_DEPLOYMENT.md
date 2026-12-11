# Reliability fixes: implementation and deployment receipt

The findings in [the review](IMPLEMENTATION_REVIEW_2026-11-15.md) were investigated at commit `2860c279c2400dcc6f83f9c383e9e58be5552312`. The user subsequently authorized implementation, testing, deployment, commits, pushes and upstream contributions.

## Shipped behavior

- Local component **1.2.0**: component-owned streaming parser and connection lifecycle; no global library monkey-patches or subnet scanning. Per-connection initialization, paced sends, correlated reads/NACKs, timeout recovery, awaited task cleanup, current availability and validated raw-sensor fallback. Heat Blast is exposed only after readable state is observed.
- Cloud fork **0.4.1**: explicit 6003 and 8920W contracts, separate temperature grids, model/mode-aware deadband and mismatch handling, independent restored secondary-zone range policies, framework shutdown cleanup and supervised WebSocket ping failures.
- Range switches preserve existing unique IDs and saved state; new switches default off. Bounds are configurable on a half-degree Celsius grid. Policy writes are coalesced, throttled and canceled with their owner.
- Climate properties use HA's native-temperature API. Documentation and synthetic protocol samples no longer promise a nonexistent fan entity or claim all secondary-zone local access is impossible.

## Verification

The worktree's **43 offline tests pass** on Python 3.14.9 with HA 2026.11.1. Internet/LAN sockets are disabled during tests. Ruff check, Ruff format check, AST/JSON validation and git whitespace checks pass. One warning originates in HA's aiohttp application class. An independent reviewer identified corrupted-length recovery, unrepresentable range bounds and malformed unit evidence; all have fixes and regression tests.

The local library contribution passes **301 packet/client/constants/socket tests**. A baseline full-library attempt reached 546 passing tests before hanging and being interrupted; its remaining interactive/session tests are not certified.

The cloud contract contribution passes **216 tests**, with **95.04%** statement coverage. The independent shutdown/ping contribution passes **203 tests**, with **95.02%** coverage. Both exceed upstream's 95.01% gate. These runs used the available Python 3.14 environment. Full-package mypy encounters six existing config-flow schema annotation incompatibilities against newer HA typing. A local attempt to provision the upstream Python 3.13 environment could not build its pinned lru-dict dependency because no C compiler is installed; upstream CI remains the check for that exact environment.

## Live acceptance

Both old component directories were backed up privately before replacement. The backup matched the reviewed repository source, so no preexisting deployment changes were overwritten. Backup directory on Hermes:

`~/.hermes/backups/home-assistant/aprilaire-reliability-20261116T035427Z`

All **43 deployed Python/JSON files were read back and SHA-256 checked**. The final deployment manifest fingerprint is `b4e21c00fda872675134098f6411a25baaf6e13d9b6a702b3eddac255ae5a04e`.

After restarting HA core to remove the previous process-wide patches, and again after reloading each entry:

- HA **2026.11.1** reports both entries loaded.
- All **31 AprilAire entities** are available; none reports unknown/unavailable.
- The existing range switch restores on and reports no policy error.
- Compared HVAC modes, heat/cool targets, fan modes and presets are unchanged.
- The current system-log list contains no AprilAire errors/warnings.

Live verification used telemetry and entry reloads. It did not deliberately change thermostat targets, fan mode, Heat Blast, humidity or schedules. Hardware behavior for other firmware/models and SZ3 writes remains unverified.

Rollback: restore the backed-up component files through the existing authenticated File editor, remove the newly introduced `aprilaire/protocol.py` and `aprilaire_cloud/range_lock.py` if reverting completely, then restart HA core. No HA configuration or registry migration is required.

## Repository publication

Source commit [`b7840a4`](https://github.com/repires/aprilaire-6000-homeassistant/commit/b7840a470c2850d717fbeb93759707c80d81dfb8) was pushed to `repires/aprilaire-review` and its remote SHA verified. [Repository PR #1](https://github.com/repires/aprilaire-6000-homeassistant/pull/1) is open. The [Test workflow](https://github.com/repires/aprilaire-6000-homeassistant/actions/runs/43803691588) passed installation, all 43 offline tests, Ruff check and format check on GitHub Actions. The code/JSON deployment hashes match this source commit.

## Upstream contributions

- [pyaprilaire #126](https://github.com/chamberlain2007/pyaprilaire/pull/126): updated against current develop while retaining upstream's newer parser/client APIs; redundant model/length changes removed.
- [Cloud #13](https://github.com/billda/ha-aprilaire-cloud/pull/13): narrowed model contracts and preserved 8920W semantics; added synthetic tests and safe config-flow isolation. Household range policy excluded.
- [Cloud #16](https://github.com/billda/ha-aprilaire-cloud/pull/16): independent coordinator shutdown and WebSocket ping-failure fixes, with regression tests.

These contributions are submitted for upstream review, not merged. No HA core dependency bump was submitted because the required library release is still a candidate.

## Upstream review follow-up (local 1.3.0, 2026-11-16)

The maintainer's review of [pyaprilaire #126](https://github.com/chamberlain2007/pyaprilaire/pull/126#pullrequestreview-5924028348) asked for four changes: `_and_wait` variants, a note that SETUP 10 is undocumented, a comment explaining the pacing, and a Heat Blast COS subscription. All four were made upstream. The PR branch was also rebased onto develop after [#127](https://github.com/chamberlain2007/pyaprilaire/pull/127). The full library suite passes (589 tests), as do ruff check and ruff format.

[HA core #186563](https://github.com/home-assistant/core/pull/186563) is the maintainer's draft bump to pyaprilaire 0.10. It zero-pads MAC addresses and migrates config entries to the padded form. Its Copilot findings about MACs regrouped by `format_mac` are fixed in the current head. An exhaustive offline check over 262,144 legacy MAC shapes found no mismatches.

This component gets the same changes where they apply:

- **Heat Blast COS.** The component writes its own subscription mask. The mask matches 0.9.1's, except that Heat Blast is on. The switch now updates when the thermostat changes, not only on the five-minute poll.
- **Pacing.** The intervals are named constants with the 6003 evidence explained. An unidentified model is paced, as it is upstream.
- **Heat Blast writes.** Each write is confirmed by reading the state back. When the write is not applied or the thermostat is disconnected, the switch raises `HomeAssistantError` instead of returning silently.
- **MAC identity.** Setup compares MACs in zero-padded form. An entry already migrated by core's 0.10 bump therefore still sets up under this component. Stored IDs are not rewritten.

**Verification:** 57 offline tests pass, including 14 new regression tests. Ruff check and ruff format pass.

**Deployment:**

- A fresh backup is at `~/.hermes/backups/home-assistant/aprilaire-upstream-review-20261116T233933Z` (43 files).
- The live files matched the previous release manifest, so no drift was overwritten.
- Five files were installed and checked by read-back hash.
- After the HA core restart, both entries loaded on 2026.11.1. All 31 entities were available, with no changes to compared controls. The range lock restored to on without error, the Heat Blast switch was present, and the system log had no AprilAire entries.
- Heat Blast was not toggled on the live system.

**Rollback:** restore `aprilaire/{__init__,coordinator,protocol}.py` and `aprilaire/manifest.json` from that backup, then restart HA core.

## Hardware test of HA core #186563 and pyaprilaire 0.10.0rc4 (2026-11-16)

The maintainer asked for this on [pyaprilaire #126](https://github.com/chamberlain2007/pyaprilaire/pull/126). The test used a throwaway HA 2026.11.1 instance with the live local entry paused. The entry was created with the built-in integration and pyaprilaire 0.9.1, then the PR integration and rc4 were loaded on the same storage. The live entry was never migrated, and it reloaded with all 31 entities available afterwards.

- **Migration:** the entry went from 1.1 to 1.2. Entity IDs, entity unique IDs and device identifiers were unchanged. This MAC has no octet below 0x10, so only the no-op path ran.
- **Control:** the heat target was moved from 21.0 to 21.5 °C, confirmed, and restored to 21.0. Reconnect took 10 s. There were no unexpected disconnects over three connections, including a 60 s watch.
- **Sync rejected:** the 6003 accepts the 1-byte Sync write (`07 02 01`) and NACKs rc4's 2-byte form (`07 02 01 00`) with 0x13 on every connect. This was reported upstream.
- **Pacing:** unpaced bursts of 11–14 frames did not drop the connection. The disconnects that originally motivated pacing were seen with 0.9.1's parser, so pacing is a precaution rather than a proven requirement. The comment in `protocol.py` was corrected in the repository only. The deployed 1.3.0 still has the old comment, but its code is otherwise identical.

## Cloud 0.4.2: moving the other setpoint to keep the deadband (2026-11-18)

Deployed after merging PR #2. A backup is at `~/.hermes/backups/home-assistant/aprilaire-cloud-042-20261118T210155Z`. The only drift before deploying was the comment-only `aprilaire/protocol.py` change, which this deploy also installed. Live files now match `main`. After the restart on HA 2026.11.2, both entries loaded and all 31 entities were available, with no control changes and no AprilAire log entries.

A live test on the 6003 primary zone (PZ1) used the cloud climate entity. Baseline: heat mode, 21.5/22.0 °C, room 23.0 °C.

| Step | Request | Result |
|---|---|---|
| Prepare | heat mode, widen to 21.5/23.5 | applied |
| Enter auto | `heat_cool` | applied |
| Raise heat into the deadband | heat 22.5, cool unchanged | 22.5/24.5: cool pushed up by 2.0 °C |
| Lower cool into the deadband | cool 23.5, heat unchanged | 21.5/23.5: heat pushed down by 2.0 °C |
| Restore | heat mode, then 21.5/22.0 | exact baseline, confirmed again 30 s later |

Each write was confirmed in 2–7 s. The HVAC stayed idle throughout, and the basement zone (SZ2, range-locked) was not touched.

## Hardware test of pyaprilaire develop and fixes #134, #137, #139, #141 (2026-12-04)

Run from Hermes against the 6003 with the live local entry disabled for each window (about 8 minutes each) and re-enabled automatically; read-only apart from the COS write and sync every connect sends. Scripts and logs are in `~/aprilaire-tools/hwtest-20261203/` on Hermes (logs hold raw frames including the MAC; not published). Library trees: `develop` at `0a9a974`, and develop with the branches merged.

| Scenario | develop | With fixes |
|---|---|---|
| Connect; name, model, Heat Blast, zone settings | all returned | same |
| `_queue_loop` tasks after 4 auto-reconnects | 5 | 1 |
| `stop_listen()` during reconnect backoff: dials afterwards | 1 (reconnected while stopped) | 0 |
| stop + start during backoff: dials / open sockets | 2 / 2 | 1 / 1 |
| One corrupted reply chunk via proxy (stray byte, dropped byte, CNT byte): status reads answered in the next 40 s | 0/6 each, still "connected" | 9/9 each |

The 6003 accepted two simultaneous connections in the restart case. Every connect NACKs CONTROL 3 and SENSORS 4 with 0x21 and IDENTIFICATION 5 with 0x07, which develop logs at ERROR (#138). About 500 captured frames had no bad CRC, stray byte or split read; the largest frame was 52 bytes.

Results were posted on [#134](https://github.com/chamberlain2007/pyaprilaire/pull/134#issuecomment-7400636575) and [#137](https://github.com/chamberlain2007/pyaprilaire/pull/137#issuecomment-7400637269), and are in issues #138 and #140. After each window HA 2026.12.0 reported both entries loaded and all 32 entities available. Nothing was deployed: this component already resyncs, owns and cancels its tasks and logs NACKs at debug, so none of these fixes change its files.


## Local 1.4.0: migration to pyaprilaire 0.10.1 (deployed 2026-12-08)

pyaprilaire 0.10.1 contains everything the component's 0.9.1 adapter added: IDENTIFICATION 2 model decoding, SETUP 10 zone settings, Heat Blast read/write/COS, the IDENTIFICATION 4 name fallback, receive resync and per-connection task cleanup. Version 1.4.0 therefore deletes `aprilaire/protocol.py` and uses `AprilaireClient` directly:

- `wait_for_ready` waits for IDENTIFICATION 2 with `read_mac_address_and_wait` and treats any `AprilaireResponseError` (timeout, NACK, `ConnectionLostError`) as not ready, so HA retries the setup. On a 6003 it then requests zone settings and Heat Blast, which pyaprilaire's connect reads do not include.
- The 60 s poll uses the client's read methods, skips the sensor array once the model has refused it, and does nothing while disconnected.
- Heat Blast writes use `set_heat_blast` and are confirmed with `read_heat_blast_and_wait`.
- Frame pacing is gone; pyaprilaire's queue sends unpaced, which the 6003 handled on 0.10.0rc4/rc5.

Offline: 68 tests pass on Python 3.14.9 with HA 2026.11.1, including a fake-transport 6003 that runs the real 0.10.1 parser, NACK handling, name fallback, Heat Blast write and reconnect/stop task cleanup. Ruff check and format pass.

**Deployment (2026-12-08, commit `66234bc`):**

- Before the deploy, the live `custom_components/aprilaire` matched `main` (`7edf07c`) byte for byte. Backup on Matrix: `/mnt/user/backups/matrix-config-backups/2026-12-08/haos-custom_components-aprilaire-1.3.1-20261208T235440Z.tar` (a second copy is at `/mnt/data/aprilaire-backup-20261208T235440Z.tar` inside HAOS).
- The 13 files were written through the HAOS qemu guest agent, `protocol.py` and `__pycache__` were removed, and all 13 SHA-256 hashes matched the commit. `check_config` was valid. HA core restarted at 23:55:12 UTC and answered again at 23:55:32. The HA container then had pyaprilaire 0.10.1.
- After the restart the entry loaded and the device was unchanged ("Whole Home", 6003, Rev. B, 2.02). All 13 entities were available with the same values as the baseline, including configured zones, Heat Blast and leaving-air temperature.
- Heat Blast round trip: on was confirmed in 0.60 s and off in 0.34 s, and each state held for 10 s.
- At 01:00:20 UTC, after the hourly reconnect, the entry was still loaded, the device was unchanged and all 13 entities were available. The system log had no AprilAire errors, only the expected `pyaprilaire.client` WARNING group for connect-time NACKs (`SENSORS 4`, `IDENTIFICATION 5`, `CONTROL 3`).
- The history shows Heat Blast on/off/on at 00:20:22–37, setpoint 22 → 23 → 23.5 at 00:20:29–33 and fresh air event `3hour` at 00:21:22. None of these changes has an HA context, so they arrived as COS from the thermostat keypad or app, not from the component.
- The 00:56:00–00:56:10 unavailability is the hourly reconnect. 1.3.1 had the same ~15 s gap every hour (14:07, 15:08, … 20:09 on 2026-12-08), so it is not a regression.

**Rollback:** extract the backup tar, write its `aprilaire/` folder back to `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` (restoring `protocol.py`) and restart HA core. HA reinstalls pyaprilaire 0.9.1 from the restored manifest. No configuration or registry migration is involved.

## 2026-12-09: planned-reconnect availability (branch fix/planned-reconnect-availability, c3ccaeb)

- **Problem:** the ~15 s hourly gap noted above made every entity `unavailable` once an hour (15–46 `unavailable` transitions a day in the recorder, Nov 28 – Dec 9; a 60.25-minute period on quiet days). Downstream automations (the climate coordinator, the outdoor-temperature feed) treated each gap as an outage.
- **Cause:** pyaprilaire's `_auto_reconnect_loop` closes the socket every `RECONNECT_INTERVAL` (3600 s) and waits 10 s before reopening. The wait stays: a fast reopen can take the thermostat's second connection slot, which answers as Zone 2.
- **Fix:** the coordinator notes when `client.auto_reconnecting` is set and the link is down, and entities stay available for up to `PLANNED_RECONNECT_GRACE` (60 s). Unplanned drops and stops are still `unavailable` immediately; after 60 s without a connection the entities go `unavailable`.
- **Deployed:** 07:34 UTC, `coordinator.py` and `entity.py` only. Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-09/aprilaire-pre-reconnect-*.tar`. HA restarted; entry loaded on Zone 1 (local setpoint 22.5 = cloud Zone 1). 75 tests pass.
- **Rollback:** extract the tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` and restart HA.

## 2026-12-09: drop wrong DAT attributes (branch fix/drop-wrong-dat-attributes, ccca214)

- **Problem:** pyaprilaire 0.10.1 decodes SETUP 10 bytes 8 and 10 as the DAT limits; the 6003 keeps them as setting indexes in bytes 7 and 8. Live before the deploy: `dat_low_limit_c 7.0`, `dat_high_limit_c 47.5` for a 4 °C / 65 °C setup.
- **Deployed:** 08:18 UTC, `sensor.py` only (live file matched ccca214's parent before the copy; SHA-256 checked after). Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-09/aprilaire-pre-dat-20261209T081803Z.tar`. Config check valid; HA restarted 08:18:43.
- **Verified 08:19:43:** the Configured zones sensor has only `location` left; local climate heat 22.5 on Zone 1, cloud Zone 1 heat 22.5 and Zone 2 heat 21.5; 33 AprilAire entities, none unavailable.
- **Rollback:** extract the tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` and restart HA.

## Local 1.5.0: Zone 2 through a second connection (branch feat/zone-2-second-connection)

- **Change:** new option "Zone 2 (second connection)". When on, the entry opens a second `AprilaireClient` after Zone 1 is ready and adds a Zone 2 device (climate, indoor temperature and humidity). `zones.py` binds each connection to the zone its IDENTIFICATION 2 model reports (28 = Zone 1, else Zone 2), holds data until then, and swaps clients when the connections return in the other order. Writes look the client up at call time.
- **Offline:** 82 tests pass (new `tests/test_zones.py` uses a two-slot fake thermostat: routing, setpoint writes per slot, a forced swapped reconnect, a stale slot 1 making Zone 1 not ready), ruff clean.
- **Hardware, read-only (11:11 UTC):** with HA holding slot 1, the router run outside HA got slot 2, identified it as model 25 "Basement" and routed it to Zone 2 (heat 21.5, indoor 21.5 °C, humidity 51 %); Zone 1 received nothing.
- **Deployed 2026-12-09:** live files matched `main` (9398702) before the copy. Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-09/aprilaire-pre-zone2-20261209T111140Z.tar`. Restarted 11:12 and (after the entity-creation fix, 1c95a30) 11:17; option turned on 11:13 through the options flow.
- **Entities:** `climate.basement_aprilaire_thermostat`, `sensor.basement_aprilaire_indoor_temperature_controlling_sensor`, `sensor.basement_aprilaire_indoor_humidity_controlling_sensor` on device "Basement" (via "Whole Home"). The first build created them before the zone's name arrived (no device, generic IDs); fixed in 1c95a30 and the three entries renamed.
- **Writes (11:19–11:28):** a local Zone 2 setpoint write (21.5 → 21.0 → 21.5) was read back from the thermostat on the Zone 2 connection; the cloud SZ2 entity did not show it within 5 minutes even with forced refreshes. A cloud SZ2 write (21.5 → 21.0 → 21.5) reached the local Zone 2 entity in about 10 s both times. Zone 1 stayed at 22.5 throughout.
- **Log:** only the known connect-time NACKs (IDENTIFICATION 5, CONTROL 3).
- **Rollback:** turn the option off (closes the second connection), or extract the backup tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` and restart HA.
- **Hourly reconnect window (12:12–12:32 UTC):** both local zones stayed available and matched their cloud setpoints in every 5 s sample (0 mismatches); HA held two established connections to port 7000 afterwards. The reconnect itself is not logged at the default level, so it was inferred from the 3600 s interval rather than observed.

## Local 1.5.1: resend CONTROL writes the thermostat ignores (branch fix/retry-ignored-control-writes)

- **Problem:** shortly after a setpoint change made in the AprilAire app (cloud), the 6003 sometimes silently ignores a local CONTROL 1 write: no NACK, no COS, the read-back keeps the old value. Seen on both zones on 2026-12-09: before this change, writes sent right after the app change reached the local entity were dropped in 1 of 3 Zone 1 runs and 3 of 4 Zone 2 runs; writes 10 s or more after the app change were applied.
- **Change:** mode, fan-mode and setpoint writes go through `AprilaireCoordinator.async_write_control`. It reads CONTROL 1 back with `read_control_and_wait` and resends every 5 s, up to 4 sends, while every changed value still reads as it was before the write. A read-back with any other value (the thermostat adjusted the request) is accepted. Values already in place are sent once and not checked. After the last attempt it logs a warning and returns without raising, so callers such as the climate coordinator scripts keep running.
- **Offline:** 89 tests pass, including `tests/test_control_writes.py`, where the fake thermostat applies CONTROL writes and can drop the first N. ruff clean.
- **Deployed 2026-12-09 20:43 UTC:** live files matched `main` before the copy. Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-09/aprilaire-pre-retry-*.tar`. Config check valid; HA restarted, both zones back in about 60 s.
- **Hardware (20:45–20:47 UTC):** the same app-then-immediate-local-write sequence, 2 runs per zone. All 4 local writes were applied; 3 took 6.5–12 s, meaning 1–2 resends, and 1 applied at once.
- **Cloud side effect:** a local write never reaches the AprilAire cloud. When the cloud is asked to set a value the thermostat already has, the write stays unconfirmed (`Accepted device write remained unconfirmed`), so the cloud entity keeps its stale value. Stepping the setpoint through the cloud and back resyncs it.
- **Rollback:** extract the backup tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` and restart HA.

## Local 1.5.2: reopen silent connections (branch fix/silent-connection-watchdog)

- **Incident 2026-12-10:** local Zone 1 (`climate.upstairs_hallway_aprilaire_thermostat` and the rest of its entities) was `unavailable` from 21:16:52 UTC until fixed by hand at 23:52. Basement and the cloud entities kept working; the outdoor-temperature automation failed 78 times. Evidence: `scratch/2026-12-10-aprilaire-zone1-offline/README.md`.
- **Cause:** with both slots taken, the 6003 accepts a third TCP connection and never answers it. It frees a closed connection's slot 10 s to over 40 s later. After the 20:15 HA restart the Zone 2 client sat on such a socket; at the 21:16 hourly reconnect the Zone 1 client landed on the freed slot 2, the router swapped clients, and Zone 1 was left with the silent socket. Its hourly reconnect waits only 10 s, kept losing the race, and nothing checked for a connected socket that never answers.
- **Fix 1:** the coordinator records when each client last connected or got thermostat data. A connection silent for `SILENT_CONNECTION_TIMEOUT` (150 s) is reopened after `SILENT_RECONNECT_WAIT` (120 s), logged at warning level.
- **Fix 2:** a connection opened right after a slot frees can leave its connect reads unanswered. The sensor poll now also re-reads CONTROL 1 (mode, setpoints) and the name while missing, and checks raw data for the controlling sensor (the built-in fallback had hidden it, so Zone 2 showed the Whole Home 23.0 °C).
- **Fix 3 (zones.py):** while slot 2 was still held, a reconnect got a session answering as **model 26** (no name, mode off, Whole Home sensors), and the router bound it to Zone 2. The router now binds only model 28 (Zone 1) and 25 (Zone 2); any other model is closed and retried after 120 s. In two-zone mode every poll re-reads IDENTIFICATION 2, and a connection whose model changes is dropped and reopened, so its data and writes never reach the wrong zone.
- **Slot release times seen:** slot 1 about 10 s to 100 s after close; slot 2 more than 10 minutes, and about an hour after the 20:15 restart. Unconfirmed theory: the 6003 notices a dead connection only when it next sends that zone a COS, and Basement changes rarely.
- **Not a crossover:** Zone 1's controlling sensor dips to 21.5–22.0 °C for seconds to minutes while heating (recorder: Dec 10 20:22–20:44, before this change, with no Zone 2 connection). It comes from the thermostat on the model-28 connection.
- **Offline:** 95 tests pass (fake thermostat accepts and ignores a third connection; Zone 1 and Zone 2 recovery; healthy connections untouched; poll catch-up). Ruff clean.
- **Deployed 2026-12-11 00:02, 00:12 and 00:31 UTC:** live files matched `main` before the copy. Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-10/aprilaire-pre-watchdog-20261211T000210Z.tar`. Config check valid.
- **Rollback:** extract the backup tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire` and restart HA.

## Cloud 0.4.1.1: billda 0.4.1 plus the zone range lock (branch feat/cloud-upstream-0.4.1)

- **Change:** `custom_components/aprilaire_cloud` replaced with billda/ha-aprilaire-cloud `main` at `7b64b6a` (0.4.1 plus the 1.5 °C Celsius deadband). The fork-only range lock (`range_lock.py`, the SZ2/SZ3 lock switch, the `range_min_c`/`range_max_c` options, climate min/max and clamping) is re-applied on top; the whole difference from upstream is `docs/aprilaire_cloud-range-lock.patch`. Our earlier 0.4.2 copy was older than upstream apart from the range lock. The directory is excluded from `ruff format`.
- **Offline:** this repo's 89 tests pass. Three cloud contract tests were updated from the old 2.0 °C gap to upstream's 1.5 °C. billda's own suite against the merged copy: 336 passed; the only change needed was the options-flow test expecting the two range fields.
- **Deployed 2026-12-09 21:05 UTC:** the live copy matched `main` (0.4.2) before the swap. Backup: Matrix `/mnt/user/backups/ha-config-backups/2026-12-09/aprilaire_cloud-pre-0.4.1-*.tar`. Config check valid; HA restarted, both AprilAire entries loaded in about 55 s, no cloud entity unavailable, the range lock came back on (Basement climate limits 18–23 °C).
- **Hardware (21:07–21:09 UTC):** cloud writes Basement 19.5 → 20.0 → 19.5 and Upstairs 22.0 → 22.5 → 22.0 reached the thermostat (local read-back) in 3–7 s. A 17.0 °C request with the lock on was refused by HA (below the entity minimum). With the lock off, a 17.5 °C setpoint was applied; switching the lock on corrected it to 18.0 in 2 s. Everything restored to Basement 19.5 and Upstairs 22.0, lock on. Log: only the known local connect-time NACKs.
- **Rollback:** extract the backup tar over `/mnt/data/supervisor/homeassistant/custom_components/aprilaire_cloud` and restart HA.
