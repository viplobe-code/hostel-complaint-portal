"""Flask pages and JSON API for the Complaint Ticket Desk."""

import os
import re
import secrets
from functools import wraps
from pathlib import Path
from threading import Lock

import click
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import (
    add_category,
    add_ticket,
    create_user,
    get_category,
    get_category_report,
    get_table_counts,
    get_ticket,
    get_tickets,
    get_status_report,
    get_user,
    get_user_for_login,
    initialize_database,
    list_categories,
    update_ticket_status,
)


APP_NAME = "Complaint Ticket Desk"
ALLOWED_STATUSES = ("Open", "In progress", "Closed")
ROLES = ("student", "warden")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,30}$")
MIN_PASSWORD_LENGTH = 8
MAX_ID = 2**63 - 1  # largest INTEGER SQLite can store; bigger IDs cannot exist
# Server-side limits (the browser forms use the same maxlength values).
MAX_LENGTHS = {
    "description": 2000, "room_no": 30, "full_name": 120, "student_name": 120,
    "name": 80, "handler": 120, "username": 30, "password": 200,
}
# Checked when a username does not exist, so a failed login takes the same time either way.
DUMMY_PASSWORD_HASH = generate_password_hash("not-a-real-password")


def load_secret_key(instance_path):
    """Use SECRET_KEY from the environment, or a random key kept in instance/."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    key_file = Path(instance_path) / "secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    key_file.chmod(0o600)
    return key


def create_app(database_path=None, initialize=True, config=None):
    """Create the Flask app; an alternate path lets tests use a temporary DB."""
    app = Flask(__name__)
    app.config.update(
        DATABASE=database_path,
        DATABASE_INITIALIZED=initialize,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = load_secret_key(app.instance_path)

    initialization_lock = Lock()
    if initialize:
        initialize_database(database_path)

    @app.before_request
    def ensure_database_is_ready():
        # The module-level app delays setup until a request, so importing app.py
        # from tests does not create or modify the real project database.
        if not app.config["DATABASE_INITIALIZED"]:
            with initialization_lock:
                if not app.config["DATABASE_INITIALIZED"]:
                    initialize_database(database_path)
                    app.config["DATABASE_INITIALIZED"] = True

    @app.before_request
    def load_current_user():
        if request.endpoint == "static":
            g.user = None
            return
        user_id = session.get("user_id")
        g.user = get_user(user_id, database_path) if user_id else None
        if user_id and g.user is None:
            session.clear()  # account no longer exists

    @app.context_processor
    def inject_user():
        return {"current_user": g.get("user")}

    # ---------- access control ----------

    def api_role(*roles):
        """JSON routes: 401 when not logged in, 403 when logged in with the wrong role."""
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if g.user is None:
                    return error("Please log in first", 401)
                if g.user["role"] not in roles:
                    return error("Your account is not allowed to do this", 403)
                return view(*args, **kwargs)
            return wrapped
        return decorator

    def page_role(*roles):
        """HTML pages: send visitors to the right login page, and others to their home."""
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if g.user is None:
                    login = "warden_login_page" if roles == ("warden",) else "student_login_page"
                    return redirect(url_for(login, next=request.full_path.rstrip("?")))
                if g.user["role"] not in roles:
                    return redirect(url_for("welcome"))
                return view(*args, **kwargs)
            return wrapped
        return decorator

    def home_for(user):
        return url_for("tickets_page") if user["role"] == "warden" else url_for("welcome")

    # ---------- errors ----------

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": "Resource not found"}), 404

    @app.errorhandler(400)
    def bad_request(_error):
        return jsonify({"error": "Invalid request"}), 400

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return jsonify({"error": "Method not allowed for this path"}), 405

    @app.errorhandler(500)
    def server_error(_error):
        return jsonify({"error": "Something went wrong on the server"}), 500

    # ---------- pages ----------

    @app.get("/")
    def welcome():
        if g.user and g.user["role"] == "warden":
            return redirect(url_for("tickets_page"))
        return render_template("index.html")

    @app.get("/student/login")
    def student_login_page():
        if g.user:
            return redirect(home_for(g.user))
        return render_template("student_login.html")

    @app.get("/student/register")
    def student_register_page():
        if g.user:
            return redirect(home_for(g.user))
        return render_template("student_register.html")

    @app.get("/warden/login")
    def warden_login_page():
        if g.user:
            return redirect(home_for(g.user))
        return render_template("warden_login.html")

    @app.get("/raise")
    @page_role("student")
    def raise_complaint_page():
        return render_template("raise_complaint.html")

    @app.get("/track")
    @page_role("student", "warden")
    def track_ticket_page():
        return render_template("track_ticket.html")

    @app.get("/tickets")
    @page_role("warden")
    def tickets_page():
        return render_template("tickets.html")

    @app.get("/categories")
    @page_role("warden")
    def categories_page():
        return render_template("categories.html")

    @app.get("/dashboard")
    @page_role("warden")
    def dashboard_page():
        return render_template("dashboard.html")

    # ---------- public API ----------

    @app.get("/api")
    def api_welcome():
        return jsonify({
            "application": APP_NAME,
            "status": "running",
            "available_api": [
                "POST /api/auth/student/register", "POST /api/auth/student/login",
                "POST /api/auth/warden/login", "POST /api/auth/logout", "GET /api/auth/me",
                "GET /api/db-check", "GET, POST /api/categories",
                "GET /api/categories/<cat_id>", "POST /api/tickets", "GET /api/my/tickets",
                "GET /api/tickets/<ticket_id>", "GET /api/warden/tickets",
                "PATCH /api/warden/tickets/<ticket_id>/status",
                "GET /api/reports/status", "GET /api/reports/category",
            ],
        })

    @app.get("/api/db-check")
    def database_check():
        counts = get_table_counts(database_path)
        return jsonify({"database": "accessible", **counts})

    # ---------- authentication ----------

    @app.post("/api/auth/student/register")
    def register_student():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Request body must be a JSON object")
        for field in ("full_name", "username", "room_no", "password"):
            if not valid_text(data.get(field)):
                return error(f"{field} must be a non-empty string")
            if too_long(field, data[field]):
                return error(f"{field} must be at most {MAX_LENGTHS[field]} characters")
        username = data["username"].strip()
        if not USERNAME_PATTERN.match(username):
            return error("username must be 3–30 letters, numbers, dots, dashes or underscores")
        if len(data["password"]) < MIN_PASSWORD_LENGTH:
            return error(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
        try:
            user_id = create_user(
                username, generate_password_hash(data["password"]), data["full_name"].strip(),
                "student", data["room_no"].strip(), database_path,
            )
        except ValueError:
            return error("That username is already taken", 409)
        session.clear()
        session["user_id"] = user_id
        return jsonify({"message": "Account created", "user": get_user(user_id, database_path)}), 201

    def log_in(role):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not valid_text(data.get("username")) \
                or not isinstance(data.get("password"), str):
            return error("username and password are required")
        account = get_user_for_login(data["username"].strip(), database_path)
        password_ok = check_password_hash(
            account["password_hash"] if account else DUMMY_PASSWORD_HASH, data["password"]
        )
        # Same message for unknown user, wrong password, or the other role's login page.
        if not account or not password_ok or account["role"] != role:
            return error("Incorrect username or password", 401)
        session.clear()
        session["user_id"] = account["user_id"]
        return jsonify({"message": "Logged in", "user": get_user(account["user_id"], database_path)})

    @app.post("/api/auth/student/login")
    def student_login():
        return log_in("student")

    @app.post("/api/auth/warden/login")
    def warden_login():
        return log_in("warden")

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify({"message": "Logged out"})

    @app.get("/api/auth/me")
    @api_role(*ROLES)
    def me():
        return jsonify(g.user)

    # ---------- categories ----------

    @app.post("/api/categories")
    @api_role("warden")
    def create_category():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Request body must be a JSON object")
        name, handler = data.get("name"), data.get("handler")
        if not valid_text(name) or not valid_text(handler):
            return error("name and handler must be non-empty strings")
        for field, value in (("name", name), ("handler", handler)):
            if too_long(field, value):
                return error(f"{field} must be at most {MAX_LENGTHS[field]} characters")
        try:
            category_id = add_category(name.strip(), handler.strip(), database_path)
        except ValueError:
            return error("A category with that name already exists", 409)
        return jsonify({"message": "Category created successfully", "cat_id": category_id}), 201

    @app.get("/api/categories")
    def categories():
        return jsonify(list_categories(database_path))

    @app.get("/api/categories/<int:cat_id>")
    def category_detail(cat_id):
        category = get_category(cat_id, database_path) if cat_id <= MAX_ID else None
        if category is None:
            return error("Category not found", 404)
        return jsonify(category)

    # ---------- tickets ----------

    @app.post("/api/tickets")
    @api_role("student")
    def create_ticket():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Request body must be a JSON object")
        cat_id = data.get("cat_id")
        if isinstance(cat_id, bool) or not isinstance(cat_id, int) or cat_id < 1:
            return error("cat_id must be a positive integer")
        if cat_id > MAX_ID:
            return error("Category not found", 400)
        missing = {
            "room_no": "Please enter your room number",
            "description": "Please describe the problem; the description cannot be empty",
        }
        for field in ("room_no", "description"):
            if not valid_text(data.get(field)):
                return error(missing[field])
            if too_long(field, data[field]):
                return error(f"{field} must be at most {MAX_LENGTHS[field]} characters")
        try:
            # The name comes from the logged-in account, never from the request body.
            ticket_id = add_ticket(
                cat_id, g.user["full_name"], data["room_no"].strip(),
                data["description"].strip(), database_path, user_id=g.user["user_id"],
            )
        except ValueError:
            return error("Category not found", 400)
        return jsonify({
            "message": "Complaint submitted successfully",
            "ticket_id": ticket_id,
            "status": "Open",
        }), 201

    @app.get("/api/my/tickets")
    @api_role("student")
    def my_tickets():
        return jsonify(get_tickets(database_path=database_path, user_id=g.user["user_id"]))

    @app.get("/api/tickets/<int:ticket_id>")
    @api_role(*ROLES)
    def track_ticket(ticket_id):
        ticket = get_ticket(ticket_id, database_path) if ticket_id <= MAX_ID else None
        # Students only see their own tickets; others look missing so IDs cannot be probed.
        if ticket is None or (g.user["role"] == "student" and ticket["user_id"] != g.user["user_id"]):
            return error("Ticket not found", 404)
        return jsonify(ticket)

    @app.get("/api/warden/tickets")
    @api_role("warden")
    def warden_tickets():
        status = request.args.get("status")
        category = request.args.get("category_id")
        if status is not None and status not in ALLOWED_STATUSES:
            return error("status must be Open, In progress, or Closed")
        category_id = None
        if category is not None:
            try:
                category_id = int(category)
                if not 1 <= category_id <= MAX_ID:
                    raise ValueError
            except ValueError:
                return error("category_id must be a positive integer")
        return jsonify(get_tickets(status, category_id, database_path))

    @app.patch("/api/warden/tickets/<int:ticket_id>/status")
    @api_role("warden")
    def change_ticket_status(ticket_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("status") not in ALLOWED_STATUSES:
            return error("status must be Open, In progress, or Closed")
        if ticket_id > MAX_ID:
            return error("Ticket not found", 404)
        try:
            changed = update_ticket_status(ticket_id, data["status"], database_path)
        except LookupError:
            return error("Ticket not found", 404)
        except ValueError as exc:
            return error(str(exc), 409)
        return jsonify({"message": "Ticket status updated", "ticket_id": ticket_id, "status": changed})

    # ---------- reports ----------

    @app.get("/api/reports/status")
    @api_role("warden")
    def status_report():
        return jsonify(get_status_report(database_path))

    @app.get("/api/reports/category")
    @api_role("warden")
    def category_report():
        return jsonify(get_category_report(database_path))

    # ---------- command line ----------

    @app.cli.command("create-warden")
    @click.option("--username", prompt=True)
    @click.option("--name", "full_name", prompt="Full name")
    @click.password_option()
    def create_warden_command(username, full_name, password):
        """Create a warden account (wardens cannot sign up from the website)."""
        initialize_database(database_path)
        if not USERNAME_PATTERN.match(username):
            raise click.ClickException("username must be 3–30 letters, numbers, dots, dashes or underscores")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise click.ClickException(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
        try:
            create_user(username, generate_password_hash(password), full_name.strip(), "warden",
                        database_path=database_path)
        except ValueError:
            raise click.ClickException("That username is already taken")
        click.echo(f"Warden account '{username}' created.")

    return app


def valid_text(value):
    """True for a non-empty string containing at least one non-space character."""
    return isinstance(value, str) and bool(value.strip())


def too_long(field, value):
    return len(value.strip()) > MAX_LENGTHS[field]


def error(message, status=400):
    return jsonify({"error": message}), status


app = create_app(initialize=False)


if __name__ == "__main__":
    app.run(debug=True)
