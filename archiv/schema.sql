PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents (
 id INTEGER PRIMARY KEY,
 sha TEXT UNIQUE NOT NULL, name TEXT NOT NULL, ext TEXT NOT NULL, imported TEXT NOT NULL,
 title TEXT NOT NULL, party TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
 day TEXT NOT NULL DEFAULT '', reference TEXT NOT NULL DEFAULT '', refkey TEXT NOT NULL DEFAULT '',
 amount TEXT NOT NULL DEFAULT '', currency TEXT NOT NULL DEFAULT '', due TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
 state TEXT NOT NULL DEFAULT 'inbox' CHECK(state IN ('inbox','filed','held')),
 note TEXT NOT NULL DEFAULT '', confirmed INTEGER NOT NULL DEFAULT 0,
 warning TEXT NOT NULL DEFAULT '', legacy_id INTEGER UNIQUE, legacy_json TEXT
);
CREATE INDEX IF NOT EXISTS by_reference ON documents(refkey);
CREATE INDEX IF NOT EXISTS by_date ON documents(day);
CREATE TABLE IF NOT EXISTS files (
 doc INTEGER REFERENCES documents, role TEXT, version INTEGER DEFAULT 0, path TEXT NOT NULL,
 sha TEXT NOT NULL, size INTEGER NOT NULL, PRIMARY KEY(doc,role,version));
CREATE TABLE IF NOT EXISTS pages (
 doc INTEGER REFERENCES documents, version INTEGER, number INTEGER,
 text TEXT NOT NULL, source TEXT NOT NULL, warning TEXT NOT NULL,
 PRIMARY KEY(doc,version,number));
CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(doc UNINDEXED,number UNINDEXED,body,tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS meta_fts USING fts5(doc UNINDEXED,title,party,other,tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS labels (
 category TEXT, key TEXT, name TEXT NOT NULL, favorite INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(category,key));
CREATE TABLE IF NOT EXISTS aliases (
 category TEXT, alias TEXT, key TEXT, PRIMARY KEY(category,alias),
 FOREIGN KEY(category,key) REFERENCES labels);
CREATE TABLE IF NOT EXISTS document_tags (
 doc INTEGER REFERENCES documents, tag TEXT, origin TEXT NOT NULL, confirmed INTEGER NOT NULL,
 PRIMARY KEY(doc,tag));
CREATE TABLE IF NOT EXISTS jobs (
 doc INTEGER PRIMARY KEY REFERENCES documents, state TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', claimed REAL);
CREATE TABLE IF NOT EXISTS suggestions (
 doc INTEGER REFERENCES documents, version INTEGER, field TEXT, value TEXT, page INTEGER,
 evidence TEXT, rule TEXT, decision TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS rules (
 id INTEGER PRIMARY KEY, phrase TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
 auto INTEGER DEFAULT 0, active INTEGER DEFAULT 0, version INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, doc INTEGER, actor TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS imports (
 id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, doc INTEGER REFERENCES documents, source TEXT,
 sha TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS clients (name TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS grants (
 client TEXT REFERENCES clients ON DELETE CASCADE, doc INTEGER REFERENCES documents,
 fulltext INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(client,doc));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_text (
 doc INTEGER PRIMARY KEY REFERENCES documents, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_labels (
 category TEXT, legacy_id INTEGER, name TEXT NOT NULL, PRIMARY KEY(category,legacy_id));
CREATE VIRTUAL TABLE IF NOT EXISTS photos_fts USING fts5(
 body,source UNINDEXED,tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS summaries_fts USING fts5(
 body,source UNINDEXED,tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS accounts (
 login TEXT PRIMARY KEY, digest TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('reader','editor')),
 active INTEGER NOT NULL DEFAULT 1, generation INTEGER NOT NULL DEFAULT 1, legacy_id INTEGER UNIQUE);
CREATE TABLE IF NOT EXISTS permissions (
 login TEXT REFERENCES accounts, doc INTEGER REFERENCES documents, editable INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(login,doc));
CREATE TABLE IF NOT EXISTS trash (
 doc INTEGER PRIMARY KEY REFERENCES documents, removed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
PRAGMA user_version=5;
