"""
Core business logic of the Examination Management Portal.

Routes never change slots, bookings or evaluations directly; they call these
functions instead, so every business rule lives in exactly one place.

Convention: every action returns (result, error)
  - success -> (object or True, None)   and the change is committed
  - failure -> (None or False, "message for the user")   and nothing is changed
All checks run BEFORE anything is modified, so a failure never leaves half-done work.
"""
from datetime import datetime

from sqlalchemy import case, update

from models import Booking, Evaluation, RubricScore, Slot, db


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _save():
    """Commit the session. On a database error, undo everything and return a message."""
    try:
        db.session.commit()
        return None
    except Exception:  # e.g. a unique constraint was broken
        db.session.rollback()
        return "Could not save the change. Please try again."


def _is_approved_examiner(user):
    return (user is not None and user.role == "examiner"
            and user.examiner_profile is not None
            and user.examiner_profile.status == "Approved")


def _validate_slot_fields(date, start_time, end_time, capacity):
    """Check the slot form values. Returns (capacity_as_int, error)."""
    if date is None or start_time is None or end_time is None:
        return None, "Date, start time and end time are required."
    if start_time >= end_time:
        return None, "End time must be after start time."
    if date < datetime.now().date():
        return None, "Slot date cannot be in the past."
    try:
        capacity = int(capacity)
    except (TypeError, ValueError):
        return None, "Capacity must be a whole number."
    if capacity <= 0:
        return None, "Capacity must be greater than 0."
    return capacity, None


def _has_clash(examiner, date, start_time, end_time, ignore_slot=None):
    """True if the examiner already has an active slot overlapping this time on this date."""
    for other in examiner.slots:
        if other is ignore_slot or other.status == "Cancelled" or other.date != date:
            continue
        # Two time ranges overlap when each one starts before the other ends
        if start_time < other.end_time and other.start_time < end_time:
            return True
    return False


def _take_seat(slot):
    """
    One seat less; the slot becomes Full when no seats are left (rule 3).

    Done as ONE conditional UPDATE in the database instead of reading the seats in
    Python and writing them back. If two students try to take the last seat at the
    same moment, the database runs the two UPDATEs one after the other: the first
    one finds a seat, the second one finds 0 seats, matches no row, and fails.
    Inside SET, `available_seats` still means the value BEFORE this update.
    Returns True if a seat was taken, False if the slot was already full.
    """
    try:
        taken = db.session.execute(
            update(Slot)
            .where(Slot.id == slot.id, Slot.status == "Available", Slot.available_seats > 0)
            .values(available_seats=Slot.available_seats - 1,
                    status=case((Slot.available_seats == 1, "Full"), else_=Slot.status))
            .execution_options(synchronize_session=False)
        ).rowcount
    except Exception:  # e.g. the database stayed locked by another writer
        return False
    db.session.refresh(slot, ["available_seats", "status"])  # load the new values
    return taken == 1


def _free_seat(slot):
    """One seat more; a Full slot becomes Available again (rules 5 and 8). Same atomic UPDATE."""
    db.session.execute(
        update(Slot)
        .where(Slot.id == slot.id, Slot.available_seats < Slot.capacity)
        .values(available_seats=Slot.available_seats + 1,
                status=case((Slot.status == "Full", "Available"), else_=Slot.status))
        .execution_options(synchronize_session=False)
    )
    db.session.refresh(slot, ["available_seats", "status"])


# ---------------------------------------------------------------------------
# Rule 1: time windows
# ---------------------------------------------------------------------------
def slot_creation_open(exam, now=None):
    """Status must be 'Slot Creation' AND now must be inside the creation window."""
    now = now or datetime.now()
    return (exam.status == "Slot Creation"
            and exam.slot_creation_start <= now <= exam.slot_creation_end)


def booking_open(exam, now=None):
    """Status must be 'Booking Open' AND now must be inside the booking window."""
    now = now or datetime.now()
    return (exam.status == "Booking Open"
            and exam.booking_start <= now <= exam.booking_end)


# ---------------------------------------------------------------------------
# Slots (examiner): rules 1, 2, 9
# ---------------------------------------------------------------------------
def create_slot(exam, examiner, date, start_time, end_time, capacity):
    if not _is_approved_examiner(examiner):
        return None, "Only approved examiners can create slots."
    if examiner not in exam.examiners:
        return None, "You are not assigned to this exam."
    if not slot_creation_open(exam):
        return None, "Slot creation is not open for this exam."

    capacity, error = _validate_slot_fields(date, start_time, end_time, capacity)
    if error:
        return None, error
    if _has_clash(examiner, date, start_time, end_time):
        return None, "You already have a slot at this time."

    slot = Slot(exam_id=exam.id, examiner_id=examiner.id, date=date,
                start_time=start_time, end_time=end_time,
                capacity=capacity, available_seats=capacity, status="Available")
    db.session.add(slot)
    error = _save()
    return (None, error) if error else (slot, None)


def update_slot(slot, examiner, date, start_time, end_time, capacity):
    if slot.examiner_id != examiner.id:
        return None, "You can only edit your own slots."
    if slot.exam.status != "Slot Creation":  # rule 2
        return None, "Slots can only be edited while the exam is in 'Slot Creation'."
    if slot.status == "Cancelled":
        return None, "This slot has been removed."

    capacity, error = _validate_slot_fields(date, start_time, end_time, capacity)
    if error:
        return None, error
    if _has_clash(examiner, date, start_time, end_time, ignore_slot=slot):
        return None, "You already have a slot at this time."

    # Seats already taken stay taken; capacity can't go below them
    booked = slot.capacity - slot.available_seats
    if capacity < booked:
        return None, f"Capacity cannot be less than the {booked} seat(s) already booked."

    slot.date, slot.start_time, slot.end_time = date, start_time, end_time
    slot.capacity = capacity
    slot.available_seats = capacity - booked
    slot.status = "Full" if slot.available_seats == 0 else "Available"
    error = _save()
    return (None, error) if error else (slot, None)


def delete_slot(slot, examiner):
    """'Delete' = mark Cancelled, so the row stays in history (rule 9)."""
    if slot.examiner_id != examiner.id:
        return False, "You can only remove your own slots."
    if slot.exam.status != "Slot Creation":  # rule 2
        return False, "Slots can only be removed while the exam is in 'Slot Creation'."
    if slot.status == "Cancelled":
        return False, "This slot is already removed."
    if any(b.status == "Booked" for b in slot.bookings):
        return False, "This slot has bookings and cannot be removed."

    slot.status = "Cancelled"
    error = _save()
    return (False, error) if error else (True, None)


# ---------------------------------------------------------------------------
# Bookings (student): rules 1, 3, 4, 5, 9
# ---------------------------------------------------------------------------
def book_slot(student, slot):
    exam = slot.exam
    if student.role != "student":
        return None, "Only students can book slots."
    if not booking_open(exam):  # rule 1
        return None, "Booking is not open for this exam."
    if slot.status != "Available" or slot.available_seats <= 0:  # rule 3
        return None, "This slot is full or not available."

    # Rule 4: at most one active booking per student per exam
    # (a Completed booking also counts: the student has already taken the exam)
    existing = Booking.query.filter(
        Booking.student_id == student.id,
        Booking.exam_id == exam.id,
        Booking.status.in_(["Booked", "Completed"]),
    ).first()
    if existing:
        return None, "You already have a booking for this exam."

    booking = Booking(student_id=student.id, slot_id=slot.id, exam_id=exam.id,
                      status="Booked")
    db.session.add(booking)
    if not _take_seat(slot):  # someone else took the last seat a moment ago
        db.session.rollback()  # also drops the booking added above
        return None, "Sorry, this slot just filled up. Please pick another slot."
    error = _save()
    return (None, error) if error else (booking, None)


def cancel_booking(booking, student):
    """Cancel = status change, never a delete (rule 9)."""
    if booking.student_id != student.id:
        return False, "You can only cancel your own bookings."
    if booking.status != "Booked":
        return False, "Only active bookings can be cancelled."
    if datetime.now() >= booking.exam.booking_end:  # rule 5
        return False, "The cancellation deadline has passed."

    booking.status = "Cancelled"
    _free_seat(booking.slot)
    error = _save()
    return (False, error) if error else (True, None)


# ---------------------------------------------------------------------------
# Evaluation (examiner): rule 6
# ---------------------------------------------------------------------------
def evaluate_booking(booking, examiner, marks, remarks):
    """
    marks: {rubric_id: marks} with one entry per rubric of the exam.
    Total = sum of the rubric marks. The booking becomes Completed.
    """
    if booking.slot.examiner_id != examiner.id:
        return None, "Only the examiner of this slot can evaluate it."
    if booking.status == "Completed" or booking.evaluation is not None:
        return None, "This booking has already been evaluated."
    if booking.status != "Booked":
        return None, "Only active bookings can be evaluated."

    rubrics = booking.exam.rubrics
    if not rubrics:
        return None, "This exam has no rubric yet. Ask the admin to add one."

    # Check every rubric's marks first; only then create anything
    clean = {}
    for rubric in rubrics:
        value = marks.get(rubric.id, marks.get(str(rubric.id)))
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None, f"Enter numeric marks for '{rubric.criterion}'."
        if value < 0 or value > rubric.max_marks:
            return None, f"Marks for '{rubric.criterion}' must be between 0 and {rubric.max_marks:g}."
        clean[rubric.id] = value

    evaluation = Evaluation(booking_id=booking.id, total_marks=sum(clean.values()),
                            remarks=(remarks or "").strip())
    for rubric_id, value in clean.items():
        evaluation.scores.append(RubricScore(rubric_id=rubric_id, marks=value))
    db.session.add(evaluation)
    booking.status = "Completed"
    _complete_slot_if_done(booking.slot)
    error = _save()
    return (None, error) if error else (evaluation, None)


def _complete_slot_if_done(slot):
    """
    Mark the slot Completed once its session is over: booking has closed for the exam
    (so no one else can join) and nobody in the slot is still waiting to be evaluated.
    """
    if booking_open(slot.exam):
        return  # students may still book the free seats
    if any(b.status == "Booked" for b in slot.bookings):
        return  # someone still needs marks
    slot.status = "Completed"


# ---------------------------------------------------------------------------
# Admin actions: rule 8
# ---------------------------------------------------------------------------
def reschedule_booking(booking, new_slot):
    """Move a booking to another slot of the same exam, fixing seats on both slots."""
    if booking.status != "Booked":
        return False, "Only active bookings can be rescheduled."
    if new_slot.id == booking.slot_id:
        return False, "The booking is already in this slot."
    if new_slot.exam_id != booking.exam_id:
        return False, "The new slot must belong to the same exam."
    if new_slot.status != "Available" or new_slot.available_seats <= 0:
        return False, "The new slot is full or not available."

    _free_seat(booking.slot)       # old slot gets its seat back
    if not _take_seat(new_slot):   # new slot loses one, unless it just filled up
        db.session.rollback()      # also undoes the freed seat above
        return False, "The new slot just filled up. Please pick another slot."
    booking.slot = new_slot
    error = _save()
    return (False, error) if error else (True, None)


def change_slot_examiner(slot, new_examiner):
    if slot.status == "Cancelled":
        return False, "This slot has been removed."
    if slot.status == "Completed":
        return False, "This slot's session is already completed."
    if not _is_approved_examiner(new_examiner):
        return False, "The new examiner must be an approved examiner."
    if new_examiner.id == slot.examiner_id:
        return False, "This examiner already runs the slot."
    if new_examiner not in slot.exam.examiners:
        return False, "The new examiner is not assigned to this exam."
    if _has_clash(new_examiner, slot.date, slot.start_time, slot.end_time):
        return False, "The new examiner already has a slot at this time."

    slot.examiner = new_examiner
    error = _save()
    return (False, error) if error else (True, None)


# ---------------------------------------------------------------------------
# Rule 7: results
# ---------------------------------------------------------------------------
def results_visible(exam):
    """Students may see marks only after the admin marks the exam Completed."""
    return exam.status == "Completed"
