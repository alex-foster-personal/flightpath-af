# Notes for coding agents

- Python 3.11+, standard library only.
- Test: `python3 -m unittest discover -s tests -t .` (no network or key needed).
- `flightpath_af/itinerary.py` validates input, `gate.py` calls AeroDataBox,
  `timeline.py` plans and writes .ics, `cli.py` wires the three commands.
- Times are timezone-aware everywhere. Reject naive times.
- A failed lookup must be visible to the user, never silently replaced.
- Do not cache or store API responses.
- Use made-up data only in tests and examples.
