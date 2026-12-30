# SPDX-License-Identifier: GPL-3.0-only
"""Role selection, adaptive modes and portable per-pair profile storage."""
from __future__ import annotations
import copy
import re
import uuid
from backend import DisplayError, PC_DEFAULT, TV_DEFAULT, preset, is_custom, verify_request, find_mode, target_enabled, target_source

BUILTINS = ("desktop","performance","quality","tv-performance","tv-only","tv-cinema","pc-only")

def identity(o):
    return {"uuid":o.uuid, "name":o.name}

def pair_identity(a,b):
    return {"pc":identity(a), "tv":identity(b)}

def resolve_identity(outputs, saved):
    if not isinstance(saved,dict):
        return None
    connected=[o for o in outputs.values() if o.connected]
    if saved.get("uuid"):
        matches=[o.name for o in connected if o.uuid==saved["uuid"]]
        return matches[0] if len(matches)==1 else None
    return saved.get("name") if any(o.name==saved.get("name") for o in connected) else None

def same_pair(outputs,pc,tv,saved):
    return isinstance(saved,dict) and resolve_identity(outputs,saved.get("pc"))==pc and resolve_identity(outputs,saved.get("tv"))==tv

def is_legacy(a,b):
    # Preserve the original 1440p/180 + 4K/120 workflow on compatible hardware.
    # No particular user's EDID, UUID or connector is required.
    try:
        return (native_res(a)==(2560,1440) and native_res(b)==(3840,2160)
                and all(find_mode(a,s) for s in ([2560,1440,180],[2560,1440,120]))
                and find_mode(b,[2560,1440,120]) is not None
                and find_mode(b,[3840,2160,60]) is not None)
    except DisplayError:
        return False

def suggested_pair(outputs):
    connected=[o for o in outputs.values() if o.connected]
    if len(connected)<2:
        return (connected[0].name if connected else "", "")
    pc=next((o for o in connected if o.enabled and o.priority==1 and not o.name.startswith("HDMI")),None)
    pc=pc or next((o for o in connected if not o.name.startswith("HDMI")),None)
    pc=pc or next((o for o in connected if o.enabled and o.priority==1),connected[0])
    tv=next((o for o in connected if o.name!=pc.name and o.name.startswith("HDMI")),None)
    tv=tv or next(o for o in connected if o.name!=pc.name)
    return pc.name,tv.name

def resolve_pair(outputs, saved=None, explicit_pc=None, explicit_tv=None, demo=False):
    """Return suggested/selected connector names and whether switching is authorized."""
    if explicit_pc or explicit_tv:
        if not (explicit_pc and explicit_tv):
            raise DisplayError("Specify both --pc-output and --tv-output.")
        if explicit_pc==explicit_tv or any(n not in outputs or not outputs[n].connected for n in (explicit_pc,explicit_tv)):
            raise DisplayError("Explicit display names must be two distinct connected outputs.")
        return explicit_pc,explicit_tv,True
    if isinstance(saved,dict) and saved:
        a=resolve_identity(outputs,saved.get("pc")); b=resolve_identity(outputs,saved.get("tv"))
        if a and b and a!=b: return a,b,True
        pc,tv=suggested_pair(outputs)
        return a or pc,b or tv,False
    a,b=suggested_pair(outputs)
    return a,b,bool(a and b and demo)

def native_modes(o):
    return [m for m in o.modes if not is_custom(o,m)] or list(o.modes)

def native_res(o):
    modes=native_modes(o)
    pref=[m for m in modes if m.preferred]
    if not modes: raise DisplayError(f"No advertised modes for {o.name}.")
    m=max(pref or modes,key=lambda m:(m.width*m.height,m.hz))
    return m.width,m.height

def modes_at(o,res):
    return [m for m in native_modes(o) if (m.width,m.height)==res]

def near_rate(o,res,hz):
    modes=modes_at(o,res)
    if not modes: raise DisplayError(f"{o.name} has no advertised mode at {res[0]}×{res[1]}.")
    return min(modes,key=lambda m:(abs(m.hz-hz),-m.hz))

def fast(o,res):
    modes=modes_at(o,res)
    if not modes: raise DisplayError(f"No mode for {o.name}.")
    return max(modes,key=lambda m:m.hz)

def common_pair(a,b):
    ar=native_res(a); br=native_res(b)
    common={ (m.width,m.height) for m in native_modes(a)} & {(m.width,m.height) for m in native_modes(b)}
    fits=[r for r in common if r[0]<=min(ar[0],br[0],2560) and r[1]<=min(ar[1],br[1],1440)]
    res=max(fits or list(common),key=lambda r:(r[0]*r[1],r[0])) if common else None
    if res is None:
        return near_rate(a,ar,120),near_rate(b,br,120)
    ma,mb=modes_at(a,res),modes_at(b,res)
    pairs=[(x,y) for x in ma for y in mb if abs(x.hz-y.hz)<=.35]
    if pairs:
        return min(pairs,key=lambda p:(abs(p[0].hz-120)+abs(p[1].hz-120),-p[0].hz))
    return near_rate(a,res,120),near_rate(b,res,120)

def adaptive_preset(key,a,b):
    if is_legacy(a,b): return preset(key)
    if key not in BUILTINS: raise DisplayError("Unknown preset.")
    ar,br=native_res(a),native_res(b)
    low_a,low_b=common_pair(a,b)
    high_b=near_rate(b,br,120)
    pc=low_a; tv=low_b
    primary="tv"; layout="clone"
    scale_a=1.0; scale_b=1.0
    if key=="desktop":
        pc=fast(a,(low_a.width,low_a.height)); primary="pc"
    elif key=="quality":
        tv=high_b
        pc=near_rate(a,ar,tv.hz)
        scale_b=min(3,max(1.0,round((tv.width/pc.width)*20)/20))
    elif key=="tv-performance":
        layout="tv-only"
        limited={(m.width,m.height) for m in native_modes(b) if m.width<=2560 and m.height<=1440}
        res=max(limited,key=lambda r:(r[0]*r[1],r[0])) if limited else br
        tv=near_rate(b,res,120)
    elif key=="tv-only":
        layout="tv-only"; tv=high_b
    elif key=="tv-cinema":
        layout="tv-only"; tv=near_rate(b,br,60)
    elif key=="pc-only":
        layout="pc-only"; pc=fast(a,ar); primary="pc"
    return dict(name=key,layout=layout,pc=pc.spec,tv=tv.spec,primary=primary,pc_scale=scale_a,tv_scale=scale_b)

def profile_record(title, profile, pair, record_id=None):
    title=title.strip()
    if not title or len(title)>60:
        raise DisplayError("Profile name must contain 1–60 characters.")
    p=copy.deepcopy(profile)
    p["name"]="custom"
    p.pop("force",None)  # v0.4 migration; missing modes never trigger custom timings.
    verify_request(p)
    return {"id":record_id or uuid.uuid4().hex[:12],"title":title,"pair":copy.deepcopy(pair),"profile":p}

def valid_records(raw):
    if not isinstance(raw,list): return []
    result=[]; ids=set()
    for r in raw:
        try:
            if not isinstance(r,dict) or not re.fullmatch(r"[a-z0-9-]{1,48}",r.get("id","")) or r["id"] in ids:
                continue
            if not isinstance(r["title"],str) or not isinstance(r["pair"],dict) or not isinstance(r["profile"],dict):
                continue
            entry=profile_record(r["title"],r["profile"],r["pair"],r["id"])
            ids.add(entry["id"]);result.append(entry)
        except (DisplayError,KeyError,TypeError,ValueError):
            continue
    return result

def profile_for_pair(records,key,outputs,pc,tv):
    rid=key.removeprefix("saved:")
    r=next((r for r in records if r["id"]==rid),None)
    if not r: raise DisplayError("Saved profile not found. Open My Profiles to check its shortcut ID.")
    if not same_pair(outputs,pc,tv,r["pair"]):
        raise DisplayError("This profile belongs to a different display pair. Select that pair in Display Setup.")
    return copy.deepcopy(r["profile"])

def short_mode(spec):
    if not spec:return "—"
    w,h,hz=spec
    res={(3840,2160):"4K",(2560,1440):"1440p",(1920,1080):"1080p",(1280,720):"720p"}.get((w,h), f"{w}×{h}")
    return f"{res} · {round(hz) if abs(hz-round(hz))<.2 else hz:g} Hz"

def describe(profile):
    return "  /  ".join(("PC "+short_mode(profile.get("pc")) if target_enabled(profile,"pc") else "PC off",
                        "TV "+short_mode(profile.get("tv")) if target_enabled(profile,"tv") else "TV off"))
