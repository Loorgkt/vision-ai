# SQL essentials

## Statements
CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
SELECT col FROM t WHERE cond ORDER BY col LIMIT n;
INSERT INTO t (a, b) VALUES (?, ?); UPDATE t SET a = ? WHERE id = ?; DELETE FROM t WHERE id = ?;

## Safety
ALWAYS use parameter placeholders (?, :name) — never concatenate user input into SQL.
Parameter binding prevents SQL injection.

## Indexes and joins
CREATE INDEX idx_name ON t(name); joins: SELECT * FROM a JOIN b ON a.id = b.a_id.

## SQLite in Python
sqlite3.connect(path); conn.execute('SELECT ...', (param,)); conn.commit();
Use `with conn:` for automatic commit/rollback.
