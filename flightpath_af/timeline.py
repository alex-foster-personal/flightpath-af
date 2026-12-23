"""Plan backwards from departure in named blocks, and write them as an .ics calendar.

    slack -> travel -> security -> walk -> be at gate -> gate closed -> flight
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .itinerary import Segment


@dataclass(frozen=True)
class Preset:
    """Minutes allowed for each stage."""

    travel: int  # door to terminal
    security: int  # terminal entrance to airside
    walk: int  # airside to the gate
    at_gate: int  # aim to be at the gate this long before departure
    slack: int  # spare time before you have to leave


PRESETS = {
    "normal": Preset(travel=60, security=40, walk=15, at_gate=45, slack=15),
    "tight": Preset(travel=45, security=25, walk=10, at_gate=35, slack=5),
    "relaxed": Preset(travel=90, security=60, walk=20, at_gate=60, slack=30),
}
DEFAULT_PRESET = "normal"

# Stages that can be reported as finished.
STAGES = ("travel", "security", "walk")

# A later departure smaller than this does not move the plan, because it can be won back.
# An earlier departure always moves it.
LATE_THRESHOLD = timedelta(minutes=20)


@dataclass(frozen=True)
class Block:
    key: str
    title: str
    start: datetime
    end: datetime
    alarm_minutes: int | None = None

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


@dataclass(frozen=True)
class Timeline:
    segment: Segment
    blocks: list[Block]
    departure: datetime
    moved: bool

    def block(self, key: str) -> Block:
        return next(b for b in self.blocks if b.key == key)

    def status_line(self, now: datetime, done: str = "") -> str:
        """One line, deadline first. `done` is the last stage actually finished."""
        if done and done not in STAGES:
            raise ValueError(f"unknown stage {done!r}")
        now = now.astimezone(self.departure.tzinfo)
        closes = self.block("gate_closed").start
        left = int((closes - now).total_seconds() // 60)
        if now >= self.departure:
            return f"Departure time {self.departure:%H:%M} has passed"
        if done == STAGES[-1]:
            return f"Gate closes {closes:%H:%M} | you are at the gate"
        if now >= closes:
            return f"GATE CLOSED at {closes:%H:%M}"
        if closes - now >= timedelta(days=1):
            return f"Gate closes {closes:%a %d %b %H:%M}, in {(closes - now).days} day(s)"

        remaining = STAGES[STAGES.index(done) + 1 :] if done else STAGES
        needed = sum((self.block(k).end - self.block(k).start for k in remaining), timedelta())
        spare = int((self.block("be_at_gate").start - now - needed).total_seconds() // 60)
        if spare >= 0:
            pace = f"{spare} min spare"
        else:
            pace = f"{-spare} MIN BEHIND PLAN"
        return f"GATE CLOSES {closes:%H:%M}, in {left} min | {pace} | next: {remaining[0]}"


def build(
    segment: Segment,
    preset: Preset,
    revised: datetime | None = None,
    gate: str = "",
) -> Timeline:
    departure, arrival, moved = segment.departs, segment.arrives, False
    if revised is not None:
        shift = revised - segment.departs
        if shift < timedelta() or shift >= LATE_THRESHOLD:
            departure, arrival, moved = revised, segment.arrives + shift, True

    gate = gate or segment.gate
    gate_label = f"gate {gate}" if gate else "gate TBC"
    closes = departure - timedelta(minutes=segment.gate_closes_minutes)
    # Always aim to arrive before the gate closes.
    be_at_gate = departure - timedelta(
        minutes=max(preset.at_gate, segment.gate_closes_minutes + 5)
    )
    security_end = be_at_gate - timedelta(minutes=preset.walk)
    security_start = security_end - timedelta(minutes=preset.security)
    leave = security_start - timedelta(minutes=preset.travel)
    terminal = f", terminal {segment.origin_terminal}" if segment.origin_terminal else ""
    arrival_terminal = (
        f", arrive terminal {segment.destination_terminal}" if segment.destination_terminal else ""
    )
    name = segment.flight_no

    blocks = [
        Block("slack", f"Get ready to leave for {name}",
              leave - timedelta(minutes=preset.slack), leave, 0),
        Block("travel", f"Travel to {segment.origin}{terminal}", leave, security_start, 0),
        Block("security", f"Bag drop and security at {segment.origin}",
              security_start, security_end),
        Block("walk", f"Walk to {gate_label}", security_end, be_at_gate),
        Block("be_at_gate", f"Be at {gate_label} for {name}", be_at_gate, closes, 10),
        Block("gate_closed", f"GATE CLOSES {closes:%H:%M} for {name}, {gate_label}",
              closes, departure, 0),
        Block("flight", f"Flight {name} {segment.origin} -> {segment.destination}{arrival_terminal}",
              departure, arrival),
    ]
    return Timeline(segment, blocks, departure, moved)


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """RFC 5545 lines are at most 75 octets; continuation lines start with a space."""
    parts, current = [], ""
    for char in line:
        if len((current + char).encode("utf-8")) > 75:
            parts.append(current)
            current = " "
        current += char
    parts.append(current)
    return "\r\n".join(parts)


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def to_ics(plan: Timeline, now: datetime | None = None) -> str:
    """Event UIDs depend only on flight, origin, booked date and block, so importing a
    newer file can update events instead of adding copies."""
    now = now or datetime.now(timezone.utc)
    seg = plan.segment
    # Must grow with each revision, or calendar apps may ignore the update.
    sequence = int((now - datetime(2020, 1, 1, tzinfo=timezone.utc)).total_seconds() // 60)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//alex-foster-personal//flightpath-af//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for block in plan.blocks:
        seed = f"{seg.carrier}{seg.number}-{seg.origin}-{seg.departs:%Y%m%d}-{block.key}"
        uid = hashlib.sha256(seed.encode()).hexdigest()[:32]
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@io.github.alex-foster-personal.flightpath-af",
            f"DTSTAMP:{_utc(now)}",
            f"DTSTART:{_utc(block.start)}",
            f"DTEND:{_utc(block.end)}",
            f"SUMMARY:{_escape(block.title)}",
            f"SEQUENCE:{sequence}",
        ]
        if block.alarm_minutes is not None:
            lines += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_escape(block.title)}",
                f"TRIGGER:-PT{block.alarm_minutes}M",
                "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)
