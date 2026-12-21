"""ExamSeat core logic.

Assigns students to exam-room seats while trying to avoid placing students
from the same branch next to each other (left/right/front/back neighbours).

Algorithm (deterministic, greedy + bounded local-swap improvement):
  1. Group students by branch; shuffle inside each branch with a seeded RNG
     so a given seed always reproduces the same plan.
  2. Fill seats room by room, row by row.  For each seat, look at the
     already-placed left and above neighbours and pick the branch with the
     most students still unplaced that does not clash with those neighbours.
     Preferring the largest remaining branch is what keeps a dominant branch
     spread out instead of bunching at the end.  If every remaining branch
     clashes (e.g. only one branch is left), place it anyway -- uneven
     branch sizes degrade gracefully instead of failing.
  3. Run a bounded local-search pass: while a swap of two students strictly
     reduces the total same-branch neighbour count, apply the first such
     swap found (deterministic order) and repeat, up to a pass cap.

Only the Python standard library is used.
"""

from __future__ import annotations

import csv
import io
import random
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------
class ExamSeatError(Exception):
    """Base class for all ExamSeat errors."""


class ValidationError(ExamSeatError, ValueError):
    """Input data is malformed (empty roll, duplicate room, bad size...)."""


class DuplicateRollError(ValidationError):
    """Two students share the same roll number."""


class InsufficientSeatsError(ExamSeatError):
    """Total room capacity is smaller than the number of students."""

    def __init__(self, students: int, capacity: int) -> None:
        self.students = students
        self.capacity = capacity
        self.shortage = students - capacity
        super().__init__(
            f"insufficient seats: {students} students but only "
            f"{capacity} seats available (short by {self.shortage})"
        )


class StudentNotFoundError(ExamSeatError, LookupError):
    """No seat assignment exists for the requested roll number."""


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
def _clean(value: object, field: str) -> str:
    text = str(value).strip()
    if not text:
        raise ValidationError(f"{field} must not be empty")
    return text


@dataclass(frozen=True)
class Student:
    roll: str
    name: str
    branch: str

    def __post_init__(self) -> None:
        # frozen dataclass: normalise via object.__setattr__
        object.__setattr__(self, "roll", _clean(self.roll, "roll").upper())
        object.__setattr__(self, "name", _clean(self.name, "name"))
        object.__setattr__(self, "branch", _clean(self.branch, "branch").upper())


@dataclass(frozen=True)
class Room:
    name: str
    rows: int
    cols: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _clean(self.name, "room name"))
        for field in ("rows", "cols"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValidationError(
                    f"room {self.name!r}: {field} must be a positive integer, "
                    f"got {value!r}"
                )

    @property
    def capacity(self) -> int:
        return self.rows * self.cols

    def seats(self) -> Iterable[tuple[int, int]]:
        """Yield (row, col) pairs, 1-based, in row-major order."""
        for row in range(1, self.rows + 1):
            for col in range(1, self.cols + 1):
                yield row, col


@dataclass(frozen=True)
class SeatAssignment:
    student: Student
    room_name: str
    row: int  # 1-based
    col: int  # 1-based

    @property
    def seat_label(self) -> str:
        return f"{self.room_name}-R{self.row}C{self.col}"


# --------------------------------------------------------------------------
# Seating plan
# --------------------------------------------------------------------------
class SeatingPlan:
    """Result of an assignment run: who sits where, plus quality metrics."""

    def __init__(
        self,
        rooms: Sequence[Room],
        assignments: Sequence[SeatAssignment],
    ) -> None:
        self.rooms: tuple[Room, ...] = tuple(rooms)
        self.assignments: tuple[SeatAssignment, ...] = tuple(assignments)
        self._by_roll = {a.student.roll: a for a in self.assignments}
        self._grid: dict[tuple[str, int, int], SeatAssignment] = {
            (a.room_name, a.row, a.col): a for a in self.assignments
        }

    def __len__(self) -> int:
        return len(self.assignments)

    @property
    def capacity(self) -> int:
        return sum(room.capacity for room in self.rooms)

    @property
    def empty_seats(self) -> int:
        return self.capacity - len(self.assignments)

    # -- lookup ------------------------------------------------------------
    def lookup(self, roll: str) -> SeatAssignment:
        """Find a student's seat by roll number (case-insensitive)."""
        key = str(roll).strip().upper()
        if not key:
            raise ValidationError("roll must not be empty")
        try:
            return self._by_roll[key]
        except KeyError:
            raise StudentNotFoundError(
                f"no seat found for roll {key!r}"
            ) from None

    def find(self, roll: str) -> SeatAssignment | None:
        """Like :meth:`lookup` but returns ``None`` instead of raising."""
        return self._by_roll.get(str(roll).strip().upper())

    # -- per-room views ------------------------------------------------------
    def room_grid(self, room_name: str) -> list[list[SeatAssignment | None]]:
        """Rows x cols grid for one room; ``None`` marks an empty seat."""
        room = self._room(room_name)
        return [
            [self._grid.get((room.name, row, col)) for col in range(1, room.cols + 1)]
            for row in range(1, room.rows + 1)
        ]

    def _room(self, room_name: str) -> Room:
        for room in self.rooms:
            if room.name == room_name:
                return room
        raise ValidationError(f"unknown room {room_name!r}")

    # -- conflict metric -----------------------------------------------------
    def adjacent_pairs(self) -> list[tuple[SeatAssignment, SeatAssignment]]:
        """Every occupied left/right and front/back neighbour pair, once."""
        pairs: list[tuple[SeatAssignment, SeatAssignment]] = []
        for a in self.assignments:
            for dr, dc in ((0, 1), (1, 0)):  # right and below: each pair once
                neighbour = self._grid.get((a.room_name, a.row + dr, a.col + dc))
                if neighbour is not None:
                    pairs.append((a, neighbour))
        return pairs

    def conflict_count(self) -> int:
        """Number of adjacent pairs where both students share a branch."""
        return sum(
            1
            for a, b in self.adjacent_pairs()
            if a.student.branch == b.student.branch
        )

    def conflict_rate(self) -> float:
        """Conflicts as a fraction of all adjacent pairs (0.0 if none)."""
        pairs = self.adjacent_pairs()
        if not pairs:
            return 0.0
        return self.conflict_count() / len(pairs)

    def branch_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(a.student.branch for a in self.assignments).items()))

    def summary(self) -> dict[str, object]:
        return {
            "students": len(self.assignments),
            "rooms": len(self.rooms),
            "capacity": self.capacity,
            "empty_seats": self.empty_seats,
            "adjacent_pairs": len(self.adjacent_pairs()),
            "conflicts": self.conflict_count(),
            "conflict_rate": round(self.conflict_rate(), 4),
            "branches": self.branch_counts(),
        }

    # -- export --------------------------------------------------------------
    def chart_rows(self) -> list[dict[str, object]]:
        """Flat rows for the printable room chart, in room/seat order."""
        room_order = {room.name: i for i, room in enumerate(self.rooms)}
        ordered = sorted(
            self.assignments,
            key=lambda a: (room_order[a.room_name], a.row, a.col),
        )
        return [
            {
                "room": a.room_name,
                "row": a.row,
                "column": a.col,
                "seat": a.seat_label,
                "roll": a.student.roll,
                "name": a.student.name,
                "branch": a.student.branch,
            }
            for a in ordered
        ]

    def to_csv(self) -> str:
        """Room chart as CSV text (header + one row per occupied seat)."""
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer,
            fieldnames=["room", "row", "column", "seat", "roll", "name", "branch"],
        )
        writer.writeheader()
        writer.writerows(self.chart_rows())
        return buffer.getvalue()

    def write_csv(self, path: str | Path) -> Path:
        target = Path(path)
        target.write_text(self.to_csv(), encoding="utf-8", newline="")
        return target

    def render_room_chart(self, room_name: str) -> str:
        """Plain-text grid for one room, e.g. for printing / notice boards."""
        room = self._room(room_name)
        grid = self.room_grid(room_name)
        cells = [
            [
                f"{a.student.roll} ({a.student.branch})" if a else "EMPTY"
                for a in row
            ]
            for row in grid
        ]
        width = max((len(c) for row in cells for c in row), default=5)
        lines = [f"Room {room.name}  ({room.rows} rows x {room.cols} cols)"]
        for i, row in enumerate(cells, start=1):
            lines.append(
                f"  R{i}: " + " | ".join(c.ljust(width) for c in row)
            )
        return "\n".join(lines)

    def render_all_charts(self) -> str:
        return "\n\n".join(self.render_room_chart(room.name) for room in self.rooms)


# --------------------------------------------------------------------------
# Assignment algorithm
# --------------------------------------------------------------------------
def _validate_inputs(students: Sequence[Student], rooms: Sequence[Room]) -> None:
    seen_rolls: set[str] = set()
    for student in students:
        if student.roll in seen_rolls:
            raise DuplicateRollError(f"duplicate roll number: {student.roll}")
        seen_rolls.add(student.roll)

    seen_rooms: set[str] = set()
    for room in rooms:
        if room.name in seen_rooms:
            raise ValidationError(f"duplicate room name: {room.name!r}")
        seen_rooms.add(room.name)

    capacity = sum(room.capacity for room in rooms)
    if len(students) > capacity:
        raise InsufficientSeatsError(len(students), capacity)


def _greedy_fill(
    students: Sequence[Student], rooms: Sequence[Room], seed: int
) -> list[SeatAssignment]:
    """Seat-by-seat greedy placement (see module docstring)."""
    rng = random.Random(seed)
    queues: dict[str, deque[Student]] = {}
    grouped: dict[str, list[Student]] = defaultdict(list)
    for student in students:
        grouped[student.branch].append(student)
    # Sort first so the result depends only on the seed, not input order.
    for branch in sorted(grouped):
        members = sorted(grouped[branch], key=lambda s: s.roll)
        rng.shuffle(members)
        queues[branch] = deque(members)

    placed: dict[tuple[str, int, int], Student] = {}
    assignments: list[SeatAssignment] = []
    remaining = len(students)

    for room in rooms:
        for row, col in room.seats():
            if remaining == 0:
                return assignments
            neighbour_branches = {
                placed[key].branch
                for key in ((room.name, row, col - 1), (room.name, row - 1, col))
                if key in placed
            }
            # Prefer a non-clashing branch with the most students left;
            # branch name breaks ties so the choice is deterministic.
            branch = min(
                (b for b, q in queues.items() if q),
                key=lambda b: (b in neighbour_branches, -len(queues[b]), b),
            )
            student = queues[branch].popleft()
            placed[(room.name, row, col)] = student
            assignments.append(SeatAssignment(student, room.name, row, col))
            remaining -= 1
    return assignments


def _local_conflicts(
    grid: Mapping[tuple[str, int, int], Student],
    key: tuple[str, int, int],
) -> int:
    room_name, row, col = key
    branch = grid[key].branch
    return sum(
        1
        for neighbour_key in (
            (room_name, row, col - 1),
            (room_name, row, col + 1),
            (room_name, row - 1, col),
            (room_name, row + 1, col),
        )
        if neighbour_key in grid and grid[neighbour_key].branch == branch
    )


def _improve_with_swaps(
    assignments: list[SeatAssignment], max_passes: int = 60
) -> list[SeatAssignment]:
    """Bounded local search: apply strictly-improving swaps until none help.

    Only seats currently in a conflict are considered as swap sources, and
    the scan order is fixed, so the result stays deterministic.  Skipped for
    very large plans where the greedy result is already good and an O(n^2)
    scan would be wasteful.
    """
    if len(assignments) > 600:
        return assignments

    seats = [(a.room_name, a.row, a.col) for a in assignments]
    grid: dict[tuple[str, int, int], Student] = {
        seat: a.student for seat, a in zip(seats, assignments)
    }

    for _ in range(max_passes):
        improved = False
        conflicted = [s for s in seats if _local_conflicts(grid, s) > 0]
        if not conflicted:
            break
        for source in conflicted:
            before_source = _local_conflicts(grid, source)
            for target in seats:
                if target == source or grid[target].branch == grid[source].branch:
                    continue
                # If the seats are adjacent, their shared edge is counted in
                # both local scores; comparing before/after sums still works
                # because the same double-count applies on both sides.
                before = before_source + _local_conflicts(grid, target)
                grid[source], grid[target] = grid[target], grid[source]
                after = _local_conflicts(grid, source) + _local_conflicts(grid, target)
                if after < before:
                    improved = True
                    break  # keep the swap, rescan from the top
                grid[source], grid[target] = grid[target], grid[source]  # undo
            if improved:
                break
        if not improved:
            break

    return [
        SeatAssignment(grid[seat], seat[0], seat[1], seat[2]) for seat in seats
    ]


def assign_seats(
    students: Sequence[Student],
    rooms: Sequence[Room],
    seed: int = 42,
    improve: bool = True,
) -> SeatingPlan:
    """Assign every student to a seat, minimising same-branch neighbours.

    Raises InsufficientSeatsError if capacity is too small,
    DuplicateRollError for repeated rolls, ValidationError for bad rooms.
    The same inputs + seed always produce the same plan.
    """
    students = list(students)
    rooms = list(rooms)
    _validate_inputs(students, rooms)
    assignments = _greedy_fill(students, rooms, seed)
    if improve:
        assignments = _improve_with_swaps(assignments)
    return SeatingPlan(rooms, assignments)


# --------------------------------------------------------------------------
# Parsing helpers + sample data
# --------------------------------------------------------------------------
def parse_rooms(spec: str) -> list[Room]:
    """Parse ``"A:5x6, B:4x5"`` into rooms (name:rows x cols)."""
    rooms: list[Room] = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, size = part.partition(":")
        rows_text, x, cols_text = size.strip().lower().partition("x")
        if not sep or not x:
            raise ValidationError(
                f"invalid room spec {part!r}; expected 'Name:ROWSxCOLS', "
                "e.g. 'A:5x6'"
            )
        try:
            rooms.append(Room(name.strip(), int(rows_text), int(cols_text)))
        except ValueError as exc:
            raise ValidationError(f"invalid room spec {part!r}: {exc}") from exc
    if not rooms:
        raise ValidationError("at least one room is required, e.g. 'A:5x6'")
    return rooms


def parse_students_csv(text: str) -> list[Student]:
    """Parse CSV text with a ``roll,name,branch`` header (any column order)."""
    reader = csv.DictReader(io.StringIO(text.strip()))
    if reader.fieldnames is None:
        raise ValidationError("student CSV is empty")
    fields = {name.strip().lower(): name for name in reader.fieldnames if name}
    missing = {"roll", "name", "branch"} - set(fields)
    if missing:
        raise ValidationError(
            "student CSV must have roll,name,branch columns; "
            f"missing: {', '.join(sorted(missing))}"
        )
    students: list[Student] = []
    for line_no, row in enumerate(reader, start=2):
        if not any((value or "").strip() for value in row.values()):
            continue  # skip blank lines
        try:
            students.append(
                Student(
                    roll=row[fields["roll"]] or "",
                    name=row[fields["name"]] or "",
                    branch=row[fields["branch"]] or "",
                )
            )
        except ValidationError as exc:
            raise ValidationError(f"student CSV line {line_no}: {exc}") from exc
    if not students:
        raise ValidationError("student CSV contains no students")
    return students


_FIRST_NAMES = [
    "Aarav", "Ananya", "Arjun", "Diya", "Kabir", "Meera", "Rohan", "Sanya",
    "Vikram", "Priya", "Aditya", "Ishita", "Karan", "Neha", "Rahul", "Tara",
    "Varun", "Kavya", "Nikhil", "Pooja",
]
_LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Singh", "Kumar", "Gupta", "Mehta", "Rao",
    "Iyer", "Das", "Nair", "Joshi", "Khan", "Bose", "Chopra", "Reddy",
]


def generate_sample_students(
    branch_counts: Mapping[str, int] | None = None,
) -> list[Student]:
    """Deterministic sample class, uneven by default (like a real cohort)."""
    counts = dict(branch_counts or {"CSE": 18, "ECE": 14, "ME": 10, "CE": 8})
    students: list[Student] = []
    counter = 0
    for branch, count in counts.items():
        branch = _clean(branch, "branch").upper()
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValidationError(
                f"count for branch {branch} must be a non-negative integer"
            )
        for i in range(1, count + 1):
            first = _FIRST_NAMES[counter % len(_FIRST_NAMES)]
            last = _LAST_NAMES[(counter // len(_FIRST_NAMES)) % len(_LAST_NAMES)]
            students.append(
                Student(
                    roll=f"{branch}{i:03d}",
                    name=f"{first} {last}",
                    branch=branch,
                )
            )
            counter += 1
    return students


def sample_rooms() -> list[Room]:
    """Two rooms holding exactly the default 50 sample students."""
    return [Room("A", 5, 6), Room("B", 4, 5)]
