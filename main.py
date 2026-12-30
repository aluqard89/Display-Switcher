#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Display Switcher – native KDE Wayland profile selector."""
from __future__ import annotations
import argparse
import copy
import dataclasses
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from backend import (
    PC_DEFAULT, TV_DEFAULT, PROFILE_NAMES, ROLLBACK_SECONDS, DisplayError,
    parse_outputs, enumerate_outputs, require_pair, clone_source, target_source, target_layout, target_enabled, desired_state, build_plan, preset,
    atomic_json, read_json, clean_environment, find_mode, matches_mode,
)

from profiles import (BUILTINS, adaptive_preset, resolve_pair, pair_identity, same_pair, is_legacy,
                      valid_records, profile_for_pair, profile_record, describe, short_mode)

from diagnostics import read_events, record_event, make_event, make_report

BASE = Path(__file__).resolve().parent
VERSION = "0.5"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "display-switcher"
DEMO = BASE / "demo.txt"

def arguments():
    p = argparse.ArgumentParser(description="Switch modes and mirror direction on KDE Wayland.")
    p.add_argument("--version", action="version", version=f"Display Switcher {VERSION}")
    p.add_argument("--profile", help="Built-in profile key, custom, or saved:<id>. Confirmation required.")
    p.add_argument("--fullscreen", action="store_true", help="Controller-friendly fullscreen mode (recommended for Steam).")
    p.add_argument("--windowed", action="store_true", help="Force a normal window.")
    p.add_argument("--pc-scale", type=float, help="Override PC scale in percent (75–300).")
    p.add_argument("--tv-scale", type=float, help="Override TV scale in percent (75–300).")
    p.add_argument("--pc-output", help="Explicit PC connector (also specify --tv-output).")
    p.add_argument("--tv-output", help="Explicit TV connector (also specify --pc-output).")
    p.add_argument("--list-profiles", action="store_true", help="List built-in and saved profile keys.")
    p.add_argument("--status", action="store_true", help="List current modes without making changes.")
    p.add_argument("--diagnostics", action="store_true", help="Print a redacted diagnostic report without changing displays.")
    p.add_argument("--dry-run", action="store_true", help="Show planned commands, never modify displays.")
    p.add_argument("--demo", action="store_true", help="Use simulated outputs only; no KDE modifications.")
    return p.parse_args()

def get_outputs(args):
    return parse_outputs(DEMO.read_text()) if args.demo else enumerate_outputs()

def config_read(args,name,default=None):
    return default if args.demo else read_json(CONFIG/name,default)

def get_custom(args,outputs,pc,tv):
    data=config_read(args,"last-custom-v04.json",{})
    if isinstance(data,dict) and same_pair(outputs,pc,tv,data.get("pair")):
        return copy.deepcopy(data["profile"])
    if is_legacy(outputs[pc],outputs[tv]):
        data=config_read(args,"custom.json",{})
        if isinstance(data,dict) and data.get("pc"):
            return copy.deepcopy(data)
    raise DisplayError("No saved Custom profile for this display pair. Create one first.")

def prefs_key(a,b):
    return (a.uuid or a.name)+"|"+(b.uuid or b.name)

def load_prefs(args,a=None,b=None):
    if not a or not b: return {}
    if is_legacy(a,b):
        data=config_read(args,"preferences.json",{})
    else:
        all_prefs=config_read(args,"preferences-v04.json",{})
        data=all_prefs.get(prefs_key(a,b),{}) if isinstance(all_prefs,dict) else {}
    return data if isinstance(data,dict) else {}

def selected_profile(args,key,outputs,pc,tv,prefs=None,records=None):
    if key=="custom":
        p=get_custom(args,outputs,pc,tv)
    elif key and key.startswith("saved:"):
        p=profile_for_pair(records if records is not None else valid_records(config_read(args,"profiles-v04.json",[])),key,outputs,pc,tv)
    else:
        p=adaptive_preset(key,outputs[pc],outputs[tv])
    prefs=load_prefs(args,outputs[pc],outputs[tv]) if prefs is None else prefs
    if key in ("quality","tv-only"):
        scale=prefs.get(key+"_scale",p["tv_scale"])
        if isinstance(scale,(int,float)) and .75<=scale<=3:
            p["tv_scale"]=scale
    if args.pc_scale is not None:
        p["pc_scale"]=args.pc_scale/100
    if args.tv_scale is not None:
        p["tv_scale"]=args.tv_scale/100
    p.pop("force",None)  # Legacy profile migration; no timing generation.
    return p

def cli(args):
    try:
        if args.list_profiles:
            for k,v in PROFILE_NAMES.items(): print(k+"  "+v)
            for r in valid_records(config_read(args,"profiles-v04.json",[])):
                print("saved:"+r["id"]+"  "+r["title"])
            return 0
        if args.diagnostics:
            o={};error=""
            try:o=get_outputs(args)
            except Exception as e:error=str(e)
            pc=tv=""
            if o:
                try:pc,tv,_=resolve_pair(o,config_read(args,"pair-v04.json",{}),args.pc_output,args.tv_output,args.demo)
                except Exception as e:error=str(e)
            print(make_report(VERSION,o,pc,tv,[] if args.demo else read_events(CONFIG),args.demo,error),end="")
            return 0
        o = get_outputs(args)
        if args.status:
            for out in o.values():
                print(f"{out.name}: {out.current.label if out.enabled and out.current else 'OFF'} | connected {out.connected} | scale {out.scale} | priority {out.priority} | HDR {out.hdr} | replication {out.replication} | UUID {out.uuid}")
            return 0
        pc,tv,confirmed=resolve_pair(o,config_read(args,"pair-v04.json",{}),args.pc_output,args.tv_output,args.demo)
        if not confirmed:
            raise DisplayError("Select and save displays in Display Setup first, or specify both output names.")
        require_pair(o,pc,tv)
        if not args.profile:
            raise DisplayError("--dry-run needs --profile. See --list-profiles.")
        p = selected_profile(args,args.profile,o,pc,tv)
        add, commands, am, bm = build_plan(o, pc, tv, p)
        print("kscreen-doctor", *commands)
        return 0
    except Exception as e:
        print(f"Display Switcher: {e}", file=sys.stderr)
        return 1

def gui(args):
    from PySide6.QtCore import Qt, QTimer, QEvent
    from PySide6.QtGui import QFont, QKeyEvent, QIcon
    from PySide6.QtWidgets import (
        QApplication, QWidget, QLabel, QPushButton, QFrame, QVBoxLayout, QHBoxLayout,
        QGridLayout, QStackedWidget, QComboBox, QCheckBox, QSpinBox, QDoubleSpinBox,
        QScrollArea, QSizePolicy, QLineEdit, QPlainTextEdit, QFileDialog,
    )
    from controller import Gamepads

    def label(text="", name="", wrap=False):
        w = QLabel(text)
        if name:
            w.setObjectName(name)
        w.setWordWrap(wrap)
        return w

    def button(text, cb, name=""):
        w = QPushButton(text)
        if name:
            w.setObjectName(name)
        w.clicked.connect(cb)
        w.setCursor(Qt.CursorShape.PointingHandCursor)
        return w

    class Card(QPushButton):
        def __init__(self, title, mode, description, accent, cb):
            super().__init__()
            self.setObjectName("profile")
            self.setAccessibleName(title)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            box = QVBoxLayout(self)
            box.setContentsMargins(21, 12, 21, 12)
            box.setSpacing(5)
            top = QHBoxLayout()
            t = label(title, "cardTitle")
            self.tag = label("", "tag")
            self.tag.hide()
            top.addWidget(t)
            top.addStretch()
            top.addWidget(self.tag)
            box.addLayout(top)
            self.mode_label = m = label(mode, "mode")
            m.setStyleSheet(f"color: {accent};")
            box.addWidget(m)
            self.description = label(description, "secondary", True)
            box.addWidget(self.description)
            box.addStretch()
            for child in self.findChildren(QLabel):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.clicked.connect(cb)
        def set_active(self, active):
            self.tag.setText("ACTIVE")
            self.tag.setVisible(active)
            self.setProperty("active", active)
            self.style().unpolish(self)
            self.style().polish(self)

    class Window(QWidget):
        def __init__(self):
            super().__init__()
            self.args = args
            self.pc, self.tv = args.pc_output or "", args.tv_output or ""
            self.pair_saved=config_read(args,"pair-v04.json",{})
            self.pair_confirmed=False
            self.records=valid_records(config_read(args,"profiles-v04.json",[]))
            self.editor_id=None
            self.pending_record=None
            self.prefs_pair=None
            self.setWindowTitle("Display Switcher "+VERSION)
            icon = BASE / "icon.png"
            if icon.exists():
                self.setWindowIcon(QIcon(str(icon)))
            self.resize(1160, 940)
            self.setMinimumSize(640, 480)
            self.minimal = False
            self.outputs = {}
            self.valid = False
            self.tx = None
            self.worker = None
            self.pending = None
            self.demo_before = None
            self.demo_state = None
            self.demo_deadline = None
            self.start_direct = bool(args.profile)
            self.confirm_since = 0
            self.confirming = False
            self.confirm_sent = False
            self.current_page = "home"
            self.last_error = ""
            self.events=[] if args.demo else read_events(CONFIG)
            self.last_logged=None
            self.saved_custom = {}
            self.prefs={}
            self.gamepads = Gamepads()
            self.setObjectName("root")
            main = QVBoxLayout(self)
            main.setContentsMargins(35, 29, 35, 24)
            main.setSpacing(18)

            h = QHBoxLayout()
            heading = QVBoxLayout()
            heading.setSpacing(2)
            heading.addWidget(label("Display Switcher", "heading"))
            heading.addWidget(label("KDE Wayland  /  Display profiles", "secondary"))
            from PySide6.QtGui import QPixmap
            logo=QLabel()
            logo.setPixmap(QPixmap(str(BASE/"icon.png")).scaled(48,48,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            logo.setFixedSize(48,48)
            h.addWidget(logo)
            h.addSpacing(8)
            h.addLayout(heading)
            h.addStretch()
            self.session = label(("DEMO" if args.demo else "KDE WAYLAND")+"  ·  "+VERSION, "session")
            h.addWidget(self.session)
            main.addLayout(h)

            self.stack = QStackedWidget()
            self.page_scrolls={}
            main.addWidget(self.stack, 1)
            self.make_home()
            self.make_custom()
            self.make_setup()
            self.make_saved()
            self.make_diagnostics()
            self.make_confirmation()

            self.footer = label("← ↑ ↓ →  Navigate     Enter / A  Select     Esc / B  Back", "footer")
            main.addWidget(self.footer)
            self.apply_style()
            self.refresh()
            self.tick_timer = QTimer(self)
            self.tick_timer.timeout.connect(self.tick)
            self.tick_timer.start(100)
            self.controller_timer = QTimer(self)
            self.controller_timer.timeout.connect(self.poll_controller)
            self.controller_timer.start(50)
            QApplication.instance().installEventFilter(self)
            self.show_home()
            if not self.pair_confirmed and self.outputs:
                self.open_setup()
            elif args.profile:
                QTimer.singleShot(500, self.launch_direct)

        def apply_style(self):
            style = """
            QWidget#root, QWidget#page, QWidget#viewport { background: #101520; color: #eef4fc; }
            QScrollBar:vertical { background: #101520; width: 10px; }
            QScrollBar:horizontal { background: #101520; height: 10px; }
            QScrollBar::handle { background: #40536b; border-radius: 5px; min-height: 24px; min-width: 24px; }
            QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
            QScrollBar::add-page, QScrollBar::sub-page { background: #101520; }
            QWidget { color: #e8eef8; font-family: 'Noto Sans', 'DejaVu Sans', sans-serif; font-size: 15px; }
            QLabel#heading { font-size: 32px; font-weight: 700; color: #f3f6fb; }
            QLabel#secondary { color: #a4b3c9; font-size: 14px; }
            QLabel#footer { color: #91a1b9; font-size: 13px; }
            QLabel#session { background: #233143; border: 1px solid #3c526a; border-radius: 12px; padding: 8px 13px; color: #b6dffb; font-size: 12px; font-weight: 700; }
            QFrame#panel { background: #182232; border: 1px solid #2e4056; border-radius: 16px; }
            QLabel#panelTitle { color: #9cb2c9; font-size: 13px; font-weight: 600; }
            QLabel#panelValue { font-size: 20px; font-weight: 700; color: #edf4ff; }
            QLabel#cardTitle { font-size: 20px; font-weight: 650; color: #f2f5fc; }
            QLabel#mode { font-size: 25px; font-weight: 700; }
            QLabel#tag { color: #8de7bf; background: #1d453d; border-radius: 8px; padding: 4px 8px; font-size: 11px; font-weight: 700; }
            QLabel#section { font-size: 22px; font-weight: 650; }
            QLabel#countdown { color: #9ce1fc; font-size: 44px; font-weight: 700; }
            QLabel#warning { color: #ffcd8b; font-size: 14px; }
            QPushButton { color: #e6eefc; padding: 12px 18px; border: 2px solid #34465c; border-radius: 11px; background: #1c2a3c; font-weight: 600; text-align: center; }
            QPushButton:hover { background: #25394e; }
            QPushButton:focus { border: 2px solid #80d5ff; background: #233a52; }
            QPushButton:disabled { color: #61728a; background: #151d29; border-color: #263445; }
            QPushButton#profile { background: #1a2535; border: 2px solid #34475f; border-radius: 16px; text-align: left; min-height: 88px; }
            QPushButton#profile[active="true"] { border-color: #498b76; }
            QPushButton#profile:hover { background: #25374c; border-color: #52718d; }
            QPushButton#profile:focus { background: #243d55; border: 3px solid #8bdcff; }
            QPushButton#primary { background: #207d9b; border-color: #2b98b7; color: #fff; }
            QPushButton#primary:focus { background: #2698b9; border-color: #b2eeff; }
            QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit { background: #1b2b40; color: #eaf3ff; border: 2px solid #40536b; border-radius: 9px; padding: 10px 12px; min-height: 24px; }
            QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus { border-color: #80d5ff; background: #253e57; }
            QComboBox QAbstractItemView { background: #1b2b40; color: #eef4fc; selection-background-color: #306285; selection-color: white; }
            QCheckBox { spacing: 10px; padding: 8px; border: 2px solid transparent; border-radius: 8px; }
            QCheckBox:focus { border-color: #80d5ff; }
            QCheckBox::indicator { width: 20px; height: 20px; border: 2px solid #607c98; border-radius: 4px; background: #152132; }
            QCheckBox::indicator:checked { background: #69cae9; border-color: #b5ebff; }
            QScrollArea { border: none; background: transparent; }
            """
            scale = min(2.0, max(.7, self.height()/1050)) if self.isFullScreen() else min(1.0,max(.72,self.height()/900))
            self.style_scale=scale
            self.setStyleSheet(re.sub(r"(\d+)px", lambda m: f"{max(1, round(int(m[1])*scale))}px", style))

        def resizeEvent(self, event):
            super().resizeEvent(event)
            scale = min(2.0, max(.7, self.height()/1050)) if self.isFullScreen() else min(1.0,max(.72,self.height()/900))
            if abs(scale-getattr(self,"style_scale",1.0)) > .08:
                self.style_scale=scale
                self.apply_style()

        def add_page(self,page):
            scroll=QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            page.setObjectName("page")
            scroll.viewport().setObjectName("viewport")
            scroll.setWidget(page)
            self.page_scrolls[page]=scroll
            self.stack.addWidget(scroll)

        def set_page(self,page):
            self.stack.setCurrentWidget(self.page_scrolls[page])

        def focus_control(self,w):
            w.setFocus()
            sc=self.stack.currentWidget()
            if isinstance(sc,QScrollArea):sc.ensureWidgetVisible(w,12,12)

        def make_home(self):
            self.home = QWidget()
            layout = QVBoxLayout(self.home)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(15)

            live = QFrame(objectName="panel")
            bar = QHBoxLayout(live)
            bar.setContentsMargins(20, 15, 20, 15)
            bar.setSpacing(24)
            self.pc_value = label("Reading...", "panelValue")
            self.tv_value = label("Reading...", "panelValue")
            self.pc_title=label("PC", "panelTitle")
            self.tv_title=label("TV", "panelTitle")
            for title, value in [(self.pc_title, self.pc_value), (self.tv_title, self.tv_value)]:
                col = QVBoxLayout()
                col.setSpacing(5)
                col.addWidget(title)
                col.addWidget(value)
                bar.addLayout(col, 1)
            layout.addWidget(live)
            self.clone_status = label("", "secondary", True)
            layout.addWidget(self.clone_status)
            cards = QGridLayout()
            cards.setSpacing(13)
            self.card_keys=list(BUILTINS)
            colors=["#c5d5ef","#83e0bb","#92d7ff","#83e0bb","#92d7ff","#b7b1f5","#c5d5ef"]
            self.cards=[Card(PROFILE_NAMES[key],"—","Reading modes…",color,lambda checked=False,k=key:self.apply_preset(k))
                        for key,color in zip(self.card_keys,colors)]
            self.custom_card=Card("Custom","Edit modes","Choose your own resolution, refresh and scale","#c2a8ff",self.open_custom)
            self.saved_card=Card("My Profiles","Saved setups","Apply, edit or remove your profiles","#c2a8ff",self.open_saved)
            self.cards += [self.custom_card,self.saved_card]
            for i, card in enumerate(self.cards):
                cards.addWidget(card, i//3, i%3)
            for i in range(3):
                cards.setRowStretch(i,1)
                cards.setColumnStretch(i,1)
            layout.addLayout(cards, 1)
            scale_row=QHBoxLayout()
            scale_row.setSpacing(12)
            self.quality_scale=self.scale_combo(self.prefs.get("quality_scale",1.5))
            self.tv_only_scale=self.scale_combo(self.prefs.get("tv-only_scale",1.0))
            scale_row.addWidget(label("Quality clone scale","panelTitle"))
            scale_row.addWidget(self.quality_scale,1)
            scale_row.addWidget(label("TV Quality scale","panelTitle"))
            scale_row.addWidget(self.tv_only_scale,1)
            layout.addLayout(scale_row)
            self.quality_scale.currentIndexChanged.connect(self.update_prefs)
            self.tv_only_scale.currentIndexChanged.connect(self.update_prefs)
            self.home_message = label("", "warning", True)
            self.home_message.hide()
            layout.addWidget(self.home_message)
            actions = QHBoxLayout()
            self.reload_btn = button("Refresh", self.refresh)
            self.exit_btn = button("Exit", self.close)
            self.setup_btn=button("Display Setup",self.open_setup)
            actions.addWidget(self.reload_btn)
            actions.addWidget(self.setup_btn)
            self.diag_btn=button("Diagnostics",self.open_diagnostics)
            actions.addWidget(self.diag_btn)
            actions.addStretch()
            actions.addWidget(self.exit_btn)
            layout.addLayout(actions)
            self.home_controls = self.cards + [self.quality_scale,self.tv_only_scale, self.reload_btn, self.setup_btn, self.diag_btn, self.exit_btn]
            self.add_page(self.home)

        def scale_combo(self,value=1.0):
            w=QComboBox()
            for n in (75,100,110,120,125,133,140,150,160,175,180,200,225,250,275,300):
                w.addItem(f"{n}%",n/100)
            if not isinstance(value,(int,float)):
                value=1.0
            idx=min(range(w.count()),key=lambda i:abs(w.itemData(i)-value))
            w.setCurrentIndex(idx)
            return w

        def update_prefs(self,*_):
            if not self.pair_confirmed or self.pc not in self.outputs or self.tv not in self.outputs:
                return
            self.prefs["quality_scale"]=self.quality_scale.currentData()
            self.prefs["tv-only_scale"]=self.tv_only_scale.currentData()
            if not args.demo:
                try:
                    CONFIG.mkdir(parents=True,exist_ok=True)
                    a,b=self.outputs[self.pc],self.outputs[self.tv]
                    if is_legacy(a,b):
                        atomic_json(CONFIG/"preferences.json",self.prefs)
                    else:
                        path=CONFIG/"preferences-v04.json"
                        data=read_json(path,{})
                        if not isinstance(data,dict): data={}
                        data[prefs_key(a,b)]=self.prefs
                        atomic_json(path,data)
                except OSError as e:
                    self.message(f"Could not save scale preferences: {e}")
            if self.valid:
                self.update_active()

        def apply_pair_preferences(self,a,b):
            token=prefs_key(a,b)
            if token==self.prefs_pair:return
            self.prefs_pair=token
            self.prefs=load_prefs(args,a,b)
            for key,combo in (("quality",self.quality_scale),("tv-only",self.tv_only_scale)):
                default=adaptive_preset(key,a,b)["tv_scale"]
                value=self.prefs.get(key+"_scale",default)
                if not isinstance(value,(int,float)):value=default
                combo.blockSignals(True)
                combo.setCurrentIndex(min(range(combo.count()),key=lambda i:abs(combo.itemData(i)-value)))
                combo.blockSignals(False)
            try:self.saved_custom=get_custom(args,self.outputs,self.pc,self.tv)
            except DisplayError:self.saved_custom={}

        def make_custom(self):
            self.custom = QWidget()
            outer = QVBoxLayout(self.custom)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(12)
            self.custom_heading=label("Custom display mode", "section")
            outer.addWidget(self.custom_heading)
            outer.addWidget(label("Select from display modes reported by KDE. No experimental timings are created.", "secondary", True))
            panel = QFrame(objectName="panel")
            grid = QGridLayout(panel)
            grid.setContentsMargins(20, 20, 20, 20)
            grid.setHorizontalSpacing(15)
            grid.setVerticalSpacing(12)
            self.layout_combo=QComboBox()
            self.layout_combo.addItem("Clone both screens","clone")
            self.layout_combo.addItem("TV only — PC off","tv-only")
            self.layout_combo.addItem("PC only — TV off","pc-only")
            grid.addWidget(label("Active displays","panelTitle"),0,0,1,2)
            grid.addWidget(self.layout_combo,1,0,1,2)
            self.pc_combo = QComboBox()
            self.tv_combo = QComboBox()
            self.tv_combo.currentIndexChanged.connect(self.custom_mode_changed)
            self.primary_combo = QComboBox()
            self.primary_combo.addItem("TV — " + self.tv, "tv")
            self.primary_combo.addItem("PC — " + self.pc, "pc")
            self.pc_mode_title=label("PC mode","panelTitle")
            grid.addWidget(self.pc_mode_title, 2, 0)
            grid.addWidget(self.pc_combo, 3, 0)
            self.tv_mode_title=label("TV mode","panelTitle")
            grid.addWidget(self.tv_mode_title, 2, 1)
            grid.addWidget(self.tv_combo, 3, 1)
            self.pc_scale=self.scale_combo(1.0)
            self.tv_scale=self.scale_combo(1.0)
            grid.addWidget(label("PC scale","panelTitle"),5,0)
            grid.addWidget(label("TV scale","panelTitle"),5,1)
            grid.addWidget(self.pc_scale,6,0)
            grid.addWidget(self.tv_scale,6,1)
            grid.addWidget(label("Primary display", "panelTitle"), 7, 0)
            grid.addWidget(self.primary_combo, 8, 0)
            self.source_combo = QComboBox()
            self.source_combo.addItem("Automatic (higher resolution)", "auto")
            self.source_combo.addItem("TV — " + self.tv, "tv")
            self.source_combo.addItem("PC — " + self.pc, "pc")
            grid.addWidget(label("Clone source", "panelTitle"), 7, 1)
            grid.addWidget(self.source_combo, 8, 1)
            self.layout_combo.currentIndexChanged.connect(self.custom_mode_changed)
            outer.addWidget(panel)
            name_row=QHBoxLayout()
            name_row.addWidget(label("Profile name","panelTitle"))
            self.profile_name=QLineEdit()
            self.profile_name.setMaxLength(60)
            self.profile_name.setPlaceholderText("My profile")
            name_row.addWidget(self.profile_name,1)
            outer.addLayout(name_row)
            self.custom_message = label("", "warning", True)
            outer.addWidget(self.custom_message)
            outer.addStretch()
            a = QHBoxLayout()
            self.back_btn = button("Back", self.show_home)
            self.save_btn=button("Save only",self.save_custom_only)
            self.apply_btn = button("Apply and save", self.apply_custom, "primary")
            a.addWidget(self.back_btn)
            a.addStretch()
            a.addWidget(self.save_btn)
            a.addWidget(self.apply_btn)
            outer.addLayout(a)
            self.add_page(self.custom)

        def make_setup(self):
            self.setup=QWidget()
            v=QVBoxLayout(self.setup);v.setContentsMargins(0,0,0,0)
            v.addWidget(label("Display Setup","section"))
            v.addWidget(label("Choose which connected display is the PC and which is the TV. No display settings are changed here.","secondary",True))
            panel=QFrame(objectName="panel")
            g=QGridLayout(panel);g.setContentsMargins(22,22,22,22);g.setSpacing(16)
            self.setup_pc=QComboBox();self.setup_tv=QComboBox()
            g.addWidget(label("PC display","panelTitle"),0,0)
            g.addWidget(self.setup_pc,1,0)
            g.addWidget(label("TV / secondary display","panelTitle"),2,0)
            g.addWidget(self.setup_tv,3,0)
            v.addWidget(panel)
            self.setup_message=label("","warning",True);v.addWidget(self.setup_message)
            v.addWidget(label("Two selected connected screens are supported. Any additional active screen must be disabled in KDE before switching profiles.","secondary",True))
            v.addStretch()
            row=QHBoxLayout()
            self.setup_back=button("Back",self.show_home)
            self.setup_reload=button("Rescan",self.open_setup)
            self.setup_save=button("Use these displays",self.save_setup,"primary")
            row.addWidget(self.setup_back);row.addWidget(self.setup_reload);row.addStretch();row.addWidget(self.setup_save)
            v.addLayout(row)
            self.add_page(self.setup)

        def open_setup(self,*_):
            if not args.demo or not self.outputs:
                try:self.outputs=get_outputs(args)
                except Exception as e:self.message(str(e))
            if self.outputs:
                from profiles import suggested_pair
                a,b=suggested_pair(self.outputs)
                cur=(self.pc or a,self.tv or b)
            else:cur=("","")
            for box,desired in zip((self.setup_pc,self.setup_tv),cur):
                box.clear()
                for o in self.outputs.values():
                    if o.connected:
                        detail=o.current.label if o.enabled and o.current else "Off"
                        box.addItem(o.name+"  ·  "+detail,o.name)
                ix=box.findData(desired)
                if ix>=0:box.setCurrentIndex(ix)
            if self.setup_pc.currentData()==self.setup_tv.currentData() and self.setup_tv.count()>1:
                self.setup_tv.setCurrentIndex((self.setup_pc.currentIndex()+1)%self.setup_tv.count())
            self.setup_message.setText("" if len([o for o in self.outputs.values() if o.connected])>=2 else "Connect two displays and rescan.")
            self.setup_save.setEnabled(self.setup_pc.count()>1)
            self.current_page="setup";self.set_page(self.setup)
            self.setup_pc.setFocus()

        def save_setup(self):
            a,b=self.setup_pc.currentData(),self.setup_tv.currentData()
            if not a or not b or a==b:
                self.setup_message.setText("Choose two different connected displays.")
                return
            pair=pair_identity(self.outputs[a],self.outputs[b])
            try:
                if not args.demo:
                    CONFIG.mkdir(parents=True,exist_ok=True)
                    atomic_json(CONFIG/"pair-v04.json",pair)
                self.pair_saved=pair
                args.pc_output=args.tv_output=None
                self.prefs_pair=None
                self.refresh();self.show_home()
            except Exception as e:self.setup_message.setText(str(e))

        def make_saved(self):
            self.saved_page=QWidget()
            v=QVBoxLayout(self.saved_page);v.setContentsMargins(0,0,0,0)
            v.addWidget(label("My Profiles","section"))
            v.addWidget(label("Saved profiles are tied to the selected display pair. They follow stable display identities when connectors change.","secondary",True))
            panel=QFrame(objectName="panel");l=QVBoxLayout(panel);l.setContentsMargins(22,22,22,22);l.setSpacing(16)
            self.saved_combo=QComboBox();self.saved_combo.currentIndexChanged.connect(self.saved_changed)
            self.saved_detail=label("","panelValue",True)
            self.saved_shortcut=label("","secondary",True)
            l.addWidget(self.saved_combo);l.addWidget(self.saved_detail);l.addWidget(self.saved_shortcut)
            v.addWidget(panel)
            self.saved_message=label("","warning",True);v.addWidget(self.saved_message)
            row=QHBoxLayout()
            self.saved_new=button("New profile",self.open_custom)
            self.saved_edit=button("Edit",self.edit_saved)
            self.saved_delete=button("Delete",self.delete_saved)
            self.saved_apply=button("Apply",self.apply_saved,"primary")
            for w in (self.saved_new,self.saved_edit,self.saved_delete,self.saved_apply):row.addWidget(w)
            v.addLayout(row);v.addStretch()
            self.saved_back=button("Back",self.show_home);v.addWidget(self.saved_back)
            self.delete_armed=None
            self.add_page(self.saved_page)

        def active_records(self):
            return [r for r in self.records if same_pair(self.outputs,self.pc,self.tv,r["pair"])]

        def selected_record(self):
            rid=self.saved_combo.currentData()
            return next((r for r in self.active_records() if r["id"]==rid),None)

        def open_saved(self,*_):
            if not self.valid:return
            prev=self.saved_combo.currentData()
            self.saved_combo.blockSignals(True);self.saved_combo.clear()
            for r in self.active_records():self.saved_combo.addItem(r["title"],r["id"])
            if not self.saved_combo.count():self.saved_combo.addItem("No saved profiles",None)
            ix=self.saved_combo.findData(prev)
            if ix>=0:self.saved_combo.setCurrentIndex(ix)
            self.saved_combo.blockSignals(False)
            self.current_page="saved";self.set_page(self.saved_page)
            self.saved_changed();self.saved_combo.setFocus()

        def saved_changed(self,*_):
            r=self.selected_record();self.delete_armed=None
            self.saved_delete.setText("Delete")
            for w in (self.saved_edit,self.saved_delete,self.saved_apply):w.setEnabled(bool(r))
            self.saved_detail.setText(describe(r["profile"]) if r else "Create a profile with Custom.")
            self.saved_shortcut.setText("--fullscreen --profile saved:"+r["id"] if r else "")
            self.saved_message.setText("")

        def edit_saved(self):
            r=self.selected_record()
            if r:self.open_custom(record=r)

        def apply_saved(self):
            r=self.selected_record()
            if r:
                self.pending_record=None
                self.start_switch(copy.deepcopy(r["profile"]))

        def persist_records(self,records):
            if not args.demo:
                CONFIG.mkdir(parents=True,exist_ok=True)
                atomic_json(CONFIG/"profiles-v04.json",records)
            self.records=records

        def delete_saved(self):
            r=self.selected_record()
            if not r:return
            if self.delete_armed!=r["id"]:
                self.delete_armed=r["id"]
                self.saved_delete.setText("Confirm delete")
                self.saved_message.setText("Press Confirm delete again to remove this profile.")
                return
            try:
                self.persist_records([x for x in self.records if x["id"]!=r["id"]])
                self.open_saved()
            except Exception as e:self.saved_message.setText(str(e))

        def log(self,phase,message):
            # Avoid duplicate messages from repeated refresh attempts. Nothing is sent anywhere.
            key=(phase,str(message))
            if key==self.last_logged:return
            self.last_logged=key
            if args.demo:
                self.events=(self.events+[make_event(phase,message)])[-40:]
            else:
                try:self.events=record_event(CONFIG,phase,message)
                except OSError:self.events=(self.events+[make_event(phase,message)])[-40:]

        def make_diagnostics(self):
            self.diag=QWidget()
            v=QVBoxLayout(self.diag);v.setContentsMargins(0,0,0,0)
            v.addWidget(label("Diagnostics","section"))
            v.addWidget(label("Preview the display modes and recent switch results. UUIDs and common personal paths are redacted; review before sharing.","secondary",True))
            self.diag_text=QPlainTextEdit()
            self.diag_text.setReadOnly(True)
            self.diag_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            self.diag_text.setMinimumHeight(190)
            v.addWidget(self.diag_text,1)
            self.diag_message=label("","secondary",True);v.addWidget(self.diag_message)
            row=QHBoxLayout()
            self.diag_back=button("Back",self.show_home)
            self.diag_refresh=button("Refresh report",self.open_diagnostics)
            self.diag_copy=button("Copy report",self.copy_diagnostics)
            self.diag_save=button("Save report…",self.save_diagnostics,"primary")
            for w in (self.diag_back,self.diag_refresh,self.diag_copy,self.diag_save):row.addWidget(w)
            v.addLayout(row);self.add_page(self.diag)

        def open_diagnostics(self,*_):
            error=self.last_error
            try:
                if not args.demo:self.outputs=get_outputs(args)
            except Exception as e:error=str(e)
            self.diag_text.setPlainText(make_report(VERSION,self.outputs,self.pc,self.tv,self.events,args.demo,error))
            self.diag_message.setText("")
            self.current_page="diagnostics";self.set_page(self.diag)
            self.diag_copy.setFocus()

        def copy_diagnostics(self):
            QApplication.clipboard().setText(self.diag_text.toPlainText())
            self.diag_message.setText("Report copied. Review before sharing.")

        def save_diagnostics(self):
            path,_=QFileDialog.getSaveFileName(self,"Save display report",str(Path.home()/"display-switcher-report.txt"),"Text files (*.txt)")
            if not path:return
            try:
                Path(path).write_text(self.diag_text.toPlainText(),encoding="utf-8")
                self.diag_message.setText("Report saved.")
            except OSError as e:self.diag_message.setText("Could not save report: "+str(e))

        def make_confirmation(self):
            self.confirm = QWidget()
            v = QVBoxLayout(self.confirm)
            v.setContentsMargins(0, 20, 0, 15)
            v.setSpacing(15)
            v.addStretch()
            panel = QFrame(objectName="panel")
            pl = QVBoxLayout(panel)
            pl.setContentsMargins(30, 30, 30, 30)
            pl.setSpacing(16)
            self.confirm_title = label("Switching display mode…", "section")
            self.confirm_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(self.confirm_title)
            self.confirm_timer = label("", "countdown")
            self.confirm_timer.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(self.confirm_timer)
            self.confirm_details = label("Waiting for KDE…", "secondary", True)
            self.confirm_details.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(self.confirm_details)
            self.confirm_hint = label("If you cannot see the image, the previous display modes will be restored automatically.", "secondary", True)
            self.confirm_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(self.confirm_hint)
            buttons = QHBoxLayout()
            self.revert_btn = button("Revert", lambda: self.decide("revert"))
            self.keep_btn = button("Keep and return", lambda: self.decide("keep"), "primary")
            buttons.addWidget(self.revert_btn)
            buttons.addWidget(self.keep_btn)
            pl.addLayout(buttons)
            v.addWidget(panel)
            v.addStretch()
            self.add_page(self.confirm)

        def message(self, msg):
            self.last_error = msg
            self.home_message.setText(msg)
            self.home_message.setVisible(bool(msg))
            self.custom_message.setText(msg)
            self.saved_message.setText(msg)

        def refresh(self):
            try:
                if not args.demo or not self.outputs:
                    self.outputs=get_outputs(args)
                self.pc,self.tv,self.pair_confirmed=resolve_pair(self.outputs,self.pair_saved,args.pc_output,args.tv_output,args.demo)
                self.pc_title.setText("PC  ·  "+(self.pc or "Not selected"))
                self.tv_title.setText("TV  ·  "+(self.tv or "Not selected"))
                for name,value in ((self.pc,self.pc_value),(self.tv,self.tv_value)):
                    o=self.outputs.get(name)
                    value.setText(("Off · output disabled" if not o.enabled else o.current.label+(f" · {o.scale*100:g}%" if o.scale else "")+(" · HDR" if o.hdr=="enabled" else "")) if o and o.connected and (o.current or not o.enabled) else "Unavailable")
                if not self.pair_confirmed:
                    raise DisplayError("Select and confirm your two displays in Display Setup.")
                a,b=require_pair(self.outputs,self.pc,self.tv)
                self.apply_pair_preferences(a,b)
                self.valid=True
                source=clone_source(a,b)
                status={"none":"Extended desktop","pc-only":"PC Only · TV disabled","tv-only":"TV Only · PC disabled","pc":"Clone active · PC is source","tv":"Clone active · TV is source"}[source]
                self.clone_status.setText("●  "+status)
                self.clone_status.setStyleSheet("color:#81dabb;")
                self.message("")
            except Exception as e:
                self.valid=False
                self.clone_status.setText("●  Not ready")
                self.clone_status.setStyleSheet("color:#ffcd8b;")
                self.message(str(e))
                self.log("display-check",str(e))
            self.quality_scale.setEnabled(self.valid)
            self.tv_only_scale.setEnabled(self.valid)
            self.custom_card.setEnabled(self.valid)
            self.saved_card.setEnabled(self.valid)
            self.update_active()

        def update_active(self):
            self.saved_card.mode_label.setText(f"{len(self.active_records())} saved")
            for i,key in enumerate(self.card_keys):
                card=self.cards[i]
                card.setEnabled(False);card.set_active(False)
                if not self.valid:
                    card.mode_label.setText("—");card.description.setText("Select displays first")
                    continue
                try:
                    a,b=self.outputs[self.pc],self.outputs[self.tv]
                    p=selected_profile(args,key,self.outputs,self.pc,self.tv,self.prefs,self.records)
                    source=clone_source(a,b)
                    side="pc" if key in ("desktop","pc-only") else "tv"
                    card.mode_label.setText(short_mode(p[side]))
                    card.description.setText(describe(p))
                    add,cmd,am,bm=build_plan(self.outputs,self.pc,self.tv,p)
                    active=source==target_source(p)
                    primary="pc" if p["layout"]=="pc-only" else "tv" if p["layout"]=="tv-only" else p["primary"]
                    active=active and (a if primary=="pc" else b).priority==1
                    for side,o,m in (("pc",a,am),("tv",b,bm)):
                        on=target_enabled(p,side)
                        scale=p.get(side+"_scale")
                        if o.enabled!=on or (on and (not m or not matches_mode(o,m.spec) or (scale is not None and (o.scale is None or abs(o.scale-scale)>.015)))):
                            active=False
                    card.setToolTip("")
                    card.setEnabled(True);card.set_active(active)
                except Exception as e:
                    card.description.setText("Unavailable · choose Custom")
                    card.setToolTip(str(e))
            self.custom_card.setEnabled(self.valid);self.saved_card.setEnabled(self.valid)

        def show_home(self):
            self.current_page = "home"
            self.set_page(self.home)
            QTimer.singleShot(0, lambda: next((w for w in self.cards if w.isEnabled()),self.setup_btn).setFocus())

        def populate_modes(self, combo, output, desired=None):
            combo.blockSignals(True)
            combo.clear()
            specs = set()
            modes = sorted(output.modes, key=lambda x:(-x.width*x.height,-x.hz))
            for m in modes:
                key = tuple(m.spec)
                if key not in specs:
                    specs.add(key)
                    combo.addItem(m.label, m.spec)
            fallback=output.current or next((m for m in output.modes if m.preferred),None) or next(iter(output.modes),None)
            idx = combo.findData(desired if desired is not None else (fallback.spec if fallback else []))
            combo.setCurrentIndex(idx if desired is not None else max(0,idx))
            combo.blockSignals(False)

        def open_custom(self,*_,record=None):
            if not self.valid:return
            a,b=self.outputs[self.pc],self.outputs[self.tv]
            p=record["profile"] if record else (self.saved_custom if isinstance(self.saved_custom,dict) else {})
            self.editor_id=record["id"] if record else None
            self.profile_name.setText(record["title"] if record else f"My profile {len(self.active_records())+1}")
            self.custom_heading.setText("Edit saved profile" if record else "Custom display mode")
            self.pc_mode_title.setText("PC mode  ·  "+self.pc)
            self.tv_mode_title.setText("TV mode  ·  "+self.tv)
            for combo in (self.primary_combo,self.source_combo):
                for i in range(combo.count()):
                    role=combo.itemData(i)
                    if role in ("pc","tv"):combo.setItemText(i,role.upper()+" — "+(self.pc if role=="pc" else self.tv))
            self.populate_modes(self.pc_combo,a,p.get("pc"))
            self.populate_modes(self.tv_combo,b,p.get("tv"))
            self.primary_combo.setCurrentIndex(0 if p.get("primary","tv")=="tv" else 1)
            self.source_combo.setCurrentIndex(max(0,self.source_combo.findData(p.get("source","auto"))))
            self.layout_combo.setCurrentIndex(max(0,self.layout_combo.findData(p.get("layout","clone"))))
            for w,out,side in [(self.pc_scale,a,"pc"),(self.tv_scale,b,"tv")]:
                val=p.get(side+"_scale",out.scale or 1)
                if not isinstance(val,(float,int)):val=out.scale or 1
                w.setCurrentIndex(min(range(w.count()),key=lambda i:abs(w.itemData(i)-val)))
            self.custom_mode_changed();self.message("")
            if (self.pc_combo.isEnabled() and self.pc_combo.currentIndex()<0) or (self.tv_combo.isEnabled() and self.tv_combo.currentIndex()<0):
                self.message("A saved native mode is no longer available. Select a current mode before saving.")
            self.current_page="custom";self.set_page(self.custom)
            self.layout_combo.setFocus()

        def custom_mode_changed(self, *_):
            layout=self.layout_combo.currentData()
            pc_on=layout!="tv-only"
            tv_on=layout!="pc-only"
            for w in (self.pc_combo,self.pc_scale):
                w.setEnabled(pc_on)
            for w in (self.tv_combo,self.tv_scale):
                w.setEnabled(tv_on)
            self.source_combo.setEnabled(layout=="clone")
            self.primary_combo.setEnabled(layout=="clone")

        def editor_profile(self):
            tv=self.tv_combo.currentData()
            p={"name":"custom","pc":self.pc_combo.currentData(),"tv":tv,
               "primary":self.primary_combo.currentData(),"source":self.source_combo.currentData(),
               "layout":self.layout_combo.currentData(),"pc_scale":self.pc_scale.currentData(),"tv_scale":self.tv_scale.currentData()}
            record=profile_record(self.profile_name.text(),p,pair_identity(self.outputs[self.pc],self.outputs[self.tv]),self.editor_id)
            build_plan(self.outputs,self.pc,self.tv,p)
            return p,record

        def store_record(self,record):
            records=list(self.records)
            idx=next((i for i,r in enumerate(records) if r["id"]==record["id"]),None)
            if idx is None:records.append(record)
            else:records[idx]=record
            self.persist_records(records)

        def save_custom_only(self):
            try:
                p,r=self.editor_profile()
                self.store_record(r)
                self.open_saved()
                self.saved_combo.setCurrentIndex(self.saved_combo.findData(r["id"]))
                self.saved_message.setText("Profile saved without changing displays.")
            except Exception as e:self.message(str(e))

        def apply_custom(self):
            try:
                p,r=self.editor_profile()
                self.pending_record=r
                self.start_switch(p)
            except Exception as e:self.pending_record=None;self.message(str(e))

        def apply_preset(self,key):
            try:
                self.pending_record=None
                p=selected_profile(args,key,self.outputs,self.pc,self.tv,self.prefs,self.records)
                self.start_switch(p)
            except Exception as e:self.message(str(e))

        def launch_direct(self):
            if not self.valid:return
            try:
                self.pending_record=None
                p=selected_profile(args,args.profile,self.outputs,self.pc,self.tv,self.prefs,self.records)
                self.start_switch(p)
            except Exception as e:self.message(str(e))

        def start_switch(self, profile):
            if not self.valid or self.tx or self.demo_state:
                return
            try:
                # Read live state in the worker again before it modifies anything.
                add, ops, am, bm = build_plan(self.outputs,self.pc,self.tv,profile)
                self.pending = profile
                self.log("switch-request",describe(profile))
                if args.demo:
                    self.demo_before = copy.deepcopy(self.outputs)
                    desired=desired_state(profile,self.pc,self.tv,am,bm)
                    for name,mode in [(self.pc,am),(self.tv,bm)]:
                        out=self.outputs[name]; d=desired[name]
                        out.enabled=d["enabled"]
                        if mode:
                            out.modes=[dataclasses.replace(m,current=m.id==mode.id) for m in out.modes]
                        else:
                            out.modes=[dataclasses.replace(m,current=False) for m in out.modes]
                        out.priority=d["priority"]
                        if d["scale"] is not None:
                            out.scale=d["scale"]
                        out.replication=self.outputs[d["mirror"]].id if d["mirror"] else 0
                    self.demo_deadline=time.time()+ROLLBACK_SECONDS
                    self.demo_state={"phase":"confirm","deadline":self.demo_deadline,"actual":desired}
                else:
                    runtime_parent = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir())) / f"display-switcher-{os.getuid()}"
                    runtime_parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                    if runtime_parent.stat().st_uid != os.getuid() or runtime_parent.is_symlink():
                        raise DisplayError("Unsafe runtime directory.")
                    root = Path(tempfile.mkdtemp(prefix="switch-",dir=runtime_parent))
                    # An independent copy in the runtime directory survives AppImage unmount
                    # and UI termination; use the host's Python, not the bundled interpreter.
                    sys_python = Path("/usr/bin/python3")
                    if not sys_python.is_file():
                        raise DisplayError("System python3 is required for independent rollback.")
                    shutil.copy2(BASE/"backend.py",root/"backend.py")
                    atomic_json(root/"request.json",{"pc":self.pc,"tv":self.tv,"profile":profile,"identities":{n:self.outputs[n].uuid for n in (self.pc,self.tv)}})
                    self.worker = subprocess.Popen([str(sys_python),str(root/"backend.py"),"--transaction",str(root)],
                        env=clean_environment(),start_new_session=True,stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    self.tx = root
            except Exception as e:
                self.pending = None
                self.log("switch-failed",str(e))
                self.message(str(e))
                return
            self.current_page = "confirm"
            self.confirming = False
            self.confirm_sent = False
            self.confirm_title.setText("Switching display mode…")
            self.confirm_details.setText("Waiting for KDE to apply and verify the modes.")
            self.confirm_timer.setText("")
            self.keep_btn.setEnabled(False)
            self.revert_btn.setEnabled(True)
            self.set_page(self.confirm)
            self.revert_btn.setFocus()
            self.last_phase = ""

        def decide(self, action):
            if self.current_page != "confirm" or self.confirm_sent:
                return
            if action == "keep" and (not self.confirming or time.monotonic()-self.confirm_since < .65):
                return
            self.confirm_sent = True
            self.keep_btn.setEnabled(False)
            self.revert_btn.setEnabled(False)
            self.confirm_title.setText("Saving…" if action=="keep" else "Restoring…")
            if args.demo:
                if action == "revert":
                    self.outputs = self.demo_before
                self.demo_state = {"phase": "kept" if action=="keep" else "reverted",
                                   "message":"Demo profile applied." if action=="keep" else "Demo profile restored."}
            elif self.tx:
                atomic_json(self.tx/"decision.json",{"action":action})

        def tick(self):
            if self.current_page != "confirm":
                return
            if args.demo:
                data = self.demo_state or {}
                if data.get("phase")=="confirm" and time.time() >= self.demo_deadline:
                    self.outputs = self.demo_before
                    self.demo_state = data = {"phase":"reverted","message":"Demo profile restored."}
            elif self.tx:
                data = read_json(self.tx/"status.json",{})
                if self.worker and self.worker.poll() is not None and data.get("phase") not in ("kept","reverted","failed","rollback_failed"):
                    data = {"phase":"rollback_failed","message":"Independent display worker exited unexpectedly. Check KDE Display Settings."}
            else:
                return
            phase = data.get("phase","preparing")
            if phase == "confirm":
                left = max(0, int(data["deadline"]-time.time()+.999))
                if not self.confirm_sent:
                    self.confirm_timer.setText(f"{left} s")
                    self.confirm_title.setText("Keep these display settings?")
                    if not self.confirming:
                        self.confirming = True
                        self.confirm_since = time.monotonic()
                        details=[]
                        for k,v in data["actual"].items():
                            display="PC" if k==self.pc else "TV"
                            if not v["enabled"]:
                                details.append(display+"  OFF")
                            else:
                                scale=f" · {v['scale']*100:g}%" if v.get("scale") else ""
                                details.append(f"{display}  {v['spec'][0]} × {v['spec'][1]} @ {v['spec'][2]:g} Hz"+scale)
                        source=target_source(self.pending)
                        layout_note={"pc-only":"PC Only","tv-only":"TV Only","pc":"Clone source: PC","tv":"Clone source: TV"}[source]
                        self.confirm_details.setText("  ·  ".join(details)+"\n"+layout_note)
                        self.keep_btn.setEnabled(True)
                        self.keep_btn.setFocus()
            elif phase == "reverting":
                self.confirm_title.setText("Restoring previous display modes…")
                self.confirm_timer.setText("")
                self.keep_btn.setEnabled(False)
                self.revert_btn.setEnabled(False)
            elif phase in ("kept","reverted","failed","rollback_failed"):
                self.finish_switch(phase,data.get("message",""))
            self.last_phase = phase

        def finish_switch(self, phase, message):
            self.log(phase,message)
            if phase=="kept" and self.pending_record:
                try:
                    self.store_record(self.pending_record)
                    self.saved_custom=copy.deepcopy(self.pending)
                    if not args.demo:
                        CONFIG.mkdir(parents=True,exist_ok=True)
                        atomic_json(CONFIG/"last-custom-v04.json",{"pair":pair_identity(self.outputs[self.pc],self.outputs[self.tv]),"profile":self.pending})
                except Exception as e:message+=f" Profile save failed: {e}"
            self.pending_record=None
            if self.tx and phase != "rollback_failed":
                # Worker writes final status immediately before exiting.
                if self.worker and self.worker.poll() is None:
                    try:
                        self.worker.wait(timeout=.25)
                    except subprocess.TimeoutExpired:
                        pass
                shutil.rmtree(self.tx,ignore_errors=True)
            self.tx = None
            self.worker = None
            self.demo_state = None
            self.pending = None
            self.refresh()
            if phase == "kept":
                self.message(message)
                # Fullscreen or direct Steam shortcut returns to Big Picture.
                if (args.fullscreen or self.start_direct) and not args.demo:
                    self.close()
                    return
            else:
                self.message(message or "Previous modes restored.")
            self.show_home()

        def navigation_controls(self):
            if self.current_page=="home":
                return [w for w in self.home_controls if w.isEnabled()]
            if self.current_page=="confirm":
                return [w for w in [self.revert_btn,self.keep_btn] if w.isEnabled()]
            if self.current_page=="setup":
                return [w for w in (self.setup_pc,self.setup_tv,self.setup_back,self.setup_reload,self.setup_save) if w.isEnabled()]
            if self.current_page=="saved":
                return [w for w in (self.saved_combo,self.saved_new,self.saved_edit,self.saved_delete,self.saved_apply,self.saved_back) if w.isEnabled()]
            if self.current_page=="diagnostics":
                return [self.diag_back,self.diag_refresh,self.diag_copy,self.diag_save]
            controls=[self.layout_combo,self.pc_combo,self.tv_combo]
            return [w for w in controls+[self.pc_scale,self.tv_scale,self.primary_combo,self.source_combo,self.profile_name,self.back_btn,self.save_btn,self.apply_btn] if w.isEnabled()]

        def navigate(self, action):
            controls=self.navigation_controls()
            focus=QApplication.focusWidget()
            if action=="back":
                if self.current_page=="confirm":
                    self.decide("revert")
                elif self.current_page in ("custom","setup","saved","diagnostics"):
                    self.show_home()
                else:
                    self.close()
                return
            if not controls:
                return
            # A focused spinbox's editor is a child, not the spinbox.
            idx=next((i for i,w in enumerate(controls) if focus is w or (focus and w.isAncestorOf(focus))),0)
            w=controls[idx]
            if action=="accept":
                if isinstance(w,(QPushButton,QCheckBox)):
                    w.click()
                elif isinstance(w,QComboBox):
                    w.setCurrentIndex((w.currentIndex()+1)%max(1,w.count()))
                else:
                    self.focus_control(controls[(idx+1)%len(controls)])
                return
            if self.current_page in ("home","custom","setup","saved") and action in ("left","right") and isinstance(w,(QComboBox,QSpinBox,QDoubleSpinBox)):
                step=1 if action=="right" else -1
                if isinstance(w,QComboBox):
                    w.setCurrentIndex((w.currentIndex()+step)%max(1,w.count()))
                elif step==1:
                    w.stepUp()
                else:
                    w.stepDown()
                return
            step=1 if action in ("right","down") else -1
            if self.current_page=="home" and w in self.cards and action in ("up","down"):
                step=3 if action=="down" else -3
            self.focus_control(controls[(idx+step)%len(controls)])

        def eventFilter(self, obj, event):
            if event.type()==QEvent.Type.KeyPress and self.isActiveWindow() and not QApplication.activePopupWidget():
                key=event.key()
                mapping={Qt.Key.Key_Escape:"back",Qt.Key.Key_Left:"left",Qt.Key.Key_Right:"right",
                         Qt.Key.Key_Up:"up",Qt.Key.Key_Down:"down",Qt.Key.Key_Return:"accept",Qt.Key.Key_Enter:"accept"}
                if key==Qt.Key.Key_F11:
                    if self.isFullScreen(): self.showNormal()
                    else: self.showFullScreen()
                    return True
                if isinstance(QApplication.focusWidget(),QLineEdit) and key in (Qt.Key.Key_Left,Qt.Key.Key_Right):
                    return super().eventFilter(obj,event)
                if key in mapping:
                    if event.isAutoRepeat() and mapping[key] in ("accept","back"):
                        return True
                    self.navigate(mapping[key])
                    return True
            return super().eventFilter(obj,event)

        def poll_controller(self):
            actions=self.gamepads.poll()
            if self.isActiveWindow():
                for action in actions:
                    self.navigate(action)

        def closeEvent(self,event):
            if self.tx and not self.confirm_sent:
                try: atomic_json(self.tx/"decision.json",{"action":"revert"})
                except OSError: pass
            self.gamepads.close()
            event.accept()

    app=QApplication(sys.argv[:1])
    app.setApplicationName("Display Switcher")
    app.setOrganizationName("Display Switcher")
    app.setFont(QFont("Noto Sans", 12))
    w=Window()
    if args.fullscreen and not args.windowed:
        w.showFullScreen()
    else:
        w.show()
    return app.exec()

if __name__=="__main__":
    args=arguments()
    if args.dry_run or args.status or args.list_profiles or args.diagnostics:
        sys.exit(cli(args))
    sys.exit(gui(args))
