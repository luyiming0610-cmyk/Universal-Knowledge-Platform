"""Durable task queue with concurrency control and restart recovery."""

import json
import sqlite3
import threading
import time
import uuid

from contextlib import contextmanager
from config import DATA_DIR


DB = DATA_DIR / "tasks.sqlite3"

KINDS = {
    "document_parse",
    "index_sync",
    "wiki_compile",
    "graph_build",
    "impact_analysis",
    "vault_sync",
    "quality_evaluation",
}

WRITE_KINDS = KINDS - {
    "impact_analysis",
    "quality_evaluation",
}

_thread = None
_lock = threading.Lock()


# ==================================================
# 1. 数据库连接
# ==================================================

@contextmanager
def connect():

    db = sqlite3.connect(DB, timeout=15)

    db.row_factory = sqlite3.Row

    try:

        yield db
        db.commit()

    except Exception:

        db.rollback()
        raise

    finally:

        db.close()


# ==================================================
# 2. 初始化任务数据库
# ==================================================

def init():

    DB.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with connect() as db:

        db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                knowledge_base TEXT NOT NULL,
                kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                step TEXT NOT NULL DEFAULT '',
                log_json TEXT NOT NULL DEFAULT '[]',
                error TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                idempotency_key TEXT,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,
                started_at TEXT,
                finished_at TEXT,
                cancel_requested INTEGER NOT NULL
                    DEFAULT 0,
                result_json TEXT
            );

            CREATE UNIQUE INDEX IF NOT EXISTS
                task_idempotency

            ON tasks (
                knowledge_base,
                kind,
                idempotency_key
            )

            WHERE idempotency_key IS NOT NULL;

            CREATE INDEX IF NOT EXISTS task_queue
            ON tasks(status, created_at);
        """)


# ==================================================
# 3. 检查维护状态
# ==================================================

def ensure_available():

    from core.backup import maintenance

    if maintenance():

        raise ValueError(
            "System maintenance is active"
        )


# ==================================================
# 4. 写任务并发保护
# ==================================================

def ensure_write_available(
    db,
    kb,
    exclude_task=None,
):

    kinds = sorted(WRITE_KINDS)

    placeholders = ",".join(
        "?" for _ in kinds
    )

    sql = f"""
        SELECT id

        FROM tasks

        WHERE knowledge_base = ?

          AND status IN ('queued', 'running')

          AND kind IN ({placeholders})
    """

    args = [kb, *kinds]

    if exclude_task is not None:

        sql += " AND id != ?"

        args.append(exclude_task)

    sql += " LIMIT 1"

    existing = db.execute(
        sql,
        args,
    ).fetchone()

    if existing:

        raise ValueError(
            "A write task is already pending "
            "for this knowledge base"
        )


# ==================================================
# 5. 提交任务
# ==================================================

def submit(kb, kind, payload, key=None):

    if kind not in KINDS:

        raise ValueError("Invalid task kind")

    if not isinstance(payload, dict):

        raise ValueError("Invalid task payload")

    payload_json = json.dumps(
        payload,
        ensure_ascii=False,
    )

    if len(payload_json) > 100000:

        raise ValueError("Task payload too large")

    init()

    from core.profiles import current

    task_rules = current(kb).get(
        "task_rules",
        {},
    )

    with connect() as db:

        db.execute("BEGIN IMMEDIATE")

        ensure_available()

        # 幂等任务优先返回，避免重复提交。

        existing = None

        if key:

            existing = db.execute("""
                SELECT *

                FROM tasks

                WHERE knowledge_base = ?
                  AND kind = ?
                  AND idempotency_key = ?
            """, (
                kb,
                kind,
                key,
            )).fetchone()

        if existing:

            if json.loads(
                existing["payload_json"]
            ) != payload:

                raise ValueError(
                    "Idempotency key payload conflict"
                )

            result = dict(existing)

        else:

            if kind == "wiki_compile":

                recent = db.execute("""
                    SELECT COUNT(*)

                    FROM tasks

                    WHERE knowledge_base = ?
                      AND kind = 'wiki_compile'

                      AND created_at >=
                          datetime('now', '-1 hour')
                """, (kb,)).fetchone()[0]

                limit = task_rules.get(
                    "max_wiki_compilations_per_hour",
                    5,
                )

                if recent >= limit:

                    raise ValueError(
                        "Wiki compilation limit reached"
                    )

            if kind in WRITE_KINDS:

                ensure_write_available(
                    db,
                    kb,
                )

            task_id = uuid.uuid4().hex

            db.execute("""
                INSERT INTO tasks (
                    id,
                    knowledge_base,
                    kind,
                    payload_json,
                    status,
                    idempotency_key
                )

                VALUES (?, ?, ?, ?, 'queued', ?)
            """, (
                task_id,
                kb,
                kind,
                payload_json,
                key,
            ))

            result = dict(
                db.execute("""
                    SELECT *

                    FROM tasks

                    WHERE id = ?
                """, (task_id,)).fetchone()
            )

    if result["status"] == "queued":

        start_worker()

    return result


# ==================================================
# 6. 查询任务
# ==================================================

def get(task_id, kb):

    init()

    with connect() as db:

        row = db.execute("""
            SELECT *

            FROM tasks

            WHERE id = ?
              AND knowledge_base = ?
        """, (
            task_id,
            kb,
        )).fetchone()

        if not row:

            raise ValueError("Task not found")

        return dict(row)


def list_tasks(kb):

    init()

    with connect() as db:

        return [
            dict(row)

            for row in db.execute("""
                SELECT *

                FROM tasks

                WHERE knowledge_base = ?

                ORDER BY created_at DESC

                LIMIT 100
            """, (kb,))
        ]


# ==================================================
# 7. 取消任务
# ==================================================

def cancel(task_id, kb):

    with connect() as db:

        db.execute("BEGIN IMMEDIATE")

        ensure_available()

        row = db.execute("""
            SELECT *

            FROM tasks

            WHERE id = ?
              AND knowledge_base = ?
        """, (
            task_id,
            kb,
        )).fetchone()

        if not row:

            raise ValueError("Task not found")

        if row["status"] == "queued":

            db.execute("""
                UPDATE tasks

                SET status = 'cancelled',
                    step = 'cancelled',
                    finished_at = CURRENT_TIMESTAMP

                WHERE id = ?
            """, (task_id,))

        elif row["status"] == "running":

            db.execute("""
                UPDATE tasks

                SET cancel_requested = 1

                WHERE id = ?
            """, (task_id,))

    return get(task_id, kb)


# ==================================================
# 8. 重试任务
# ==================================================

def retry(task_id, kb):

    with connect() as db:

        db.execute("BEGIN IMMEDIATE")

        ensure_available()

        row = db.execute("""
            SELECT *

            FROM tasks

            WHERE id = ?
              AND knowledge_base = ?
        """, (
            task_id,
            kb,
        )).fetchone()

        if not row:

            raise ValueError("Task not found")

        if (
            row["status"] not in {
                "failed",
                "cancelled",
            }

            or row["attempts"] >= 3
        ):

            raise ValueError(
                "Task cannot be retried"
            )

        # 重试同样必须满足写入并发约束。

        if row["kind"] in WRITE_KINDS:

            ensure_write_available(
                db,
                kb,
                exclude_task=task_id,
            )

        db.execute("""
            UPDATE tasks

            SET status = 'queued',
                cancel_requested = 0,
                error = NULL,
                progress = 0,
                step = '',
                started_at = NULL,
                finished_at = NULL,
                result_json = NULL

            WHERE id = ?
        """, (task_id,))

    start_worker()

    return get(task_id, kb)


# ==================================================
# 9. 实际任务执行
# ==================================================

def run_task(kind, kb, payload):

    if kind == "document_parse":

        from core.document_loader import load_documents
        from knowledge_api import get_directory

        documents = load_documents(
            get_directory(kb),
            kb,
        )

        return {
            "documents": len(documents),
        }

    if kind == "index_sync":

        from knowledge_api import sync_knowledge_base

        return sync_knowledge_base(kb)

    if kind == "wiki_compile":

        from core.wiki_engine import compile_source
        from core.profiles import current

        limit = current(kb).get(
            "task_rules",
            {},
        ).get(
            "max_wiki_chunks",
            8,
        )

        max_chunks = min(
            max(
                int(
                    payload.get(
                        "max_chunks",
                        limit,
                    )
                ),
                1,
            ),
            limit,
        )

        return compile_source(
            knowledge_base=kb,
            source=payload["source"],
            max_chunks=max_chunks,
        )

    if kind == "graph_build":

        from core.knowledge_graph import (
            build_from_approved,
        )

        return build_from_approved(kb)

    if kind == "impact_analysis":

        from core.knowledge_graph import impact

        return impact(
            kb,
            payload["kind"],
            payload["identifier"],
            min(
                int(payload.get("depth", 4)),
                20,
            ),
        )

    if kind == "vault_sync":

        from core.wiki_sync import apply_sync

        from core.wiki_engine import (
            connect as wiki_connect,
        )

        from contextlib import closing

        with closing(wiki_connect()) as db:

            row = db.execute("""
                SELECT knowledge_base

                FROM vault_registry

                WHERE id = ?
            """, (
                payload["vault_id"],
            )).fetchone()

            if not row or row[0] != kb:

                raise ValueError(
                    "Vault does not belong "
                    "to knowledge base"
                )

        allow_delete = payload.get(
            "allow_delete",
            False,
        )

        if not isinstance(allow_delete, bool):

            raise ValueError(
                "allow_delete must be boolean"
            )

        return apply_sync(
            payload["vault_id"],
            allow_delete=allow_delete,
        )

    if kind == "quality_evaluation":

        from evaluation_api import (
            EvaluationRequest,
            evaluate,
        )

        return evaluate(
            EvaluationRequest(
                knowledge_base=kb,
                **payload,
            )
        )

    raise ValueError("Unsupported task")


# ==================================================
# 10. 后台工作线程
# ==================================================

def work():

    global _thread

    from core.backup import maintenance

    while True:

        row = None
        paused = False

        # 与 start_worker 共用线程锁。
        # 避免退出时新任务无人处理。

        with _lock:

            with connect() as db:

                db.execute("BEGIN IMMEDIATE")

                if maintenance():

                    paused = True

                else:

                    row = db.execute("""
                        SELECT *

                        FROM tasks

                        WHERE status = 'queued'

                        ORDER BY created_at, id

                        LIMIT 1
                    """).fetchone()

                    if row is not None:

                        db.execute("""
                            UPDATE tasks

                            SET status = 'running',
                                step = 'executing',
                                progress = 10,
                                attempts = attempts + 1,
                                started_at =
                                    CURRENT_TIMESTAMP,
                                result_json = NULL,
                                error = NULL

                            WHERE id = ?
                        """, (row["id"],))

            if row is None and not paused:

                if (
                    _thread
                    is threading.current_thread()
                ):

                    _thread = None

                return

        # 维护期间释放数据库事务和线程锁。

        if paused:

            time.sleep(0.2)

            continue

        result = None

        try:

            result = run_task(
                row["kind"],
                row["knowledge_base"],
                json.loads(row["payload_json"]),
            )

            # Vault 同步必须取得业务成功结果。

            if row["kind"] == "vault_sync":

                if not isinstance(result, dict):

                    raise RuntimeError(
                        "Invalid vault sync result"
                    )

                if result.get("status") != "success":

                    raise RuntimeError(
                        "Vault sync did not complete: "
                        + str(
                            result.get(
                                "status",
                                "unknown",
                            )
                        )
                    )

            with connect() as db:

                cancelled = db.execute("""
                    SELECT cancel_requested

                    FROM tasks

                    WHERE id = ?
                """, (row["id"],)).fetchone()[0]

                step = (
                    "completed_before_cancel"

                    if cancelled

                    else "finished"
                )

                db.execute("""
                    UPDATE tasks

                    SET status = 'succeeded',
                        step = ?,
                        progress = 100,
                        result_json = ?,
                        finished_at =
                            CURRENT_TIMESTAMP

                    WHERE id = ?
                """, (
                    step,

                    json.dumps(
                        result,
                        ensure_ascii=False,
                        default=str,
                    ),

                    row["id"],
                ))

        except Exception as exc:

            error = str(exc)[:1000]

            logs = [{
                "step": "executing",
                "error": error,
            }]

            with connect() as db:

                db.execute("""
                    UPDATE tasks

                    SET status = 'failed',
                        step = 'failed',
                        error = ?,
                        log_json = ?,
                        result_json = ?,
                        finished_at =
                            CURRENT_TIMESTAMP

                    WHERE id = ?
                """, (
                    error,

                    json.dumps(
                        logs,
                        ensure_ascii=False,
                    ),

                    json.dumps(
                        result,
                        ensure_ascii=False,
                        default=str,
                    )

                    if result is not None

                    else None,

                    row["id"],
                ))


# ==================================================
# 11. 启动后台线程
# ==================================================

def start_worker():

    global _thread

    with _lock:

        if (
            _thread is None

            or not _thread.is_alive()
        ):

            _thread = threading.Thread(
                target=work,
                name="knowledge-task-worker",
                daemon=True,
            )

            _thread.start()


# ==================================================
# 12. 服务重启恢复
# ==================================================

def recover():

    init()

    with connect() as db:

        db.execute("BEGIN IMMEDIATE")

        db.execute("""
            UPDATE tasks

            SET status = 'queued',
                step = 'recovered_after_restart',
                error =
                    'Process interrupted; retrying',
                started_at = NULL,
                finished_at = NULL,
                cancel_requested = 0

            WHERE status = 'running'
              AND attempts < 3
              AND cancel_requested = 0
        """)

        db.execute("""
            UPDATE tasks

            SET status = 'failed',
                step = 'recovery_failed',
                error =
                    'Interrupted task requires review',
                finished_at = CURRENT_TIMESTAMP

            WHERE status = 'running'
        """)

    start_worker()