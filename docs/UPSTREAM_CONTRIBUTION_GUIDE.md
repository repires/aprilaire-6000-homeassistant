# AprilAire upstream contribution guide

Status last checked 2026-12-03; verify linked PRs before starting new work.

| Project | Contribution target |
|---|---|
| [chamberlain2007/pyaprilaire](https://github.com/chamberlain2007/pyaprilaire) | Local protocol/library fixes against `develop`. Stable is **0.10.0** (2026-11-17), which HA core `dev` now pins ([core #186563](https://github.com/home-assistant/core/pull/186563)). #126 and #132 are merged to `develop` but are not in 0.10.0; they ship in the next release. |
| [home-assistant/core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/aprilaire) | HA entities and lifecycle, after needed library APIs reach an appropriate release. Introduced in HA **2024.3**. |
| [billda/ha-aprilaire-cloud](https://github.com/billda/ha-aprilaire-cloud) | Complete cloud HA integration. Keep generic model contracts and lifecycle fixes separate from local household policies. |
| [chamberlain2007/aprilaire-ha](https://github.com/chamberlain2007/aprilaire-ha) | Archived; do not submit new implementation work here. |
| [rborkow/pyaprilaire-cloud](https://github.com/rborkow/pyaprilaire-cloud) | Small REST library tested with E-series dehumidifiers; not a multizone thermostat HA replacement. |

## Existing proposals

### pyaprilaire

| Item | State | What it covers |
|---|---|---|
| [#126](https://github.com/chamberlain2007/pyaprilaire/pull/126) | Merged to `develop` | Extended IDENTIFICATION 2 (model 28), SETUP 10 zone settings, Heat Blast read/write and COS. Frame pacing was dropped after 0.10.0rc4 hardware tests showed unpaced bursts were fine. |
| [#132](https://github.com/chamberlain2007/pyaprilaire/pull/132) / [issue #131](https://github.com/chamberlain2007/pyaprilaire/issues/131) | Merged to `develop` | Read the thermostat name from IDENTIFICATION 4 when the 6003 NACKs 5. |
| [Issue #125](https://github.com/chamberlain2007/pyaprilaire/issues/125) | Closed (completed) | Umbrella 6003 findings; everything actionable landed in #126/#132. |
| [#134](https://github.com/chamberlain2007/pyaprilaire/pull/134) / [issue #135](https://github.com/chamberlain2007/pyaprilaire/issues/135) | Open | Stale reconnects (in backoff or mid-dial) reviving a stopped or replaced `SocketClient`; cancelled reconnect leaving `reconnecting` stuck; stale protocol `connection_lost` tearing down the current connection. Supersedes chrillios's [#110](https://github.com/chamberlain2007/pyaprilaire/pull/110) after its review stalled. |
| [#137](https://github.com/chamberlain2007/pyaprilaire/pull/137) / [issue #136](https://github.com/chamberlain2007/pyaprilaire/issues/136) | Open | Each lost connection left its `_queue_loop` running forever (one more per hourly reconnect); the protocol now cancels its queue loop, `connected_action` and NACK retries in `connection_lost`. |

Not proposed: frame resync after a corrupted length byte. This component's `StreamDecoder` resyncs by CRC and pyaprilaire does not, but there is no 6003 capture showing misframed bytes, so there is no evidence to submit.

### home-assistant/core

Branch `aprilaire-late-entities` on `repires/core` ("Add AprilAire entities when their data arrives after setup", the core counterpart of this repo's PR #5) is not opened. `home-assistant/core` forbids agent-authored PRs, so the owner opens it.

### Cloud

- [Cloud #13](https://github.com/billda/ha-aprilaire-cloud/pull/13) (open): 6003 multizone setpoints. Restrict contracts to evidenced models, preserve the 8920W grid and make final-pair validation mode-aware. A similar JSON shape does not establish units, constraints or write support.
- [Cloud #14](https://github.com/billda/ha-aprilaire-cloud/pull/14) (merged): operating-state variants, including split cooling/heating statuses.
- [Cloud #12](https://github.com/billda/ha-aprilaire-cloud/pull/12) (open): explicit thermostat settings `scale` as display-unit evidence; distinguish display preference from Celsius wire values.

The cloud integrations do not use pyaprilaire, so cloud fixes never belong there.

## Contribution boundaries

Submit focused changes with synthetic fixtures, exact behavior and reproducible tests. Never attach tokens, raw account/device IDs, addresses, room names or unsanitized wire dumps. A model name added to an allowlist needs evidence for its wire unit, grid, mode/deadband and zone mapping. Observations from one 6003 two-zone installation do not establish all 6000/6002/8840 devices or SZ3 writes.

The local component owns a compatibility adapter over pyaprilaire 0.9.1; it must not mutate global packet tables/classes. With 0.10.0 now stable and pinned by core, the adapter can be replaced by upstream's client through a tested migration once a release includes #126 and #132. The cloud range policy belongs in this fork unless the upstream maintainer explicitly accepts it; it is opt-in, independent per device/zone and not a physical thermostat lock.

The patch under `patches/` is historical and has been superseded by the linked PRs. It includes old workstation paths and site-specific behavior and must not be applied blindly. Generate future patches with `git diff` against a named upstream commit.

See [the review](IMPLEMENTATION_REVIEW_2026-11-15.md) for evidence, limitations and the ranked roadmap.
