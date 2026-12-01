"""Household members: who is here, who is talking, and when to greet them.

The voice loop tells us who asked a question (voice recognition). The optional
camera loop tells us who walked up (face recognition). This module decides who
"I" and "my" refer to, and when a spoken greeting is welcome.
"""
from __future__ import annotations

import time
from collections import deque
from datetime import datetime

from data import DataHub

FACE_RECENT_SECONDS = 45   # a face seen this recently can stand in for an unknown voice


def _mins(hhmm: str) -> int:
    h, m = map(int, str(hhmm).split(":"))
    return h * 60 + m


class Household:
    def __init__(self, cfg: dict, hub: DataHub):
        self.hub = hub
        self.pcfg = cfg.get("people", {}) or {}
        self.display = cfg.get("display", {}) or {}
        self.members = {m["name"]: m for m in self.pcfg.get("members", []) or [] if m.get("name")}
        self.last_seen: dict[str, float] = {}
        self.last_greeted: dict[str, float] = {}
        self.say_queue: deque[str] = deque(maxlen=5)

    # ----- who is talking -----
    def resolve_speaker(self, voice_name: str | None) -> str | None:
        """Voice match wins; otherwise the one person the camera saw just now, if exactly one."""
        if voice_name and voice_name in self.members:
            return voice_name
        if voice_name:  # enrolled but missing from config: still use the name
            return voice_name
        now = time.time()
        recent = [n for n, t in self.last_seen.items() if now - t <= FACE_RECENT_SECONDS]
        return recent[0] if len(recent) == 1 else None

    def member(self, name: str | None) -> dict:
        return self.members.get(name or "", {})

    # ----- greeting on sight -----
    def is_night(self) -> bool:
        now = datetime.now(self.hub.tz)
        cur = now.hour * 60 + now.minute
        a, b = _mins(self.display.get("night_start", "22:00")), _mins(self.display.get("night_end", "05:30"))
        return (cur >= a or cur < b) if a > b else (a <= cur < b)

    def seen(self, name: str) -> str | None:
        """Record that someone was seen. Returns greeting text if we should greet now."""
        now = time.time()
        self.last_seen[name] = now
        cooldown = float(self.pcfg.get("greet_cooldown_minutes", 120)) * 60
        if not self.pcfg.get("greet_on_sight", True) or self.is_night():
            return None
        if now - self.last_greeted.get(name, 0) < cooldown:
            return None
        self.last_greeted[name] = now
        text = self.greeting(name)
        self.say_queue.append(text)
        return text

    def greeting(self, name: str) -> str:
        h = datetime.now(self.hub.tz).hour
        part = "morning" if h < 12 else "afternoon" if h < 17 else "evening"
        text = f"Good {part}, {name}."
        place = self.member(name).get("commute")
        if place:
            c = self.hub.commute(place)
            if "minutes" in c:
                text += f" It's {c['minutes']} minutes to {c['label'].lower()}"
                text += f", {c['delay_minutes']} slower than usual." if c.get("delay_minutes") else "."
                if c.get("leave_by") and 0 < c.get("minutes_until_leave", -1) <= 60:
                    text += f" Leave by {c['leave_by']}."
        return text

    def next_say(self) -> str:
        return self.say_queue.popleft() if self.say_queue else ""
