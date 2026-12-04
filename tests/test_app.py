"""API tests using a fresh temporary SQLite database for each test."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path

from werkzeug.security import generate_password_hash

from app import create_app
from database import create_user

PASSWORD = "correct-horse-1"


class ComplaintTicketTestCase(unittest.TestCase):
    """Fresh database with one student and one warden, each with a logged-in client."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test.db"
        self.app = create_app(self.database_path, config={"TESTING": True, "SECRET_KEY": "test-key"})
        self.anonymous = self.app.test_client()
        self.category_id = self.anonymous.get("/api/categories").get_json()[0]["cat_id"]

        self.make_user("warden1", "Hostel Warden", "warden")
        self.make_user("asha", "Asha Rao", "student", "B-12")
        self.warden = self.login("warden", "warden1")
        self.student = self.login("student", "asha")

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_user(self, username, full_name, role, room_no=None):
        return create_user(username, generate_password_hash(PASSWORD), full_name, role,
                           room_no, self.database_path)

    def login(self, role, username, password=PASSWORD):
        client = self.app.test_client()
        response = client.post(f"/api/auth/{role}/login", json={"username": username, "password": password})
        self.assertEqual(response.status_code, 200, response.json)
        return client

    def create_ticket(self, description="Fan is not working", client=None):
        return (client or self.student).post("/api/tickets", json={
            "cat_id": self.category_id,
            "room_no": "A-204",
            "description": description,
        })


class AuthenticationTests(ComplaintTicketTestCase):
    def test_student_registration_logs_in_and_validates(self):
        client = self.app.test_client()
        created = client.post("/api/auth/student/register", json={
            "full_name": "Rahul Sharma", "username": "rahul", "room_no": "A-204", "password": "longenough",
        })
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json["user"]["role"], "student")
        self.assertNotIn("password_hash", created.json["user"])
        self.assertEqual(client.get("/api/auth/me").json["username"], "rahul")

        base = {"full_name": "X", "username": "newuser", "room_no": "1", "password": "longenough"}
        for change, label in [({"password": "short"}, "short password"),
                              ({"username": "a b"}, "invalid username"),
                              ({"username": "ab"}, "too-short username"),
                              ({"full_name": "  "}, "blank name"),
                              ({"room_no": None}, "missing room")]:
            with self.subTest(label):
                response = self.app.test_client().post("/api/auth/student/register", json={**base, **change})
                self.assertEqual(response.status_code, 400)

        # Usernames are unique regardless of case.
        duplicate = self.app.test_client().post("/api/auth/student/register", json={**base, "username": "RAHUL"})
        self.assertEqual(duplicate.status_code, 409)

    def test_registration_cannot_create_a_warden(self):
        client = self.app.test_client()
        response = client.post("/api/auth/student/register", json={
            "full_name": "Sneaky", "username": "sneaky", "room_no": "1",
            "password": "longenough", "role": "warden",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["user"]["role"], "student")
        self.assertEqual(client.get("/api/warden/tickets").status_code, 403)

    def test_login_rejects_wrong_password_unknown_user_and_wrong_portal(self):
        cases = [
            ("student", "asha", "wrong-password"),
            ("student", "nobody", PASSWORD),
            ("warden", "asha", PASSWORD),      # a student on the warden login page
            ("student", "warden1", PASSWORD),  # a warden on the student login page
        ]
        for role, username, password in cases:
            with self.subTest(role=role, username=username):
                response = self.app.test_client().post(
                    f"/api/auth/{role}/login", json={"username": username, "password": password})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json["error"], "Incorrect username or password")
        self.assertEqual(self.app.test_client().post("/api/auth/student/login", json={}).status_code, 400)

    def test_username_login_is_case_insensitive(self):
        self.login("student", "ASHA")

    def test_logout_ends_the_session(self):
        self.assertEqual(self.student.post("/api/auth/logout", json={}).status_code, 200)
        self.assertEqual(self.student.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.create_ticket().status_code, 401)

    def test_api_requires_login_and_the_right_role(self):
        student_only = [("post", "/api/tickets"), ("get", "/api/my/tickets")]
        warden_only = [("get", "/api/warden/tickets"), ("patch", "/api/warden/tickets/1/status"),
                       ("post", "/api/categories"), ("get", "/api/reports/status"),
                       ("get", "/api/reports/category")]
        for method, path in student_only + warden_only + [("get", "/api/tickets/1"), ("get", "/api/auth/me")]:
            with self.subTest(anonymous=path):
                self.assertEqual(getattr(self.anonymous, method)(path, json={}).status_code, 401)
        for method, path in warden_only:
            with self.subTest(student=path):
                self.assertEqual(getattr(self.student, method)(path, json={}).status_code, 403)
        for method, path in student_only:
            with self.subTest(warden=path):
                self.assertEqual(getattr(self.warden, method)(path, json={}).status_code, 403)

    def test_cli_creates_a_warden(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=["create-warden", "--username", "head", "--name", "Head Warden",
                                     "--password", "verysecret1"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.login("warden", "head", "verysecret1")
        duplicate = runner.invoke(args=["create-warden", "--username", "HEAD", "--name", "X",
                                        "--password", "verysecret1"])
        self.assertNotEqual(duplicate.exit_code, 0)
        short = runner.invoke(args=["create-warden", "--username", "other", "--name", "X",
                                    "--password", "short"])
        self.assertNotEqual(short.exit_code, 0)


class PageTests(ComplaintTicketTestCase):
    def test_public_pages(self):
        for path, marker in [("/", b"Report an issue"), ("/student/login", b"Student Login"),
                             ("/student/register", b"Create Student Account"),
                             ("/warden/login", b"Warden Login")]:
            with self.subTest(path=path):
                response = self.anonymous.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(marker, response.data)

    def test_pages_redirect_to_the_matching_login(self):
        for path, login in [("/raise", "/student/login"), ("/tickets", "/warden/login"),
                            ("/categories", "/warden/login"), ("/dashboard", "/warden/login"),
                            ("/track", "/student/login")]:
            with self.subTest(path=path):
                response = self.anonymous.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.location.startswith(f"{login}?next="), response.location)

    def test_role_pages_render_and_wrong_role_is_sent_home(self):
        for client, path, marker in [
            (self.student, "/", b"My complaints"), (self.student, "/raise", b"Submit a Complaint"),
            (self.student, "/track", b"Track a Ticket"), (self.warden, "/tickets", b"Filters &amp; Search"),
            (self.warden, "/categories", b"Add a Category"), (self.warden, "/dashboard", b"Status Breakdown"),
            (self.warden, "/track", b"Track a Ticket"),
        ]:
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(marker, response.data)
                self.assertIn(b"Log out", response.data)
        self.assertEqual(self.student.get("/tickets").status_code, 302)
        self.assertEqual(self.warden.get("/raise").status_code, 302)
        self.assertEqual(self.warden.get("/").location, "/tickets")
        self.assertEqual(self.student.get("/student/login").status_code, 302)


class TicketTests(ComplaintTicketTestCase):
    def test_database_check(self):
        self.assertEqual(self.anonymous.get("/api").status_code, 200)
        response = self.anonymous.get("/api/db-check")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["categories"], 5)

    def test_category_create_duplicate_list_and_detail(self):
        created = self.warden.post("/api/categories", json={"name": "Security", "handler": "Security Office"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.anonymous.get("/api/categories").status_code, 200)
        cat_id = created.json["cat_id"]
        self.assertEqual(self.anonymous.get(f"/api/categories/{cat_id}").json["name"], "Security")
        duplicate = self.warden.post("/api/categories", json={"name": "Security", "handler": "Another Team"})
        self.assertEqual(duplicate.status_code, 409)

    def test_ticket_uses_account_name_and_tracks(self):
        created = self.student.post("/api/tickets", json={
            "cat_id": self.category_id, "student_name": "Someone Else",
            "room_no": "A-204", "description": "Fan is not working",
        })
        self.assertEqual(created.status_code, 201)
        ticket_id = created.json["ticket_id"]
        tracked = self.student.get(f"/api/tickets/{ticket_id}")
        self.assertEqual(tracked.status_code, 200)
        self.assertEqual(tracked.json["status"], "Open")
        self.assertEqual(tracked.json["category"], "Electricity")
        self.assertEqual(tracked.json["student_name"], "Asha Rao")  # not the name in the body
        self.assertEqual(self.student.get("/api/tickets/999999").status_code, 404)
        self.assertEqual(self.create_ticket("   ").status_code, 400)
        invalid_category = self.student.post("/api/tickets", json={
            "cat_id": 9999, "room_no": "1", "description": "Issue"})
        self.assertEqual(invalid_category.status_code, 400)

    def test_students_only_see_their_own_tickets(self):
        own = self.create_ticket("mine").json["ticket_id"]
        self.make_user("ravi", "Ravi K", "student", "C-1")
        other_student = self.login("student", "ravi")
        theirs = self.create_ticket("theirs", client=other_student).json["ticket_id"]

        self.assertEqual([t["ticket_id"] for t in self.student.get("/api/my/tickets").json], [own])
        self.assertEqual(self.student.get(f"/api/tickets/{theirs}").status_code, 404)
        self.assertEqual(other_student.get(f"/api/tickets/{own}").status_code, 404)
        self.assertEqual(self.warden.get(f"/api/tickets/{own}").status_code, 200)
        self.assertEqual(len(self.warden.get("/api/warden/tickets").json), 2)

    def test_warden_list_filters_and_status_workflow(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        self.assertEqual(len(self.warden.get("/api/warden/tickets").json), 1)
        self.assertEqual(len(self.warden.get("/api/warden/tickets?status=Open").json), 1)
        self.assertEqual(len(self.warden.get(f"/api/warden/tickets?category_id={self.category_id}").json), 1)

        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        self.assertEqual(self.warden.patch(endpoint, json={"status": "In progress"}).status_code, 200)
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Closed"}).status_code, 200)
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Open"}).status_code, 409)
        self.assertEqual(self.student.get(f"/api/tickets/{ticket_id}").json["status"], "Closed")

    def test_invalid_transition_and_conflicting_update(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Closed"}).status_code, 409)
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Pending"}).status_code, 400)

        # Two wardens trying to apply the same next step: the second request conflicts.
        self.assertEqual(self.warden.patch(endpoint, json={"status": "In progress"}).status_code, 200)
        conflict = self.warden.patch(endpoint, json={"status": "In progress"})
        self.assertEqual(conflict.status_code, 409)

    def test_simultaneous_status_updates_only_advance_once(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        clients = [self.login("warden", "warden1") for _ in range(2)]
        start_together = Barrier(2)

        def update_once(client):
            start_together.wait()
            return client.patch(endpoint, json={"status": "In progress"}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update_once, clients))
        self.assertCountEqual(results, [200, 409])
        self.assertEqual(self.warden.get(f"/api/tickets/{ticket_id}").json["status"], "In progress")

    def test_reports_count_and_include_empty_categories(self):
        self.create_ticket()
        statuses = self.warden.get("/api/reports/status").json
        self.assertEqual(statuses, {"Open": 1, "In progress": 0, "Closed": 0})
        category_report = self.warden.get("/api/reports/category").json
        self.assertEqual(len(category_report), 5)
        self.assertIn({"category": "Plumbing", "total_tickets": 0}, category_report)


class AssignmentRuleTests(ComplaintTicketTestCase):
    """One test per rule in the brief, including attempts to bypass the API."""

    def raw(self):
        import sqlite3
        connection = sqlite3.connect(self.database_path)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def raw_write(self, sql, params=()):
        """Run SQL straight against the database; returns the error text or None."""
        import sqlite3
        connection = self.raw()
        try:
            connection.execute(sql, params)
            connection.commit()
            return None
        except sqlite3.DatabaseError as exc:
            return str(exc)
        finally:
            connection.close()

    def test_description_can_never_be_empty(self):
        for blank in ["", " ", "   ", "\t", "\n", " \t\r\n "]:
            with self.subTest(api=repr(blank)):
                self.assertEqual(self.create_ticket(blank).status_code, 400)
            with self.subTest(database=repr(blank)):
                failure = self.raw_write(
                    "INSERT INTO tickets (cat_id, student_name, room_no, description) VALUES (1, 'A', '1', ?)",
                    (blank,))
                self.assertIsNotNone(failure, "blank description reached the database")
        ticket_id = self.create_ticket("real issue").json["ticket_id"]
        failure = self.raw_write("UPDATE tickets SET description = '\t' WHERE ticket_id = ?", (ticket_id,))
        self.assertIsNotNone(failure, "description was edited to blank")

    def test_status_only_moves_forward_and_closed_is_final(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Closed"}).status_code, 409)  # skip
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Open"}).status_code, 409)    # stay
        self.assertEqual(self.warden.patch(endpoint, json={"status": "In progress"}).status_code, 200)
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Open"}).status_code, 409)    # back
        self.assertEqual(self.warden.patch(endpoint, json={"status": "Closed"}).status_code, 200)
        for target in ("Open", "In progress", "Closed"):
            with self.subTest(reopen_api=target):
                self.assertEqual(self.warden.patch(endpoint, json={"status": target}).status_code, 409)
            with self.subTest(reopen_database=target):
                self.assertIsNotNone(self.raw_write(
                    "UPDATE tickets SET status = ? WHERE ticket_id = ?", (target, ticket_id)))
        self.assertEqual(self.warden.get(f"/api/tickets/{ticket_id}").json["status"], "Closed")

    def test_database_blocks_skipping_and_new_closed_tickets(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        self.assertIsNotNone(self.raw_write("UPDATE tickets SET status = 'Closed' WHERE ticket_id = ?", (ticket_id,)))
        for status in ("In progress", "Closed"):
            with self.subTest(insert_as=status):
                self.assertIsNotNone(self.raw_write(
                    "INSERT INTO tickets (cat_id, student_name, room_no, description, status) "
                    "VALUES (1, 'A', '1', 'x', ?)", (status,)))
        # A student cannot choose the starting status either.
        created = self.student.post("/api/tickets", json={
            "cat_id": self.category_id, "room_no": "1", "description": "x", "status": "Closed"})
        self.assertEqual(created.json["status"], "Open")
        self.assertEqual(self.student.get(f"/api/tickets/{created.json['ticket_id']}").json["status"], "Open")

    def test_twenty_wardens_pressing_the_same_button(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        clients = [self.login("warden", "warden1") for _ in range(20)]
        for step in ("In progress", "Closed"):
            start_together = Barrier(len(clients))

            def press(client, step=step):
                start_together.wait()
                return client.patch(endpoint, json={"status": step}).status_code

            with ThreadPoolExecutor(max_workers=len(clients)) as pool:
                results = list(pool.map(press, clients))
            with self.subTest(step=step):
                self.assertEqual(results.count(200), 1, results)
                self.assertEqual(results.count(409), len(clients) - 1, results)
                self.assertEqual(self.warden.get(f"/api/tickets/{ticket_id}").json["status"], step)

    def test_ticket_number_is_returned_and_unique(self):
        ids = [self.create_ticket(f"issue {n}").json["ticket_id"] for n in range(5)]
        self.assertEqual(len(set(ids)), 5)
        self.assertEqual(ids, sorted(ids))

    def test_summary_counts_by_status_and_category(self):
        first = self.create_ticket("a").json["ticket_id"]
        self.create_ticket("b")
        self.warden.patch(f"/api/warden/tickets/{first}/status", json={"status": "In progress"})
        self.assertEqual(self.warden.get("/api/reports/status").json,
                         {"Open": 1, "In progress": 1, "Closed": 0})
        report = {row["category"]: row["total_tickets"] for row in self.warden.get("/api/reports/category").json}
        self.assertEqual(report, {"Electricity": 2, "Plumbing": 0, "Internet": 0, "Cleaning": 0, "Maintenance": 0})

    def test_days_open_counts_until_closed(self):
        ticket_id = self.create_ticket().json["ticket_id"]
        connection = self.raw()
        connection.execute("UPDATE tickets SET raised_at = datetime('now', '-5 days') WHERE ticket_id = ?", (ticket_id,))
        connection.commit()
        connection.close()
        ticket = self.warden.get(f"/api/tickets/{ticket_id}").json
        self.assertEqual(ticket["days_open"], 5)
        self.assertIsNone(ticket["closed_at"])

        endpoint = f"/api/warden/tickets/{ticket_id}/status"
        self.warden.patch(endpoint, json={"status": "In progress"})
        self.assertIsNone(self.warden.get(f"/api/tickets/{ticket_id}").json["closed_at"])
        self.warden.patch(endpoint, json={"status": "Closed"})
        closed = self.warden.get(f"/api/tickets/{ticket_id}").json
        self.assertIsNotNone(closed["closed_at"])
        self.assertEqual(closed["days_open"], 5)  # stops counting once closed

    def test_category_names_are_unique_ignoring_case(self):
        self.assertEqual(self.warden.post("/api/categories", json={"name": "ELECTRICITY", "handler": "x"}).status_code, 409)
        self.assertEqual(self.warden.post("/api/categories", json={"name": " electricity ", "handler": "x"}).status_code, 409)

    def test_length_limits(self):
        self.assertEqual(self.create_ticket("x" * 2001).status_code, 400)
        self.assertEqual(self.create_ticket("x" * 2000).status_code, 201)
        too_long_room = self.student.post("/api/tickets", json={
            "cat_id": self.category_id, "room_no": "r" * 31, "description": "x"})
        self.assertEqual(too_long_room.status_code, 400)
        self.assertEqual(self.warden.post("/api/categories", json={"name": "n" * 81, "handler": "h"}).status_code, 400)

    def test_huge_ids_never_crash_the_server(self):
        huge = 10**20
        checks = [
            self.warden.get(f"/api/tickets/{huge}"),
            self.anonymous.get(f"/api/categories/{huge}"),
            self.warden.patch(f"/api/warden/tickets/{huge}/status", json={"status": "In progress"}),
            self.warden.get(f"/api/warden/tickets?category_id={huge}"),
            self.student.post("/api/tickets", json={"cat_id": huge, "room_no": "1", "description": "x"}),
        ]
        for response in checks:
            with self.subTest(url=response.request.path):
                self.assertIn(response.status_code, (400, 404))
                self.assertIn("error", response.json)


class MigrationTests(unittest.TestCase):
    def test_old_database_gains_user_column_and_keeps_tickets(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            connection = sqlite3.connect(path)
            try:
                connection.executescript("""
                    CREATE TABLE categories (cat_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL UNIQUE, handler TEXT NOT NULL);
                    CREATE TABLE tickets (ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        cat_id INTEGER NOT NULL, student_name TEXT NOT NULL, room_no TEXT NOT NULL,
                        description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open',
                        raised_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    INSERT INTO categories (name, handler) VALUES ('Old', 'Team');
                    INSERT INTO tickets (cat_id, student_name, room_no, description)
                        VALUES (1, 'Legacy', 'Z-1', 'old ticket');
                """)
            finally:
                connection.close()
            app = create_app(path, config={"TESTING": True, "SECRET_KEY": "k"})
            create_user("w", generate_password_hash(PASSWORD), "W", "warden", database_path=path)
            client = app.test_client()
            client.post("/api/auth/warden/login", json={"username": "w", "password": PASSWORD})
            tickets = client.get("/api/warden/tickets").json
            self.assertEqual(len(tickets), 1)
            self.assertIsNone(tickets[0]["user_id"])


if __name__ == "__main__":
    unittest.main()
