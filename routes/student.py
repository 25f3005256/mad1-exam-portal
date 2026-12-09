"""Student pages. Only the dashboard placeholder exists for now (built fully in Step 6)."""
from flask import Blueprint, render_template

from routes.utils import role_required

student = Blueprint("student", __name__, url_prefix="/student")


@student.route("/dashboard")
@role_required("student")
def dashboard():
    return render_template("student/dashboard.html")
