# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import diagnostics as d
import backend as b
import profiles as p

class TestDiagnostics(unittest.TestCase):
    def test_hide_uuid_and_paths(self):
        uuid="12345678-0000-4000-8000-0123456789ab"
        self.assertNotIn(uuid,d.redact(uuid))
        self.assertNotIn("private-user",d.redact("/home/private-user/file.json"))
        self.assertNotIn("/run/user/1000",d.redact("/run/user/1000/kscreen"))
    def test_report_contains_modes_not_identifiers(self):
        out=b.parse_outputs((Path(__file__).parent/"demo.txt").read_text())
        report=d.make_report("0.5",out,"DP-2","HDMI-A-1",demo=True)
        for o in out.values():self.assertNotIn(o.uuid,report)
        self.assertIn("2560x1440@120",report)
        self.assertIn("3840x2160@119.88",report)
        self.assertIn("simulation",report)
    def test_bounded_events(self):
        with TemporaryDirectory() as t:
            for i in range(d.MAX_EVENTS+3):
                d.record_event(t,"test",f"message {i} /home/private-user/demo")
            events=d.read_events(t)
            self.assertEqual(len(events),d.MAX_EVENTS)
            self.assertNotIn("private-user",str(events))
            self.assertIn("message 3",events[0]["message"])
    def test_legacy_record_force_stripped(self):
        out=b.parse_outputs((Path(__file__).parent/"demo.txt").read_text())
        req=b.preset("quality");req["force"]=True
        record=p.profile_record("Test",req,p.pair_identity(out["DP-2"],out["HDMI-A-1"]))
        self.assertNotIn("force",record["profile"])
    def test_no_display_report(self):
        report=d.make_report("0.5",{},error="Missing /home/private-user/thing")
        self.assertIn("No display information",report)
        self.assertNotIn("private-user",report)

if __name__=="__main__":
    unittest.main()
