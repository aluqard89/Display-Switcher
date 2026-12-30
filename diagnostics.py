# SPDX-License-Identifier: GPL-3.0-only
"""Bounded local diagnostics. No network calls, raw EDID, full system logs or UUID export."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import os
import platform
import re
import shutil
import tempfile
from backend import read_json

MAX_EVENTS=40
EVENT_FILE="diagnostics-v05.json"
UUID_RE=re.compile(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",re.I)
PATH_RE=re.compile(r"(?<![\w/])/(?:home|Users|run/user|tmp|var/tmp|mnt|media|workspace)(?:/[^\s'\";,)]*)?",re.I)

def redact(value):
    s=str(value)
    home=str(Path.home())
    if home and home!="/":s=s.replace(home,"[home]")
    s=UUID_RE.sub("[display-id]",s)
    s=PATH_RE.sub("[path]",s)
    # Strip control characters, keep report newlines readable.
    s=re.sub(r"[\x00-\x08\x0b-\x1f\x7f]","",s)
    return s[:1400]

def read_events(config):
    raw=read_json(Path(config)/EVENT_FILE,[])
    if not isinstance(raw,list):return []
    return [dict(time=redact(e.get("time","")),phase=redact(e.get("phase","")),message=redact(e.get("message",""))) for e in raw[-MAX_EVENTS:] if isinstance(e,dict)]

def make_event(phase,message):
    return {"time":datetime.now(timezone.utc).isoformat(timespec="seconds"),"phase":redact(phase),"message":redact(message)}

def record_event(config,phase,message):
    import json
    config=Path(config);config.mkdir(parents=True,exist_ok=True)
    data=(read_events(config)+[make_event(phase,message)])[-MAX_EVENTS:]
    # Unique, private temp file; rename atomically. Diagnostics never block screen switching.
    fd,tmp=tempfile.mkstemp(prefix=".diagnostics-",dir=config)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False)
        os.replace(tmp,config/EVENT_FILE)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return data

def make_report(version,outputs,pc="",tv="",events=(),demo=False,error=""):
    lines=[f"Display Switcher {version} — diagnostic report",
           "Mode: "+("simulation (no actual displays changed)" if demo else "live"),
           "Session: "+redact(os.environ.get("XDG_SESSION_TYPE","unknown")),
           "Desktop: "+redact(os.environ.get("XDG_CURRENT_DESKTOP","unknown")),
           "Kernel: "+redact(platform.release()),
           "kscreen-doctor: "+("found" if shutil.which("kscreen-doctor",path="/usr/bin:/usr/local/bin:"+os.environ.get("PATH","")) else "not found"),
           "System Python: "+("found" if Path("/usr/bin/python3").is_file() else "not found"),
           "", "Displays (identities omitted)"]
    for o in outputs.values():
        role="PC" if o.name==pc else "TV" if o.name==tv else "Other"
        state="connected" if o.connected else "disconnected"
        mode=o.current.label if o.enabled and o.current else "OFF" if not o.enabled else "unknown"
        lines.append(f"{role}: {redact(o.name)} | {state} | {mode} | scale {o.scale} | priority {o.priority} | HDR {redact(o.hdr)} | WCG {redact(o.wcg)} | replication {o.replication}")
        modes=", ".join(f"{m.width}x{m.height}@{m.hz:g}" for m in o.modes[:100])
        lines.append("  Reported modes: "+(modes or "none")+(" [truncated]" if len(o.modes)>100 else ""))
    if not outputs:lines.append("No display information available.")
    if error:lines.extend(["","Last status: "+redact(error)])
    lines.extend(["","Recent local events (UTC)"])
    for e in list(events)[-MAX_EVENTS:]:
        if isinstance(e,dict):lines.append(f"{redact(e.get('time',''))} [{redact(e.get('phase',''))}] {redact(e.get('message',''))}")
    if not events:lines.append("No recent events.")
    lines.extend(["","Review before sharing. No raw UUIDs, EDIDs, profile names or full system logs are intentionally included."])
    return "\n".join(lines)+"\n"
