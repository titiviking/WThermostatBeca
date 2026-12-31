"""Temperature calibration through the real thermostat, a UART panel and saved settings.

The user's value is panel + offset. Setpoint and program must reach the panel
corrected, and a refused change must leave panel, state and flash untouched.
"""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import native_support as native
from native_support import ROOT
from test_firmware_loop import build_panel

TAG = 0x54434100
ERASED = 0xFFFFFFFF
# Fixture number, wire steps per °C and the data point of the weekly program.
# 0-11 are BHT and 12-23 BAC, with 0.1, 0.5 and 1 °C steps. 6 adds a floor probe.
CASES = [(0, 10, 101), (4, 2, 101), (8, 1, 101), (12, 10, 104), (16, 2, 104), (20, 1, 104)]


def word(tenths):
    return TAG | (128 + tenths) if tenths else ERASED


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="thermostat-calibration-")
        cls.addClassCleanup(directory.cleanup)
        cls.binary = build_panel(Path(directory.name))

    def run_panel(self, case, commands, stored=None):
        """Return (outgoing DP ids, JSON) for the initial state and each command."""
        model = "1" if case % 24 >= 12 else "0"
        arguments = [self.binary, str(case)] + ([model, f"{stored:08x}"] if stored is not None else [])
        out = subprocess.run(arguments, input="".join(f"{k} {v}\n" for k, v in commands),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(0, out.returncode, out.stderr[-3000:])
        records = []
        for line in out.stdout.splitlines():
            ids, body = line.split("\t")
            records.append((tuple(int(i) for i in ids.split(",") if i), json.loads(body)))
        self.assertEqual(len(commands) + 1, len(records))
        return records

    def test_wrapping_class(self):
        native.NativeTests().compile_run(r'''
#include "Arduino.h"
int main(){
    for(double scale:{1.,2.,10.})for(int steps=int(-5*scale);steps<=int(5*scale);++steps){
        int parsed=99;
        assert(WCalibration::parse(steps/scale,scale,parsed)&&parsed==steps);
        assert(WCalibration::decode(WCalibration::encode(steps,scale),scale)==steps);
        for(int raw=0;raw<=255;++raw)
            assert(WCalibration::toPanel(WCalibration::toUser(raw,steps,scale),steps,scale)==raw);
    }
    int steps=7;
    for(double bad:{5.1,-5.1,0.25,0.05,double(NAN),double(INFINITY),-double(INFINITY)})
        assert(!WCalibration::parse(bad,2,steps)&&steps==7);
    // Erased, zeroed, wrongly tagged and out of range words mean no calibration.
    for(uint32_t stored:{0xffffffffU,0U,0x54434200U|138U,0x54434100U|77U,0x54434100U|179U,0x54434100U})
        assert(WCalibration::decode(stored,2)==0);
    assert(WCalibration::decode(0x54434100U|(128+15),1)==2&&WCalibration::decode(0x54434100U|(128-15),1)==-2);
}
''', 'calibration_arithmetic')

    def test_manual_mode_moves_setpoint_and_program(self):
        for case, scale, program in CASES:
            for offset in (1, -2):
                with self.subTest(case=case, offset=offset):
                    _, changed, wire, same, wire_same, back, wire_back = self.run_panel(case, [
                        ("temperatureOffset", offset), ("@wire", "-"),
                        ("temperatureOffset", offset), ("@wire", "-"),
                        ("temperatureOffset", 0), ("@wire", "-")])
                    self.assertEqual({2, program}, set(changed[0]))
                    self.assertEqual(2, len(changed[0]))
                    self.assertEqual((offset, 21 + offset, 22), tuple(
                        changed[1][k] for k in ("temperatureOffset", "temperature", "targetTemperature")))
                    raw = (22 - offset) * scale
                    self.assertEqual((raw, [raw] * 18, 21 * scale, word(offset * 10)), (
                        wire[1]["setpoint"], wire[1]["program"], wire[1]["room"], wire[1]["word"]))
                    # Repeating a value writes neither to the panel nor to flash.
                    self.assertEqual(((), wire[1]), (same[0], wire_same[1]))
                    self.assertEqual((0, 21, 22), tuple(
                        back[1][k] for k in ("temperatureOffset", "temperature", "targetTemperature")))
                    self.assertEqual((22 * scale, [22 * scale] * 18, ERASED), (
                        wire_back[1]["setpoint"], wire_back[1]["program"], wire_back[1]["word"]))

    def test_smallest_step_and_later_targets(self):
        for case, scale, _ in CASES:
            with self.subTest(case=case):
                step = 1 / scale
                records = self.run_panel(case, [
                    ("temperatureOffset", step), ("@wire", "-"), ("targetTemperature", 20), ("@wire", "-"),
                    ("temperatureOffset", step / 2), ("temperatureOffset", 5.5), ("temperatureOffset", -6),
                    ("temperatureOffset", "nan"), ("temperatureOffset", "1x"), ("@wire", "-")])
                self.assertEqual(word(round(10 * step)), records[2][1]["word"])
                self.assertEqual(((2,), 20), (records[3][0], records[3][1]["targetTemperature"]))
                self.assertEqual(20 * scale - 1, records[4][1]["setpoint"])
                for ids, state in records[5:10]:
                    self.assertEqual(((), step), (ids, state["temperatureOffset"]))
                self.assertEqual(records[4][1], records[10][1])

    def test_auto_keeps_the_mode_and_the_stored_manual_target(self):
        for case, scale, program in CASES:
            with self.subTest(case=case):
                records = self.run_panel(case, [
                    ("schedulesMode", "auto"), ("temperatureOffset", 2), ("@wire", "-"), ("schedulesMode", "off")])
                ids, state = records[2]
                self.assertEqual((program,), ids)  # No DP 2: it could end AUTO.
                self.assertEqual(("auto", 22, 23), (state["schedulesMode"], state["targetTemperature"], state["temperature"]))
                self.assertEqual((22 * scale, [20 * scale] * 18), (records[3][1]["setpoint"], records[3][1]["program"]))
                # The panel's own manual value was not written. It reads corrected.
                self.assertEqual(24, records[4][1]["targetTemperature"])

    def test_eco_keeps_the_mode(self):
        for case, scale, program in CASES:
            with self.subTest(case=case):
                records = self.run_panel(case, [("preset", "away"), ("temperatureOffset", -1), ("@wire", "-"),
                                                ("preset", "none")])
                ids, state = records[2]
                self.assertEqual((program,), ids)
                self.assertTrue(state["ecoMode"])
                self.assertIsNone(state["targetTemperature"])
                self.assertEqual((22 * scale, [23 * scale] * 18), (records[3][1]["setpoint"], records[3][1]["program"]))
                self.assertEqual(21, records[4][1]["targetTemperature"])

    def test_floor_probe_is_not_corrected(self):
        records = self.run_panel(6, [("temperatureOffset", 3)])
        self.assertEqual((24, 24), tuple(r[1]["floorTemperature"] for r in records))
        self.assertEqual((21, 24), tuple(r[1]["temperature"] for r in records))

    def test_panel_limits(self):
        for case, scale, _ in CASES:
            low, high = (10 if case >= 12 else 5), 35
            byte = min(high * scale, 255)
            with self.subTest(case=case):
                records = self.run_panel(case, [
                    ("targetTemperature", low + 1), ("@set-program", low * scale), ("temperatureOffset", 5), ("@wire", "-"),
                    ("temperatureOffset", 0), ("@wire", "-")])
                self.assertEqual((low * scale, [low * scale] * 18), (records[4][1]["setpoint"], records[4][1]["program"]))
                # The panel's echo shows what it really accepted.
                self.assertEqual(low + 5, records[3][1]["targetTemperature"])
                records = self.run_panel(case, [
                    ("targetTemperature", high), ("@set-program", byte), ("temperatureOffset", -5), ("@wire", "-")])
                self.assertEqual((high * scale, [byte] * 18), (records[4][1]["setpoint"], records[4][1]["program"]))
                self.assertEqual(high - 5, records[3][1]["targetTemperature"])
        # A BHT installer can allow 45 °C. Keep such a program value.
        records = self.run_panel(4, [("@set-program", 80), ("temperatureOffset", -1), ("@wire", "-"),
                                     ("temperatureOffset", 1), ("@wire", "-")])
        self.assertEqual(([80] * 18, [76] * 18), (records[3][1]["program"], records[5][1]["program"]))

    def test_combined_commands_are_refused_in_any_order(self):
        others = [("targetTemperature", 20), ("mode", "auto"), ("schedulesMode", "auto"), ("preset", "away"),
                  ("ecoMode", True), ("deviceOn", False), ("holdState", "eco"), ("locked", True)]
        for case in (4, 16):
            commands = [("-", json.dumps(dict(order), separators=(",", ":"))) for other in others
                        for order in ([("temperatureOffset", 1), other], [other, ("temperatureOffset", 1)])]
            records = self.run_panel(case, [*commands, ("@wire", "-"), ("-", '{"temperatureOffset":1}')])
            for command, record in zip(commands, records[1:-2], strict=True):
                with self.subTest(case=case, command=command):
                    self.assertEqual(records[0], record)
            self.assertEqual(0, records[-2][1]["commits"])
            self.assertEqual(1, records[-1][1]["temperatureOffset"])

    def test_web_form(self):
        for case, scale, program in CASES:
            with self.subTest(case=case):
                records = self.run_panel(case, [
                    ("@form", 1), ("@wire", "-"), ("@calibration-page", "-"), ("@form", 1), ("@form", "abc"),
                    ("@form", 6), ("@form", 0.5 / scale), ("@wire", "-")])
                self.assertEqual({2, program}, set(records[1][0]))
                self.assertEqual((200, 1, 22, 22), (records[1][1]["status"], *(
                    records[1][1]["state"][k] for k in ("temperatureOffset", "temperature", "targetTemperature"))))
                html = records[3][1]["html"]
                self.assertIn("action='/save_thermostat_calibration' method='post'", html)
                self.assertIn("name='csrf' value='fixture'", html)
                self.assertIn(f"min='-5' max='5' step='{1 / scale:.1f}' value='1.0' required", html)
                self.assertEqual([200, 400, 400, 400], [r[1]["status"] for r in records[4:8]])
                self.assertTrue(all(not ids and body["state"]["temperatureOffset"] == 1 for ids, body in records[4:8]))
                self.assertEqual(records[2][1], records[8][1])

    def test_refused_while_the_panel_is_not_ready(self):
        for case in (4, 16):
            for situation, expected in (("pending", (6,)), ("silent", ()), ("busy", ())):
                with self.subTest(case=case, situation=situation):
                    initial, before, refused, wire, accepted = self.run_panel(case, [
                        ("@wire", "-"), (f"@form-{situation}", 1), ("@wire", "-"), ("@form", 1)])
                    self.assertEqual((expected, 503), (refused[0], refused[1]["status"]))
                    self.assertEqual(before[1], wire[1])
                    for field in ("temperatureOffset", "temperature", "targetTemperature"):
                        self.assertEqual(initial[1][field], refused[1]["state"][field])
                    self.assertEqual((200, 1), (accepted[1]["status"], accepted[1]["state"]["temperatureOffset"]))

    def test_stale_report_during_the_write_is_not_sent_back(self):
        for case, scale, _ in CASES:
            with self.subTest(case=case):
                changed, wire = self.run_panel(case, [("@form-stale", 1), ("@wire", "-")])[1:]
                self.assertEqual((21 * scale, [21 * scale] * 18), (wire[1]["setpoint"], wire[1]["program"]))
                self.assertEqual((200, 22), (changed[1]["status"], changed[1]["state"]["targetTemperature"]))

    def test_failed_save_changes_nothing(self):
        for case in (4, 16):
            with self.subTest(case=case):
                start, before, _, failed, wire = self.run_panel(case, [
                    ("@wire", "-"), ("@fail-save", 1), ("@form", 1), ("@wire", "-")])
                self.assertEqual(((), 500, start[1]["temperature"], 0), (
                    failed[0], failed[1]["status"], failed[1]["state"]["temperature"], failed[1]["state"]["temperatureOffset"]))
                for key in ("setpoint", "program", "word"):
                    self.assertEqual(before[1][key], wire[1][key])
                start, _, failed = self.run_panel(case, [("@fail-save", 1), ("temperatureOffset", 1)])
                self.assertEqual(((), start[1]), failed)  # MQTT reports the value in use.

    def test_stored_offset_after_reboot(self):
        for case, scale, _ in CASES:
            with self.subTest(case=case):
                # The panel still holds 22 °C on its own scale.
                state, wire = self.run_panel(case, [("@wire", "-")], stored=word(-20))
                self.assertEqual((-2, 19, 20), tuple(
                    state[1][k] for k in ("temperatureOffset", "temperature", "targetTemperature")))
                self.assertEqual((22 * scale, 0), (wire[1]["setpoint"], wire[1]["commits"]))
        for damaged in (0, ERASED, TAG, TAG | 0xFF, 0x54434200 | 138):
            self.assertEqual(0, self.run_panel(4, [], stored=damaged)[0][1]["temperatureOffset"])

    def test_reserved_word_keeps_its_place(self):
        # DP bytes 5-8 of the test image are the first reserved word on flash.
        text = (ROOT / "WThermostat/WBecaDevice.h").read_text()
        keys = re.findall(r"network->getSettings\(\)->set(?:Byte|UnsignedLong)\((PROP_\w+)", text)
        self.assertEqual(["PROP_BECABITS1", "PROP_BECABITS2", "PROP_DEADZONETEMP", "PROP_BECARES1", "PROP_BECARES5",
                          "PROP_THERMOSTATMODEL", "PROP_SCHEDULESDAYOFFSET"], keys)


if __name__ == "__main__":
    unittest.main()
