# SPDX-License-Identifier: GPL-3.0-only
"""Regression tests: no real screen commands are executed."""
import copy
import dataclasses
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import backend as b

BASE=Path(__file__).parent
PC,TV=b.PC_DEFAULT,b.TV_DEFAULT

class FakeKDE:
    def __init__(self):
        self.outputs=b.parse_outputs((BASE/"demo.txt").read_text())
        self.calls=[]
        self.ignore_modes=False
        self.fail_once=False
        self.reject_mirror=False
        self.move_on_mirror=False
        self.ignore_disable=False
        self.ignore_scale=False
    def read(self):
        return copy.deepcopy(self.outputs)
    def doctor(self,*args):
        self.calls.append(args)
        if self.reject_mirror and any(".mirror." in arg for arg in args):
            raise b.DisplayError("Unknown subcommand mirror")
        for arg in args:
            _,name,op,*rest=arg.split(".")
            o=self.outputs[name]
            if op=="mode":
                if self.fail_once:
                    self.fail_once=False
                    raise b.DisplayError("simulated failure")
                if not self.ignore_modes:
                    o.modes=[dataclasses.replace(m,current=m.id==rest[0]) for m in o.modes]
            elif op=="priority":
                o.priority=int(rest[0])
            elif op=="mirror":
                o.replication=0 if rest[0]=="none" else self.outputs[rest[0]].id
                if self.move_on_mirror:
                    o.position=(0,0)
            elif op=="position":
                o.position=tuple(map(int,rest[0].split(",")))
            elif op=="enable":
                o.enabled=True
                if not o.current:
                    o.modes=[dataclasses.replace(m,current=i==0) for i,m in enumerate(o.modes)]
            elif op=="disable":
                if not self.ignore_disable:
                    o.enabled=False
                    o.priority=0
                    o.modes=[dataclasses.replace(m,current=False) for m in o.modes]
            elif op=="scale":
                if not self.ignore_scale:
                    o.scale=float(".".join(rest))
            elif op=="hdr":
                o.hdr="enabled" if rest[0]=="enable" else "disabled"
            elif op=="wcg":
                o.wcg="enabled" if rest[0]=="enable" else "disabled"
            elif op=="addCustomMode":
                w,h,hz=map(int,rest[:3])
                o.custom.append((len(o.custom),w,h,hz/1000-.06,True))
                # Simulate re-enumeration with different IDs across *both* screens.
                for out in self.outputs.values():
                    out.modes=[dataclasses.replace(m,id=str(int(m.id)+100)) for m in out.modes]
                o.modes.append(b.Mode("999",w,h,hz/1000-.06))
            elif op=="removeCustomMode":
                idx=int(rest[0])
                custom=next(c for c in o.custom if c[0]==idx)
                o.custom=[c for c in o.custom if c[0]!=idx]
                o.modes=[m for m in o.modes if m.spec!=list(custom[1:4])]
            else:
                raise AssertionError(arg)

class TestEngine(unittest.TestCase):
    def setUp(self):
        self.f=FakeKDE()
    def test_native_quality_preferred(self):
        add,cmd,pc,tv=b.build_plan(self.f.read(),PC,TV,b.preset("quality"))
        self.assertIsNone(add)
        self.assertEqual(pc.spec,[2560,1440,120])
        self.assertEqual(tv.spec,[3840,2160,119.88])
        self.assertIn("output.HDMI-A-1.priority.1",cmd)
    def test_desktop_and_performance(self):
        for key,rate in [("desktop",179.88),("performance",120)]:
            _,_,pc,tv=b.build_plan(self.f.read(),PC,TV,b.preset(key))
            self.assertEqual(pc.hz,rate)
            self.assertEqual(tv.spec,[2560,1440,120])
    def test_missing_mode_refused_even_for_legacy_force_flag(self):
        self.remove_4k120()
        for force in (False,True):
            req=b.preset("quality");req["force"]=force
            with self.assertRaises(b.DisplayError):
                b.build_plan(self.f.read(),PC,TV,req)
        self.assertEqual(self.f.calls,[])
    def test_refuse_circular_clone_or_pc_4k(self):
        self.f.outputs[PC].replication=self.f.outputs[TV].id
        with self.assertRaises(b.DisplayError):
            b.build_plan(self.f.read(),PC,TV,b.preset("quality"))
        self.f.outputs[PC].replication=0
        p=b.preset("quality");p["pc"]=[3840,2160,120]
        with self.assertRaises(b.DisplayError):
            b.build_plan(self.f.read(),PC,TV,p)
    def test_actual_pc_source_quality_plan(self):
        # User's latest kscreen-doctor: HDMI-A-1 replicates DP-2 (id 2).
        self.assertEqual(b.clone_source(self.f.outputs[PC],self.f.outputs[TV]),"pc")
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("quality"))
        self.assertEqual(cmd[:2],["output.HDMI-A-1.mirror.none","output.DP-2.mirror.HDMI-A-1"])
    def test_desktop_restores_pc_source(self):
        self.f.outputs[PC].replication=self.f.outputs[TV].id
        self.f.outputs[TV].replication=0
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("desktop"))
        self.assertEqual(cmd[:2],["output.DP-2.mirror.none","output.HDMI-A-1.mirror.DP-2"])
        result=self.execute(b.preset("desktop"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertEqual(b.clone_source(self.f.outputs[PC],self.f.outputs[TV]),"pc")
    def test_already_correct_mirror_no_extra_command(self):
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("desktop"))
        self.assertFalse(any(".mirror." in a for a in cmd))
    def test_extended_to_clone_and_timeout_restores_positions(self):
        self.f.outputs[TV].replication=0
        self.f.move_on_mirror=True
        old=b.capture(self.f.read(),PC,TV)
        result=self.execute(b.preset("quality"))
        self.assertEqual(result["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_rejected_mirror_does_not_restore_using_unsupported_command(self):
        self.f.reject_mirror=True
        old=b.capture(self.f.read(),PC,TV)
        result=self.execute(b.preset("quality"))
        self.assertEqual(result["phase"],"reverted")
        self.assertIn("Clone switch failed",result["message"])
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
        self.assertEqual(len(self.f.calls),1)
    def test_custom_source_higher_resolution_or_explicit(self):
        p={"name":"custom","pc":[2560,1440,120],"tv":[3840,2160,119.88],"primary":"pc","force":False}
        self.assertEqual(b.target_source(p),"tv")
        p["source"]="pc"
        self.assertEqual(b.target_source(p),"pc")
    def test_output_ids_dynamic(self):
        for out in self.f.outputs.values():
            out.modes=[dataclasses.replace(m,id=str(int(m.id)+500)) for m in out.modes]
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("quality"))
        self.assertIn("output.DP-2.mode.541",cmd)
        self.assertIn("output.HDMI-A-1.mode.510",cmd)
    def remove_4k120(self):
        o=self.f.outputs[TV]
        o.custom=[]
        o.modes=[dataclasses.replace(m,current=m.id=="1") for m in o.modes if not(m.width==3840 and m.hz>110)]
    def execute(self,p,decision=None):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"tx";root.mkdir()
            b.atomic_json(root/"request.json",{"pc":PC,"tv":TV,"profile":p})
            # Use patched sleep to send an explicit user decision only after confirmation.
            orig_sleep=time.sleep
            def inject(s):
                if decision and b.read_json(root/"status.json",{}).get("phase")=="confirm":
                    b.atomic_json(root/"decision.json",{"action":decision})
                orig_sleep(.005)
            with patch.object(b,"enumerate_outputs",self.f.read),patch.object(b,"doctor",self.f.doctor),patch.object(b,"ROLLBACK_SECONDS",.06),patch.object(b.time,"sleep",inject):
                b.transaction(root)
            return b.read_json(root/"status.json")
    def test_keep(self):
        result=self.execute(b.preset("performance"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertEqual(self.f.outputs[PC].current.hz,120)
        self.assertEqual(self.f.outputs[TV].priority,1)
        self.assertEqual(b.clone_source(self.f.outputs[PC],self.f.outputs[TV]),"tv")
        self.assertEqual(self.f.outputs[TV].hdr,"enabled")
    def test_timeout_rollback(self):
        old=b.capture(self.f.read(),PC,TV)
        result=self.execute(b.preset("performance"))
        self.assertEqual(result["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_cancel_rollback(self):
        old=b.capture(self.f.read(),PC,TV)
        result=self.execute(b.preset("performance"),"revert")
        self.assertEqual(result["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_failed_apply_rollback(self):
        old=b.capture(self.f.read(),PC,TV)
        self.f.fail_once=True
        result=self.execute(b.preset("performance"))
        self.assertEqual(result["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_quality_scale_and_desktop_reset(self):
        result=self.execute(b.preset("quality"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertEqual(self.f.outputs[TV].scale,1.5)
        self.assertEqual(self.f.outputs[PC].scale,1.0)
        result=self.execute(b.preset("desktop"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertEqual(self.f.outputs[TV].scale,1.0)
    def test_tv_only_disables_pc_and_reenables(self):
        result=self.execute(b.preset("tv-only"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertFalse(self.f.outputs[PC].enabled)
        self.assertIsNone(self.f.outputs[PC].current)
        self.assertEqual(self.f.outputs[TV].current.spec,[3840,2160,119.88])
        self.assertEqual(b.clone_source(self.f.outputs[PC],self.f.outputs[TV]),"tv-only")
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("desktop"))
        self.assertIn("output.DP-2.enable",cmd)
        result=self.execute(b.preset("desktop"),"keep")
        self.assertEqual(result["phase"],"kept")
        self.assertTrue(self.f.outputs[PC].enabled)
        self.assertTrue(self.f.outputs[TV].enabled)
        self.assertEqual(b.clone_source(self.f.outputs[PC],self.f.outputs[TV]),"pc")
    def test_pc_only_and_direct_to_tv_only(self):
        self.assertEqual(self.execute(b.preset("pc-only"),"keep")["phase"],"kept")
        self.assertTrue(self.f.outputs[PC].enabled)
        self.assertFalse(self.f.outputs[TV].enabled)
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("tv-only"))
        self.assertLess(cmd.index("output.HDMI-A-1.enable"),cmd.index("output.DP-2.disable"))
        self.assertEqual(self.execute(b.preset("tv-only"),"keep")["phase"],"kept")
        self.assertTrue(self.f.outputs[TV].enabled)
        self.assertFalse(self.f.outputs[PC].enabled)
        _,cmd,*_=b.build_plan(self.f.read(),PC,TV,b.preset("pc-only"))
        self.assertLess(cmd.index("output.DP-2.enable"),cmd.index("output.HDMI-A-1.disable"))
        self.assertEqual(self.execute(b.preset("pc-only"),"keep")["phase"],"kept")
    def test_tv_only_timeout_restores_clone(self):
        self.assertEqual(self.execute(b.preset("quality"),"keep")["phase"],"kept")
        old=b.capture(self.f.read(),PC,TV)
        self.assertEqual(self.execute(b.preset("tv-only"))["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_clone_timeout_from_single_restores_disabled_state(self):
        self.assertEqual(self.execute(b.preset("tv-only"),"keep")["phase"],"kept")
        old=b.capture(self.f.read(),PC,TV)
        self.assertEqual(self.execute(b.preset("quality"))["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_ignore_disable_rolls_back(self):
        old=b.capture(self.f.read(),PC,TV)
        self.f.ignore_disable=True
        self.assertEqual(self.execute(b.preset("tv-only"),"keep")["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_ignore_scale_rolls_back(self):
        old=b.capture(self.f.read(),PC,TV)
        self.f.ignore_scale=True
        self.assertEqual(self.execute(b.preset("quality"),"keep")["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_custom_single_ignores_disabled_mode(self):
        p={"name":"custom","layout":"tv-only","primary":"pc","tv":[2560,1440,120],"tv_scale":1.25}
        self.assertEqual(self.execute(p,"keep")["phase"],"kept")
        self.assertFalse(self.f.outputs[PC].enabled)
        self.assertEqual(self.f.outputs[TV].scale,1.25)
        self.assertEqual(self.f.outputs[TV].priority,1)
    def test_refuse_all_off_and_nondisable(self):
        p=b.preset("desktop");p["layout"]="none"
        with self.assertRaises(b.DisplayError):
            b.build_plan(self.f.read(),PC,TV,p)
        self.f.outputs[PC].can_disable=False
        with self.assertRaises(b.DisplayError):
            b.build_plan(self.f.read(),PC,TV,b.preset("tv-only"))
    def test_missing_mode_transaction_does_not_change_outputs(self):
        self.remove_4k120()
        old=b.capture(self.f.read(),PC,TV)
        p=b.preset("quality");p["force"]=True
        result=self.execute(p,"keep")
        self.assertEqual(result["phase"],"failed")
        self.assertEqual(self.f.calls,[])
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
    def test_preexisting_reported_timing_preserved(self):
        old=b.capture(self.f.read(),PC,TV)
        self.assertTrue(old[TV]["custom"])
        result=self.execute(b.preset("quality"))
        self.assertEqual(result["phase"],"reverted")
        self.assertEqual(old,b.capture(self.f.read(),PC,TV))
        self.assertFalse(any("CustomMode" in arg for call in self.f.calls for arg in call))

if __name__=="__main__":
    unittest.main(verbosity=2)
