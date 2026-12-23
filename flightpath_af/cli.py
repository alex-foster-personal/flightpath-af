"""Command line: brief, gate and timeline."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from . import gate as gate_mod
from . import itinerary as itinerary_mod
from . import timeline as timeline_mod
from .itinerary import Segment


def _load(args) -> Segment:
    try:
        raw = sys.stdin.read() if args.itinerary == "-" else Path(args.itinerary).read_text("utf-8")
        flights = itinerary_mod.parse(raw)
    except (OSError, UnicodeError, itinerary_mod.ItineraryError) as exc:
        raise SystemExit(f"{args.itinerary}: {exc}")
    if args.leg is not None:
        if not 1 <= args.leg <= len(flights):
            raise SystemExit(f"--leg must be from 1 to {len(flights)}")
        return flights[args.leg - 1]
    upcoming = [s for s in flights if s.departs > args.now]
    if upcoming:
        return min(upcoming, key=lambda s: s.departs)
    print("note: every flight has departed, showing the latest one", file=sys.stderr)
    return max(flights, key=lambda s: s.departs)


def _live(segment: Segment, args) -> gate_mod.GateInfo | None:
    """Live information, or None when offline or the lookup fails (with a warning)."""
    if args.offline:
        return None
    try:
        return gate_mod.lookup(segment)
    except gate_mod.MissingKey as exc:
        raise SystemExit(f"{exc} Or pass --offline to plan from the itinerary alone.")
    except gate_mod.LookupFailed as exc:
        print(f"WARNING: no live data, using the itinerary times: {exc}", file=sys.stderr)
        return None


def _plan(segment: Segment, args, info) -> timeline_mod.Timeline:
    preset = timeline_mod.PRESETS[args.preset]
    overrides = {k: getattr(args, k) for k in ("travel", "security", "walk") if getattr(args, k)}
    return timeline_mod.build(
        segment,
        replace(preset, **overrides),
        revised=info.revised if info else None,
        gate=info.gate if info else "",
    )


def _header(segment: Segment) -> str:
    return (
        f"{segment.flight_no}  {segment.origin} -> {segment.destination}  "
        f"departs {segment.departs:%a %d %b %Y %H:%M}"
    )


def _print_live(info: gate_mod.GateInfo, segment: Segment) -> None:
    line = f"gate {info.gate or 'not yet published'}"
    if info.terminal:
        line += f", terminal {info.terminal}"
    if info.status:
        line += f", status {info.status}"
    print(line)
    if info.status.startswith("Canceled"):
        print("THIS FLIGHT MAY BE CANCELLED. Check with the airline.")
    if info.revised and info.revised != segment.departs:
        minutes = round((info.revised - segment.departs).total_seconds() / 60)
        print(f"revised departure {info.revised:%H:%M} ({minutes:+d} min)")
    print(gate_mod.ATTRIBUTION)


def _print_blocks(plan: timeline_mod.Timeline, now: datetime | None = None) -> None:
    if plan.moved:
        print(f"plan moved to the revised departure, {plan.departure:%H:%M}")
    for block in plan.blocks:
        marker = ">>" if now and block.contains(now) else "  "
        print(f"{marker} {block.start:%H:%M}-{block.end:%H:%M}  {block.title}")


def cmd_gate(args) -> int:
    segment = _load(args)
    try:
        info = gate_mod.lookup(segment)
    except gate_mod.LookupFailed as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(_header(segment))
    _print_live(info, segment)
    return 0


def cmd_brief(args) -> int:
    segment = _load(args)
    info = _live(segment, args)
    plan = _plan(segment, args, info)
    print(_header(segment))
    if info:
        _print_live(info, segment)
    print()
    _print_blocks(plan, args.now)
    print()
    print(plan.status_line(args.now, args.done))
    return 0


def cmd_timeline(args) -> int:
    segment = _load(args)
    info = _live(segment, args)
    plan = _plan(segment, args, info)
    print(_header(segment))
    if info:
        _print_live(info, segment)
    _print_blocks(plan)
    if args.out:
        try:
            Path(args.out).write_bytes(timeline_mod.to_ics(plan).encode("utf-8"))
        except OSError as exc:
            raise SystemExit(f"{args.out}: {exc}")
        print(f"wrote {args.out}")
    return 0


def _minutes(text: str) -> int:
    value = int(text)
    if not 1 <= value <= 1440:
        raise argparse.ArgumentTypeError("must be from 1 to 1440")
    return value


def _moment(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise argparse.ArgumentTypeError("needs a UTC offset, such as +01:00")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flightpath-af", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("itinerary", help="itinerary JSON file, or - for stdin")
    common.add_argument("--leg", type=int, help="flight to use, from 1 (default: the next one)")
    common.add_argument(
        "--now", type=_moment, default=None,
        help="pretend it is this time, ISO 8601 with offset",
    )

    planning = argparse.ArgumentParser(add_help=False)
    planning.add_argument(
        "--preset", choices=sorted(timeline_mod.PRESETS), default=timeline_mod.DEFAULT_PRESET
    )
    for stage in timeline_mod.STAGES:
        planning.add_argument(f"--{stage}", type=_minutes, help=f"minutes for {stage}")
    planning.add_argument("--offline", action="store_true", help="do not look up the gate")

    gate = sub.add_parser("gate", parents=[common], help="look up gate and revised time")
    gate.set_defaults(func=cmd_gate)
    brief = sub.add_parser("brief", parents=[common, planning], help="gate, plan and countdown")
    brief.add_argument("--done", choices=timeline_mod.STAGES, default="",
                       help="last stage you have finished")
    brief.set_defaults(func=cmd_brief)
    timeline = sub.add_parser("timeline", parents=[common, planning], help="calendar blocks")
    timeline.add_argument("-o", "--out", help="also write an .ics file")
    timeline.set_defaults(func=cmd_timeline)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.now = args.now or datetime.now().astimezone()
    return args.func(args)
