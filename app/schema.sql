PRAGMA foreign_keys=OFF;

CREATE TABLE IF NOT EXISTS team (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    username TEXT,
    telegram_id INTEGER,
    status TEXT
);

CREATE TABLE IF NOT EXISTS doc_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT,
    doc_type TEXT,
    requestor TEXT,
    doc_url TEXT,
    signatory TEXT,
    status TEXT,
    comment TEXT,
    client TEXT,
    unit TEXT,
    create_date TEXT
);
