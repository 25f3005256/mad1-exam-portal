# Examination Management Portal (EMP)

MAD-1 project (IIT Madras BS, Modern Application Development I).

EMP is a web portal for running practical exams such as vivas, project demos and assessments.
It has three roles:

- **Admin** manages courses, examinations, rubrics and examiners, controls exam timelines,
  and can view, search and reschedule everything.
- **Examiner** registers, waits for admin approval, creates exam slots, and evaluates the
  students who booked them using the exam's rubric.
- **Student** registers, browses exams, books and cancels slots, and views published results.

## Tech stack

- Back-end: Flask, Flask-SQLAlchemy, Flask-Login, Werkzeug
- Front-end: Jinja2 templates, HTML, CSS, Bootstrap 5 (CDN)
- Database: SQLite (tables are created automatically on first run)

## Setup and run (Windows)

You need Python 3.10 or later.

```powershell
# 1. Clone the repository and enter it
git clone <repo-url>
cd mad1-exam-portal

# 2. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python app.py
```

Then open http://127.0.0.1:5000 in your browser.

The SQLite database (`instance/emp.db`) and the admin account are created automatically
on the first run. To start fresh, stop the app and delete `instance/emp.db`.

## Demo data (optional)

To try every feature quickly, load demo data. It has an exam in every status, with time
windows set around the current time:

```powershell
python seed_demo.py           # on a fresh database
python seed_demo.py --reset   # wipes the existing database first
```

## Demo logins

| Role     | Email          | Password    | Notes                         |
|----------|----------------|-------------|-------------------------------|
| Admin    | admin@emp.com  | admin123    | Always created on startup     |
| Examiner | asha@emp.com   | examiner123 | Approved (demo data)          |
| Examiner | vikram@emp.com | examiner123 | Approved (demo data)          |
| Examiner | neha@emp.com   | examiner123 | Pending approval (demo data)  |
| Student  | arjun@emp.com  | student123  | Has a published result        |
| Student  | meera@emp.com  | student123  | Has active bookings           |
| Student  | rahul@emp.com  | student123  | Has a cancelled booking       |

Without demo data, examiners and students register through the app. Examiner accounts must
be approved by the admin before they can use the dashboard.
