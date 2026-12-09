"""Admin pages. Only the dashboard placeholder exists for now (built fully in Step 4)."""
from flask import Blueprint, render_template

from routes.utils import role_required

admin = Blueprint("admin", __name__, url_prefix="/admin")


@admin.route("/dashboard")
@role_required("admin")
def dashboard():
    return render_template("admin/dashboard.html")
