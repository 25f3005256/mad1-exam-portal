"""Examiner pages. Only the dashboard placeholder exists for now (built fully in Step 5)."""
from flask import Blueprint, render_template

from routes.utils import role_required

examiner = Blueprint("examiner", __name__, url_prefix="/examiner")


@examiner.route("/dashboard")
@role_required("examiner")
def dashboard():
    return render_template("examiner/dashboard.html")
