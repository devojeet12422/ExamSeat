"""Tests for ExamSeat core logic and CLI. Run: python -m unittest discover -s tests -v"""

import csv
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examseat import (  # noqa: E402
    DuplicateRollError,
    InsufficientSeatsError,
    Room,
    Student,
    StudentNotFoundError,
    ValidationError,
    assign_seats,
    generate_sample_students,
    parse_rooms,
    parse_students_csv,
    sample_rooms,
)
from examseat.cli import main as cli_main  # noqa: E402


def make_students(branch_counts):
    students = []
    for branch, count in branch_counts.items():
        for i in range(1, count + 1):
            students.append(Student(f"{branch}{i:03d}", f"Student {branch} {i}", branch))
    return students


class AssignmentTests(unittest.TestCase):
    def test_every_student_seated_exactly_once_in_unique_seats(self):
        students = generate_sample_students()
        plan = assign_seats(students, sample_rooms(), seed=42)
        self.assertEqual(len(plan), 50)
        self.assertEqual(
            {a.student.roll for a in plan.assignments},
            {s.roll for s in students},
        )
        seats = {(a.room_name, a.row, a.col) for a in plan.assignments}
        self.assertEqual(len(seats), 50)  # no seat double-booked
        for room in plan.rooms:
            in_room = [a for a in plan.assignments if a.room_name == room.name]
            self.assertLessEqual(len(in_room), room.capacity)

    def test_balanced_two_branches_have_zero_conflicts(self):
        # 8 + 8 in a 4x4 room admits a perfect checkerboard.
        plan = assign_seats(make_students({"CSE": 8, "ECE": 8}), [Room("A", 4, 4)])
        self.assertEqual(plan.conflict_count(), 0)
        self.assertEqual(plan.conflict_rate(), 0.0)

    def test_single_branch_conflict_metric_counts_all_adjacent_pairs(self):
        plan = assign_seats(make_students({"CSE": 4}), [Room("A", 2, 2)])
        # 2 horizontal + 2 vertical pairs, all same-branch.
        self.assertEqual(len(plan.adjacent_pairs()), 4)
        self.assertEqual(plan.conflict_count(), 4)

    def test_dominant_branch_degrades_gracefully_and_optimally(self):
        # 9 CSE + 1 ECE in a single row: the lone ECE can break at most two
        # adjacencies, so 7 conflicts is the floor -- and we must reach it
        # without dropping anyone.
        plan = assign_seats(make_students({"CSE": 9, "ECE": 1}), [Room("A", 1, 10)])
        self.assertEqual(len(plan), 10)
        self.assertEqual(plan.conflict_count(), 7)

    def test_uneven_branches_sample_plan_has_few_conflicts(self):
        plan = assign_seats(generate_sample_students(), sample_rooms(), seed=42)
        self.assertEqual(plan.branch_counts(), {"CE": 8, "CSE": 18, "ECE": 14, "ME": 10})
        # Far better than random seating (~30% same-branch pairs expected).
        self.assertLess(plan.conflict_rate(), 0.10)

    def test_deterministic_for_same_seed_regardless_of_input_order(self):
        students = generate_sample_students()
        rooms = sample_rooms()
        first = assign_seats(students, rooms, seed=7)
        second = assign_seats(list(reversed(students)), rooms, seed=7)
        self.assertEqual(
            [(a.student.roll, a.seat_label) for a in first.assignments],
            [(a.student.roll, a.seat_label) for a in second.assignments],
        )

    def test_insufficient_seats_raises_with_shortage(self):
        students = make_students({"CSE": 11})
        with self.assertRaises(InsufficientSeatsError) as ctx:
            assign_seats(students, [Room("A", 2, 5)])
        self.assertEqual(ctx.exception.students, 11)
        self.assertEqual(ctx.exception.capacity, 10)
        self.assertEqual(ctx.exception.shortage, 1)

    def test_duplicate_roll_and_duplicate_room_rejected(self):
        dup = [Student("CSE001", "A", "CSE"), Student("cse001", "B", "ECE")]
        with self.assertRaises(DuplicateRollError):
            assign_seats(dup, [Room("A", 2, 2)])
        with self.assertRaises(ValidationError):
            assign_seats(make_students({"CSE": 2}), [Room("A", 2, 2), Room("A", 2, 2)])

    def test_invalid_student_and_room_values_rejected(self):
        with self.assertRaises(ValidationError):
            Student("  ", "Name", "CSE")
        with self.assertRaises(ValidationError):
            Student("CSE001", "Name", "")
        with self.assertRaises(ValidationError):
            Room("A", 0, 5)
        with self.assertRaises(ValidationError):
            Room("A", 5, -1)

    def test_empty_class_and_spare_capacity_leave_empty_seats(self):
        plan = assign_seats(make_students({"CSE": 3, "ECE": 3}), [Room("A", 3, 3)])
        self.assertEqual(plan.empty_seats, 3)
        self.assertIn("EMPTY", plan.render_room_chart("A"))
        empty = assign_seats([], [Room("A", 2, 2)])
        self.assertEqual(len(empty), 0)
        self.assertEqual(empty.conflict_count(), 0)


class LookupAndExportTests(unittest.TestCase):
    def setUp(self):
        self.plan = assign_seats(generate_sample_students(), sample_rooms(), seed=42)

    def test_lookup_by_roll_is_case_insensitive(self):
        seat = self.plan.lookup("  cse001 ")
        self.assertEqual(seat.student.roll, "CSE001")
        self.assertIn(seat.room_name, {"A", "B"})
        self.assertTrue(seat.seat_label.startswith(seat.room_name + "-R"))
        # The grid agrees with the lookup.
        grid = self.plan.room_grid(seat.room_name)
        self.assertEqual(grid[seat.row - 1][seat.col - 1].student.roll, "CSE001")

    def test_lookup_unknown_roll_raises_and_find_returns_none(self):
        with self.assertRaises(StudentNotFoundError):
            self.plan.lookup("XXX999")
        self.assertIsNone(self.plan.find("XXX999"))

    def test_csv_export_header_rows_and_quoting(self):
        students = [
            Student("CSE001", "Doe, Jane", "CSE"),
            Student("ECE001", "Roe John", "ECE"),
        ]
        plan = assign_seats(students, [Room("A", 1, 2)])
        rows = list(csv.DictReader(io.StringIO(plan.to_csv())))
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            set(rows[0]), {"room", "row", "column", "seat", "roll", "name", "branch"}
        )
        names = {row["roll"]: row["name"] for row in rows}
        self.assertEqual(names["CSE001"], "Doe, Jane")  # comma survives quoting

    def test_room_chart_text_lists_rolls(self):
        chart = self.plan.render_room_chart("A")
        self.assertIn("Room A", chart)
        self.assertIn("(CSE)", chart + self.plan.render_room_chart("B"))


class ParsingAndCliTests(unittest.TestCase):
    def test_parse_rooms_spec(self):
        rooms = parse_rooms("A:5x6, Hall-1:10x8")
        self.assertEqual([(r.name, r.capacity) for r in rooms], [("A", 30), ("Hall-1", 80)])
        for bad in ["", "A5x6", "A:5", "A:0x6", "A:fivex6"]:
            with self.assertRaises(ValidationError, msg=bad):
                parse_rooms(bad)

    def test_parse_students_csv_any_column_order(self):
        students = parse_students_csv(
            "branch,roll,name\nCSE,CSE001,Asha Rao\nECE,ECE001,Ben Lee\n"
        )
        self.assertEqual([s.roll for s in students], ["CSE001", "ECE001"])
        with self.assertRaises(ValidationError):
            parse_students_csv("roll,name\nCSE001,Asha\n")

    def test_sample_generation_counts_and_unique_rolls(self):
        students = generate_sample_students({"CSE": 3, "ECE": 2})
        self.assertEqual(len(students), 5)
        self.assertEqual(len({s.roll for s in students}), 5)

    def test_cli_demo_and_lookup_succeed(self):
        self.assertEqual(cli_main(["--no-chart", "--lookup", "ECE001"]), 0)

    def test_cli_reports_errors_with_exit_code_2(self):
        # 50 sample students cannot fit in a 2x2 room.
        self.assertEqual(cli_main(["--rooms", "Tiny:2x2", "--no-chart"]), 2)
        self.assertEqual(cli_main(["--no-chart", "--lookup", "NOPE001"]), 2)


if __name__ == "__main__":
    unittest.main()
