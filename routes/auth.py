"""
Authentication: login, registration (student/examiner only), logout,
and the waiting page for examiners who are not approved.
"""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from models import ExaminerProfile, User, db
from routes.utils import dashboard_url, examiner_approved, is_valid_email

auth = Blueprint("auth", __name__)

# Roles a visitor may pick on the register form (admin is never allowed)
REGISTER_ROLES = ["student", "examiner"]


@auth.route("/")
def index():
    """Home: send logged-in users to their dashboard, everyone else to login."""
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))
    return redirect(url_for("auth.login"))


@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "danger")
            return render_template("auth/login.html", form=request.form)

        user = User.query.filter_by(email=email).first()
        # Same message for "no such user" and "wrong password", so we don't reveal which emails exist
        if user is None or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", form=request.form)

        login_user(user)
        flash(f"Welcome, {user.name}!", "success")
        # Examiners who are not approved go to the waiting page instead
        if user.role == "examiner" and not examiner_approved(user):
            return redirect(url_for("auth.pending"))
        return redirect(dashboard_url(user))

    return render_template("auth/login.html", form={})


def validate_registration(form):
    """Return a list of error messages for the register form (empty list = valid)."""
    errors = []
    name = form.get("name", "").strip()
    email = form.get("email", "").strip().lower()
    password = form.get("password", "")
    confirm = form.get("confirm_password", "")
    role = form.get("role", "")

    if not name or not email or not password or not role:
        errors.append("Name, email, password and role are required.")
    if email and not is_valid_email(email):
        errors.append("Please enter a valid email address.")
    if password and len(password) < 6:
        errors.append("Password must be at least 6 characters.")
    if password != confirm:
        errors.append("Passwords do not match.")
    if role and role not in REGISTER_ROLES:
        errors.append("You can register only as a student or an examiner.")
    if role == "examiner" and not form.get("department", "").strip():
        errors.append("Department is required for examiners.")
    if email and User.query.filter_by(email=email).first():
        errors.append("An account with this email already exists.")
    return errors


@auth.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))

    if request.method == "POST":
        errors = validate_registration(request.form)
        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template("auth/register.html", form=request.form)

        user = User(
            name=request.form["name"].strip(),
            email=request.form["email"].strip().lower(),
            phone=request.form.get("phone", "").strip(),
            role=request.form["role"],
        )
        user.set_password(request.form["password"])
        db.session.add(user)

        if user.role == "examiner":
            # New examiners must wait for the admin to approve them
            user.examiner_profile = ExaminerProfile(
                department=request.form.get("department", "").strip(),
                contact=request.form.get("contact", "").strip(),
                status="Pending",
            )

        db.session.commit()
        if user.role == "examiner":
            flash("Registered! Your examiner account is waiting for admin approval.", "info")
        else:
            flash("Registered successfully. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form={})


@auth.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))


@auth.route("/pending")
@login_required
def pending():
    """Shown to examiners whose account is Pending or Deactivated."""
    if current_user.role != "examiner" or examiner_approved(current_user):
        return redirect(dashboard_url(current_user))
    status = current_user.examiner_profile.status if current_user.examiner_profile else "Pending"
    return render_template("auth/pending.html", status=status)
