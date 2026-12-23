# flightpath-af

A command line tool that turns a small itinerary file into a flight day brief, a gate lookup and a calendar timeline. It is for travellers who are comfortable in a terminal and want to see what they should be doing before a flight, and by when.

Started Mon 10 Aug 2026 as a private tool. This public copy was cleaned up and published, with a fresh history, on Wed 23 Dec 2026.

![A flight day plan that says you are 20 minutes behind, then on time again, then saves the whole plan as a calendar file.](docs/demo.svg)

## Requirements

- Python 3.11 or newer. No third-party packages are needed to run it.
- For live gate information only: a [RapidAPI](https://rapidapi.com/aedbx-aedbx/api/aerodatabox) key subscribed to AeroDataBox, and a network connection. Planning with `--offline` needs neither.

## Install

From a clone of this repository:

```sh
python3 -m venv .venv
.venv/bin/pip install .
. .venv/bin/activate
```

Installing downloads the `setuptools` build tool. You can also skip installing and run `python3 -m flightpath_af` from the repository folder.

## Use

Write your flights in a JSON file. [examples/trip.json](examples/trip.json) holds two made-up flights:

```json
{
  "flights": [
    {
      "flight": "ZZ 123",
      "from": "AAA",
      "to": "BBB",
      "departs": "2027-03-15T14:30+01:00",
      "arrives": "2027-03-15T15:45+00:00",
      "from_terminal": "1"
    }
  ]
}
```

`flight`, `from`, `to`, `departs` and `arrives` are required. Times are local, with their UTC offset. Optional: `from_terminal`, `to_terminal`, `gate`, and `gate_closes_minutes` (minutes before departure that the gate closes, default 30). Check your airline's own rule and set it.

Brief, without a lookup:

```console
$ flightpath-af brief examples/trip.json --offline --now 2027-03-15T12:10+01:00
ZZ 123  AAA -> BBB  departs Mon 15 Mar 2027 14:30

   11:35-11:50  Get ready to leave for ZZ 123
>> 11:50-12:50  Travel to AAA, terminal 1
   12:50-13:30  Bag drop and security at AAA
   13:30-13:45  Walk to gate TBC
   13:45-14:00  Be at gate TBC for ZZ 123
   14:00-14:30  GATE CLOSES 14:00 for ZZ 123, gate TBC
   14:30-15:45  Flight ZZ 123 AAA -> BBB

GATE CLOSES 14:00, in 110 min | 20 MIN BEHIND PLAN | next: travel
```

`--now` is there to try things out; leave it off on the day. `>>` marks the current block. Tell it what you have finished with `--done travel`, `--done security` or `--done walk`.

Calendar file:

```sh
flightpath-af timeline examples/trip.json --offline -o trip.ics
```

Import `trip.ics` into your calendar app.

With a key, look up the gate, or drop `--offline` to include it in `brief` and `timeline`. The made-up flights will not be found, so use your own file:

```sh
export AERODATABOX_KEY=your-key
flightpath-af gate trip.json
flightpath-af brief trip.json --preset relaxed --travel 75
```

Other options: `--leg N` picks a flight (default: the next one to depart), `-` reads the itinerary from stdin.

## How it works

The plan is built backwards from departure. Minutes per preset:

| Preset | Spare time | Travel | Bag drop and security | Walk | At gate before departure |
|---|---|---|---|---|---|
| `tight` | 5 | 45 | 25 | 10 | 35 |
| `normal` | 15 | 60 | 40 | 15 | 45 |
| `relaxed` | 30 | 90 | 60 | 20 | 60 |

The gate target is always at least 5 minutes before the gate closes. These numbers are starting points, not advice about any airport. `--travel`, `--security` and `--walk` override them.

The lookup makes one request to AeroDataBox's [flight status endpoint](https://doc.aerodatabox.com/) with the flight number and date, and reads the gate, terminal, status and revised departure time. Nothing is cached. A revised departure moves the plan if it is earlier than booked, or at least 20 minutes later. If the lookup fails, `brief` and `timeline` print a warning and use your times; if the key is missing they stop and say so.

Your API key, flight number and travel date are sent to RapidAPI and AeroDataBox. Their terms apply to the data returned, including when you must credit AeroDataBox; see [their terms](https://aerodatabox.com/terms). The tool prints a credit line with every live result.

## Test

```sh
python3 -m unittest discover -s tests -t .
```

The tests use no network and no key.

## Uninstall

Delete the `.venv` folder, the `build` and `*.egg-info` folders that installing may create, any `__pycache__` folders Python made, and any `.ics` files you made. The tool writes no other files.

## Known gaps

- The lookup has only been tested against made-up responses shaped like the published API specification, not against the live service.
- Gate and revised time are often missing: coverage varies by airport and date.
- It does not read booking emails; you type the flights in.
- It only runs when you run it. There are no notifications or background updates.
- Whether re-importing an `.ics` file updates events or adds copies depends on the calendar app. No specific app has been tested.
- It does not know bag drop or check-in deadlines. Check them with your airline.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
