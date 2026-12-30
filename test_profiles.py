# SPDX-License-Identifier: GPL-3.0-only
"""Tests for universal pair selection and saved profiles, without real outputs."""
import copy
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import backend as b
import profiles as p
from test_backend import FakeKDE

class TestProfiles(unittest.TestCase):
    def setUp(self):
        self.f=FakeKDE()
        self.o=self.f.read()
        self.a=self.o[b.PC_DEFAULT]
        self.b=self.o[b.TV_DEFAULT]
    def other(self):
        self.a.uuid="monitor-x"
        self.b.uuid="monitor-y"
        self.a.name="DP-5"
        self.b.name="HDMI-A-3"
        self.o={x.name:x for x in (self.a,self.b)}
    def test_existing_user_exact_presets(self):
        for k in p.BUILTINS:
            self.assertEqual(p.adaptive_preset(k,self.a,self.b),b.preset(k))
            b.build_plan(self.o,self.a.name,self.b.name,p.adaptive_preset(k,self.a,self.b))
    def test_tv_performance(self):
        _,cmd,am,bm=b.build_plan(self.o,self.a.name,self.b.name,b.preset("tv-performance"))
        self.assertIsNone(am)
        self.assertEqual(bm.spec,[2560,1440,120])
        self.assertIn("output.DP-2.disable",cmd)
    def test_cinema(self):
        _,_,_,bm=b.build_plan(self.o,self.a.name,self.b.name,b.preset("tv-cinema"))
        self.assertEqual(bm.spec,[3840,2160,60])
    def test_require_setup_for_unknown_pair(self):
        self.other()
        self.assertEqual(p.resolve_pair(self.o),("DP-5","HDMI-A-3",False))
        pair=p.pair_identity(self.a,self.b)
        self.assertEqual(p.resolve_pair(self.o,pair),("DP-5","HDMI-A-3",True))
    def test_demo_auto_pair_after_rename(self):
        self.a.name="DP-9";self.b.name="HDMI-A-5"
        self.o={x.name:x for x in (self.a,self.b)}
        self.assertEqual(p.resolve_pair(self.o,demo=True),("DP-9","HDMI-A-5",True))
    def test_persist_pair_on_connector_rename(self):
        pair=p.pair_identity(self.a,self.b)
        self.a.name="DP-9";self.b.name="HDMI-A-5"
        self.o={x.name:x for x in (self.a,self.b)}
        self.assertEqual(p.resolve_pair(self.o,pair),("DP-9","HDMI-A-5",True))
    def test_different_uuid_same_connector_refused(self):
        pair=p.pair_identity(self.a,self.b)
        self.a.uuid="new-screen"
        self.assertFalse(p.resolve_pair(self.o,pair)[2])
    def test_explicit_pair(self):
        self.other()
        self.assertEqual(p.resolve_pair(self.o,None,self.a.name,self.b.name),(self.a.name,self.b.name,True))
        with self.assertRaises(b.DisplayError):p.resolve_pair(self.o,None,self.a.name,None)
        with self.assertRaises(b.DisplayError):p.resolve_pair(self.o,None,self.a.name,self.a.name)
    def test_duplicate_uuid_fails_closed(self):
        pair=p.pair_identity(self.a,self.b)
        third=copy.deepcopy(self.a);third.name="DP-7";self.o[third.name]=third
        self.assertFalse(p.resolve_pair(self.o,pair)[2])
    def test_generic_1080_and_4k(self):
        self.other()
        self.a.modes=[b.Mode("1",1920,1080,59.94,False,True),b.Mode("2",1920,1080,144,True),b.Mode("3",1920,1080,120)]
        self.b.modes=[b.Mode("4",3840,2160,60,False,True),b.Mode("5",1920,1080,120,True),b.Mode("6",3840,2160,119.88)]
        for k in p.BUILTINS:
            pr=p.adaptive_preset(k,self.a,self.b)
            b.build_plan(self.o,self.a.name,self.b.name,pr)
        self.assertEqual(p.adaptive_preset("performance",self.a,self.b)["pc"],[1920,1080,120])
        self.assertEqual(p.adaptive_preset("desktop",self.a,self.b)["pc"],[1920,1080,144])
        self.assertEqual(p.adaptive_preset("quality",self.a,self.b)["tv_scale"],2)
    def test_tv_performance_independent_of_pc(self):
        self.other()
        self.a.modes=[b.Mode("1",1920,1080,120,True,True)]
        self.b.modes=[b.Mode("2",3840,2160,60,False,True),b.Mode("3",2560,1440,120),b.Mode("4",1920,1080,120,True)]
        self.assertEqual(p.adaptive_preset("tv-performance",self.a,self.b)["tv"],[2560,1440,120])
    def test_worker_refuses_changed_uuid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"switch";root.mkdir()
            b.atomic_json(root/"request.json",{"pc":self.a.name,"tv":self.b.name,"profile":b.preset("quality"),
                         "identities":{self.a.name:"wrong-uuid",self.b.name:self.b.uuid}})
            with patch.object(b,"enumerate_outputs",self.f.read),patch.object(b,"doctor",self.f.doctor):
                b.transaction(root)
            self.assertEqual(b.read_json(root/"status.json")["phase"],"failed")
            self.assertEqual(self.f.calls,[])
    def test_generic_60hz_only(self):
        self.other()
        self.a.modes=[b.Mode("1",1920,1080,60,True,True)]
        self.b.modes=[b.Mode("2",1920,1080,60,True,True)]
        for k in p.BUILTINS:
            pr=p.adaptive_preset(k,self.a,self.b)
            self.assertEqual(pr["pc"],[1920,1080,60])
            self.assertEqual(pr["tv"],[1920,1080,60])
            b.build_plan(self.o,self.a.name,self.b.name,pr)
    def test_high_refresh_native(self):
        self.other()
        self.a.modes=[b.Mode("1",1920,1080,360,True,True)]
        self.b.modes=[b.Mode("2",1920,1080,60,True,True)]
        pr=p.adaptive_preset("pc-only",self.a,self.b)
        self.assertEqual(pr["pc"],[1920,1080,360])
        b.build_plan(self.o,self.a.name,self.b.name,pr)
    def test_save_reload_and_other_pair_guard(self):
        pair=p.pair_identity(self.a,self.b)
        r=p.profile_record("TV game",b.preset("tv-performance"),pair)
        self.assertEqual(r["profile"]["name"],"custom")
        self.assertEqual(p.valid_records([r,{},r]),[r])
        self.assertEqual(p.profile_for_pair([r],"saved:"+r["id"],self.o,self.a.name,self.b.name),r["profile"])
        self.a.uuid="other"
        with self.assertRaises(b.DisplayError):
            p.profile_for_pair([r],"saved:"+r["id"],self.o,self.a.name,self.b.name)
    def test_record_validation(self):
        with self.assertRaises(b.DisplayError):p.profile_record("   ",b.preset("desktop"),p.pair_identity(self.a,self.b))
        pr=b.preset("desktop");pr["layout"]="all-off"
        with self.assertRaises(b.DisplayError):p.profile_record("bad",pr,p.pair_identity(self.a,self.b))
    def test_missing_common_resolution_uses_real_modes(self):
        self.other()
        self.a.modes=[b.Mode("1",1600,900,60,True,True)]
        self.b.modes=[b.Mode("2",3840,2160,60,True,True)]
        for k in p.BUILTINS:
            b.build_plan(self.o,self.a.name,self.b.name,p.adaptive_preset(k,self.a,self.b))

if __name__=="__main__":unittest.main(verbosity=2)
