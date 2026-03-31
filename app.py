import base64
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from deepface import DeepFace
except ImportError:
    DeepFace = None


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get(
    "FLASK_SECRET_KEY",
    "change-this-secret-key-in-production",
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "database.db"
STATIC_DIR = BASE_DIR / "static"
FACES_FOLDER = STATIC_DIR / "faces"
CAPTURE_FOLDER = STATIC_DIR / "captures"


def get_db_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def ensure_storage_folders() -> None:
    FACES_FOLDER.mkdir(parents=True, exist_ok=True)
    CAPTURE_FOLDER.mkdir(parents=True, exist_ok=True)


def get_table_columns(cursor: sqlite3.Cursor, table_name: str) -> set[str]:
    cursor.execute(f"PRAGMA table_info({table_name})")
    return {column[1] for column in cursor.fetchall()}


def ensure_faculty_account(
    cursor: sqlite3.Cursor,
    full_name: str,
    email: str,
    password: str,
) -> None:
    cursor.execute(
        """
        INSERT OR IGNORE INTO faculties (
            full_name,
            email,
            password_hash,
            created_at,
            active
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            full_name,
            email,
            generate_password_hash(password),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            1,
        ),
    )


def seed_default_faculty(cursor: sqlite3.Cursor) -> None:
    ensure_faculty_account(
        cursor,
        os.environ.get("DEFAULT_FACULTY_NAME", "Main Faculty"),
        os.environ.get("DEFAULT_FACULTY_EMAIL", "faculty@example.com"),
        os.environ.get("DEFAULT_FACULTY_PASSWORD", "faculty123"),
    )
    ensure_faculty_account(
        cursor,
        os.environ.get("DEMO_FACULTY_NAME", "Demo Faculty"),
        os.environ.get("DEMO_FACULTY_EMAIL", "demo.faculty@example.com"),
        os.environ.get("DEMO_FACULTY_PASSWORD", "demo123"),
    )


def init_db() -> None:
    ensure_storage_folders()

    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                class_name TEXT,
                roll_number TEXT,
                date_of_birth TEXT,
                other_details TEXT,
                image_path TEXT NOT NULL,
                created_by_faculty INTEGER,
                created_at TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                date TEXT,
                in_time TEXT,
                out_time TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS faculties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
            """
        )

        user_columns = get_table_columns(cursor, "users")
        if "image_path" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN image_path TEXT")
        if "class_name" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN class_name TEXT")
        if "roll_number" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN roll_number TEXT")
        if "date_of_birth" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN date_of_birth TEXT")
        if "other_details" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN other_details TEXT")
        if "created_by_faculty" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN created_by_faculty INTEGER")
        if "created_at" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN created_at TEXT")

        seed_default_faculty(cursor)
        connection.commit()


def save_user(
    name: str,
    class_name: str,
    roll_number: str,
    date_of_birth: str,
    other_details: str,
    image_path: str,
    created_by_faculty: int | None,
) -> None:
    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()
        user_columns = get_table_columns(cursor, "users")
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if "face_encoding" in user_columns:
            cursor.execute(
                """
                INSERT INTO users (
                    name,
                    class_name,
                    roll_number,
                    date_of_birth,
                    other_details,
                    face_encoding,
                    image_path,
                    created_by_faculty,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    class_name,
                    roll_number,
                    date_of_birth,
                    other_details,
                    "",
                    image_path,
                    created_by_faculty,
                    created_at,
                ),
            )
        else:
            cursor.execute(
                """
                INSERT INTO users (
                    name,
                    class_name,
                    roll_number,
                    date_of_birth,
                    other_details,
                    image_path,
                    created_by_faculty,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    class_name,
                    roll_number,
                    date_of_birth,
                    other_details,
                    image_path,
                    created_by_faculty,
                    created_at,
                ),
            )

        connection.commit()


def get_all_users() -> list[sqlite3.Row]:
    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()
        cursor.execute(
            """
            SELECT id, name, class_name, roll_number, date_of_birth, image_path
            FROM users
            WHERE image_path IS NOT NULL
            """
        )
        return cursor.fetchall()


def get_faculty_by_email(email: str) -> sqlite3.Row | None:
    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()
        cursor.execute(
            """
            SELECT id, full_name, email, password_hash, active
            FROM faculties
            WHERE email = ?
            """,
            (email,),
        )
        return cursor.fetchone()


def save_uploaded_image(uploaded_image) -> str:
    ensure_storage_folders()
    file_extension = Path(uploaded_image.filename or "").suffix.lower() or ".jpg"
    unique_filename = f"{uuid.uuid4().hex}{file_extension}"
    file_path = FACES_FOLDER / unique_filename
    uploaded_image.save(file_path)
    return f"static/faces/{unique_filename}"


def save_captured_image(image_data: str) -> Path | None:
    if not image_data:
        return None

    encoded_image = image_data
    if "," in image_data:
        _, encoded_image = image_data.split(",", 1)

    try:
        image_bytes = base64.b64decode(encoded_image)
    except Exception:
        return None

    ensure_storage_folders()
    file_path = CAPTURE_FOLDER / f"{uuid.uuid4().hex}.jpg"
    file_path.write_bytes(image_bytes)
    return file_path


def mark_attendance(user_id: int) -> str:
    current_datetime = datetime.now()
    current_date = current_datetime.strftime("%Y-%m-%d")
    current_time = current_datetime.strftime("%H:%M:%S")

    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()
        cursor.execute(
            """
            SELECT id, in_time, out_time
            FROM attendance
            WHERE user_id = ? AND date = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id, current_date),
        )
        attendance_record = cursor.fetchone()

        if attendance_record is None or attendance_record["out_time"]:
            cursor.execute(
                """
                INSERT INTO attendance (user_id, date, in_time, out_time)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, current_date, current_time, None),
            )
            connection.commit()
            return "Entry Marked"

        cursor.execute(
            "UPDATE attendance SET out_time = ? WHERE id = ?",
            (current_time, attendance_record["id"]),
        )
        connection.commit()
        return "Exit Marked"


def get_attendance_records(name_filter: str = "") -> list[sqlite3.Row]:
    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()
        query = """
            SELECT
                users.name,
                users.class_name,
                users.roll_number,
                attendance.date,
                attendance.in_time,
                attendance.out_time
            FROM attendance
            INNER JOIN users ON attendance.user_id = users.id
        """
        parameters: list[str] = []

        if name_filter:
            query += " WHERE users.name LIKE ?"
            parameters.append(f"%{name_filter}%")

        query += " ORDER BY attendance.date DESC, attendance.id DESC"
        cursor.execute(query, parameters)
        return cursor.fetchall()


def get_dashboard_summary(name_filter: str = "") -> dict[str, int]:
    current_date = datetime.now().strftime("%Y-%m-%d")

    with closing(get_db_connection()) as connection:
        cursor = connection.cursor()

        user_query = "SELECT COUNT(*) FROM users"
        user_parameters: list[str] = []
        if name_filter:
            user_query += " WHERE name LIKE ?"
            user_parameters.append(f"%{name_filter}%")
        cursor.execute(user_query, user_parameters)
        total_students = cursor.fetchone()[0]

        attendance_query = """
            SELECT
                COUNT(attendance.in_time) AS total_entries,
                COUNT(attendance.out_time) AS total_exits
            FROM attendance
            INNER JOIN users ON attendance.user_id = users.id
            WHERE attendance.date = ?
        """
        attendance_parameters: list[str] = [current_date]
        if name_filter:
            attendance_query += " AND users.name LIKE ?"
            attendance_parameters.append(f"%{name_filter}%")
        cursor.execute(attendance_query, attendance_parameters)
        attendance_summary = cursor.fetchone()

        return {
            "total_students": total_students,
            "total_entries": attendance_summary["total_entries"] if attendance_summary else 0,
            "total_exits": attendance_summary["total_exits"] if attendance_summary else 0,
        }


def detect_face_in_image(image_path: str) -> bool:
    if DeepFace is None:
        return False

    try:
        DeepFace.extract_faces(img_path=image_path, enforce_detection=True)
        return True
    except Exception:
        return False


def faculty_login_required(view_function):
    @wraps(view_function)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "faculty":
            next_page = request.path
            return redirect(url_for("faculty_login", next=next_page))
        return view_function(*args, **kwargs)

    return wrapped_view


@app.context_processor
def inject_user_context() -> dict[str, str | bool]:
    return {
        "faculty_logged_in": session.get("role") == "faculty",
        "faculty_name": session.get("faculty_name", ""),
        "faculty_email": session.get("faculty_email", ""),
    }


init_db()


@app.route("/")
def home() -> str:
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
@faculty_login_required
def register() -> str:
    form_data = {
        "name": "",
        "class_name": "",
        "roll_number": "",
        "date_of_birth": "",
        "other_details": "",
    }

    if request.method == "GET":
        return render_template("register.html", form_data=form_data)

    name = request.form.get("name", "").strip()
    class_name = request.form.get("class_name", "").strip()
    roll_number = request.form.get("roll_number", "").strip()
    date_of_birth = request.form.get("date_of_birth", "").strip()
    other_details = request.form.get("other_details", "").strip()
    uploaded_image = request.files.get("image")

    form_data.update(
        {
            "name": name,
            "class_name": class_name,
            "roll_number": roll_number,
            "date_of_birth": date_of_birth,
            "other_details": other_details,
        }
    )

    if not name:
        flash("Student name is required.", "error")
        return render_template("register.html", form_data=form_data)
    if not class_name:
        flash("Class is required.", "error")
        return render_template("register.html", form_data=form_data)
    if not roll_number:
        flash("Roll number is required.", "error")
        return render_template("register.html", form_data=form_data)
    if not date_of_birth:
        flash("Date of birth is required.", "error")
        return render_template("register.html", form_data=form_data)
    if uploaded_image is None or uploaded_image.filename == "":
        flash("Student photo is required.", "error")
        return render_template("register.html", form_data=form_data)

    image_path = save_uploaded_image(uploaded_image)
    save_user(
        name=name,
        class_name=class_name,
        roll_number=roll_number,
        date_of_birth=date_of_birth,
        other_details=other_details,
        image_path=image_path,
        created_by_faculty=session.get("faculty_id"),
    )
    flash("Student registered successfully.", "success")
    return redirect(url_for("register"))


@app.route("/camera")
def camera() -> str:
    return render_template("camera.html")


@app.route("/dashboard")
@faculty_login_required
def dashboard() -> str:
    name_filter = request.args.get("name", "").strip()
    attendance_records = get_attendance_records(name_filter)
    summary = get_dashboard_summary(name_filter)
    return render_template(
        "dashboard.html",
        attendance_records=attendance_records,
        summary=summary,
        name_filter=name_filter,
    )


@app.route("/faculty/login", methods=["GET", "POST"])
def faculty_login():
    if session.get("role") == "faculty":
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        faculty = get_faculty_by_email(email)

        if faculty and faculty["active"] and check_password_hash(
            faculty["password_hash"], password
        ):
            session.clear()
            session["role"] = "faculty"
            session["faculty_id"] = faculty["id"]
            session["faculty_name"] = faculty["full_name"]
            session["faculty_email"] = faculty["email"]
            next_page = request.args.get("next") or url_for("dashboard")
            return redirect(next_page)

        flash("Invalid faculty email or password.", "error")

    return render_template("faculty_login.html")


@app.route("/faculty/logout")
@faculty_login_required
def faculty_logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/recognize", methods=["POST"])
def recognize():
    request_data = request.get_json(silent=True) or {}
    image_data = request_data.get("image", "")
    captured_image_path = save_captured_image(image_data)

    if captured_image_path is None:
        return jsonify({"status": "fail", "message": "Invalid image data"})

    try:
        if DeepFace is None:
            return jsonify({"status": "fail", "message": "DeepFace is not installed"})

        captured_image_full_path = str(captured_image_path)

        if not detect_face_in_image(captured_image_full_path):
            return jsonify({"status": "fail", "message": "No face detected"})

        last_verification_error = ""

        for user in get_all_users():
            stored_image_path = BASE_DIR / user["image_path"]

            if not stored_image_path.exists():
                continue

            try:
                verification_result = DeepFace.verify(
                    img1_path=captured_image_full_path,
                    img2_path=str(stored_image_path),
                )
            except Exception as error:
                last_verification_error = str(error)
                continue

            if verification_result.get("verified"):
                attendance_message = mark_attendance(user["id"])
                return jsonify(
                    {
                        "status": "success",
                        "message": f"Gatepass Approved. {attendance_message}",
                        "student": {
                            "name": user["name"],
                            "class_name": user["class_name"] or "",
                            "roll_number": user["roll_number"] or "",
                            "date_of_birth": user["date_of_birth"] or "",
                        },
                    }
                )

        if last_verification_error:
            return jsonify({"status": "fail", "message": "Face verification error"})

        return jsonify({"status": "fail", "message": "Student not found"})
    finally:
        if captured_image_path.exists():
            captured_image_path.unlink()


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
