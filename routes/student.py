"""
Student blueprint: dashboard, exam browsing (search + filters), slots of an exam,
booking, cancelling and profile.

Every route uses @role_required("student"). Booking and cancelling go through
services.py (rules 1, 3, 4, 5); results are shown only if services.results_visible (rule 7).
"""
from datetime import date, datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

import services
from models import EXAM_TYPES, Booking, Course, Examination, Slot, db
from routes.utils import apply_profile, parse_int, profile_errors, role_required

student = Blueprint("student", __name__, url_prefix="/student")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def visible_exam(exam_id):
    """Students never see Draft exams."""
    exam = db.get_or_404(Examination, exam_id)
    if exam.status == "Draft":
        abort(404)
    return exam


def my_booking(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if booking.student_id != current_user.id:
        abort(404)
    return booking


def active_booking_for(exam):
    """The student's current 'Booked' booking for this exam, or None."""
    for b in current_user.bookings:
        if b.exam_id == exam.id and b.status == "Booked":
            return b
    return None


def can_cancel(booking):
    """Used by templates to decide whether to show the Cancel button (rule 5)."""
    return booking.status == "Booked" and datetime.now() < booking.exam.booking_end


def open_slots(exam):
    return [s for s in exam.slots if s.status == "Available" and s.available_seats > 0]


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@student.route("/dashboard")
@role_required("student")
def dashboard():
    now = datetime.now()
    mine = sorted(current_user.bookings, key=lambda b: (b.slot.date, b.slot.start_time))
    taken_exam_ids = {b.exam_id for b in mine if b.status in ("Booked", "Completed")}

    # Exams I can book right now (rule 1) and have not booked yet (rule 4)
    candidates = Examination.query.filter_by(status="Booking Open").all()
    available = [e for e in candidates if services.booking_open(e, now)
                 and e.id not in taken_exam_ids]
    # Exams whose booking opens later
    upcoming = [e for e in Examination.query.filter(
                    Examination.status.in_(["Slot Creation", "Booking Open"])).all()
                if e.booking_start > now]
    booked = [b for b in mine if b.status == "Booked"]
    # Rule 7: results only for exams the admin has marked Completed
    results = [b for b in mine if b.status == "Completed" and services.results_visible(b.exam)]

    # Every slot I could book right now, earliest first
    slots = sorted([s for e in available for s in open_slots(e)],
                   key=lambda s: (s.date, s.start_time))

    stats = {
        "Available exams": len(available),
        "Available slots": len(slots),
        "Booked slots": len(booked),
        "Published results": len(results),
    }
    return render_template("student/dashboard.html", stats=stats, available=available,
                           slots=slots, upcoming=upcoming, booked=booked, results=results,
                           can_cancel=can_cancel, today=date.today())


# ---------------------------------------------------------------------------
# Browse exams
# ---------------------------------------------------------------------------
@student.route("/exams")
@role_required("student")
def exams():
    q = request.args.get("q", "").strip()
    course_id = parse_int(request.args.get("course_id"))
    exam_type = request.args.get("exam_type", "")

    query = Examination.query.join(Course).filter(Examination.status != "Draft")
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Examination.name.ilike(like), Course.code.ilike(like),
                                 Course.name.ilike(like)))
    if course_id:
        query = query.filter(Examination.course_id == course_id)
    if exam_type in EXAM_TYPES:
        query = query.filter(Examination.exam_type == exam_type)
    results = query.order_by(Examination.booking_start).all()

    return render_template("student/exams.html", exams=results, q=q, course_id=course_id,
                           exam_type=exam_type, exam_types=EXAM_TYPES,
                           courses=Course.query.order_by(Course.code).all(),
                           booking_open=services.booking_open,
                           active_booking_for=active_booking_for)


@student.route("/exams/<int:exam_id>")
@role_required("student")
def exam_detail(exam_id):
    """One exam and its slots, with Book buttons while booking is open."""
    exam = visible_exam(exam_id)
    slots = sorted([s for s in exam.slots if s.status != "Cancelled"],
                   key=lambda s: (s.date, s.start_time))
    already = any(b.exam_id == exam.id and b.status in ("Booked", "Completed")
                  for b in current_user.bookings)
    return render_template("student/exam_detail.html", exam=exam, slots=slots,
                           is_open=services.booking_open(exam), already=already,
                           booking=active_booking_for(exam), can_cancel=can_cancel)


# ---------------------------------------------------------------------------
# Book and cancel
# ---------------------------------------------------------------------------
@student.route("/slots/<int:slot_id>/book", methods=["POST"])
@role_required("student")
def book(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    booking, error = services.book_slot(current_user, slot)
    if error:
        flash(error, "danger")
    else:
        flash(f"Booked: {slot.exam.name} on {slot.date:%d %b %Y} at {slot.start_time:%H:%M}.",
              "success")
    return redirect(url_for("student.exam_detail", exam_id=slot.exam_id))


@student.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@role_required("student")
def cancel(booking_id):
    booking = my_booking(booking_id)
    ok, error = services.cancel_booking(booking, current_user)
    flash(error or "Booking cancelled. The seat has been released.",
          "danger" if error else "success")
    return redirect(request.referrer or url_for("student.dashboard"))


# ---------------------------------------------------------------------------
# History, schedule and results
# ---------------------------------------------------------------------------
@student.route("/history")
@role_required("student")
def history():
    """Every booking I ever made, in every status (nothing is deleted, rule 9)."""
    bookings = sorted(current_user.bookings, key=lambda b: b.booked_at, reverse=True)
    return render_template("student/history.html", bookings=bookings,
                           results_visible=services.results_visible)


@student.route("/schedule")
@role_required("student")
def schedule():
    """My active bookings in date order, split into upcoming and past."""
    active = sorted([b for b in current_user.bookings if b.status == "Booked"],
                    key=lambda b: (b.slot.date, b.slot.start_time))
    today = date.today()
    upcoming = [b for b in active if b.slot.date >= today]
    past = [b for b in active if b.slot.date < today]
    return render_template("student/schedule.html", upcoming=upcoming, past=past,
                           can_cancel=can_cancel)


@student.route("/results")
@role_required("student")
def results():
    """Evaluated bookings. Marks are shown only when the exam is Completed (rule 7)."""
    evaluated = [b for b in current_user.bookings if b.status == "Completed" and b.evaluation]
    published = [b for b in evaluated if services.results_visible(b.exam)]
    waiting = [b for b in evaluated if not services.results_visible(b.exam)]
    return render_template("student/results.html", published=published, waiting=waiting)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@student.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    if request.method == "POST":
        errors = profile_errors(current_user, request.form)
        if not errors:
            apply_profile(current_user, request.form)
            db.session.commit()
            flash("Profile updated.", "success")
            return redirect(url_for("student.profile"))
        for error in errors:
            flash(error, "danger")
    return render_template("profile.html")
