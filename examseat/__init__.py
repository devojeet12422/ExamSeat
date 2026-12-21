"""ExamSeat: exam seating plan generator/finder (stdlib only)."""

from .core import (
    DuplicateRollError,
    ExamSeatError,
    InsufficientSeatsError,
    Room,
    SeatAssignment,
    SeatingPlan,
    Student,
    StudentNotFoundError,
    ValidationError,
    assign_seats,
    generate_sample_students,
    parse_rooms,
    parse_students_csv,
    sample_rooms,
)

__all__ = [
    "DuplicateRollError",
    "ExamSeatError",
    "InsufficientSeatsError",
    "Room",
    "SeatAssignment",
    "SeatingPlan",
    "Student",
    "StudentNotFoundError",
    "ValidationError",
    "assign_seats",
    "generate_sample_students",
    "parse_rooms",
    "parse_students_csv",
    "sample_rooms",
]

__version__ = "1.0.0"
