"""SQLite conversation store; session IDs are opaque and bound to one KB."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from config import DATA_DIR

DB = DATA_DIR / "conversations.sqlite3"

@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
        db.commit()
    finally:
        db.close()

def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, knowledge_base TEXT NOT NULL, title TEXT NOT NULL,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
          role TEXT NOT NULL CHECK(role IN ('user','assistant')),
          content TEXT NOT NULL, sources_json TEXT NOT NULL DEFAULT '[]',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS ix_messages_session ON messages(session_id,id);
        """)
        columns={row[1] for row in db.execute('PRAGMA table_info(sessions)')}
        if 'owner_user_id' not in columns:
            db.execute('ALTER TABLE sessions ADD COLUMN owner_user_id INTEGER')
        message_columns={row[1] for row in db.execute('PRAGMA table_info(messages)')}
        if 'trace_json' not in message_columns:
            db.execute("ALTER TABLE messages ADD COLUMN trace_json TEXT NOT NULL DEFAULT '{}'")

def get_session(session_id, knowledge_base=None, owner_user_id=None):
    with connect() as db:
        row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None or (knowledge_base is not None and row["knowledge_base"] != knowledge_base) or (owner_user_id is not None and row['owner_user_id']!=owner_user_id):
        raise ValueError("Session not found in knowledge base")
    return dict(row)

def create(knowledge_base, title="New conversation", owner_user_id=None):
    session_id = uuid.uuid4().hex
    with connect() as db:
        db.execute("INSERT INTO sessions(id,knowledge_base,title,owner_user_id) VALUES(?,?,?,?)", (session_id, knowledge_base, title[:120],owner_user_id))
    return get_session(session_id)

def list_sessions(knowledge_base, owner_user_id=None):
    with connect() as db:
        return [dict(x) for x in db.execute("SELECT * FROM sessions WHERE knowledge_base=? AND owner_user_id=? ORDER BY updated_at DESC", (knowledge_base,owner_user_id))]

def messages(session_id, knowledge_base, limit=100):
    get_session(session_id, knowledge_base)
    with connect() as db:
        rows = db.execute("SELECT * FROM (SELECT * FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?) ORDER BY id", (session_id, limit)).fetchall()
    return [{**dict(x), "sources": json.loads(x["sources_json"]),"retrieval_trace":json.loads(x['trace_json'])} for x in rows]

def append_pair(session_id, knowledge_base, question, answer, sources,trace=None):
    get_session(session_id, knowledge_base)
    with connect() as db:
        db.execute("INSERT INTO messages(session_id,role,content) VALUES(?,?,?)", (session_id, "user", question))
        db.execute("INSERT INTO messages(session_id,role,content,sources_json,trace_json) VALUES(?,?,?,?,?)", (session_id, "assistant", answer, json.dumps(sources, ensure_ascii=False),json.dumps(trace or {},ensure_ascii=False)))
        db.execute("UPDATE sessions SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (session_id,))

def rename(session_id, knowledge_base, title):
    get_session(session_id, knowledge_base)
    with connect() as db:
        db.execute("UPDATE sessions SET title=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (title[:120], session_id))
    return get_session(session_id)

def delete(session_id, knowledge_base):
    get_session(session_id, knowledge_base)
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE id=?", (session_id,))

init()
