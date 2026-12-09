"""
Helpers shared by all blueprints: role-based access control and small validators.
"""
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
