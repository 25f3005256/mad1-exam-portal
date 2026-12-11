"""
Admin blueprint: dashboard, courses, exams (with timeline, status, examiners and
rubrics), examiners, students, slots, bookings, history, reports, CSV exports
and search.

Every route is protected by @role_required("admin").
Slot and booking changes go through services.py so the business rules stay in one place.
"""
import csv
import io

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

import services
from models import (BOOKING_STATUSES, COURSE_STATUSES, EXAM_TYPES, Booking, Course, Examination,
                    ExaminerProfile, Rubric, Slot, User, db)
from routes.auth import validate_registration
from routes.utils import parse_datetime, parse_float, parse_int, role_required

admin = Blueprint("admin", __name__, url_prefix="/admin")

# The only allowed status moves: one step forward at a time
NEXT_STATUS = {
    "Draft": "Slot Creation",
    "Slot Creation": "Booking Open",
    "Booking Open": "Closed",
    "Closed": "Completed",
}

DATE_FIELDS = ["slot_creation_start", "slot_creation_end", "booking_start", "booking_end"]


def flash_errors(errors):
    for error in errors:
        flash(error, "danger")


# ===========================================================================
# Dashboard
# ===========================================================================
@admin.route("/dashboard")
@role_required("admin")
def dashboard():
    totals = {
        "Courses": Course.query.count(),
        "Exams": Examination.query.count(),
        "Examiners": User.query.filter_by(role="examiner").count(),
        "Students": User.query.filter_by(role="student").count(),
        "Slots": Slot.query.count(),
        "Bookings": Booking.query.count(),
    }
    pending = ExaminerProfile.query.filter_by(status="Pending").all()
    recent_exams = Examination.query.order_by(Examination.id.desc()).limit(5).all()
    return render_template("admin/dashboard.html", totals=totals, pending=pending,
                           recent_exams=recent_exams)


# ===========================================================================
# Courses
# ===========================================================================
def validate_course(form, course=None):
    """Errors for the course form. `course` is the one being edited (None when adding)."""
    errors = []
    code = form.get("code", "").strip().upper()
    if not code or not form.get("name", "").strip():
        errors.append("Course code and name are required.")
    if form.get("status", "Active") not in COURSE_STATUSES:
        errors.append("Invalid course status.")
    same_code = Course.query.filter_by(code=code).first()
    if code and same_code and same_code is not course:
        errors.append(f"A course with code {code} already exists.")
    return errors


def fill_course(course, form):
    course.code = form["code"].strip().upper()
    course.name = form["name"].strip()
    course.description = form.get("description", "").strip()
    course.status = form.get("status", "Active")


@admin.route("/courses", methods=["GET", "POST"])
@role_required("admin")
def courses():
    """List all courses; the form on the same page adds a new one."""
    form = {}
    if request.method == "POST":
        errors = validate_course(request.form)
        if errors:
            flash_errors(errors)
            form = request.form
        else:
            course = Course()
            fill_course(course, request.form)
            db.session.add(course)
            db.session.commit()
            flash(f"Course {course.code} added.", "success")
            return redirect(url_for("admin.courses"))
    all_courses = Course.query.order_by(Course.code).all()
    return render_template("admin/courses.html", courses=all_courses, form=form,
                           statuses=COURSE_STATUSES)


@admin.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_course(course_id):
    course = db.get_or_404(Course, course_id)
    form = {}
    if request.method == "POST":
        errors = validate_course(request.form, course)
        if not errors:
            fill_course(course, request.form)
            db.session.commit()
            flash("Course updated.", "success")
            return redirect(url_for("admin.courses"))
        flash_errors(errors)
        form = request.form  # show what was typed
    return render_template("admin/course_form.html", course=course, form=form,
                           statuses=COURSE_STATUSES)


@admin.route("/courses/<int:course_id>/delete", methods=["POST"])
@role_required("admin")
def delete_course(course_id):
    course = db.get_or_404(Course, course_id)
    if course.exams:
        # Rule 9: exams are history, so a course with exams is made Inactive instead
        flash("This course has exams, so it cannot be deleted. Set it to Inactive instead.",
              "warning")
    else:
        db.session.delete(course)
        db.session.commit()
        flash(f"Course {course.code} deleted.", "success")
    return redirect(url_for("admin.courses"))


# ===========================================================================
# Examinations
# ===========================================================================
def rubric_total(exam, skip=None):
    """Sum of max marks of the exam's rubrics (optionally ignoring one rubric)."""
    return sum(r.max_marks for r in exam.rubrics if r is not skip)


def has_evaluations(exam):
    return any(b.evaluation is not None for b in exam.bookings)


def validate_exam(form, exam=None):
    """Read the exam form. Returns (data, errors); data uses Examination column names."""
    data = {
        "course_id": parse_int(form.get("course_id")),
        "name": form.get("name", "").strip(),
        "exam_type": form.get("exam_type", ""),
        "duration_min": parse_int(form.get("duration_min")),
        "max_marks": parse_int(form.get("max_marks")),
    }
    for field in DATE_FIELDS:
        data[field] = parse_datetime(form.get(field))

    errors = []
    if not data["name"]:
        errors.append("Exam name is required.")
    course = db.session.get(Course, data["course_id"]) if data["course_id"] else None
    if course is None:
        errors.append("Please choose a course.")
    elif course.status != "Active" and (exam is None or exam.course_id != course.id):
        errors.append("New exams can only be added to Active courses.")
    if data["exam_type"] not in EXAM_TYPES:
        errors.append("Please choose a valid exam type.")
    if data["duration_min"] is None or data["duration_min"] <= 0:
        errors.append("Duration must be a whole number of minutes greater than 0.")
    if data["max_marks"] is None or data["max_marks"] <= 0:
        errors.append("Max marks must be a whole number greater than 0.")
    elif exam is not None and rubric_total(exam) > data["max_marks"]:
        errors.append(f"Max marks cannot be below the rubric total ({rubric_total(exam):g}).")

    # The 4 dates must all be present and in order (rule 11)
    if any(data[f] is None for f in DATE_FIELDS):
        errors.append("All four timeline dates are required.")
    else:
        if data["slot_creation_start"] >= data["slot_creation_end"]:
            errors.append("Slot creation must end after it starts.")
        if data["slot_creation_end"] > data["booking_start"]:
            errors.append("Booking cannot start before slot creation ends.")
        if data["booking_start"] >= data["booking_end"]:
            errors.append("Booking must end after it starts.")
    return data, errors


def render_exam_form(exam, form):
    courses = Course.query.order_by(Course.code).all()
    return render_template("admin/exam_form.html", exam=exam, form=form, courses=courses,
                           exam_types=EXAM_TYPES)


@admin.route("/exams")
@role_required("admin")
def exams():
    all_exams = Examination.query.order_by(Examination.booking_start.desc()).all()
    return render_template("admin/exams.html", exams=all_exams)


@admin.route("/exams/new", methods=["GET", "POST"])
@role_required("admin")
def new_exam():
    if request.method == "POST":
        data, errors = validate_exam(request.form)
        if errors:
            flash_errors(errors)
            return render_exam_form(None, request.form)
        exam = Examination(status="Draft", **data)
        db.session.add(exam)
        db.session.commit()
        flash("Exam created as Draft. Now assign examiners and add rubrics.", "success")
        return redirect(url_for("admin.exam_detail", exam_id=exam.id))
    return render_exam_form(None, {})


@admin.route("/exams/<int:exam_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_exam(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if request.method == "POST":
        data, errors = validate_exam(request.form, exam)
        if errors:
            flash_errors(errors)
            return render_exam_form(exam, request.form)
        for field, value in data.items():
            setattr(exam, field, value)
        db.session.commit()
        flash("Exam updated.", "success")
        return redirect(url_for("admin.exam_detail", exam_id=exam.id))
    return render_exam_form(exam, {})


@admin.route("/exams/<int:exam_id>/delete", methods=["POST"])
@role_required("admin")
def delete_exam(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    # Only an unused Draft can be deleted; anything else is history (rule 9)
    if exam.status != "Draft" or exam.slots or exam.bookings:
        flash("Only a Draft exam with no slots can be deleted.", "warning")
        return redirect(url_for("admin.exam_detail", exam_id=exam.id))
    for rubric in exam.rubrics:
        db.session.delete(rubric)
    exam.examiners = []
    db.session.delete(exam)
    db.session.commit()
    flash("Exam deleted.", "success")
    return redirect(url_for("admin.exams"))


@admin.route("/exams/<int:exam_id>")
@role_required("admin")
def exam_detail(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    # Approved examiners who are not yet assigned, for the "assign" dropdown
    unassigned = [u for u in approved_examiners() if u not in exam.examiners]
    # Examiners who still run slots here cannot be unassigned, so hide their Remove button
    busy_ids = {s.examiner_id for s in exam.slots if s.status != "Cancelled"}
    return render_template("admin/exam_detail.html", exam=exam, unassigned=unassigned,
                           busy_ids=busy_ids,
                           next_status=NEXT_STATUS.get(exam.status),
                           rubric_sum=rubric_total(exam), locked=has_evaluations(exam))


def status_change_error(exam, new_status):
    """Why the exam may not move to new_status (None = allowed)."""
    if NEXT_STATUS.get(exam.status) != new_status:
        return "The status can only move one step forward."
    if new_status == "Slot Creation" and not exam.examiners:
        return "Assign at least one examiner before opening slot creation."
    if new_status == "Booking Open":
        if not exam.rubrics:
            return "Add at least one rubric before opening bookings."
        if not any(s.status != "Cancelled" for s in exam.slots):
            return "There are no slots yet, so bookings cannot open."
    return None


@admin.route("/exams/<int:exam_id>/status", methods=["POST"])
@role_required("admin")
def change_exam_status(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    new_status = request.form.get("status", "")
    error = status_change_error(exam, new_status)
    if error:
        flash(error, "danger")
    else:
        exam.status = new_status
        db.session.commit()
        flash(f"Exam is now '{new_status}'.", "success")
        # Rule 1 needs the status AND the time window; warn if the window doesn't cover now
        if new_status == "Slot Creation" and not services.slot_creation_open(exam):
            flash("Note: the slot creation window does not include the current time, "
                  "so examiners cannot create slots until it does.", "warning")
        if new_status == "Booking Open" and not services.booking_open(exam):
            flash("Note: the booking window does not include the current time, "
                  "so students cannot book until it does.", "warning")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


# --- Examiner assignment ------------------------------------------------------
def approved_examiners():
    return (User.query.join(ExaminerProfile)
            .filter(User.role == "examiner", ExaminerProfile.status == "Approved")
            .order_by(User.name).all())


@admin.route("/exams/<int:exam_id>/examiners/add", methods=["POST"])
@role_required("admin")
def assign_examiner(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    user = db.session.get(User, parse_int(request.form.get("examiner_id")) or 0)
    if user is None or user not in approved_examiners():
        flash("Please choose an approved examiner.", "danger")
    elif user in exam.examiners:
        flash(f"{user.name} is already assigned.", "info")
    else:
        exam.examiners.append(user)
        db.session.commit()
        flash(f"{user.name} assigned to this exam.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


@admin.route("/exams/<int:exam_id>/examiners/<int:user_id>/remove", methods=["POST"])
@role_required("admin")
def unassign_examiner(exam_id, user_id):
    exam = db.get_or_404(Examination, exam_id)
    user = db.get_or_404(User, user_id)
    active_slots = [s for s in exam.slots if s.examiner_id == user.id and s.status != "Cancelled"]
    if active_slots:
        flash(f"{user.name} has slots in this exam. Move them to another examiner first.",
              "warning")
    elif user in exam.examiners:
        exam.examiners.remove(user)
        db.session.commit()
        flash(f"{user.name} removed from this exam.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


# --- Rubrics ----------------------------------------------------------------------
def validate_rubric(form, exam, rubric=None):
    """Returns (data, errors). The sum of rubric max marks must stay <= exam max marks."""
    data = {
        "criterion": form.get("criterion", "").strip(),
        "max_marks": parse_float(form.get("max_marks")),
        "weightage": parse_float(form.get("weightage")) if form.get("weightage") else None,
        "description": form.get("description", "").strip(),
    }
    errors = []
    if not data["criterion"]:
        errors.append("Criterion is required.")
    if data["max_marks"] is None or data["max_marks"] <= 0:
        errors.append("Rubric max marks must be a number greater than 0.")
    elif rubric_total(exam, skip=rubric) + data["max_marks"] > exam.max_marks:
        left = exam.max_marks - rubric_total(exam, skip=rubric)
        errors.append(f"Rubric total would exceed the exam's {exam.max_marks} marks "
                      f"(only {left:g} left).")
    if form.get("weightage") and (data["weightage"] is None or data["weightage"] < 0):
        errors.append("Weightage must be a number of 0 or more.")
    if has_evaluations(exam):
        errors.append("Students have already been evaluated, so the rubric is locked.")
    return data, errors


@admin.route("/exams/<int:exam_id>/rubrics/add", methods=["POST"])
@role_required("admin")
def add_rubric(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    data, errors = validate_rubric(request.form, exam)
    if errors:
        flash_errors(errors)
    else:
        db.session.add(Rubric(exam_id=exam.id, **data))
        db.session.commit()
        flash("Rubric added.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


@admin.route("/rubrics/<int:rubric_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_rubric(rubric_id):
    rubric = db.get_or_404(Rubric, rubric_id)
    if request.method == "POST":
        data, errors = validate_rubric(request.form, rubric.exam, rubric)
        if not errors:
            for field, value in data.items():
                setattr(rubric, field, value)
            db.session.commit()
            flash("Rubric updated.", "success")
            return redirect(url_for("admin.exam_detail", exam_id=rubric.exam_id))
        flash_errors(errors)
    return render_template("admin/rubric_form.html", rubric=rubric)


@admin.route("/rubrics/<int:rubric_id>/delete", methods=["POST"])
@role_required("admin")
def delete_rubric(rubric_id):
    rubric = db.get_or_404(Rubric, rubric_id)
    exam_id = rubric.exam_id
    if has_evaluations(rubric.exam):
        flash("Students have already been evaluated, so the rubric is locked.", "warning")
    else:
        db.session.delete(rubric)
        db.session.commit()
        flash("Rubric deleted.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam_id))


# ===========================================================================
# Examiners and students
# ===========================================================================
@admin.route("/examiners", methods=["GET", "POST"])
@role_required("admin")
def examiners():
    """List examiners; the form on the same page adds an (already approved) examiner."""
    form = {}
    if request.method == "POST":
        # Reuse the registration checks; the admin's form has no role/confirm fields
        data = request.form.to_dict()
        data.update(role="examiner", confirm_password=data.get("password", ""))
        errors = validate_registration(data)
        if errors:
            flash_errors(errors)
            form = request.form
        else:
            user = User(name=data["name"].strip(), email=data["email"].strip().lower(),
                        phone=data.get("phone", "").strip(), role="examiner")
            user.set_password(data["password"])
            user.examiner_profile = ExaminerProfile(department=data["department"].strip(),
                                                    contact=data.get("contact", "").strip(),
                                                    status="Approved")
            db.session.add(user)
            db.session.commit()
            flash(f"Examiner {user.name} added and approved.", "success")
            return redirect(url_for("admin.examiners"))
    all_examiners = User.query.filter_by(role="examiner").order_by(User.name).all()
    return render_template("admin/examiners.html", examiners=all_examiners, form=form)


@admin.route("/examiners/<int:user_id>/status", methods=["POST"])
@role_required("admin")
def set_examiner_status(user_id):
    """Approve (also re-activates) or deactivate an examiner. Never deletes (rule 9)."""
    user = db.get_or_404(User, user_id)
    new_status = request.form.get("status")
    if user.role != "examiner" or user.examiner_profile is None:
        flash("That user is not an examiner.", "danger")
    elif new_status not in ("Approved", "Deactivated"):
        flash("Invalid status.", "danger")
    else:
        user.examiner_profile.status = new_status
        db.session.commit()
        flash(f"{user.name} is now {new_status}.", "success")
    return redirect(request.referrer or url_for("admin.examiners"))


@admin.route("/students")
@role_required("admin")
def students():
    all_students = User.query.filter_by(role="student").order_by(User.name).all()
    return render_template("admin/students.html", students=all_students)


# ===========================================================================
# Slots and bookings
# ===========================================================================
@admin.route("/slots")
@role_required("admin")
def slots():
    exam_id = parse_int(request.args.get("exam_id"))
    query = Slot.query
    if exam_id:
        query = query.filter_by(exam_id=exam_id)
    all_slots = query.order_by(Slot.date, Slot.start_time).all()
    return render_template("admin/slots.html", slots=all_slots, exam_id=exam_id,
                           exams=Examination.query.order_by(Examination.name).all())


@admin.route("/slots/<int:slot_id>/examiner", methods=["POST"])
@role_required("admin")
def change_examiner(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    new_examiner = db.session.get(User, parse_int(request.form.get("examiner_id")) or 0)
    if new_examiner is None:
        flash("Please choose an examiner.", "danger")
    else:
        ok, error = services.change_slot_examiner(slot, new_examiner)
        flash(error or f"Slot now runs with {new_examiner.name}.", "danger" if error else "success")
    return redirect(request.referrer or url_for("admin.slots"))


@admin.route("/bookings")
@role_required("admin")
def bookings():
    status = request.args.get("status", "")
    query = Booking.query
    if status:
        query = query.filter_by(status=status)
    all_bookings = query.order_by(Booking.booked_at.desc()).all()
    return render_template("admin/bookings.html", bookings=all_bookings, status=status)


@admin.route("/bookings/<int:booking_id>/reschedule", methods=["GET", "POST"])
@role_required("admin")
def reschedule(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if request.method == "POST":
        new_slot = db.session.get(Slot, parse_int(request.form.get("slot_id")) or 0)
        if new_slot is None:
            flash("Please choose a slot.", "danger")
        else:
            ok, error = services.reschedule_booking(booking, new_slot)
            if ok:
                flash("Booking rescheduled.", "success")
                return redirect(url_for("admin.bookings"))
            flash(error, "danger")
    # Other open slots of the same exam that still have seats
    options = [s for s in booking.exam.slots
               if s.id != booking.slot_id and s.status == "Available" and s.available_seats > 0]
    return render_template("admin/reschedule.html", booking=booking, options=options)


def history_query(args):
    """Bookings filtered by the ?student_id= &exam_id= &status= values (newest first).
    Shared by the history page and its CSV download, so both show the same rows."""
    student_id = parse_int(args.get("student_id"))
    exam_id = parse_int(args.get("exam_id"))
    status = args.get("status", "")
    query = Booking.query
    if student_id:
        query = query.filter_by(student_id=student_id)
    if exam_id:
        query = query.filter_by(exam_id=exam_id)
    if status:
        query = query.filter_by(status=status)
    rows = query.order_by(Booking.booked_at.desc()).all()
    return rows, student_id, exam_id, status


@admin.route("/history")
@role_required("admin")
def history():
    """Full booking history (every status), filterable by student, exam and status."""
    rows, student_id, exam_id, status = history_query(request.args)
    return render_template("admin/history.html", bookings=rows, student_id=student_id,
                           exam_id=exam_id, status=status,
                           students=User.query.filter_by(role="student").order_by(User.name).all(),
                           exams=Examination.query.order_by(Examination.name).all())


# ===========================================================================
# Reports (read-only numbers; bars are plain Bootstrap progress bars, no JS)
# ===========================================================================
def percent(part, whole):
    """part as a whole-number percentage of whole (0 when whole is 0)."""
    return round(part * 100 / whole) if whole else 0


def exam_report(exam):
    """All the numbers shown for one exam on the reports page."""
    counts = {s: sum(1 for b in exam.bookings if b.status == s) for s in BOOKING_STATUSES}

    # Seat use: cancelled slots don't count
    live_slots = [s for s in exam.slots if s.status != "Cancelled"]
    capacity = sum(s.capacity for s in live_slots)
    taken = sum(s.capacity - s.available_seats for s in live_slots)

    totals = [b.evaluation.total_marks for b in exam.bookings if b.evaluation]
    report = {
        "exam": exam, "counts": counts, "slots": len(live_slots),
        "capacity": capacity, "taken": taken, "fill": percent(taken, capacity),
        "evaluated": len(totals), "average": None, "highest": None, "lowest": None,
        "bands": [], "rubrics": [],
    }
    if not totals:
        return report

    report["average"] = sum(totals) / len(totals)
    report["highest"], report["lowest"] = max(totals), min(totals)

    # Score spread: five bands of 20% of the exam's max marks (a full score goes in the top band)
    bands = [0] * 5
    for total in totals:
        bands[min(int(total * 5 / exam.max_marks), 4)] += 1
    report["bands"] = [(f"{i * 20}-{i * 20 + 20}%", n, percent(n, len(totals)))
                       for i, n in enumerate(bands)]

    # Average marks per rubric, also as a % of that rubric's max marks
    for rubric in exam.rubrics:
        marks = [sc.marks for sc in rubric.scores]
        avg = sum(marks) / len(marks) if marks else 0
        report["rubrics"].append((rubric, avg, percent(avg, rubric.max_marks)))
    return report


@admin.route("/reports")
@role_required("admin")
def reports():
    """Booking, seat and score summary for every exam that has left Draft."""
    exams = (Examination.query.filter(Examination.status != "Draft")
             .order_by(Examination.id.desc()).all())
    return render_template("admin/reports.html", reports=[exam_report(e) for e in exams])


# ===========================================================================
# CSV downloads
# ===========================================================================
def csv_cell(value):
    """
    Text starting with = + - @ would run as a formula when the file is opened in
    Excel ("CSV injection"), so such text gets a leading apostrophe. Numbers stay as they are.
    """
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def csv_response(filename, header, rows):
    """Build a CSV file in memory and send it as a download."""
    out = io.StringIO()
    out.write("\ufeff")  # byte-order mark: Excel then reads names with accents correctly
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def marks_text(value):
    return f"{value:g}"  # 44.0 -> 44, 7.5 -> 7.5


@admin.route("/exams/<int:exam_id>/results.csv")
@role_required("admin")
def exam_results_csv(exam_id):
    """One row per evaluated student, with a column for every rubric."""
    exam = db.get_or_404(Examination, exam_id)
    header = (["Booking ID", "Student ID", "Student", "Email", "Slot date", "Start",
               "Examiner"]
              + [f"{r.criterion} (/{marks_text(r.max_marks)})" for r in exam.rubrics]
              + ["Total", "Max marks", "Remarks", "Evaluated at"])
    done = sorted((b for b in exam.bookings if b.evaluation), key=lambda b: b.student.name)
    rows = []
    for b in done:
        ev = b.evaluation
        by_rubric = {sc.rubric_id: sc.marks for sc in ev.scores}
        rows.append([b.id, b.student.id, b.student.name, b.student.email,
                     b.slot.date.isoformat(), b.slot.start_time.strftime("%H:%M"),
                     b.slot.examiner.name]
                    + [marks_text(by_rubric[r.id]) if r.id in by_rubric else ""
                       for r in exam.rubrics]
                    + [marks_text(ev.total_marks), exam.max_marks, ev.remarks or "",
                       ev.evaluated_at.strftime("%Y-%m-%d %H:%M")])
    return csv_response(f"exam_{exam.id}_results.csv", header, rows)


@admin.route("/history.csv")
@role_required("admin")
def history_csv():
    """The history page's rows (same filters) as a CSV file."""
    rows, _, _, _ = history_query(request.args)
    header = ["Booking ID", "Booked at", "Student ID", "Student", "Course", "Exam",
              "Slot date", "Start", "Examiner", "Status", "Total", "Max marks", "Remarks"]
    data = []
    for b in rows:
        ev = b.evaluation
        data.append([b.id, b.booked_at.strftime("%Y-%m-%d %H:%M"), b.student.id,
                     b.student.name, b.exam.course.code, b.exam.name,
                     b.slot.date.isoformat(), b.slot.start_time.strftime("%H:%M"),
                     b.slot.examiner.name, b.status,
                     marks_text(ev.total_marks) if ev else "",
                     b.exam.max_marks, (ev.remarks or "") if ev else ""])
    return csv_response("booking_history.csv", header, data)


# ===========================================================================
# Search
# ===========================================================================
def search_users(role, q, q_id):
    """Users of a role whose name/email contains q, or whose id is q."""
    like = f"%{q}%"
    return User.query.filter(User.role == role,
                             or_(User.name.ilike(like), User.email.ilike(like),
                                 User.id == q_id)).all()


@admin.route("/search")
@role_required("admin")
def search():
    q = request.args.get("q", "").strip()
    results = None
    if q:
        like = f"%{q}%"
        q_id = parse_int(q) or -1  # -1 never matches a real id
        results = {
            "students": search_users("student", q, q_id),
            "examiners": search_users("examiner", q, q_id),
            "exams": Examination.query.join(Course).filter(or_(
                Examination.name.ilike(like), Course.code.ilike(like),
                Course.name.ilike(like), Examination.id == q_id)).all(),
            # Bookings by booking id, student name or exam name
            "bookings": Booking.query.join(User, Booking.student_id == User.id)
                                     .join(Examination, Booking.exam_id == Examination.id)
                                     .filter(or_(Booking.id == q_id, User.name.ilike(like),
                                                 Examination.name.ilike(like))).all(),
        }
    return render_template("admin/search.html", q=q, results=results)
