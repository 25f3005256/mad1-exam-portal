"""
Examiner blueprint: dashboard, slots (create/edit/remove), booked students,
evaluation and profile.

Every route uses @role_required("examiner"), which also blocks examiners who are
not Approved. Slot and evaluation changes go through services.py (rules 1, 2, 6).
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

import services
from models import Booking, Examination, Slot, db
from routes.utils import (apply_profile, parse_date, parse_time, profile_errors,
                          role_required)

examiner = Blueprint("examiner", __name__, url_prefix="/examiner")


# ---------------------------------------------------------------------------
# Helpers: load a record and make sure it belongs to the logged-in examiner
# ---------------------------------------------------------------------------
def my_exam(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if current_user not in exam.examiners:
        abort(404)  # not assigned: behave as if the exam doesn't exist
    return exam


def my_slot(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    if slot.examiner_id != current_user.id:
        abort(404)
    return slot


def my_booking(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if booking.slot.examiner_id != current_user.id:
        abort(404)
    return booking


def active_slots(user):
    """The examiner's slots that are not removed, earliest first."""
    slots = [s for s in user.slots if s.status != "Cancelled"]
    return sorted(slots, key=lambda s: (s.date, s.start_time))


def read_slot_form(form):
    """Parse the slot form into the arguments services.create_slot/update_slot expect."""
    return (parse_date(form.get("date")), parse_time(form.get("start_time")),
            parse_time(form.get("end_time")), form.get("capacity"))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@examiner.route("/dashboard")
@role_required("examiner")
def dashboard():
    slots = active_slots(current_user)
    # Students who booked my slots (active or already evaluated)
    booked = [b for s in slots for b in s.bookings if b.status in ("Booked", "Completed")]
    pending = [b for b in booked if b.status == "Booked"]
    stats = {
        "Assigned exams": len(current_user.assigned_exams),
        "My slots": len(slots),
        "Students booked": len(booked),
        "Pending evaluations": len(pending),
    }
    return render_template("examiner/dashboard.html", stats=stats, slots=slots,
                           pending=pending, exams=current_user.assigned_exams,
                           slot_creation_open=services.slot_creation_open)


# ---------------------------------------------------------------------------
# Slots
# ---------------------------------------------------------------------------
@examiner.route("/exams/<int:exam_id>", methods=["GET", "POST"])
@role_required("examiner")
def exam_slots(exam_id):
    """One exam: my slots in it, plus the form to create a new slot."""
    exam = my_exam(exam_id)
    form = {}
    if request.method == "POST":
        slot, error = services.create_slot(exam, current_user, *read_slot_form(request.form))
        if error:
            flash(error, "danger")
            form = request.form  # keep what was typed
        else:
            flash("Slot created.", "success")
            return redirect(url_for("examiner.exam_slots", exam_id=exam.id))
    slots = [s for s in exam.slots if s.examiner_id == current_user.id]
    return render_template("examiner/exam.html", exam=exam, slots=slots, form=form,
                           can_create=services.slot_creation_open(exam))


@examiner.route("/slots")
@role_required("examiner")
def slots():
    """All my slots across exams (including removed ones, for history)."""
    all_slots = sorted(current_user.slots, key=lambda s: (s.date, s.start_time))
    return render_template("examiner/slots.html", slots=all_slots)


@examiner.route("/slots/<int:slot_id>/edit", methods=["GET", "POST"])
@role_required("examiner")
def edit_slot(slot_id):
    slot = my_slot(slot_id)
    if request.method == "POST":
        result, error = services.update_slot(slot, current_user, *read_slot_form(request.form))
        if not error:
            flash("Slot updated.", "success")
            return redirect(url_for("examiner.exam_slots", exam_id=slot.exam_id))
        flash(error, "danger")
    return render_template("examiner/slot_form.html", slot=slot)


@examiner.route("/slots/<int:slot_id>/delete", methods=["POST"])
@role_required("examiner")
def delete_slot(slot_id):
    slot = my_slot(slot_id)
    ok, error = services.delete_slot(slot, current_user)
    flash(error or "Slot removed.", "danger" if error else "success")
    return redirect(url_for("examiner.exam_slots", exam_id=slot.exam_id))


@examiner.route("/slots/<int:slot_id>")
@role_required("examiner")
def slot_bookings(slot_id):
    """Students booked into one of my slots."""
    slot = my_slot(slot_id)
    bookings = sorted(slot.bookings, key=lambda b: b.booked_at)
    return render_template("examiner/slot_bookings.html", slot=slot, bookings=bookings)


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
@examiner.route("/bookings/<int:booking_id>/evaluate", methods=["GET", "POST"])
@role_required("examiner")
def evaluate(booking_id):
    booking = my_booking(booking_id)
    rubrics = booking.exam.rubrics
    if request.method == "POST":
        # One input per rubric, named marks_<rubric id>
        marks = {r.id: request.form.get(f"marks_{r.id}") for r in rubrics}
        evaluation, error = services.evaluate_booking(booking, current_user, marks,
                                                      request.form.get("remarks", ""))
        if not error:
            flash(f"Evaluation saved: {evaluation.total_marks:g} / {booking.exam.max_marks}.",
                  "success")
            return redirect(url_for("examiner.slot_bookings", slot_id=booking.slot_id))
        flash(error, "danger")
    # Existing scores by rubric id, to show a completed evaluation
    scores = {}
    if booking.evaluation:
        scores = {sc.rubric_id: sc.marks for sc in booking.evaluation.scores}
    return render_template("examiner/evaluate.html", booking=booking, rubrics=rubrics,
                           scores=scores)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@examiner.route("/profile", methods=["GET", "POST"])
@role_required("examiner")
def profile():
    if request.method == "POST":
        errors = profile_errors(current_user, request.form)
        if not errors:
            apply_profile(current_user, request.form)
            db.session.commit()
            flash("Profile updated.", "success")
            return redirect(url_for("examiner.profile"))
        for error in errors:
            flash(error, "danger")
    return render_template("profile.html")
