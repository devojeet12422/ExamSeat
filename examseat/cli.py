"""Command-line demo for ExamSeat.

Examples:
    python -m examseat.cli                          # sample class + charts
    python -m examseat.cli --lookup CSE001          # find one student's seat
    python -m examseat.cli --rooms "A:5x6,B:4x5" --seed 7 --export chart.csv
    python -m examseat.cli --students students.csv --rooms "Hall-1:10x8"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import (
    ExamSeatError,
    assign_seats,
    generate_sample_students,
    parse_rooms,
    parse_students_csv,
    sample_rooms,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="examseat",
        description="Generate an exam seating plan that keeps same-branch "
        "students apart where possible.",
    )
    parser.add_argument(
        "--students",
        metavar="CSV",
        help="CSV file with roll,name,branch columns "
        "(default: generated sample class)",
    )
    parser.add_argument(
        "--rooms",
        metavar="SPEC",
        help='rooms as "A:5x6,B:4x5" (name:rows x cols); '
        "default: A:5x6,B:4x5 for the sample class",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="deterministic shuffle seed (default: 42)",
    )
    parser.add_argument(
        "--lookup",
        metavar="ROLL",
        help="print the seat for this roll number, e.g. CSE001",
    )
    parser.add_argument(
        "--export",
        metavar="CSV",
        help="also write the printable room chart to this CSV file",
    )
    parser.add_argument(
        "--no-chart",
        action="store_true",
        help="print only the summary (skip the text room charts)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.students:
            students = parse_students_csv(
                Path(args.students).read_text(encoding="utf-8")
            )
        else:
            students = generate_sample_students()

        rooms = parse_rooms(args.rooms) if args.rooms else sample_rooms()
        plan = assign_seats(students, rooms, seed=args.seed)

        summary = plan.summary()
        print("ExamSeat seating plan")
        print(
            f"  students={summary['students']}  rooms={summary['rooms']}  "
            f"capacity={summary['capacity']}  empty={summary['empty_seats']}"
        )
        print(f"  branches={summary['branches']}")
        print(
            f"  same-branch neighbour pairs: {summary['conflicts']} of "
            f"{summary['adjacent_pairs']} adjacent pairs "
            f"({summary['conflict_rate']:.1%})"
        )

        if not args.no_chart:
            print()
            print(plan.render_all_charts())

        # Always demonstrate a lookup: the requested roll, else the first
        # sample student, so the demo shows the finder working.
        roll = args.lookup or (students[0].roll if students else None)
        if roll:
            seat = plan.lookup(roll)
            print()
            print(
                f"Lookup {seat.student.roll}: {seat.student.name} "
                f"({seat.student.branch}) -> Room {seat.room_name}, "
                f"row {seat.row}, column {seat.col} [{seat.seat_label}]"
            )

        if args.export:
            path = plan.write_csv(args.export)
            print(f"\nRoom chart CSV written to {path}")
        return 0
    except (ExamSeatError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
