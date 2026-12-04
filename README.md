# Complaint Ticket Desk

A small hostel complaint application with a simple browser dashboard and a JSON API. Students can submit and track complaints; wardens can list, filter, and advance ticket statuses; administrators can view simple counts. It uses Flask and SQLite without a separate database server or frontend framework.

## Problem statement

Hostel complaints can be difficult to track when they are shared informally. This application gives each complaint a ticket ID, records its category and handler, and provides a clear status workflow.

## Technologies

- Python 3 and Flask for HTTP routes and JSON responses
- SQLite and SQL for persistent data and constraints
- Python `unittest` for automated tests

## Project structure

```text
complaint-ticket-desk/
├── app.py                 # Flask page, JSON routes, and request validation
├── database.py            # SQLite connections, setup, and queries
├── schema.sql             # Tables and status-transition trigger
├── requirements.txt       # Flask dependency
├── README.md
├── .gitignore
├── tests/test_app.py      # API tests using a temporary database
├── templates/
│   ├── base.html          # Shared glass layout: navigation, backdrop, toast
│   ├── _stats.html        # Status count cards reused on several pages
│   ├── index.html         # Home: overview, quick actions, recent complaints
│   ├── raise_complaint.html  # Student complaint form
│   ├── track_ticket.html  # Ticket lookup with status progress
│   ├── tickets.html       # Warden queue with status/category filters
│   ├── categories.html    # Category list and add-category form
│   └── dashboard.html     # Status and category report charts
├── static/css/style.css   # Glass (frosted, translucent) theme
├── static/js/app.js       # Browser interactions with the JSON API
└── complaints.db          # Generated on startup; ignored by Git
```

Open `http://127.0.0.1:5000/` for the browser interface. Pages: `/` (home), `/raise`, `/track` (accepts `?id=<ticket_id>`), `/tickets` (warden queue), `/categories` and `/dashboard`. The API remains available under `/api/`; `/api` shows its status and route list. The dashboard calls the same JSON API documented below.

## Accounts: students and wardens

There are two kinds of account, each with its own login page:

| Role | Login page | Can do |
|---|---|---|
| Student | `/student/login` (sign up at `/student/register`) | Submit complaints, see and track **only their own** complaints |
| Warden | `/warden/login` | See all complaints, change statuses, manage categories, view reports |

Students create their own accounts. Warden accounts **cannot** be created from the website; create one from the command line (it asks for a password):

```bash
flask --app app create-warden
```

Passwords are stored as salted hashes (Werkzeug `scrypt`), never as plain text. A login on the wrong portal (a student on the warden page, or the reverse) fails with the same "Incorrect username or password" message as a wrong password. Sessions use Flask's signed cookie; the signing key comes from the `SECRET_KEY` environment variable, or is generated once and kept in `instance/secret_key` (ignored by Git).

## How the brief's rules are enforced

Every rule is checked twice: once in the Flask API (clear error messages) and once inside SQLite (so it holds even if someone edits the database directly).

| Rule | API | Database |
|---|---|---|
| Description cannot be empty | Rejects empty or whitespace-only text (`400`) | `CHECK` constraint plus triggers that also reject tabs and newlines, on insert and on edit |
| A new ticket starts as Open | The status in the request is ignored | `tickets_start_open` trigger |
| Status only moves forward: Open → In progress → Closed | Only the next step is accepted; anything else is `409` | `tickets_status_transition` trigger |
| A closed ticket is never reopened | Closed has no next step, so every change is `409` | Same trigger: no transition leaves Closed |
| Two wardens press the same button | `BEGIN IMMEDIATE` makes wardens take turns; the update only applies if the status is still the one read. The second warden gets `409` | Conditional `UPDATE … WHERE status = ?` |

## Changes to the starting tables, and why

| Change | Why |
|---|---|
| New `users` table | Students and wardens need separate logins; the role decides who may raise, see or move tickets |
| `tickets.user_id` | Links a ticket to the student who raised it, so students see only their own tickets |
| `tickets.closed_at` | Needed for the optional extra: days open stop counting when a ticket closes |
| Case-insensitive unique index on `categories.name` | Stops "Security" and "SECURITY" from both being created |

`student_name` is kept, as the brief asks; it is filled from the logged-in account. Days open are calculated in SQL with `julianday()`, from `raised_at` to `closed_at` (or to now, while still open).

## Database schema

`users` stores each account: a unique username (case-insensitive), the password hash, full name, room number (students only) and role (`student` or `warden`).

`categories` stores a unique category name and the team that handles it. On an empty database, initialization inserts five example categories: Electricity, Plumbing, Internet, Cleaning, and Maintenance.

`tickets` stores the owning `user_id`, the student, room, description, category, status, and timestamp. SQLite generates `ticket_id` automatically. A foreign key requires a real category, a CHECK constraint rejects blank descriptions and unknown statuses, and `raised_at` defaults to the current timestamp. Foreign keys are enabled on every connection.

A database trigger allows only `Open → In progress → Closed`. The API uses a transaction (`BEGIN IMMEDIATE`) and an update conditional on the previously read status. Competing wardens serialize at the write lock; after the first update commits, the next request sees the new status and receives HTTP 409 instead of advancing it twice.

## Install and run on Ubuntu

```bash
cd complaint-ticket-desk
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

The API listens on `http://127.0.0.1:5000`. The database and tables are created automatically on startup. Stop the server with Ctrl+C.

## API

JSON errors use the shape `{"error":"..."}`.

| Method and path | Purpose | Success |
|---|---|---|
| `GET /` | Browser home page | `200` HTML |
| `GET /raise`, `/track`, `/tickets`, `/categories`, `/dashboard` | Browser pages | `200` HTML |
| `GET /api` | API status and available routes | `200` JSON |
| `GET /api/db-check` | Database status and row counts | `200` |
| `POST /api/auth/student/register` | Create a student account (`full_name`, `username`, `room_no`, `password`) and log in | `201`; taken username `409` |
| `POST /api/auth/student/login` · `POST /api/auth/warden/login` | Log in (`username`, `password`) | `200`; wrong details `401` |
| `POST /api/auth/logout` · `GET /api/auth/me` | Log out · current account | `200`; `me` needs login |
| `GET /api/my/tickets` | Student: own complaints | `200` |
| `POST /api/categories` | Create category (`name`, `handler`) | `201`; duplicate is `409` |
| `GET /api/categories` | List categories | `200` |
| `GET /api/categories/<cat_id>` | Get one category | `200`; missing is `404` |
| `POST /api/tickets` | Student: submit (`cat_id`, `room_no`, `description`; name comes from the account) | `201`; invalid category/input is `400` |
| `GET /api/tickets/<ticket_id>` | Track a ticket and see handler/status | `200`; missing is `404` |
| `GET /api/warden/tickets` | List tickets; optional `status` and/or `category_id` | `200` |
| `PATCH /api/warden/tickets/<ticket_id>/status` | Advance one status step | `200`; conflict/invalid step is `409` |
| `GET /api/reports/status` | Counts grouped by status (including zeroes) | `200` |
| `GET /api/reports/category` | Counts grouped by category, including empty categories | `200` |

### Try the endpoints with curl

Run these in a second terminal while `python app.py` is running. The POST responses contain IDs; use the returned IDs in later commands if they differ from the examples.

```bash
curl http://127.0.0.1:5000/
curl http://127.0.0.1:5000/api/db-check
curl http://127.0.0.1:5000/api/categories
curl http://127.0.0.1:5000/api/categories/1

curl -X POST http://127.0.0.1:5000/api/categories \
  -H 'Content-Type: application/json' \
  -d '{"name":"Security","handler":"Security Office"}'

curl -X POST http://127.0.0.1:5000/api/tickets \
  -H 'Content-Type: application/json' \
  -d '{"cat_id":1,"student_name":"Rahul Sharma","room_no":"A-204","description":"The ceiling fan is not working."}'

curl http://127.0.0.1:5000/api/tickets/1
curl 'http://127.0.0.1:5000/api/warden/tickets'
curl 'http://127.0.0.1:5000/api/warden/tickets?status=Open'
curl 'http://127.0.0.1:5000/api/warden/tickets?category_id=1'

curl -X PATCH http://127.0.0.1:5000/api/warden/tickets/1/status \
  -H 'Content-Type: application/json' -d '{"status":"In progress"}'
curl -X PATCH http://127.0.0.1:5000/api/warden/tickets/1/status \
  -H 'Content-Type: application/json' -d '{"status":"Closed"}'

curl http://127.0.0.1:5000/api/reports/status
curl http://127.0.0.1:5000/api/reports/category
```

`PATCH` only advances one step; call it once for each transition. Repeating a transition after another warden has advanced the ticket returns `409 Conflict`.

## Tests

The tests use Python's built-in `unittest` runner and create a disposable SQLite file, leaving the real `complaints.db` untouched:

```bash
source venv/bin/activate
python -m unittest discover -s tests -v
```

## Inspect SQLite

Install the SQLite CLI if required, then:

```bash
sqlite3 complaints.db
```

Useful commands inside the SQLite prompt:

```sql
.tables
.schema categories
.schema tickets
SELECT * FROM categories;
SELECT * FROM tickets;
SELECT status, COUNT(*) FROM tickets GROUP BY status;
.quit
```

The database file is ignored by Git. Do not commit it; it is generated automatically from `schema.sql`.

## Three-minute demo

1. Start the server and show `GET /` and `/api/db-check`.
2. List the example categories, then submit a complaint with `POST /api/tickets`; point out its generated ticket ID and `Open` status.
3. Track that ID with `GET /api/tickets/<id>` and show the category handler.
4. List warden tickets, advance the ticket to `In progress`, then to `Closed`.
5. Try to reopen it to show the conflict response, then display both reports.

## Viva questions to practice

1. **Why Flask?** It provides simple URL routing and JSON responses without a large framework.
2. **Why SQLite?** It stores this small project's data in one local file and needs no database server.
3. **What is a primary key?** A unique identifier for each row, such as `ticket_id`.
4. **How does a ticket reference its category?** `tickets.cat_id` is a foreign key to `categories.cat_id`.
5. **How is the foreign key enabled?** Every new SQLite connection runs `PRAGMA foreign_keys = ON`.
6. **Why use SQL placeholders?** They keep user values separate from SQL syntax and prevent SQL injection.
7. **How is a ticket ID generated?** SQLite assigns it through `INTEGER PRIMARY KEY AUTOINCREMENT`.
8. **How is a blank description rejected?** The API validates it and the table has a `CHECK(length(trim(description)) > 0)` constraint.
9. **Where does the submission time come from?** SQLite's `CURRENT_TIMESTAMP` default.
10. **What does `sqlite3.Row` do?** It lets query results be accessed by column name as well as position.
11. **Why use `pathlib`?** It builds a reliable database path independent of the shell's current directory.
12. **How are connections closed safely?** The `get_connection` context manager commits on success, rolls back on error, and closes in `finally`.
13. **What does `GROUP BY` do in the reports?** It groups rows by status or category so `COUNT()` can summarize each group.
14. **How do category reports include categories with no complaints?** A `LEFT JOIN` keeps every category; `COUNT(ticket_id)` is zero when there is no ticket.
15. **How are competing wardens handled?** `BEGIN IMMEDIATE` serializes writers; each transition checks the current status and only updates the expected old status.
16. **Why return HTTP 409?** It indicates the requested update conflicts with the ticket's current state, such as another warden already advancing it.
17. **Why use a test database?** Tests can create and destroy their own database without changing real project data.
18. **What is the trigger for?** It enforces allowed status changes inside SQLite, even if a write bypasses the Flask route.

Access rules for the API: not logged in → `401`; logged in with the wrong role → `403`. Students asking for another student's ticket get `404`, so ticket numbers cannot be probed. Categories and `/api/db-check` stay public.
