# AprilAire upstream contribution guide

Status last checked 2026-12-08; verify linked PRs before starting new work.

| Project | Contribution target |
|---|---|
| [chamberlain2007/pyaprilaire](https://github.com/chamberlain2007/pyaprilaire) | Local protocol/library fixes against `develop`. Stable is **0.10.1** (2026-12-08, release PR [#156](https://github.com/chamberlain2007/pyaprilaire/pull/156)) and includes all 6003 and client fixes below. HA core `dev` still pins 0.10.0 ([core #186563](https://github.com/home-assistant/core/pull/186563)); the bump is [core #197263](https://github.com/home-assistant/core/pull/197263) (open). Tracking issue [#148](https://github.com/chamberlain2007/pyaprilaire/issues/148) stays open until that lands. |
| [home-assistant/core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/aprilaire) | HA entities and lifecycle, after needed library APIs reach an appropriate release. Introduced in HA **2024.3**. |
| [billda/ha-aprilaire-cloud](https://github.com/billda/ha-aprilaire-cloud) | Complete cloud HA integration. Keep generic model contracts and lifecycle fixes separate from local household policies. |
| [chamberlain2007/aprilaire-ha](https://github.com/chamberlain2007/aprilaire-ha) | Archived; do not submit new implementation work here. |
| [rborkow/pyaprilaire-cloud](https://github.com/rborkow/pyaprilaire-cloud) | Small REST library tested with E-series dehumidifiers; not a multizone thermostat HA replacement. |

## Existing proposals

### pyaprilaire

| Item | State | What it covers |
|---|---|---|
| [#126](https://github.com/chamberlain2007/pyaprilaire/pull/126) | Merged (`0.10.1`) | Extended IDENTIFICATION 2 (model 28), SETUP 10 zone settings, Heat Blast read/write and COS. Frame pacing was dropped after 0.10.0rc4 hardware tests showed unpaced bursts were fine. |
| [#132](https://github.com/chamberlain2007/pyaprilaire/pull/132) / [issue #131](https://github.com/chamberlain2007/pyaprilaire/issues/131) | Merged (`0.10.1`) | Read the thermostat name from IDENTIFICATION 4 when the 6003 NACKs 5. |
| [Issue #125](https://github.com/chamberlain2007/pyaprilaire/issues/125) | Closed (completed) | Umbrella 6003 findings; everything actionable landed in #126/#132. |
| [#134](https://github.com/chamberlain2007/pyaprilaire/pull/134) / [issue #135](https://github.com/chamberlain2007/pyaprilaire/issues/135) | Merged (`0.10.1`) | Stale reconnects (in backoff or mid-dial) reviving a stopped or replaced `SocketClient`; cancelled reconnect leaving `reconnecting` stuck; stale protocol `connection_lost` tearing down the current connection. Supersedes chrillios's [#110](https://github.com/chamberlain2007/pyaprilaire/pull/110) after its review stalled. |
| [#137](https://github.com/chamberlain2007/pyaprilaire/pull/137) / [issue #136](https://github.com/chamberlain2007/pyaprilaire/issues/136) | Merged (`0.10.1`) | Each lost connection left its `_queue_loop` running forever (one more per hourly reconnect); the protocol now cancels its queue loop, `connected_action` and NACK retries in `connection_lost`. |
| [#139](https://github.com/chamberlain2007/pyaprilaire/pull/139) / [issue #138](https://github.com/chamberlain2007/pyaprilaire/issues/138) | Merged (`0.10.1`) | A 6003 NACKs CONTROL 3 and SENSORS 4 with 0x21 (and IDENTIFICATION 5 with 0x07) on every connect; terminal NACKs on optional connect-time reads are now logged at warning instead of error while keeping caller read NACKs at error. |
| [#141](https://github.com/chamberlain2007/pyaprilaire/pull/141) / [issue #140](https://github.com/chamberlain2007/pyaprilaire/issues/140) | Merged (`0.10.1`) | One stray, dropped or corrupted CNT byte left the client deaf (still "connected") until reconnect; the receive buffer now resyncs on the next CRC-valid frame, as this component's `StreamDecoder` does. Not seen from a 6003 in ~500 captured frames; proven with a corrupting proxy in front of the real thermostat. |
| [#143](https://github.com/chamberlain2007/pyaprilaire/pull/143) / [issue #142](https://github.com/chamberlain2007/pyaprilaire/issues/142) | Merged (`0.10.1`) | PR title lint failed at startup on every PR from 2026-12-03, because GitHub now blocks `pull_request_target` on public repos by default. Switched to `pull_request`; verified on the PR itself. |
| [#145](https://github.com/chamberlain2007/pyaprilaire/pull/145) / [issue #144](https://github.com/chamberlain2007/pyaprilaire/issues/144) | Merged (`0.10.1`) | README "Using the library" section (example run against the mock server), and `-p 7000` in CLI examples, because the CLI defaults to the mock server's 7001. |
| [#147](https://github.com/chamberlain2007/pyaprilaire/pull/147) / [issue #146](https://github.com/chamberlain2007/pyaprilaire/issues/146) | Merged (`0.10.1`) | Set `asyncio_default_fixture_loop_scope` to silence the pytest-asyncio deprecation warning. |
| [#155](https://github.com/chamberlain2007/pyaprilaire/pull/155) / [issue #154](https://github.com/chamberlain2007/pyaprilaire/issues/154) | Merged (`0.10.1`) | Fail pending `wait_for_response` calls immediately with `ConnectionLostError(AprilaireResponseError)` on disconnect or `stop_listen()`. |
| [#157](https://github.com/chamberlain2007/pyaprilaire/pull/157) | Merged (`0.10.1`) | Maintainer test covering `AprilaireClient.set_heat_blast`, bringing `#156` to 100% coverage. |
| [#156](https://github.com/chamberlain2007/pyaprilaire/pull/156) / [issue #148](https://github.com/chamberlain2007/pyaprilaire/issues/148) | Merged; `0.10.1` on PyPI (issue open) | Release PR for `0.10.1`, merged 2026-12-08. Issue #148 waits on the HA core bump [core #197263](https://github.com/home-assistant/core/pull/197263), opened by the maintainer on 2026-12-08. It only changes the pin; it does not add the `ConnectionLostError` handling in `coordinator.wait_for_ready()` suggested in #148, so a connection lost during that read would surface as a setup error rather than a retry. |
| [Issue #38](https://github.com/chamberlain2007/pyaprilaire/issues/38#issuecomment-7401106115) | Comment | S86W temperature (5/0x13). 6003 probe: 5/0x13 and 5/9 NACK 0x07, connection survives NACKs; 8/2 is 14 bytes on the 6003 too, so length can't identify an S86, but the S86's 8/2 decodes as model 36. Waiting on S86 confirmation before any PR. |


### home-assistant/core

Branch `aprilaire-late-entities` on `repires/core` ("Add AprilAire entities when their data arrives after setup", the core counterpart of this repo's PR #5) is not opened. `home-assistant/core` forbids agent-authored PRs, so the owner opens it.

### Cloud

- [Cloud #13](https://github.com/billda/ha-aprilaire-cloud/pull/13) (open, rebased on 0.4.0b5, no maintainer response since the 2026-11-26 ping): 6003 multizone setpoints. Restrict contracts to evidenced models, preserve the 8920W grid and make final-pair validation mode-aware. A similar JSON shape does not establish units, constraints or write support.
- [Cloud #14](https://github.com/billda/ha-aprilaire-cloud/pull/14) (merged, released in 0.4.0b5 on 2026-11-17; already in this repo's fork): operating-state variants, including split cooling/heating statuses.
- [Cloud #15](https://github.com/billda/ha-aprilaire-cloud/pull/15), [#16](https://github.com/billda/ha-aprilaire-cloud/pull/16), [#17](https://github.com/billda/ha-aprilaire-cloud/pull/17) (open, no review yet): docs on auto-created areas, coordinator shutdown/ping reconnect, deadband by moving the companion setpoint (stacked on #13).
- [Cloud #12](https://github.com/billda/ha-aprilaire-cloud/pull/12) (open): explicit thermostat settings `scale` as display-unit evidence; distinguish display preference from Celsius wire values.

The cloud integrations do not use pyaprilaire, so cloud fixes never belong there.

## Contribution boundaries

Submit focused changes with synthetic fixtures, exact behavior and reproducible tests. Never attach tokens, raw account/device IDs, addresses, room names or unsanitized wire dumps. A model name added to an allowlist needs evidence for its wire unit, grid, mode/deadband and zone mapping. Observations from one 6003 two-zone installation do not establish all 6000/6002/8840 devices or SZ3 writes.

The local component owns a compatibility adapter over pyaprilaire 0.9.1; it must not mutate global packet tables/classes. pyaprilaire 0.10.1 is the first stable release with #126 and #132 (plus #137, #141 and #155, which cover the adapter's own task cleanup and `StreamDecoder` resync), so the adapter can now be replaced by upstream's client through a tested migration. Plan it after [core #197263](https://github.com/home-assistant/core/pull/197263) merges, so the custom component and core pin the same version, and validate it on the 6003 before deploying. The adapter's 0.30 s frame pacing has no upstream equivalent and is not needed (unpaced bursts were fine on 0.10.0rc4/rc5). The cloud range policy belongs in this fork unless the upstream maintainer explicitly accepts it; it is opt-in, independent per device/zone and not a physical thermostat lock.

The patch under `patches/` is historical and has been superseded by the linked PRs. It includes old workstation paths and site-specific behavior and must not be applied blindly. Generate future patches with `git diff` against a named upstream commit.

See [the review](IMPLEMENTATION_REVIEW_2026-11-15.md) for evidence, limitations and the ranked roadmap.
