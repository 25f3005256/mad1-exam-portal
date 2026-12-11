"""
Fill the database with demo data for testing and the video.

    python seed_demo.py           # only runs on an empty database (just the admin)
    python seed_demo.py --reset   # WIPES the database first, then adds demo data

Times are set relative to "now", so every exam is in the right window whenever you run it.

Demo logins (all created here):
    admin@emp.com   / admin123      Admin
    asha@emp.com    / examiner123   Examiner (Approved)
    vikram@emp.com  / examiner123   Examiner (Approved)
    neha@emp.com    / examiner123   Examiner (Pending)
    arjun@emp.com   / student123    Student
    meera@emp.com   / student123    Student
    rahul@emp.com   / student123    Student
"""
import sys
from datetime import date, datetime, time, timedelta

from app import app, seed_admin
from models import (Booking, Course, Evaluation, Examination, ExaminerProfile, Rubric,
                    RubricScore, Slot, User, db)

NOW = datetime.now().replace(second=0, microsecond=0)
TODAY = date.today()
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def add_user(name, email, role, password, department=None, status=None):
    user = User(name=name, email=email, role=role, phone="98765" + str(len(name)).zfill(5))
    user.set_password(password)
    if role == "examiner":
        user.examiner_profile = ExaminerProfile(department=department, contact="Room 10" + str(len(name)),
                                                status=status)
    db.session.add(user)
    return user


def add_exam(course, name, exam_type, status, creation, booking, examiners, rubrics,
             duration=15, max_marks=100):
    """creation/booking are (start, end) pairs; rubrics are (criterion, max) pairs."""
    exam = Examination(course=course, name=name, exam_type=exam_type, status=status,
                       duration_min=duration, max_marks=max_marks,
                       slot_creation_start=creation[0], slot_creation_end=creation[1],
                       booking_start=booking[0], booking_end=booking[1])
    exam.examiners.extend(examiners)
    for criterion, marks in rubrics:
        exam.rubrics.append(Rubric(criterion=criterion, max_marks=marks,
                                   weightage=round(marks / max_marks, 2),
                                   description=f"Marks for {criterion.lower()}"))
    db.session.add(exam)
    return exam


def add_slot(exam, examiner, day, hour, capacity):
    slot = Slot(exam=exam, examiner=examiner, date=day, start_time=time(hour, 0),
                end_time=time(hour, exam.duration_min), capacity=capacity,
                available_seats=capacity, status="Available")
    db.session.add(slot)
    return slot


def add_booking(student, slot, status="Booked"):
    """Create a booking and keep the slot's seat count consistent."""
    booking = Booking(student=student, slot=slot, exam=slot.exam, status=status,
                      booked_at=NOW - 2 * DAY)
    db.session.add(booking)
    if status != "Cancelled":  # a cancelled booking gave its seat back
        slot.available_seats -= 1
        if slot.available_seats == 0:
            slot.status = "Full"
    return booking


def seed():
    # --- People --------------------------------------------------------------
    asha = add_user("Dr. Asha Rao", "asha@emp.com", "examiner", "examiner123", "Computer Science", "Approved")
    vikram = add_user("Prof. Vikram Iyer", "vikram@emp.com", "examiner", "examiner123", "Data Science", "Approved")
    add_user("Neha Kapoor", "neha@emp.com", "examiner", "examiner123", "Mathematics", "Pending")
    arjun = add_user("Arjun Mehta", "arjun@emp.com", "student", "student123")
    meera = add_user("Meera Nair", "meera@emp.com", "student", "student123")
    rahul = add_user("Rahul Verma", "rahul@emp.com", "student", "student123")

    # --- Courses ----------------------------------------------------------------
    mad1 = Course(code="MAD1", name="Modern Application Development I",
                  description="Flask, Jinja2 and SQLite web apps")
    dbms = Course(code="DBMS", name="Database Management Systems", description="SQL and design")
    pdsa = Course(code="PDSA", name="Programming, Data Structures and Algorithms",
                  description="Python DSA")
    old = Course(code="CT", name="Computational Thinking", description="Archived course",
                 status="Inactive")
    db.session.add_all([mad1, dbms, pdsa, old])

    viva_rubric = [("Concepts", 40), ("Code walkthrough", 40), ("Communication", 20)]

    # --- One exam in every status, windows around now -------------------------------
    # Draft: everything in the future, nothing assigned yet
    add_exam(mad1, "MAD1 Project Demo", "Project Demo", "Draft",
             (NOW + 5 * DAY, NOW + 7 * DAY), (NOW + 8 * DAY, NOW + 10 * DAY), [], [])

    # Slot Creation: window open now; Asha has started creating slots
    dbms_viva = add_exam(dbms, "DBMS Viva", "Viva", "Slot Creation",
                         (NOW - DAY, NOW + 2 * DAY), (NOW + 3 * DAY, NOW + 5 * DAY),
                         [asha, vikram], viva_rubric)
    add_slot(dbms_viva, asha, TODAY + 7 * DAY, 10, 3)

    # Booking Open: booking window open now
    mad1_viva = add_exam(mad1, "MAD1 Viva", "Viva", "Booking Open",
                         (NOW - 6 * DAY, NOW - 3 * DAY), (NOW - DAY, NOW + 3 * DAY),
                         [asha, vikram], viva_rubric)
    full_slot = add_slot(mad1_viva, asha, TODAY + 4 * DAY, 10, 1)      # will be Full
    open_slot = add_slot(mad1_viva, vikram, TODAY + 4 * DAY, 11, 3)
    add_slot(mad1_viva, vikram, TODAY + 5 * DAY, 14, 2)
    add_booking(arjun, full_slot)                         # the full slot
    add_booking(rahul, open_slot, status="Cancelled")     # cancelled booking (history)
    add_booking(meera, open_slot)

    # Closed: booking is over, the viva happened yesterday, evaluations pending
    pdsa_practical = add_exam(pdsa, "PDSA Practical", "Practical", "Closed",
                              (NOW - 12 * DAY, NOW - 9 * DAY), (NOW - 8 * DAY, NOW - 2 * DAY),
                              [vikram], [("Correctness", 60), ("Efficiency", 40)], duration=30)
    pdsa_slot = add_slot(pdsa_practical, vikram, TODAY - DAY, 9, 2)
    add_booking(rahul, pdsa_slot)
    add_booking(meera, pdsa_slot)

    # Completed: results published, with one finished evaluation
    mad1_quiz = add_exam(mad1, "MAD1 Oral Assessment", "Assessment", "Completed",
                         (NOW - 25 * DAY, NOW - 22 * DAY), (NOW - 21 * DAY, NOW - 15 * DAY),
                         [asha], [("Theory", 50), ("Application", 50)], duration=20)
    quiz_slot = add_slot(mad1_quiz, asha, TODAY - 14 * DAY, 15, 2)
    done = add_booking(arjun, quiz_slot, status="Completed")
    quiz_slot.status = "Completed"  # booking closed and its only student was evaluated

    db.session.flush()  # give every row its id before linking the evaluation
    theory, application = mad1_quiz.rubrics
    evaluation = Evaluation(booking=done, total_marks=82, remarks="Clear explanations; revise ORM joins.",
                            evaluated_at=NOW - 13 * DAY)
    # total_marks above = 44 + 38
    evaluation.scores.append(RubricScore(rubric=theory, marks=44))
    evaluation.scores.append(RubricScore(rubric=application, marks=38))
    db.session.add(evaluation)
    db.session.commit()


def main():
    with app.app_context():
        if "--reset" in sys.argv:
            db.drop_all()
            db.create_all()
            seed_admin()
        elif User.query.filter(User.role != "admin").count() > 0:
            print("The database already has users. Run  python seed_demo.py --reset  "
                  "to wipe it and load the demo data.")
            return
        seed()
        print("Demo data loaded. Logins:")
        print("  admin@emp.com  / admin123")
        print("  asha@emp.com, vikram@emp.com (approved), neha@emp.com (pending) / examiner123")
        print("  arjun@emp.com, meera@emp.com, rahul@emp.com / student123")


if __name__ == "__main__":
    main()
