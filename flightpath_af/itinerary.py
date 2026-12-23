"""Load and validate the itinerary file.

Every time carries its own UTC offset, so no airport or timezone table is needed and
each time is shown as local time at its airport.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

DEFAULT_GATE_CLOSES_MINUTES = 30

_FLIGHT = re.compile(r"^([A-Z0-9]{2}|[A-Z]{3})\s?(\d{1,4}[A-Z]?)$", re.ASCII)
_AIRPORT = re.compile(r"^[A-Z]{3}$")
_REQUIRED = ("flight", "from", "to", "departs", "arrives")
_OPTIONAL = ("from_terminal", "to_terminal", "gate", "gate_closes_minutes")


class ItineraryError(ValueError):
    """The itinerary file is missing something or holds a bad value."""


@dataclass(frozen=True)
class Segment:
    """One flight: a single takeoff and a single landing."""

    carrier: str
    number: str
    origin: str
    destination: str
    departs: datetime
    arrives: datetime
    origin_terminal: str = ""
    destination_terminal: str = ""
    gate: str = ""
    gate_closes_minutes: int = DEFAULT_GATE_CLOSES_MINUTES

    @property
    def flight_no(self) -> str:
        return f"{self.carrier} {self.number}"


def clean(value) -> str:
    """Text safe to print: None is empty, and control characters are dropped."""
    return "" if value is None else "".join(c for c in str(value) if c.isprintable())


def _time(value, where: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        raise ItineraryError(f"{where}: {value!r} is not an ISO 8601 time") from None
    if parsed.tzinfo is None:
        raise ItineraryError(f"{where}: {value!r} needs a UTC offset, such as +01:00")
    return parsed


def _segment(item, index: int) -> Segment:
    where = f"flight {index}"
    if not isinstance(item, dict):
        raise ItineraryError(f"{where}: expected an object")
    missing = [key for key in _REQUIRED if key not in item]
    if missing:
        raise ItineraryError(f"{where}: missing {', '.join(missing)}")
    unknown = sorted(set(item) - set(_REQUIRED) - set(_OPTIONAL))
    if unknown:
        raise ItineraryError(f"{where}: unknown field {clean(', '.join(unknown))}")

    match = _FLIGHT.match(str(item["flight"]).strip().upper())
    if not match:
        raise ItineraryError(f"{where}: {item['flight']!r} is not a flight number")
    codes = {}
    for key in ("from", "to"):
        codes[key] = str(item[key]).strip().upper()
        if not _AIRPORT.match(codes[key]):
            raise ItineraryError(f"{where}: {key} must be a three letter airport code")

    departs = _time(item["departs"], f"{where} departs")
    arrives = _time(item["arrives"], f"{where} arrives")
    if arrives <= departs:
        raise ItineraryError(f"{where}: arrives must be after departs")

    closes = item.get("gate_closes_minutes", DEFAULT_GATE_CLOSES_MINUTES)
    if type(closes) is not int or not 0 < closes <= 180:
        raise ItineraryError(f"{where}: gate_closes_minutes must be a whole number from 1 to 180")

    return Segment(
        carrier=match.group(1),
        number=match.group(2),
        origin=codes["from"],
        destination=codes["to"],
        departs=departs,
        arrives=arrives,
        origin_terminal=clean(item.get("from_terminal")),
        destination_terminal=clean(item.get("to_terminal")),
        gate=clean(item.get("gate")),
        gate_closes_minutes=closes,
    )


def parse(raw: str) -> list[Segment]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ItineraryError(f"not valid JSON ({exc})") from None
    flights = data.get("flights") if isinstance(data, dict) else None
    if not isinstance(flights, list) or not flights:
        raise ItineraryError('expected {"flights": [...]} with at least one flight')
    return [_segment(item, index) for index, item in enumerate(flights, 1)]
