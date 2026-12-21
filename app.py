import math
import os
import random
import re
import sqlite3
from functools import wraps

from flask import (Flask, flash, g, get_flashed_messages, redirect,
                   render_template, request, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "db.sqlite")

# Teachers must enter this code when registering (so students cannot make teacher accounts)
TEACHER_CODE = "TEACH-2026"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")

# ---------------------------------------------------------------------------
# Grading rules
# ---------------------------------------------------------------------------
GRADE_SCALE = [(90, "A+"), (80, "A"), (70, "B"), (60, "C"), (50, "D"), (40, "E"), (0, "F")]
GRADE_ORDER = [grade for _, grade in GRADE_SCALE]
PASS_PERCENT = 40
DEFAULT_SUBJECTS = ["Mathematics", "Programming", "Database Systems", "Web Technology", "English"]


def grade_for(percentage):
    for limit, grade in GRADE_SCALE:
        if percentage >= limit:
            return grade
    return "F"


def summarize(subjects):
    """subjects = [(name, marks, max_marks), ...] -> total, max_total, average, percentage, grade"""
    total = sum(m for _, m, _ in subjects)
    max_total = sum(x for _, _, x in subjects)
    average = total / len(subjects)
    percentage = round(total / max_total * 100, 2)
    return round(total, 2), round(max_total, 2), round(average, 2), percentage, grade_for(percentage)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    role          TEXT NOT NULL CHECK (role IN ('student', 'teacher')),
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    phone         TEXT,
    roll_no       TEXT,
    course        TEXT,
    department    TEXT,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX idx_users_roll ON users(roll_no) WHERE roll_no IS NOT NULL;

CREATE TABLE results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    teacher_id  INTEGER NOT NULL REFERENCES users(id),
    exam        TEXT NOT NULL,
    total       REAL NOT NULL,
    max_total   REAL NOT NULL,
    average     REAL NOT NULL,
    percentage  REAL NOT NULL,
    grade       TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (student_id, exam)
);

CREATE TABLE subject_marks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id  INTEGER NOT NULL REFERENCES results(id) ON DELETE CASCADE,
    subject    TEXT NOT NULL,
    marks      REAL NOT NULL,
    max_marks  REAL NOT NULL
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def save_result(db, student_id, teacher_id, exam, subjects):
    """Insert a result + its subject rows. Total, average, % and grade are calculated here."""
    total, max_total, average, percentage, grade = summarize(subjects)
    cur = db.execute(
        "INSERT INTO results (student_id, teacher_id, exam, total, max_total, average, percentage, grade) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (student_id, teacher_id, exam, total, max_total, average, percentage, grade),
    )
    db.executemany(
        "INSERT INTO subject_marks (result_id, subject, marks, max_marks) VALUES (?, ?, ?, ?)",
        [(cur.lastrowid, name, marks, mx) for name, marks, mx in subjects],
    )
    return total, max_total, average, percentage, grade


def seed_demo_data(conn):
    cur = conn.execute(
        "INSERT INTO users (role, name, email, password_hash, phone, department) VALUES (?, ?, ?, ?, ?, ?)",
        ("teacher", "Prof. Anita Rao", "teacher@example.com",
         generate_password_hash("teacher123"), "9876543210", "Computer Applications"),
    )
    teacher_id = cur.lastrowid

    students = [
        ("Asha Patil", "asha@example.com", "BCA001", 86),
        ("Rohan Kulkarni", "rohan@example.com", "BCA002", 73),
        ("Meera Shetty", "meera@example.com", "BCA003", 92),
        ("Kiran Naik", "kiran@example.com", "BCA004", 57),
        ("Sneha Joshi", "sneha@example.com", "BCA005", 66),
    ]
    rng = random.Random(7)
    for name, email, roll, level in students:
        cur = conn.execute(
            "INSERT INTO users (role, name, email, password_hash, roll_no, course) VALUES (?, ?, ?, ?, ?, ?)",
            ("student", name, email, generate_password_hash("student123"), roll, "BCA"),
        )
        for exam, shift in (("Unit Test 1", -4), ("Unit Test 2", 0), ("Mid Term", 3)):
            subjects = [
                (subject, float(min(100, max(20, level + shift + rng.randint(-10, 10)))), 100.0)
                for subject in DEFAULT_SUBJECTS
            ]
            save_result(conn, cur.lastrowid, teacher_id, exam, subjects)


def init_db():
    """If db.sqlite exists, delete it. Then create a brand-new database with demo data."""
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        print("Existing db.sqlite deleted.")
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    seed_demo_data(conn)
    conn.commit()
    conn.close()
    print("New db.sqlite created with demo data.")


# ---------------------------------------------------------------------------
# Shared layout (head, navbar, scripts) injected into every template
# ---------------------------------------------------------------------------
HEAD_HTML = """
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css" rel="stylesheet">
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
  :root { --primary:#4f46e5; --accent:#06b6d4; }
  body { font-family:"Poppins",system-ui,sans-serif; color:#1f2347; min-height:100vh;
         background:linear-gradient(180deg,#eef2ff,#e0e7ff 60%,#f5f3ff) fixed; }
  .app-nav { background:linear-gradient(135deg,#312e81,#4f46e5 60%,#06b6d4); box-shadow:0 6px 20px rgba(49,46,129,.3); }
  .app-nav .navbar-brand { letter-spacing:.02em; }
  .app-nav .nav-link { color:rgba(255,255,255,.88)!important; border-radius:50px; padding:.45rem 1rem!important; transition:all .25s; }
  .app-nav .nav-link:hover, .app-nav .nav-link.active { background:rgba(255,255,255,.2); color:#fff!important; }
  .app-nav form .nav-link { border:0; background:transparent; }
  .user-chip { color:#fff; font-size:.85rem; padding:.3rem .8rem; background:rgba(255,255,255,.15); border-radius:50px; display:inline-block; }
  .card-x { border:0; border-radius:18px; background:#fff; box-shadow:0 10px 30px rgba(79,70,229,.12); animation:rise .6s ease both; }
  @keyframes rise { from { opacity:0; transform:translateY(22px); } to { opacity:1; transform:none; } }
  @keyframes rowIn { from { opacity:0; transform:translateX(-16px); } to { opacity:1; transform:none; } }
  @keyframes bob { 0%,100% { transform:translateY(0); } 50% { transform:translateY(-6px); } }
  .btn-brand { background:linear-gradient(135deg,#4f46e5,#6366f1); color:#fff; border:0; border-radius:12px; font-weight:600;
               padding:.6rem 1.3rem; transition:transform .25s, box-shadow .25s; }
  .btn-brand:hover { color:#fff; transform:translateY(-2px); box-shadow:0 10px 22px rgba(79,70,229,.4); }
  .page-title { font-weight:700; color:#312e81; }
  .form-control, .form-select { border-radius:10px; border:1px solid #d7dbf5; }
  .form-control:focus, .form-select:focus { border-color:var(--primary); box-shadow:0 0 0 .2rem rgba(79,70,229,.18); }
  .icon-circle { width:64px; height:64px; border-radius:50%; margin:auto; display:flex; align-items:center; justify-content:center;
                 font-size:1.8rem; color:#fff; background:linear-gradient(135deg,#4f46e5,#06b6d4);
                 box-shadow:0 8px 20px rgba(79,70,229,.35); animation:bob 3s ease-in-out infinite; }
  .icon-circle.teal { background:linear-gradient(135deg,#0d9488,#06b6d4); }
  .avatar { width:92px; height:92px; border-radius:50%; display:flex; align-items:center; justify-content:center;
            font-size:2.3rem; font-weight:700; color:#fff; background:linear-gradient(135deg,#4f46e5,#06b6d4);
            box-shadow:0 10px 24px rgba(79,70,229,.35); }
  .grade-pill { display:inline-flex; align-items:center; justify-content:center; min-width:46px; height:46px; padding:0 .6rem;
                border-radius:14px; font-weight:800; font-size:1.2rem; color:#fff; }
  .grade-pill.success { background:#10b981; } .grade-pill.primary { background:#4f46e5; } .grade-pill.info { background:#06b6d4; }
  .grade-pill.warning { background:#f59e0b; } .grade-pill.secondary { background:#64748b; } .grade-pill.danger { background:#ef4444; }
  .flash-wrap .alert { border-radius:12px; }
</style>
"""

NAV_HTML = """
{% macro item(endpoint_name, icon, label) %}
<li class="nav-item">
  <a class="nav-link {% if endpoint == endpoint_name %}active{% endif %}" href="{{ url_for(endpoint_name) }}">
    <i class="bi bi-{{ icon }} me-1"></i>{{ label }}
  </a>
</li>
{% endmacro %}
<nav class="navbar navbar-expand-lg navbar-dark app-nav sticky-top">
  <div class="container">
    <a class="navbar-brand fw-bold" href="{{ url_for('index') }}"><i class="bi bi-mortarboard-fill me-2"></i>MarksHub</a>
    <button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#appNav" aria-label="Menu">
      <span class="navbar-toggler-icon"></span>
    </button>
    <div class="collapse navbar-collapse" id="appNav">
      <ul class="navbar-nav ms-auto align-items-lg-center gap-lg-1">
        {{ item('index', 'house-door-fill', 'Home') }}
        {% if user %}
          {{ item('dashboard', 'graph-up-arrow', 'Dashboard') }}
          {% if user['role'] == 'teacher' %}
            {{ item('add_marks', 'journal-plus', 'Add Marks') }}
            {{ item('view_marks', 'table', 'View Marks') }}
          {% else %}
            {{ item('view_marks', 'journal-text', 'My Marks') }}
          {% endif %}
          {{ item('profile', 'person-circle', 'Profile') }}
          <li class="nav-item d-none d-lg-block ms-lg-2">
            <span class="user-chip"><i class="bi bi-person-fill me-1"></i>{{ user['name'] }}
              <span class="badge bg-light text-dark ms-1">{{ user['role']|capitalize }}</span></span>
          </li>
          <li class="nav-item">
            <form method="post" action="{{ url_for('logout') }}">
              <button class="nav-link btn" type="submit"><i class="bi bi-box-arrow-right me-1"></i>Logout</button>
            </form>
          </li>
        {% else %}
          {{ item('student_login', 'person-fill', 'Student Login') }}
          {{ item('teacher_login', 'person-workspace', 'Teacher Login') }}
          {{ item('register', 'person-plus-fill', 'Register') }}
        {% endif %}
      </ul>
    </div>
  </div>
</nav>
<div class="container mt-3 flash-wrap">
  {% for category, message in messages %}
    <div class="alert alert-{{ category }} alert-dismissible fade show shadow-sm" role="alert">
      {{ message }}
      <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
    </div>
  {% endfor %}
</div>
"""

SCRIPTS_HTML = '<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>'

NAV_TEMPLATE = app.jinja_env.from_string(NAV_HTML)


@app.context_processor
def inject_layout():
    user = g.get("user")
    return {
        "user": user,
        "layout_head": Markup(HEAD_HTML),
        "layout_scripts": Markup(SCRIPTS_HTML),
        "layout_nav": Markup(NAV_TEMPLATE.render(
            user=user,
            endpoint=request.endpoint,
            messages=get_flashed_messages(with_categories=True),
        )),
    }


@app.template_filter("num")
def num_filter(value):
    try:
        return f"{round(float(value), 2):g}"
    except (TypeError, ValueError):
        return value


@app.template_filter("grade_color")
def grade_color(grade):
    return {"A+": "success", "A": "success", "B": "primary", "C": "info",
            "D": "warning", "E": "secondary", "F": "danger"}.get(grade, "secondary")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
@app.before_request
def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if g.user is None:
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("student_login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("teacher_login" if role == "teacher" else "student_login"))
            if g.user["role"] != role:
                flash(f"That page is only available to {role}s.", "danger")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def valid_email(value):
    return re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value) is not None


def valid_phone(value):
    return re.match(r"^[0-9+\-\s]{7,15}$", value) is not None


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    db = get_db()
    stats = {
        "students": db.execute("SELECT COUNT(*) FROM users WHERE role = 'student'").fetchone()[0],
        "teachers": db.execute("SELECT COUNT(*) FROM users WHERE role = 'teacher'").fetchone()[0],
        "results": db.execute("SELECT COUNT(*) FROM results").fetchone()[0],
    }
    return render_template("index.html", stats=stats)


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("dashboard"))
    form = {}
    if request.method == "POST":
        form = request.form
        role = form.get("role", "student")
        name = form.get("name", "").strip()
        email = form.get("email", "").strip().lower()
        phone = form.get("phone", "").strip()
        password = form.get("password", "")
        confirm = form.get("confirm", "")
        roll_no = form.get("roll_no", "").strip().upper()
        course = form.get("course", "").strip()
        department = form.get("department", "").strip()
        code = form.get("access_code", "").strip()
        db = get_db()

        error = None
        if role not in ("student", "teacher"):
            error = "Please choose a valid account type."
        elif not name:
            error = "Full name is required."
        elif not valid_email(email):
            error = "Please enter a valid email address."
        elif phone and not valid_phone(phone):
            error = "Please enter a valid phone number."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif password != confirm:
            error = "Passwords do not match."
        elif role == "student" and (not roll_no or not course):
            error = "Roll number and course are required for students."
        elif role == "teacher" and not department:
            error = "Department is required for teachers."
        elif role == "teacher" and code != TEACHER_CODE:
            error = "Invalid teacher access code."
        elif db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            error = "That email is already registered."
        elif role == "student" and db.execute("SELECT 1 FROM users WHERE roll_no = ?", (roll_no,)).fetchone():
            error = "That roll number is already registered."

        if error:
            flash(error, "danger")
        else:
            try:
                db.execute(
                    "INSERT INTO users (role, name, email, password_hash, phone, roll_no, course, department) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (role, name, email, generate_password_hash(password), phone or None,
                     roll_no if role == "student" else None,
                     course if role == "student" else None,
                     department if role == "teacher" else None),
                )
                db.commit()
                flash("Account created! Please log in.", "success")
                return redirect(url_for("teacher_login" if role == "teacher" else "student_login"))
            except sqlite3.IntegrityError:
                flash("That email or roll number is already registered.", "danger")
    return render_template("student_teacher_register.html", form=form)


def handle_login(role, template):
    if g.user:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE email = ? AND role = ?", (email, role)
        ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("dashboard"))
        flash(f"Invalid email or password for a {role} account.", "danger")
    return render_template(template)


@app.route("/student/login", methods=["GET", "POST"])
def student_login():
    return handle_login("student", "student_login.html")


@app.route("/teacher/login", methods=["GET", "POST"])
def teacher_login():
    return handle_login("teacher", "teacher_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
def student_analytics(db, student_id):
    results = db.execute(
        "SELECT id, exam, total, max_total, average, percentage, grade "
        "FROM results WHERE student_id = ? ORDER BY id", (student_id,)
    ).fetchall()
    if not results:
        return {"has_data": False, "stats": {"exams": 0, "avg_pct": 0, "best": 0, "latest_grade": "-"}}

    pcts = [r["percentage"] for r in results]
    subjects = db.execute(
        "SELECT sm.subject, ROUND(AVG(sm.marks * 100.0 / sm.max_marks), 1) AS pct "
        "FROM subject_marks sm JOIN results r ON r.id = sm.result_id "
        "WHERE r.student_id = ? GROUP BY sm.subject ORDER BY sm.subject", (student_id,)
    ).fetchall()
    latest = results[-1]
    latest_rows = db.execute(
        "SELECT subject, marks, max_marks FROM subject_marks WHERE result_id = ? ORDER BY id", (latest["id"],)
    ).fetchall()
    return {
        "has_data": True,
        "stats": {"exams": len(results), "avg_pct": round(sum(pcts) / len(pcts), 1),
                  "best": round(max(pcts), 1), "latest_grade": latest["grade"]},
        "trend": {"labels": [r["exam"] for r in results], "values": pcts},
        "subjects": {"labels": [s["subject"] for s in subjects], "values": [s["pct"] for s in subjects]},
        "latest": {
            "exam": latest["exam"], "grade": latest["grade"], "percentage": latest["percentage"],
            "total": latest["total"], "max_total": latest["max_total"], "average": latest["average"],
            "subjects": [{"subject": s["subject"], "marks": s["marks"], "max_marks": s["max_marks"],
                          "pct": round(s["marks"] / s["max_marks"] * 100, 1)} for s in latest_rows],
        },
    }


def teacher_analytics(db):
    students = db.execute("SELECT COUNT(*) FROM users WHERE role = 'student'").fetchone()[0]
    total_results = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
    if total_results == 0:
        return {"has_data": False,
                "stats": {"students": students, "results": 0, "avg_pct": 0, "pass_rate": 0}}

    avg_pct = db.execute("SELECT ROUND(AVG(percentage), 1) FROM results").fetchone()[0] or 0
    pass_rate = db.execute(
        "SELECT ROUND(100.0 * SUM(CASE WHEN percentage >= ? THEN 1 ELSE 0 END) / COUNT(*), 1) FROM results",
        (PASS_PERCENT,)
    ).fetchone()[0] or 0
    subjects = db.execute(
        "SELECT subject, ROUND(AVG(marks * 100.0 / max_marks), 1) AS pct "
        "FROM subject_marks GROUP BY subject ORDER BY subject"
    ).fetchall()
    grade_counts = {r["grade"]: r["n"] for r in db.execute(
        "SELECT grade, COUNT(*) AS n FROM results GROUP BY grade")}
    exams = db.execute(
        "SELECT exam, ROUND(AVG(percentage), 1) AS pct FROM results GROUP BY exam ORDER BY MIN(id)"
    ).fetchall()
    top = db.execute(
        "SELECT u.name, u.roll_no, ROUND(AVG(r.percentage), 1) AS avg_pct, COUNT(*) AS exams "
        "FROM results r JOIN users u ON u.id = r.student_id "
        "GROUP BY u.id ORDER BY avg_pct DESC LIMIT 5"
    ).fetchall()
    return {
        "has_data": True,
        "stats": {"students": students, "results": total_results, "avg_pct": avg_pct, "pass_rate": pass_rate},
        "subjects": {"labels": [s["subject"] for s in subjects], "values": [s["pct"] for s in subjects]},
        "grades": {"labels": GRADE_ORDER, "values": [grade_counts.get(gr, 0) for gr in GRADE_ORDER]},
        "exams": {"labels": [e["exam"] for e in exams], "values": [e["pct"] for e in exams]},
        "top": [dict(t) for t in top],
    }


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    if g.user["role"] == "teacher":
        data = teacher_analytics(db)
    else:
        data = student_analytics(db, g.user["id"])
    return render_template("dashboard.html", data=data)


# ---------------------------------------------------------------------------
# Marks
# ---------------------------------------------------------------------------
def fetch_results(db, student_id=None, q=""):
    sql = ("SELECT r.*, s.name AS student_name, s.roll_no, t.name AS teacher_name "
           "FROM results r JOIN users s ON s.id = r.student_id JOIN users t ON t.id = r.teacher_id WHERE 1 = 1")
    params = []
    if student_id:
        sql += " AND r.student_id = ?"
        params.append(student_id)
    if q:
        sql += " AND (r.exam LIKE ? OR s.name LIKE ? OR s.roll_no LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY r.id DESC"

    results = []
    for row in db.execute(sql, params).fetchall():
        item = dict(row)
        item["subjects"] = db.execute(
            "SELECT subject, marks, max_marks FROM subject_marks WHERE result_id = ? ORDER BY id", (row["id"],)
        ).fetchall()
        results.append(item)
    return results


@app.route("/marks")
@login_required
def view_marks():
    db = get_db()
    if g.user["role"] == "student":
        results = fetch_results(db, student_id=g.user["id"])
        return render_template("view_marks.html", results=results, students=[], q="", selected=None)

    q = request.args.get("q", "").strip()
    selected = request.args.get("student", type=int)
    results = fetch_results(db, student_id=selected, q=q)
    students = db.execute(
        "SELECT id, name, roll_no FROM users WHERE role = 'student' ORDER BY name").fetchall()
    return render_template("view_marks.html", results=results, students=students, q=q, selected=selected)


def parse_subjects(rows):
    if not rows:
        return None, "Add at least one subject."
    parsed, seen = [], set()
    for row in rows:
        name = (row.get("subject") or "").strip()
        if not name:
            return None, "Every subject needs a name."
        if len(name) > 40:
            return None, "Subject names must be 40 characters or fewer."
        if name.lower() in seen:
            return None, f"Subject '{name}' is entered twice."
        seen.add(name.lower())
        try:
            marks = float(row.get("marks"))
            max_marks = float(row.get("max_marks"))
        except (TypeError, ValueError):
            return None, f"Please enter valid numbers for {name}."
        if not (math.isfinite(marks) and math.isfinite(max_marks)):
            return None, f"Please enter valid numbers for {name}."
        if not 0 < max_marks <= 1000:
            return None, f"'Out of' for {name} must be between 1 and 1000."
        if not 0 <= marks <= max_marks:
            return None, f"Marks for {name} must be between 0 and {max_marks:g}."
        parsed.append((name, marks, max_marks))
    return parsed, None


@app.route("/marks/add", methods=["GET", "POST"])
@role_required("teacher")
def add_marks():
    db = get_db()
    students = db.execute(
        "SELECT id, name, roll_no FROM users WHERE role = 'student' ORDER BY name").fetchall()
    rows = [{"subject": s, "marks": "", "max_marks": 100} for s in DEFAULT_SUBJECTS]
    form = {}

    if request.method == "POST":
        form = request.form
        posted = list(zip(form.getlist("subject"), form.getlist("marks"), form.getlist("max_marks")))
        if posted:
            rows = [{"subject": s, "marks": m, "max_marks": x} for s, m, x in posted]

        student_id = form.get("student_id", type=int)
        exam = form.get("exam", "").strip()
        parsed, error = parse_subjects(rows)

        student = db.execute(
            "SELECT id, name FROM users WHERE id = ? AND role = 'student'", (student_id,)).fetchone() \
            if student_id else None
        if error is None and student is None:
            error = "Please choose a student."
        elif error is None and not exam:
            error = "Please enter the exam name."
        elif error is None and len(exam) > 60:
            error = "Exam name must be 60 characters or fewer."

        if error:
            flash(error, "danger")
        else:
            try:
                total, max_total, average, percentage, grade = save_result(
                    db, student["id"], g.user["id"], exam, parsed)
                db.commit()
                flash(f"Saved {exam} for {student['name']}: total {total:g}/{max_total:g}, "
                      f"average {average:g}, {percentage:g}%, grade {grade}.", "success")
                return redirect(url_for("view_marks", student=student["id"]))
            except sqlite3.IntegrityError:
                db.rollback()
                flash(f"{student['name']} already has marks for '{exam}'. Delete them first to re-enter.", "warning")

    return render_template("add_marks.html", students=students, rows=rows, form=form, scale=GRADE_SCALE)


@app.route("/marks/delete/<int:result_id>", methods=["POST"])
@role_required("teacher")
def delete_result(result_id):
    db = get_db()
    db.execute("DELETE FROM subject_marks WHERE result_id = ?", (result_id,))
    cur = db.execute("DELETE FROM results WHERE id = ?", (result_id,))
    db.commit()
    flash("Result deleted." if cur.rowcount else "Result not found.", "success" if cur.rowcount else "warning")
    return redirect(url_for("view_marks"))


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    user = g.user

    if request.method == "POST":
        action = request.form.get("action")

        if action == "profile":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            extra = request.form.get("course" if user["role"] == "student" else "department", "").strip()

            if not name:
                flash("Name is required.", "danger")
            elif not valid_email(email):
                flash("Please enter a valid email address.", "danger")
            elif phone and not valid_phone(phone):
                flash("Please enter a valid phone number.", "danger")
            elif not extra:
                flash("Course / department is required.", "danger")
            elif db.execute("SELECT 1 FROM users WHERE email = ? AND id <> ?", (email, user["id"])).fetchone():
                flash("That email is used by another account.", "warning")
            else:
                column = "course" if user["role"] == "student" else "department"
                db.execute(f"UPDATE users SET name = ?, email = ?, phone = ?, {column} = ? WHERE id = ?",
                           (name, email, phone or None, extra, user["id"]))
                db.commit()
                flash("Profile updated successfully.", "success")

        elif action == "password":
            current = request.form.get("current", "")
            new = request.form.get("new", "")
            confirm = request.form.get("confirm", "")
            if not check_password_hash(user["password_hash"], current):
                flash("Current password is incorrect.", "danger")
            elif len(new) < 6:
                flash("New password must be at least 6 characters.", "danger")
            elif new != confirm:
                flash("New passwords do not match.", "danger")
            else:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                           (generate_password_hash(new), user["id"]))
                db.commit()
                flash("Password changed successfully.", "success")
        return redirect(url_for("profile"))

    if user["role"] == "student":
        row = db.execute("SELECT COUNT(*) AS n, ROUND(AVG(percentage), 1) AS avg FROM results WHERE student_id = ?",
                         (user["id"],)).fetchone()
        summary = {"exams": row["n"], "avg": row["avg"] or 0}
    else:
        summary = {
            "recorded": db.execute("SELECT COUNT(*) FROM results WHERE teacher_id = ?", (user["id"],)).fetchone()[0],
            "students": db.execute("SELECT COUNT(*) FROM users WHERE role = 'student'").fetchone()[0],
        }
    return render_template("profile.html", summary=summary)


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    init_db()                                   # delete db.sqlite if it exists, then regenerate it
    app.run(debug=True, use_reloader=False)     # reloader off => the DB is rebuilt once per run