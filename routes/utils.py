"""
Helpers shared by all blueprints: role-based access control, small validators,
form-value parsers and date formatting for templates.
"""
from datetime import datetime
from functools import wraps

from flask import flash, redirect, url_for
from flask_login import current_user, login_required


def dashboard_url(user):
    """URL of the dashboard that belongs to this user's role."""
    if user.role == "admin":
        return url_for("admin.dashboard")
    if user.role == "examiner":
        return url_for("examiner.dashboard")
    return url_for("student.dashboard")


def examiner_approved(user):
    """True if the user is an examiner whose profile has been approved by the admin."""
    profile = user.examiner_profile
    return profile is not None and profile.status == "Approved"


def role_required(*roles):
    """
    Decorator for routes. Usage:  @role_required("admin")

    1. Not logged in            -> login page (done by @login_required)
    2. Logged in, wrong role    -> flash a message and go to the user's own dashboard
    3. Examiner not 'Approved'  -> the pending/deactivated page
    4. Otherwise                -> run the route
    """
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role not in roles:
                flash("You do not have access to that page.", "danger")
                return redirect(dashboard_url(current_user))
            if current_user.role == "examiner" and not examiner_approved(current_user):
                return redirect(url_for("auth.pending"))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def is_valid_email(email):
    """Very small email check: something@something.something"""
    if "@" not in email or " " in email:
        return False
    local, _, domain = email.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".") and not domain.endswith(".")


# ---------------------------------------------------------------------------
# Form parsers: turn the text a form sends into Python values.
# Each returns None when the text is empty or invalid, so callers just check for None.
# ---------------------------------------------------------------------------
def parse_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse_datetime(value):
    """From <input type="datetime-local">, e.g. '2026-12-10T14:30'."""
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%dT%H:%M")
    except (AttributeError, ValueError):
        return None


def parse_date(value):
    """From <input type="date">, e.g. '2026-12-10'."""
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (AttributeError, ValueError):
        return None


def parse_time(value):
    """From <input type="time">, e.g. '14:30'."""
    try:
        return datetime.strptime(value.strip(), "%H:%M").time()
    except (AttributeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Template filters (registered in app.py), e.g. {{ exam.booking_end | dt }}
# ---------------------------------------------------------------------------
def format_datetime(value):
    return value.strftime("%d %b %Y, %H:%M") if value else ""


def format_date(value):
    return value.strftime("%d %b %Y") if value else ""


def format_time(value):
    return value.strftime("%H:%M") if value else ""


def input_datetime(value):
    """Value for a datetime-local input box."""
    return value.strftime("%Y-%m-%dT%H:%M") if value else ""
