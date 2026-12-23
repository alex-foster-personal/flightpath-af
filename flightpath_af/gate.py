"""Gate, terminal and revised departure time from the AeroDataBox flight status API.

API specification: https://doc.aerodatabox.com/ (RapidAPI edition).
Nothing is cached or stored.
"""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta

from .itinerary import Segment, clean

KEY_VARIABLE = "AERODATABOX_KEY"
HOST = "aerodatabox.p.rapidapi.com"
ATTRIBUTION = "Flight data: AeroDataBox (https://aerodatabox.com)"
TIMEOUT_SECONDS = 15.0
# A result further than this from the booked time is a different day's flight.
MATCH_WINDOW = timedelta(hours=12)


class LookupFailed(RuntimeError):
    """The lookup could not give an answer."""


class MissingKey(LookupFailed):
    """No API key is configured."""


@dataclass(frozen=True)
class GateInfo:
    gate: str = ""
    terminal: str = ""
    status: str = ""
    revised: datetime | None = None


def api_key() -> str:
    key = os.environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise MissingKey(
            f"{KEY_VARIABLE} is not set. Gate lookup needs a RapidAPI key that is "
            f"subscribed to AeroDataBox."
        )
    # Checked here because urllib's own error for a bad header value repeats the key.
    if not (key.isascii() and key.isprintable()):
        raise MissingKey(f"{KEY_VARIABLE} holds characters that an API key cannot have.")
    return key


def _get(url: str, key: str):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "flightpath-af",
            "X-RapidAPI-Host": HOST,
        },
    )
    # Unredirected, so a redirect cannot carry the key to another address.
    request.add_unredirected_header("X-RapidAPI-Key", key)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status == 204:
                return []
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise LookupFailed(f"AeroDataBox answered HTTP {exc.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise LookupFailed(f"AeroDataBox could not be read ({exc})") from None


def _time(block, tz) -> datetime | None:
    raw = (block or {}).get("utc")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(tz)


def lookup(segment: Segment) -> GateInfo:
    key = api_key()
    flight = urllib.parse.quote(f"{segment.carrier}{segment.number}")
    url = (
        f"https://{HOST}/flights/number/{flight}/{segment.departs:%Y-%m-%d}"
        "?dateLocalRole=Departure"
    )
    payload = _get(url, key)
    tz = segment.departs.tzinfo

    try:
        return _match(payload, segment, tz)
    except (AttributeError, TypeError):
        raise LookupFailed("AeroDataBox sent an answer in an unexpected shape") from None


def _match(payload, segment: Segment, tz) -> GateInfo:
    matches = []
    for row in payload if isinstance(payload, list) else []:
        departure = row.get("departure") or {}
        if (departure.get("airport") or {}).get("iata") != segment.origin:
            continue
        scheduled = _time(departure.get("scheduledTime"), tz)
        if scheduled is None or abs(scheduled - segment.departs) > MATCH_WINDOW:
            continue
        matches.append((abs(scheduled - segment.departs), row, departure))

    if not matches:
        raise LookupFailed(
            f"AeroDataBox has no {segment.flight_no} from {segment.origin} near that time"
        )
    _, row, departure = min(matches, key=lambda m: m[0])
    return GateInfo(
        gate=clean(departure.get("gate")),
        terminal=clean(departure.get("terminal")),
        status=clean(row.get("status")),
        revised=_time(departure.get("revisedTime"), tz),
    )
