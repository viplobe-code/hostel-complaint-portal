-- Users, complaint categories and tickets.
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL CHECK (length(trim(full_name)) > 0),
    room_no TEXT,
    role TEXT NOT NULL CHECK (role IN ('student', 'warden')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
    cat_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    handler TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    student_name TEXT NOT NULL,
    room_no TEXT NOT NULL,
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK (status IN ('Open', 'In progress', 'Closed')),
    raised_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    user_id INTEGER REFERENCES users(user_id),
    closed_at TEXT,
    FOREIGN KEY (cat_id) REFERENCES categories(cat_id)
);

-- Keep the workflow valid even if a ticket is changed outside the Flask API.
CREATE TRIGGER IF NOT EXISTS tickets_status_transition
BEFORE UPDATE OF status ON tickets
WHEN NOT (
    (OLD.status = 'Open' AND NEW.status = 'In progress') OR
    (OLD.status = 'In progress' AND NEW.status = 'Closed')
)
BEGIN
    SELECT RAISE(ABORT, 'invalid ticket status transition');
END;

-- A new ticket always starts Open (no inserting a ticket that is already closed).
CREATE TRIGGER IF NOT EXISTS tickets_start_open
BEFORE INSERT ON tickets
WHEN NEW.status <> 'Open'
BEGIN
    SELECT RAISE(ABORT, 'a new ticket must start as Open');
END;

-- A description is never empty or only whitespace (spaces, tabs, newlines),
-- on insert or on any later edit. SQLite's trim() alone only strips spaces.
CREATE TRIGGER IF NOT EXISTS tickets_description_not_blank_insert
BEFORE INSERT ON tickets
WHEN length(trim(NEW.description, ' ' || char(9, 10, 11, 12, 13))) = 0
BEGIN
    SELECT RAISE(ABORT, 'description cannot be empty');
END;

CREATE TRIGGER IF NOT EXISTS tickets_description_not_blank_update
BEFORE UPDATE OF description ON tickets
WHEN length(trim(NEW.description, ' ' || char(9, 10, 11, 12, 13))) = 0
BEGIN
    SELECT RAISE(ABORT, 'description cannot be empty');
END;
