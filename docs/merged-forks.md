# Fork review and merge notes

State of the fork network of `fashberg/WThermostatBeca` on 31 December 2026: 72 forks, all branches fetched.
53 have no commits that upstream lacks. The other 19 are below, including titiviking.

Base of this branch: **labodj/WThermostatBeca-labo 1.28.6** (`f939e7b`).

| Fork | Own change | Decision |
|---|---|---|
| labodj (52 commits, Dec 2026) | Rework of MCU, MQTT, Wi-Fi, storage and OTA code, local dial and schedule editor, optional login, tests | Base |
| EECSB (Jul 2026) | Temperature offset with panel compensation | Idea adopted, rewritten (see below) |
| gabrielemur (35, Dec 2026) | Own UI, mDNS name, MCU fixes, nightly GitHub update check | mDNS name ported. Fixes overlap the base. Update check left out: adds about 113 KB and blocks direct OTA |
| GianlucaCollot (2021) | Host name instead of IP in mDNS | Ported |
| titiviking (2022) | Removed `away_mode` from Home Assistant discovery | Already in the base |
| jressel01 (2021–2023) | 64-character Wi-Fi password, MQTT name | Longer passwords already in the base. Its settings layout is now migrated |
| andicoder (Jun 2026) | Resend discovery on MQTT reconnect | Already in the base |
| fraschizzato (2020) | Minimum target 5 °C | Already in the base |
| revin34, marekorok (2022) | Compiler fixes, `away_mode` removal | Already in the base |
| bytecorner (2020) | Include path case | Already in the base |
| absinth84 (Nov 2025) | SDK 3.0.5, unknown BAC mode falls back to cooling | SDK already in the base. The fallback is not wanted: the base reports unknown |
| drakengard780 (Nov 2026) | Web UI, Italian | Left out, the base has its own UI |
| Tigger2014 (2020–2022) | Turn back ON from OFF at the next period | Left out: would undo an "off when away" automation |
| hakspiel (2023) | SHT31 temperature/humidity sensor on D5/D6 | Left out, needs extra hardware |
| olivierbarriere (2021), mtn220 (2023) | BHP-8000 heat pump panel | Incompatible: same data points, other meaning |
| badger707 (2021) | BHT-8000 binary only | No source |
| triolatice (2023) | COM port | Local setting |

`klausahrenberg/WThermostatBeca` 1.36 and later is a separate codebase without a calibration setting for this panel.

## Added in this branch

### Temperature calibration

- −5 to +5 °C in panel steps (0.5 °C on a BHT-002). Set it on the **Temperature calibration** page, with the
  Home Assistant number **Temperature offset**, or by publishing to
  `<base>/cmnd/things/thermostat/properties/temperatureOffset`.
- The setpoint and weekly program are sent to the panel corrected, so heating follows the corrected temperature.
- The panel's display keeps its own uncorrected numbers.
- Panel targets are limited to 5–35 °C. With a +2 °C offset the lowest target is therefore 7 °C.
  A schedule target below it is raised and is not lowered again when the offset is removed.
- In AUTO or ECO the stored manual target is left alone, because writing it could end that mode.
- The ECO target is an installer setting and cannot be corrected. The floor probe is not corrected.
- Differences from EECSB: whole panel steps, so targets do not come back changed; no setpoint command in AUTO;
  refused while the panel is not ready; stored in reserved bytes with a tag.
- A change is also refused while another panel write is unconfirmed, and together with another climate or keypad lock
  command in one JSON message.

The panel has its own compensation too: switch it off, hold Mode and Clock for 5 seconds, code 1 (−9 to +9 °C,
default −1). [Manual](BHT-002-Manual-long.pdf). Prefer it when whole degrees are enough. It also corrects the display.

### Settings migration from 1.20-jrs and 1.20.titiviking

Those builds store a 64-byte Wi-Fi password under the same version byte as fashberg's 32-byte layout. Other firmware
reads every later field 32 bytes too early. This branch recognises the layout by the position of the MQTT port.
Do not use the minimal image as a bridge: it drops the thermostat settings.

One case cannot be told apart: a broker name starting with four digits, such as `2024nas.local`. Such an image is read
as the 32-byte layout. An IP address is safe because of its dots. `tests/test_legacy_layout.py` covers both layouts.

Older firmware cannot read the migrated settings. Going back to 1.20 means entering them again.
