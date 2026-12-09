"""
Database models for the Examination Management Portal (EMP).

Every class below becomes one table in SQLite. Flask-SQLAlchemy names each
table after its class in snake_case, e.g. ExaminerProfile -> examiner_profile.

Allowed values for the status/role/type columns are kept as plain strings
and listed in the constants below so routes and templates can reuse them.
"""
from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# ---------------------------------------------------------------------------
# Allowed values (used for validation and for building <select> options)
# ---------------------------------------------------------------------------
ROLES = ["admin", "examiner", "student"]
EXAMINER_STATUSES = ["Pending", "Approved", "Deactivated"]
COURSE_STATUSES = ["Active", "Inactive"]
EXAM_TYPES = ["Viva", "Practical", "Project Demo", "Assessment"]
EXAM_STATUSES = ["Draft", "Slot Creation", "Booking Open", "Closed", "Completed"]
SLOT_STATUSES = ["Available", "Full", "Cancelled", "Completed"]
BOOKING_STATUSES = ["Booked", "Cancelled", "Completed"]


# ---------------------------------------------------------------------------
# Association table: which examiners are assigned to which exam (many-to-many)
# It has no model class because it only stores the two foreign keys.
# ---------------------------------------------------------------------------
exam_examiners = db.Table(
    "exam_examiners",
    db.Column("exam_id", db.Integer, db.ForeignKey("examination.id"), primary_key=True),
    db.Column("examiner_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
)


class User(db.Model, UserMixin):
    """Any person who can log in: admin, examiner or student (told apart by `role`)."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # admin / examiner / student
    phone = db.Column(db.String(20))
    # pass the function itself (no brackets) so the time is taken when the row is inserted
    created_at = db.Column(db.DateTime, default=datetime.now)

    # One user -> at most one examiner profile (only examiners have one)
    examiner_profile = db.relationship("ExaminerProfile", backref="user", uselist=False)
    # A student has many bookings; Booking.student points back here
    bookings = db.relationship("Booking", backref="student")
    # An examiner owns many slots; Slot.examiner points back here
    slots = db.relationship("Slot", backref="examiner")
    # `assigned_exams` is created as a backref by Examination.examiners

    def set_password(self, password):
        """Store a salted hash, never the plain password."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """True if `password` matches the stored hash."""
        return check_password_hash(self.password_hash, password)


class ExaminerProfile(db.Model):
    """Extra details for examiners, including their approval status."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True, nullable=False)
    department = db.Column(db.String(100))
    contact = db.Column(db.String(100))
    status = db.Column(db.String(20), nullable=False, default="Pending")


class Course(db.Model):
    """An academic course, e.g. MAD-1. A course has many examinations."""

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default="Active")

    # Examination.course points back here
    exams = db.relationship("Examination", backref="course")


class Examination(db.Model):
    """One exam of a course, with its timeline (4 dates) and current status."""

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("course.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    exam_type = db.Column(db.String(30), nullable=False)  # see EXAM_TYPES
    duration_min = db.Column(db.Integer, nullable=False)
    max_marks = db.Column(db.Integer, nullable=False)

    # Timeline: examiners create slots in the first window, students book in the second
    slot_creation_start = db.Column(db.DateTime, nullable=False)
    slot_creation_end = db.Column(db.DateTime, nullable=False)
    booking_start = db.Column(db.DateTime, nullable=False)
    booking_end = db.Column(db.DateTime, nullable=False)

    status = db.Column(db.String(20), nullable=False, default="Draft")  # see EXAM_STATUSES

    # Rubric.exam and Slot.exam point back here
    rubrics = db.relationship("Rubric", backref="exam")
    slots = db.relationship("Slot", backref="exam")
    # Many-to-many with User through exam_examiners; adds User.assigned_exams
    examiners = db.relationship("User", secondary=exam_examiners, backref="assigned_exams")


class Rubric(db.Model):
    """One marking criterion of an exam, e.g. 'Code quality' out of 20."""

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey("examination.id"), nullable=False)
    criterion = db.Column(db.String(120), nullable=False)
    max_marks = db.Column(db.Float, nullable=False)
    weightage = db.Column(db.Float)
    description = db.Column(db.Text)


class Slot(db.Model):
    """A time slot an examiner offers for an exam. Students book seats in it."""

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey("examination.id"), nullable=False)
    examiner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    available_seats = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="Available")  # see SLOT_STATUSES

    # Booking.slot points back here
    bookings = db.relationship("Booking", backref="slot")


class Booking(db.Model):
    """A student's reservation of one seat in a slot. Never deleted, only re-statused."""

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    slot_id = db.Column(db.Integer, db.ForeignKey("slot.id"), nullable=False)
    # Stored directly (not only via slot) to make the one-booking-per-exam check simple
    exam_id = db.Column(db.Integer, db.ForeignKey("examination.id"), nullable=False)
    booked_at = db.Column(db.DateTime, default=datetime.now)
    status = db.Column(db.String(20), nullable=False, default="Booked")  # see BOOKING_STATUSES

    # Also gives Examination.bookings
    exam = db.relationship("Examination", backref="bookings")
    # One booking -> at most one evaluation; Evaluation.booking points back here
    evaluation = db.relationship("Evaluation", backref="booking", uselist=False)


class Evaluation(db.Model):
    """The examiner's result for one booking: total marks and remarks."""

    id = db.Column(db.Integer, primary_key=True)
    # unique=True: a booking can be evaluated only once
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), unique=True, nullable=False)
    total_marks = db.Column(db.Float, nullable=False)
    remarks = db.Column(db.Text)
    evaluated_at = db.Column(db.DateTime, default=datetime.now)

    # RubricScore.evaluation points back here
    scores = db.relationship("RubricScore", backref="evaluation")


class RubricScore(db.Model):
    """Marks given for one rubric criterion inside one evaluation."""

    id = db.Column(db.Integer, primary_key=True)
    evaluation_id = db.Column(db.Integer, db.ForeignKey("evaluation.id"), nullable=False)
    rubric_id = db.Column(db.Integer, db.ForeignKey("rubric.id"), nullable=False)
    marks = db.Column(db.Float, nullable=False)

    # Also gives Rubric.scores
    rubric = db.relationship("Rubric", backref="scores")
