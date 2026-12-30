# SPDX-License-Identifier: GPL-3.0-only
"""KDE display transaction engine. Standard library only, runs independently of UI."""
from __future__ import annotations

import argparse
import dataclasses
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

PC_DEFAULT = "DP-2"
TV_DEFAULT = "HDMI-A-1"
ROLLBACK_SECONDS = 15
MODE_RE = re.compile(r"(\d+):(\d+)x(\d+)@([\d.]+)([*!]*)")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PROFILE_NAMES = {"desktop": "Desktop", "performance": "Gaming Performance", "quality": "Gaming Quality", "tv-only": "TV Quality", "tv-performance": "TV Performance", "tv-cinema": "TV Cinema", "pc-only": "PC Only", "custom": "Custom"}

class DisplayError(RuntimeError):
    pass

@dataclasses.dataclass(frozen=True)
class Mode:
    id: str
    width: int
    height: int
    hz: float
    current: bool = False
    preferred: bool = False

    @property
    def spec(self):
        return [self.width, self.height, self.hz]

    @property
    def label(self):
        return f"{self.width} × {self.height}  ·  {self.hz:g} Hz"

@dataclasses.dataclass
class Output:
    id: int
    name: str
    uuid: str
    enabled: bool = False
    connected: bool = False
    priority: int = 0
    replication: int | None = None
    position: tuple[int, int] | None = None
    scale: float | None = None
    can_disable: bool = True
    modes: list = dataclasses.field(default_factory=list)
    custom: list = dataclasses.field(default_factory=list)
    hdr: str = ""
    wcg: str = ""

    @property
    def current(self):
        return next((m for m in self.modes if m.current), None)

def parse_outputs(raw: str) -> dict[str, Output]:
    outputs = {}
    out = None
    section = None
    for line in ANSI.sub("", raw).splitlines():
        s = line.strip()
        header = re.match(r"^Output:\s*(\d+)\s+(\S+)(?:\s+(\S+))?", s)
        if header:
            out = Output(int(header[1]), header[2], header[3] or "")
            outputs[out.name] = out
            section = None
            continue
        if not out:
            continue
        if s == "enabled":
            out.enabled = True
        elif s == "disabled":
            out.enabled = False
        elif s == "disable unsupported":
            out.enabled = True
            out.can_disable = False
        elif s == "connected":
            out.connected = True
        elif s == "disconnected":
            out.connected = False
        elif s.startswith("priority "):
            out.priority = int(s.split()[1])
        elif s.startswith("replication source:"):
            try:
                out.replication = int(s.split(":", 1)[1])
            except ValueError:
                out.replication = None
        elif s.startswith("Geometry:"):
            match = re.match(r"Geometry:\s*(-?\d+),(-?\d+)", s)
            if match:
                out.position = (int(match[1]), int(match[2]))
            section = None
        elif s.startswith("Scale:"):
            try:
                out.scale = float(s.split(":",1)[1].strip().replace(",","."))
            except ValueError:
                out.scale = None
            section = None
        elif s.startswith("Modes:"):
            section = "modes"
        elif s.startswith("Custom modes:"):
            section = "custom"
            continue
        elif s.startswith("HDR:"):
            out.hdr = s.split(":", 1)[1].strip()
            section = None
        elif s.startswith("Wide Color Gamut:"):
            out.wcg = s.split(":", 1)[1].strip()
            section = None
        elif not re.match(r"^\d+:", s):
            section = None
        if section == "modes":
            for m in MODE_RE.finditer(s):
                out.modes.append(Mode(m[1], int(m[2]), int(m[3]), float(m[4]), "*" in m[5], "!" in m[5]))
        elif section == "custom":
            m = re.match(r"^(\d+):\s*(\d+)x(\d+)@([\d.]+)(.*)$", s)
            if m:
                out.custom.append((int(m[1]), int(m[2]), int(m[3]), float(m[4]), "reduced" in m[5]))
    if not outputs:
        raise DisplayError("No outputs reported by kscreen-doctor. Run in your KDE Wayland desktop session.")
    return outputs

def clean_environment():
    env = os.environ.copy()
    # Do not let bundled Qt/Python libraries contaminate KDE's own program.
    for k in ("LD_LIBRARY_PATH", "LD_PRELOAD", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",
              "QML2_IMPORT_PATH", "QML_IMPORT_PATH", "PYTHONHOME", "PYTHONPATH", "QT_QPA_PLATFORM"):
        env.pop(k, None)
    env["LC_ALL"] = "C"
    env["NO_COLOR"] = "1"
    return env

def doctor(*args):
    exe = shutil.which("kscreen-doctor", path="/usr/bin:/usr/local/bin:" + os.environ.get("PATH", ""))
    if not exe:
        raise DisplayError("kscreen-doctor was not found. On CachyOS install KDE's kscreen package.")
    try:
        p = subprocess.run([exe, *args], env=clean_environment(), capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired as e:
        raise DisplayError("kscreen-doctor timed out.") from e
    if p.returncode or "applying config failed!" in p.stdout.lower():
        raise DisplayError(f"kscreen-doctor failed ({p.returncode}): {(p.stderr or p.stdout).strip()[-1000:]}")
    return p.stdout

def enumerate_outputs():
    return parse_outputs(doctor("-o"))

def require_pair(outputs, pc, tv):
    if pc == tv or pc not in outputs or tv not in outputs:
        raise DisplayError(f"Could not find both {pc} and {tv}. Check connections and output names.")
    a,b = outputs[pc],outputs[tv]
    if not (a.connected and b.connected):
        raise DisplayError("Both screens must be connected (either may be disabled in KDE).")
    active = [o for o in (a,b) if o.enabled]
    if not active or any(not o.current for o in active):
        raise DisplayError("No valid active display configuration was reported.")
    clone_source(a,b)
    if any(o.name not in (pc,tv) and o.enabled and o.connected for o in outputs.values()):
        raise DisplayError("More than two enabled displays found. Disable the extra display before applying a profile.")
    if sorted(o.priority for o in active) != list(range(1,len(active)+1)):
        raise DisplayError("Unexpected active display priorities in KDE.")
    return a,b


def clone_source(a,b):
    # A disabled output may retain a stored replica link; it has no active viewport.
    if a.enabled and not b.enabled:
        return "pc-only"
    if b.enabled and not a.enabled:
        return "tv-only"
    if a.replication == 0 and b.replication == a.id:
        return "pc"
    if b.replication == 0 and a.replication == b.id:
        return "tv"
    if a.replication == 0 and b.replication == 0:
        return "none"
    raise DisplayError("Unknown or unsupported mirror topology. Check the two displays in KDE Display Settings.")


def target_layout(profile):
    return profile.get("layout","clone")


def target_source(profile):
    if target_layout(profile) != "clone":
        return target_layout(profile)
    if profile.get("source") in ("pc","tv"):
        return profile["source"]
    if profile.get("name") != "custom":
        return profile["primary"]
    pc_pixels = profile["pc"][0] * profile["pc"][1]
    tv_pixels = profile["tv"][0] * profile["tv"][1]
    return "tv" if tv_pixels > pc_pixels else "pc" if pc_pixels > tv_pixels else profile["primary"]


def target_enabled(profile, side):
    return target_layout(profile) != ("tv-only" if side=="pc" else "pc-only")


def target_primary(profile):
    return "pc" if target_layout(profile)=="pc-only" else "tv" if target_layout(profile)=="tv-only" else profile["primary"]


def target_scale(profile,side):
    # Legacy saved Custom profiles did not specify scale: leave it unchanged.
    return profile.get(side+"_scale")


def mirror_map(source,pc,tv):
    return {pc: tv if source=="tv" else None,
            tv: pc if source=="pc" else None}


def raw_mirrors(a,b):
    names={a.id:a.name,b.id:b.name}
    for o in (a,b):
        if o.replication not in (0,None,a.id,b.id) and o.enabled:
            raise DisplayError(f"Unexpected replica link for {o.name}.")
        if o.replication==o.id and o.enabled:
            raise DisplayError(f"Self-replication reported for {o.name}.")
    return {o.name:names.get(o.replication) if o.replication else None for o in (a,b)}


def mirror_args(a,b,target):
    current=raw_mirrors(a,b)
    if current==target:
        return []
    args=[]
    for name in (a.name,b.name):
        if current[name] is not None and current[name]!=target[name]:
            args.append(f"output.{name}.mirror.none")
    for name in (a.name,b.name):
        if target[name] is not None and current[name]!=target[name]:
            args.append(f"output.{name}.mirror.{target[name]}")
    return args


def is_custom(output, mode):
    return any((w, h) == (mode.width, mode.height) and abs(hz-mode.hz) <= .015
               for _, w, h, hz, _ in output.custom)

def find_mode(output, spec, exact=False):
    w, h, hz = spec
    candidates = [m for m in output.modes if (m.width, m.height) == (w, h)
                  and abs(m.hz-hz) <= (.015 if exact else .35)]
    if not candidates:
        return None
    if exact:
        return min(candidates, key=lambda m: (abs(m.hz-hz), not m.current))
    # Prefer native (EDID-reported) over previously added custom modes.
    return min(candidates, key=lambda m: (is_custom(output, m), abs(m.hz-hz), not m.current))

def preset(key):
    defaults = {"name":key,"layout":"clone","pc":[2560,1440,120],
                "tv":[2560,1440,120],"primary":"tv",
                "pc_scale":1.0,"tv_scale":1.0}
    if key == "desktop":
        return dict(defaults,pc=[2560,1440,180],primary="pc")
    if key == "performance":
        return defaults
    if key == "quality":
        return dict(defaults,tv=[3840,2160,120],tv_scale=1.5)
    if key == "tv-only":
        return dict(defaults,layout="tv-only",tv=[3840,2160,120])
    if key == "tv-performance":
        return dict(defaults,layout="tv-only")
    if key == "tv-cinema":
        return dict(defaults,layout="tv-only",tv=[3840,2160,60])
    if key == "pc-only":
        return dict(defaults,layout="pc-only",pc=[2560,1440,180],primary="pc")
    raise DisplayError("Unknown preset.")


def verify_request(profile):
    if target_layout(profile) not in ("clone","tv-only","pc-only"):
        raise DisplayError("Invalid layout. At least one screen must remain enabled.")
    for side in ("pc","tv"):
        if not target_enabled(profile,side):
            continue
        spec=profile.get(side)
        if not isinstance(spec,list) or len(spec)!=3:
            raise DisplayError("Invalid mode selection.")
        w,h,hz=spec
        if not isinstance(w,int) or not isinstance(h,int) or not isinstance(hz,(int,float)):
            raise DisplayError("Invalid mode values.")
        if not (320<=w<=16384 and 200<=h<=16384 and 20<=hz<=1000):
            raise DisplayError("Mode out of allowed range (320–16384 × 200–16384, 20–1000 Hz).")
        scale=target_scale(profile,side)
        if scale is not None and (not isinstance(scale,(int,float)) or not .75<=scale<=3):
            raise DisplayError("Scale must be between 75% and 300%.")
    if profile.get("primary") not in ("pc","tv"):
        raise DisplayError("Invalid primary display.")


def build_plan(outputs,pc,tv,profile):
    verify_request(profile)
    a,b=require_pair(outputs,pc,tv)
    exact=profile.get("name")=="custom"
    am=find_mode(a,profile["pc"],exact) if target_enabled(profile,"pc") else None
    bm=find_mode(b,profile["tv"],exact) if target_enabled(profile,"tv") else None
    if target_enabled(profile,"pc") and not am:
        raise DisplayError(f"{pc} does not advertise {profile['pc']}. Select an available mode.")
    if target_enabled(profile,"tv") and not bm:
        raise DisplayError(f"{tv} does not advertise {profile['tv']}. Select an available mode.")
    # Kept as a compatibility slot for callers/tests. No mode creation is allowed.
    addition=None
    for side,o in (("pc",a),("tv",b)):
        if not target_enabled(profile,side) and o.enabled and not o.can_disable:
            raise DisplayError(f"{o.name} cannot be disabled by KDE.")
    # All operations are submitted atomically. Enable targets first; never request all-off.
    args=[f"output.{o.name}.enable" for side,o in (("pc",a),("tv",b)) if target_enabled(profile,side) and not o.enabled]
    args+=mirror_args(a,b,mirror_map(target_source(profile),pc,tv))
    for side,o,mode in (("pc",a,am),("tv",b,bm)):
        if target_enabled(profile,side):
            if mode:
                args.append(f"output.{o.name}.mode.{mode.id}")
            scale=target_scale(profile,side)
            if scale is not None and (o.scale is None or abs(o.scale-scale)>.015):
                args.append(f"output.{o.name}.scale.{scale:g}")
    # Clear the disabled output first in the config, then assign the new primary.
    # This avoids priority reassignment based on two active screens.
    for side,o in (("pc",a),("tv",b)):
        if not target_enabled(profile,side) and o.enabled:
            args.append(f"output.{o.name}.disable")
    primary=pc if target_primary(profile)=="pc" else tv
    secondary=tv if primary==pc else pc
    args.append(f"output.{primary}.priority.1")
    if target_layout(profile)=="clone":
        args.append(f"output.{secondary}.priority.2")
    return addition,args,am,bm


def desired_state(profile,pc,tv,am,bm):
    mirrors=mirror_map(target_source(profile),pc,tv)
    result={}
    for side,name,mode in (("pc",pc,am),("tv",tv,bm)):
        enabled=target_enabled(profile,side)
        result[name]={"enabled":enabled,"spec":mode.spec if mode else None,
                      "priority":(1 if target_primary(profile)==side else 2) if enabled else 0,
                      "mirror":mirrors[name],"scale":target_scale(profile,side) if enabled else None}
    return result


def capture(outputs,pc,tv):
    a,b=require_pair(outputs,pc,tv)
    mirrors=mirror_map(clone_source(a,b),pc,tv)
    return {o.name:{"uuid":o.uuid,"enabled":o.enabled,"spec":o.current.spec if o.current else None,
                    "priority":o.priority if o.enabled else 0,
                    "mirror":mirrors[o.name],"position":list(o.position) if o.position is not None else None,
                    "scale":o.scale,"custom":[list(c) for c in o.custom],"hdr":o.hdr,"wcg":o.wcg}
            for o in (a,b)}


def matches_mode(o,spec):
    return bool(spec and o.current and o.current.spec[:2]==list(spec[:2]) and abs(o.current.hz-spec[2])<=.015)


def verify_applied(outputs,pc,tv,desired,snapshot):
    a,b=require_pair(outputs,pc,tv)
    actual_mirrors=raw_mirrors(a,b)
    for o in (a,b):
        d=desired[o.name]; old=snapshot[o.name]
        if old["uuid"] and o.uuid!=old["uuid"]:
            raise DisplayError("Display identity changed during profile switch.")
        if o.enabled != d["enabled"]:
            raise DisplayError(f"KDE did not {'enable' if d['enabled'] else 'disable'} {o.name}.")
        if not d["enabled"]:
            # Disabled screens need not report a mode, priority, or physical HDR state.
            continue
        if not matches_mode(o,d["spec"]) or o.priority!=d["priority"]:
            raise DisplayError(f"KDE did not apply the requested mode/priority on {o.name}.")
        if actual_mirrors[o.name]!=d["mirror"]:
            raise DisplayError(f"KDE did not apply the requested clone source on {o.name}.")
        if d.get("scale") is not None and (o.scale is None or abs(o.scale-d["scale"])>.015):
            raise DisplayError(f"KDE did not apply the requested scale on {o.name}.")
        pos=d.get("position")
        if pos is not None and all(v["enabled"] and v["mirror"] is None for v in desired.values()):
            if o.position is None or list(o.position)!=pos:
                raise DisplayError(f"KDE did not restore the previous extended display position on {o.name}.")
        for field in ("hdr","wcg"):
            if old[field] in ("enabled","disabled") and getattr(o,field)!=old[field]:
                raise DisplayError(f"{field.upper()} changed unexpectedly on {o.name}.")


def rollback(snapshot,pc,tv):
    outputs=enumerate_outputs()
    for name in (pc,tv):
        if name not in outputs or not outputs[name].connected or outputs[name].uuid!=snapshot[name]["uuid"]:
            raise DisplayError(f"Cannot restore {name}: display was disconnected or changed.")
    if not any(d["enabled"] for d in snapshot.values()):
        raise DisplayError("Refusing to restore a configuration with no active display.")
    a,b=outputs[pc],outputs[tv]
    target={name:snapshot[name]["mirror"] for name in (pc,tv)}
    args=[f"output.{n}.enable" for n in (pc,tv) if snapshot[n]["enabled"] and not outputs[n].enabled]
    args+=mirror_args(a,b,target)
    for name in (pc,tv):
        o=outputs[name]; old=snapshot[name]
        # Only require the previous native mode for a previously active screen.
        if old["spec"] and not matches_mode(o,old["spec"]):
            mode=find_mode(o,old["spec"],exact=True)
            if not mode and old["enabled"]:
                raise DisplayError(f"Previous mode is no longer available on {name}.")
            if mode:
                args.append(f"output.{name}.mode.{mode.id}")
        if old["enabled"]:
            for field,command in (("hdr","hdr"),("wcg","wcg")):
                if old[field] in ("enabled","disabled") and getattr(o,field)!=old[field]:
                    args.append(f"output.{name}.{command}.{'enable' if old[field]=='enabled' else 'disable'}")
        if old.get("scale") is not None and (o.scale is None or abs(o.scale-old["scale"])>.015):
            args.append(f"output.{name}.scale.{old['scale']:g}")
        pos=old.get("position")
        if pos is not None and (o.position is None or list(o.position)!=pos):
            args.append(f"output.{name}.position.{pos[0]},{pos[1]}")
    for name in (pc,tv):
        if not snapshot[name]["enabled"] and outputs[name].enabled:
            args.append(f"output.{name}.disable")
    # Set priorities after the enable/disable operations. Never set inactive priority.
    active=[n for n in (pc,tv) if snapshot[n]["enabled"]]
    if any(outputs[n].priority!=snapshot[n]["priority"] or outputs[n].enabled!=snapshot[n]["enabled"] for n in (pc,tv)):
        for n in sorted(active,key=lambda n:snapshot[n]["priority"]):
            args.append(f"output.{n}.priority.{snapshot[n]['priority']}")
    if args:
        doctor(*args)
    verify_applied(enumerate_outputs(),pc,tv,snapshot,snapshot)

def atomic_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)

def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default

def transaction(root: Path):
    req = read_json(root / "request.json")
    status = root / "status.json"
    def put(phase, **data):
        atomic_json(status, {"phase": phase, **data})
    if not req:
        put("failed", message="Missing transaction request.")
        return
    pc, tv, profile = req["pc"], req["tv"], req["profile"]
    changed = False
    old = None
    # Independent lock guarantees only one switch across instances.
    with open(root.parent / "switch.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            put("failed", message="Another display switch is already in progress.")
            return
        try:
            put("preparing")
            if read_json(root / "decision.json"):
                put("reverted", message="Switch cancelled.")
                return
            outputs = enumerate_outputs()
            expected=req.get("identities")
            if expected and any(n not in outputs or (u and outputs[n].uuid!=u) for n,u in expected.items()):
                raise DisplayError("Selected display identity changed. Refresh and select displays again.")
            old = capture(outputs, pc, tv)
            addition, args, am, bm = build_plan(outputs, pc, tv, profile)
            # If UI disappeared before any changes, don't switch.
            if read_json(root / "decision.json"):
                put("reverted", message="Switch cancelled.")
                return
            put("applying")
            desired=desired_state(profile,pc,tv,am,bm)
            changed = True
            try:
                doctor(*args)
            except DisplayError as error:
                if any(".mirror." in arg for arg in args):
                    raise DisplayError(f"Clone switch failed. Your KDE version or driver may reject mirror commands. {error}") from error
                raise
            verify_applied(enumerate_outputs(), pc, tv, desired, old)
            if read_json(root / "decision.json") == {"action": "revert"}:
                raise DisplayError("Switch cancelled.")
            deadline = time.monotonic() + ROLLBACK_SECONDS
            put("confirm", deadline=time.time()+ROLLBACK_SECONDS, actual=desired)
            while time.monotonic() < deadline:
                decision = read_json(root / "decision.json", {})
                if decision.get("action") == "keep":
                    put("kept", message="Display profile applied.", actual=desired)
                    return
                if decision.get("action") == "revert":
                    break
                time.sleep(.1)
            reason = "Previous display profile restored."
        except Exception as e:
            reason = str(e)
            if not changed:
                put("failed", message=reason)
                return
        try:
            put("reverting", message=reason)
            rollback(old, pc, tv)
            put("reverted", message=reason)
        except Exception as e:
            put("rollback_failed", message=f"{reason}\nAutomatic restore failed: {e}\nOpen KDE Display Settings to restore the previous configuration.", previous=old)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--transaction", type=Path, required=True)
    transaction(p.parse_args().transaction)
