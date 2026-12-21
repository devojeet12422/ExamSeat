# ExamSeat — Exam Seating Plan Generator & Finder

**▶ Live demo:** [https://devojeet12422.github.io/examseat.html](https://devojeet12422.github.io/examseat.html) — try it in your browser, no sign-in. The demo re-implements the core logic in JavaScript for instant access; this repo holds the full Python version.

ExamSeat assigns students to exam-room seats so that students from the same
branch are **not seated next to each other** wherever that is avoidable, lets
anyone **find a seat by roll number** in one lookup, and exports a
**printable room chart** (text grid or CSV) for the notice board.

Built with **Python 3.12 standard library only** — no dependencies to install.
A single-file, offline browser demo (`../demos/examseat.html`) mirrors the
same algorithm in vanilla JavaScript.

## Problem

Before every exam, faculty manually interleave roll lists from different
branches across rooms. Doing it by hand is slow, error-prone (double-booked
seats, students left out, rooms over capacity), and students then crowd the
notice board scanning dense lists to find their seat. When one branch is much
larger than the others, perfect interleaving is impossible — a good tool
should get as close as possible instead of failing.

## Solution

- **Model**: `Student(roll, name, branch)`, `Room(name, rows, cols)` with
  `capacity = rows × cols`.
- **Validation first**: duplicate rolls, duplicate room names, non-positive
  room sizes, and total capacity smaller than the class size are rejected
  with clear errors (`InsufficientSeatsError` reports the exact shortage)
  *before* any seat is assigned.
- **Assignment**: a deterministic greedy algorithm (seeded, so the same input
  always produces the same plan) that interleaves branches, plus a bounded
  local-swap improvement pass.
- **Quality metric**: the number (and rate) of same-branch neighbour pairs
  (left/right/front/back), so "how good is this plan?" is a number, not a
  guess. On the built-in sample — 50 students, uneven branches
  (CSE 18, ECE 14, ME 10, CE 8) across rooms A (5×6) and B (4×5) — the plan
  achieves **0 same-branch neighbour pairs out of 80** adjacent pairs.
- **Finder**: `plan.lookup("CSE001")` (case-insensitive) returns room, row,
  column, and a seat label like `B-R2C1`.
- **Chart export**: text grid per room, or CSV
  (`room,row,column,seat,roll,name,branch`) for printing/spreadsheets.

## Algorithm

1. **Group & shuffle**: students are grouped by branch, sorted by roll, then
   shuffled within each branch using `random.Random(seed)`. Sorting first
   means the plan depends only on the data and seed, not input order.
2. **Greedy fill**: seats are filled room by room, row by row. For each seat,
   only the left and above neighbours are already placed, so those two
   branches are "forbidden" for this seat. Among the remaining branches we
   pick the one with the **most students still unplaced** that doesn't clash
   (ties broken by branch name for determinism). Preferring the largest
   remaining branch is the key trick: it spreads a dominant branch evenly
   instead of exhausting the small branches first and leaving a solid block
   of the big branch at the end — the same idea as scheduling with a
   max-heap / "reorganize string" problems.
3. **Graceful degradation**: if every remaining branch clashes (e.g. only one
   branch is left), that branch is placed anyway. Uneven sizes never crash
   the run; they just produce some unavoidable conflicts, which the metric
   reports honestly. Example: 9 CSE + 1 ECE in one row yields exactly 7
   conflicts, which is provably the minimum.
4. **Local-swap improvement** ("backtracking-lite"): repeatedly find a seat
   involved in a conflict and swap its student with another seat if that
   strictly reduces the total conflict count (evaluated locally from the
   four neighbours of each seat, so each check is O(1)). Deterministic scan
   order, capped passes, skipped for very large plans (>600 students) where
   greedy is already good and an O(n²) scan isn't worth it.

Complexity: greedy is O(seats × branches); the swap pass is bounded and each
candidate evaluation is O(1). Adjacency is 4-neighbour (not diagonals), which
is what makes a perfect two-branch checkerboard possible.

## Architecture

```
examseat/
├── examseat/
│   ├── __init__.py    # public API re-exports
│   ├── core.py        # models, errors, algorithm, metrics, CSV/text export,
│   │                  # parsers (rooms spec, students CSV), sample data
│   └── cli.py         # argparse CLI: sample/CSV input, lookup, CSV export
├── tests/
│   └── test_examseat.py   # 19 unittest cases (stdlib unittest)
├── run_demo.py        # thin entry point: python run_demo.py --lookup CSE001
├── requirements.txt   # intentionally empty: stdlib only
├── LICENSE            # MIT
└── README.md
../demos/examseat.html # single-file offline JS demo (same greedy algorithm)
```

Design choices worth noting: frozen dataclasses with normalisation in
`__post_init__` (rolls/branches upper-cased, blanks rejected); a small
exception hierarchy (`ExamSeatError` → `ValidationError`,
`DuplicateRollError`, `InsufficientSeatsError`, `StudentNotFoundError`) so
callers can catch precisely; `SeatingPlan` precomputes roll and grid indexes
so lookup is O(1).

## Run it

Requires Python 3.12+ (standard library only — nothing to `pip install`).

```bash
cd examseat

# Sample class (50 students, 2 rooms), full charts + a demo lookup
python -m examseat.cli
#   or: python run_demo.py

# Find one student's seat
python -m examseat.cli --lookup CSE001
#   Lookup CSE001: Aarav Sharma (CSE) -> Room B, row 2, column 1 [B-R2C1]

# Custom rooms / seed, export the printable chart as CSV
python -m examseat.cli --rooms "A:5x6,B:4x5" --seed 7 --export chart.csv

# Your own class list (CSV with roll,name,branch header)
python -m examseat.cli --students students.csv --rooms "Hall-1:10x8" --lookup 21CSE045

# Summary only, no charts
python -m examseat.cli --no-chart
```

Invalid input (too few seats, unknown roll, malformed room spec) prints a
clear `error: ...` message and exits with code 2.

**Browser demo**: open `../demos/examseat.html` in any browser (works
offline, no build step). Set branch counts and rooms — or paste a roll list
(`ROLL,Name,Branch` per line) — generate the colour-coded seating grid, then
search a roll number to highlight its seat. Includes validation messages,
conflict stats, CSV download, and print support.

**Tests**:

```bash
python -m unittest discover -s tests -v
# Ran 19 tests ... OK
```

## Interview talking points

- **Why greedy + largest-remaining?** This is a constraint-satisfaction /
  graph-colouring-flavoured problem (seats = grid graph, branches = colours,
  but colour counts are fixed and uneven). Exact optimisation is NP-hard in
  general, so a greedy heuristic with a good priority rule plus local search
  is the pragmatic engineering answer — and I can *measure* quality with the
  conflict metric instead of claiming it's optimal.
- **Determinism**: seeded shuffle + sorted tie-breaking ⇒ reproducible plans,
  which matters when a printed chart must match the system, and makes tests
  stable. Same seed + same data (any input order) ⇒ identical plan.
- **Uneven branches**: the algorithm degrades gracefully and I can reason
  about lower bounds (e.g. a branch larger than half the seats must have
  same-branch neighbours; 9+1 in a row ⇒ ≥7 conflicts, and we achieve 7).
- **Validation & errors**: fail fast before assigning anything; typed
  exceptions carrying structured data (`shortage`) instead of string parsing.
- **Complexity trade-offs**: O(1) local conflict evaluation for swaps, a pass
  cap, and skipping local search for large inputs — knowing when *not* to
  run an O(n²) pass.
- **Testing**: property-style checks (every student seated once, no seat
  reused, capacity respected), known-optimum cases (checkerboard = 0
  conflicts, single branch = all pairs conflict), CSV quoting, CLI exit codes.
- **Same algorithm, two runtimes**: the JS demo re-implements the greedy core
  with a seeded PRNG (mulberry32) so behaviour matches conceptually offline.

## Future work

- Diagonal-neighbour avoidance as an option, and per-room branch quotas.
- Constraints beyond branch: keep specific students apart/together,
  accessibility seats (front row), left-handed desks, invigilator zones.
- Multi-session planning (same rooms, different subjects/timings) with
  seat-rotation fairness across exams.
- Import from Excel/Google Sheets, export PDF charts with QR code per room
  linking to the roll-number finder.
- A small web service (FastAPI) + database so departments can publish plans
  and students can search from their phones.
- Simulated annealing / constraint programming (e.g. OR-Tools CP-SAT) as an
  optional exact-ish optimiser for hard, highly uneven cohorts.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Devojeet Dey.
