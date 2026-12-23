import contextlib
import http.client
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from flightpath_af import cli, gate, itinerary, timeline

EXAMPLE = Path(__file__).parent.parent / "examples" / "trip.json"
NORMAL = timeline.PRESETS["normal"]


def flight(**changes):
    item = {
        "flight": "ZZ 123", "from": "AAA", "to": "BBB",
        "departs": "2027-03-15T14:30+01:00", "arrives": "2027-03-15T15:45+00:00",
    }
    item.update(changes)
    return itinerary.parse(json.dumps({"flights": [item]}))[0]


def at(clock):
    return datetime.fromisoformat(f"2027-03-15T{clock}+01:00")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def response(**departure):
    block = {
        "airport": {"iata": "AAA"},
        "scheduledTime": {"utc": "2027-03-15 13:30Z"},
    }
    block.update(departure)
    return [{"status": "Expected", "departure": block}]


class ItineraryTests(unittest.TestCase):
    def test_bad_values_are_rejected(self):
        for changes in (
            {"departs": "2027-03-15T14:30"},
            {"arrives": "2027-03-15T10:00+00:00"},
            {"from": "Somewhere"},
            {"flight": "hello"},
            {"gate_closes_minutes": "30"},
            {"gate_close": 30},
        ):
            with self.subTest(changes), self.assertRaises(itinerary.ItineraryError):
                flight(**changes)

    def test_optional_text_is_cleaned(self):
        segment = flight(gate=None, from_terminal="1\x1b\n", to_terminal=2)
        self.assertEqual(
            (segment.gate, segment.origin_terminal, segment.destination_terminal), ("", "1", "2")
        )


class TimelineTests(unittest.TestCase):
    def test_arrival_terminal_is_shown(self):
        plan = timeline.build(flight(to_terminal="2"), NORMAL)
        self.assertIn("arrive terminal 2", plan.block("flight").title)

    def test_blocks_are_contiguous_and_end_at_the_right_times(self):
        plan = timeline.build(flight(), NORMAL)
        for first, second in zip(plan.blocks, plan.blocks[1:]):
            self.assertEqual(first.end, second.start)
        self.assertEqual(plan.block("travel").start, at("11:50"))
        self.assertEqual(plan.block("be_at_gate").start, at("13:45"))
        self.assertEqual(plan.block("gate_closed").start, at("14:00"))

    def test_only_a_large_delay_or_an_early_departure_moves_the_plan(self):
        for minutes, moved in ((19, False), (20, True), (-5, True)):
            revised = at("14:30") + timedelta(minutes=minutes)
            self.assertEqual(timeline.build(flight(), NORMAL, revised).moved, moved)

    def test_late_gate_closure_still_leaves_time_at_the_gate(self):
        plan = timeline.build(flight(gate_closes_minutes=60), NORMAL)
        self.assertLess(plan.block("be_at_gate").start, plan.block("gate_closed").start)

    def test_status_line(self):
        plan = timeline.build(flight(), NORMAL)
        self.assertIn("spare", plan.status_line(at("11:00")))
        self.assertIn("20 MIN BEHIND", plan.status_line(at("12:10")))
        self.assertIn("next: walk", plan.status_line(at("13:00"), "security"))
        self.assertIn("GATE CLOSED", plan.status_line(at("14:05")))
        self.assertIn("at the gate", plan.status_line(at("14:05"), "walk"))
        self.assertIn("in 3 day(s)", plan.status_line(at("14:00") - timedelta(days=3)))
        self.assertIn("has passed", plan.status_line(at("15:00")))

    def test_ics_has_stable_ids_and_short_lines(self):
        segment = flight()
        first = timeline.to_ics(timeline.build(segment, NORMAL), at("08:00"))
        second = timeline.to_ics(timeline.build(segment, NORMAL, gate="B" * 90), at("09:00"))
        uids = lambda text: [l for l in text.split("\r\n") if l.startswith("UID:")]
        self.assertEqual(uids(first), uids(second))
        self.assertEqual(len(uids(first)), 7)
        self.assertTrue(all(len(l.encode()) <= 75 for l in second.split("\r\n")))


class GateTests(unittest.TestCase):
    def lookup(self, payload):
        with mock.patch.dict(os.environ, {gate.KEY_VARIABLE: "made-up"}):
            with mock.patch.object(gate, "_get", return_value=payload) as get:
                info = gate.lookup(flight())
        self.assertIn("/flights/number/ZZ123/2027-03-15?", get.call_args.args[0])
        return info

    def test_reads_documented_fields(self):
        info = self.lookup(response(gate="B7", terminal="1",
                                    revisedTime={"utc": "2027-03-15 14:15Z"}))
        self.assertEqual((info.gate, info.terminal, info.status), ("B7", "1", "Expected"))
        self.assertEqual(info.revised, at("15:15"))

    def test_other_airport_or_day_is_not_a_match(self):
        for payload in ([], response(airport={"iata": "CCC"}),
                        response(scheduledTime={"utc": "2027-03-17 13:30Z"})):
            with self.assertRaises(gate.LookupFailed):
                self.lookup(payload)

    def test_unexpected_answer_is_a_failed_lookup(self):
        for payload in (["text"], [{"departure": "text"}],
                        response(scheduledTime={"utc": 5})):
            with self.subTest(payload=payload), self.assertRaises(gate.LookupFailed):
                self.lookup(payload)

    def test_malformed_key_is_rejected_without_repeating_it(self):
        for key in ("made\nup", "made-up\u00e9"):
            with mock.patch.dict(os.environ, {gate.KEY_VARIABLE: key}):
                with self.assertRaises(gate.MissingKey) as caught:
                    gate.api_key()
            self.assertNotIn("made", str(caught.exception))

    def test_key_is_not_forwarded_on_redirect(self):
        with mock.patch.object(gate.urllib.request, "urlopen",
                               side_effect=http.client.IncompleteRead(b"")) as urlopen:
            with self.assertRaises(gate.LookupFailed):
                gate._get("https://example.invalid/", "made-up")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.unredirected_hdrs, {"X-rapidapi-key": "made-up"})
        self.assertNotIn("X-rapidapi-key", request.headers)


class CliTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop(gate.KEY_VARIABLE, None)

    def test_offline_brief_picks_the_next_flight(self):
        code, out, _ = run("brief", str(EXAMPLE), "--offline",
                           "--now", "2027-03-16T08:00+00:00")
        self.assertEqual(code, 0)
        self.assertIn("ZZ 124", out)

    def test_missing_key_is_a_clear_error(self):
        with self.assertRaises(SystemExit) as caught:
            run("brief", str(EXAMPLE))
        self.assertIn("AERODATABOX_KEY", str(caught.exception))
        code, _, err = run("gate", str(EXAMPLE))
        self.assertEqual(code, 1)
        self.assertIn("AERODATABOX_KEY", err)

    def test_failed_lookup_warns_and_still_plans(self):
        with mock.patch.object(gate, "lookup", side_effect=gate.LookupFailed("HTTP 500")):
            code, out, err = run("brief", str(EXAMPLE), "--leg", "1")
        self.assertEqual(code, 0)
        self.assertIn("WARNING", err)
        self.assertIn("GATE CLOSES", out)

    def test_timeline_writes_a_calendar(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "trip.ics"
            run("timeline", str(EXAMPLE), "--offline", "--leg", "1", "-o", str(target))
            self.assertTrue(target.read_bytes().startswith(b"BEGIN:VCALENDAR\r\n"))


if __name__ == "__main__":
    unittest.main()
