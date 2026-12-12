# M2 — eight-sector mode wheel
Run `python -m prototypes.milestone_02.game_demo` from the repository root.
Truth sectors range from 0 to 8; default 4. Each sector is equally likely.
The wheel updates immediately when the slider changes. Controls lock during spins.
The existing locally corrected question_display.py is intentionally not included in this patch.
The randomizer and coordinator now accept truth_sectors (integer), not truth_probability.
Run `python -m pytest -v` after extracting.
