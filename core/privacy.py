"""Minimal telemetry retention and explicitly authorized offline cleanup.

Never automatically delete pre-upgrade rows or user-created content.
"""
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import DATA_DIR

TRACE_KEYS = frozenset({
    'mode', 'top_k', 'candidates', 'rerank', 'vector_weight', 'keyword_weight',
    'reason', 'requested_top_k', 'configured_candidates', 'algorithm',
    'fallback', 'raw_candidates', 'wiki_candidates', 'wiki_evidence_chunks',
    'candidate_count', 'wiki_returned', 'hit_count', 'elapsed_ms',
})
TRACE_ENUMS = {
    'mode': {'vector', 'keyword', 'hybrid', 'adaptive'},
    'reason': {'exact_identifier', 'short_query', 'semantic_query'},
    'algorithm': {'evidence_aware_rrf_v1'},
}


def enabled(name):
    value = os.getenv(name, 'false').strip().lower()
    if value not in {'true', 'false', '1', '0'}:
        raise ValueError(f'Invalid boolean setting: {name}')
    return value in {'true', '1'}


def retention_days():
    value = int(os.getenv('UKP_RETRIEVAL_LOG_RETENTION_DAYS', '30'))
    if not 1 <= value <= 3650:
        raise ValueError('UKP_RETRIEVAL_LOG_RETENTION_DAYS must be 1..3650')
    return value


def cutoff(days):
    if not 1 <= days <= 36500:
        raise ValueError('Retention days must be 1..36500')
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def safe_trace(trace):
    return {key: value for key, value in trace.items()
            if key in TRACE_KEYS and (type(value) in (int, float, bool)
            or (isinstance(value, str) and value in TRACE_ENUMS.get(key, set())))}


def init_events(db):
    db.execute('''CREATE TABLE IF NOT EXISTS adaptive_events(
        id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,question TEXT NOT NULL,
        trace_json TEXT NOT NULL,created_at TEXT NOT NULL,
        retention_managed INTEGER NOT NULL DEFAULT 0)''')
    # Serialize the migration with other writers (caller starts a transaction).
    if 'retention_managed' not in {row[1] for row in db.execute('PRAGMA table_info(adaptive_events)')}:
        db.execute('ALTER TABLE adaptive_events ADD COLUMN retention_managed INTEGER NOT NULL DEFAULT 0')
    db.execute('CREATE INDEX IF NOT EXISTS ix_adaptive_retention ON adaptive_events(retention_managed,created_at)')


def prune_managed(db):
    return db.execute('''DELETE FROM adaptive_events WHERE retention_managed=1
        AND julianday(created_at)<julianday(?)''', (cutoff(retention_days()),)).rowcount


def record_event(db, kb, question, trace, created_at):
    import json

    db.execute('BEGIN IMMEDIATE')
    init_events(db)
    raw = question if enabled('UKP_RETRIEVAL_LOG_RAW_QUERY') else ''
    db.execute('''INSERT INTO adaptive_events(knowledge_base,question,trace_json,created_at,retention_managed)
        VALUES(?,?,?,?,1)''', (kb, raw, json.dumps(safe_trace(trace), ensure_ascii=False), created_at))
    prune_managed(db)
    db.commit()


def startup_cleanup():
    from core.wiki_engine import connect

    with closing(connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        init_events(db)
        count = prune_managed(db)
        db.commit()
        return count


def safe_path(path):
    if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
        raise ValueError(f'Unsafe link: {path}')
    return path


def attachment_root(root=DATA_DIR):
    path = safe_path(Path(root) / 'chat_tmp')
    path.mkdir(parents=True, exist_ok=True)
    return path


# Single database per purge scope, so each database purge is transactional.
SCOPES = {
    'adaptive-events': ('wiki_data/knowledge.sqlite3', 'adaptive_events', 'created_at'),
    'conversations': ('conversations.sqlite3', 'sessions', 'updated_at'),
    'feedback': ('wiki_data/knowledge.sqlite3', 'knowledge_feedback', 'updated_at'),
    'evaluation-datasets': ('wiki_data/knowledge.sqlite3', 'evaluation_datasets', 'created_at'),
    'audit-logs': ('auth.sqlite3', 'audit', 'created_at'),
    'terminal-tasks': ('tasks.sqlite3', 'tasks', 'finished_at'),
}


def existing_db(root, relative):
    path = Path(root)
    for part in Path(relative).parts:
        path = safe_path(path / part)
    return path if path.is_file() else None


def table_exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def database_scope(root, scope, before=None, *, execute=False):
    relative, table, stamp = SCOPES[scope]
    path = existing_db(root, relative)
    if path is None:
        return {}
    # No database creation on inventory/dry-run.
    with closing(sqlite3.connect(path.as_uri() + ('?mode=rw' if execute else '?mode=ro'), uri=True, timeout=10)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        if execute:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('BEGIN IMMEDIATE')
        if not table_exists(db, table):
            return {}
        conditions, params = [], []
        if before is not None:
            conditions.append(f'julianday({stamp}) < julianday(?)')
            params.append(before)
        if scope == 'terminal-tasks':
            conditions.append("status IN ('succeeded','failed','cancelled') AND finished_at IS NOT NULL")
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        selected = f'SELECT id FROM {table}{where}'
        counts = {}
        dependencies = {
            'conversations': [('messages', 'session_id')],
            'feedback': [('feedback_reviews', 'feedback_id'), ('curated_knowledge', 'feedback_id')],
        }.get(scope, [])
        # IDs are globally unique in the existing schemas; no user-supplied SQL.
        for child, foreign in dependencies:
            if table_exists(db, child):
                predicate = f' WHERE {foreign} IN ({selected})'
                counts[child] = db.execute(f'SELECT COUNT(*) FROM {child}{predicate}', params).fetchone()[0]
                if execute:
                    db.execute(f'DELETE FROM {child}{predicate}', params)
        counts[table] = db.execute(f'SELECT COUNT(*) FROM {table}{where}', params).fetchone()[0]
        if execute:
            db.execute(f'DELETE FROM {table}{where}', params)
            db.commit()
        return counts


def attachment_scope(root, before=None, *, execute=False):
    folder = safe_path(Path(root) / 'chat_tmp')
    if not folder.exists():
        return {'attachment_directories': 0}
    selected = []
    for path in folder.iterdir():
        safe_path(path)
        if not path.name.startswith('ukp-chat-') or not path.is_dir():
            continue
        if before and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) >= datetime.fromisoformat(before):
            continue
        # Never recurse through a symlink or junction, including nested entries.
        for base, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                safe_path(Path(base) / name)
        selected.append(path)
    if execute:
        for path in selected:
            shutil.rmtree(path)
    return {'attachment_directories': len(selected)}


def inventory(root):
    result = {scope: database_scope(root, scope) for scope in SCOPES}
    result['chat-attachments'] = attachment_scope(root)
    backups = safe_path(Path(root) / 'backups')
    result['backups'] = {'directories': sum(p.is_dir() for p in backups.iterdir()) if backups.exists() else 0}
    return result


def purge(root, scope, before=None, *, execute=False):
    if scope == 'chat-attachments':
        return attachment_scope(root, before, execute=execute)
    return database_scope(root, scope, before, execute=execute)
