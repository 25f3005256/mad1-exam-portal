"""
Entry point of the Examination Management Portal.

Run with:  python app.py   then open http://127.0.0.1:5000
"""
from flask import Flask
from flask_login import LoginManager

from models import User, db

app = Flask(__name__)

# --- Config -----------------------------------------------------------
app.config["SECRET_KEY"] = "emp-mad1-secret-key"  # signs the session cookie
# A relative SQLite path: Flask-SQLAlchemy puts the file in the instance/ folder
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///emp.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# --- Extensions --------------------------------------------------------------
db.init_app(app)

login_manager = LoginManager(app)
# Where @login_required sends users who are not logged in
login_manager.login_view = "auth.login"
login_manager.login_message_category = "warning"


@login_manager.user_loader
def load_user(user_id):
    """Flask-Login stores only the user id in the session; this turns it back into a User."""
    return db.session.get(User, int(user_id))


# --- Blueprints --------------------------------------------------------------
# Imported here (after db and login_manager exist) and attached to the app.
from routes.admin import admin  # noqa: E402
from routes.auth import auth  # noqa: E402
from routes.examiner import examiner  # noqa: E402
from routes.student import student  # noqa: E402

app.register_blueprint(auth)
app.register_blueprint(admin)
app.register_blueprint(examiner)
app.register_blueprint(student)

# --- Template filters ----------------------------------------------------------
# Lets templates write {{ exam.booking_end | dt }} instead of calling strftime
from routes.utils import format_date, format_datetime, format_time, input_datetime  # noqa: E402

app.jinja_env.filters["dt"] = format_datetime
app.jinja_env.filters["d"] = format_date
app.jinja_env.filters["t"] = format_time
app.jinja_env.filters["input_dt"] = input_datetime


# --- Database setup ----------------------------------------------------------
def seed_admin():
    """Create the single admin account if it does not exist yet."""
    if User.query.filter_by(email="admin@emp.com").first() is None:
        admin = User(name="Admin", email="admin@emp.com", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()


with app.app_context():
    db.create_all()  # builds every table from models.py (skips tables that already exist)
    seed_admin()


if __name__ == "__main__":
    app.run(debug=True)
