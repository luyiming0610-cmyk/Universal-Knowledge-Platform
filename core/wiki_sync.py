import argparse
import hashlib
import json
import re

from contextlib import closing
from pathlib import Path

import requests

from core.wiki_engine import connect, now, WIKI_DIR
from core.obsidian_adapter import init_registry
from knowledge_api import get_directory


API_BASE = "http://127.0.0.1:8000"


def init_sync(db):

    init_registry(db)

    db.executescript("""
        CREATE TABLE IF NOT EXISTS vault_index_map (
            vault_id INTEGER NOT NULL,
            path TEXT NOT NULL,
            source TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            updated_at TEXT NOT NULL,

            PRIMARY KEY(vault_id, path),
            UNIQUE(vault_id, source),

            FOREIGN KEY(vault_id)
                REFERENCES vault_registry(id)
        );

        CREATE TABLE IF NOT EXISTS sync_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vault_id INTEGER NOT NULL,
            knowledge_base TEXT NOT NULL,
            path TEXT NOT NULL,
            source TEXT NOT NULL,
            action TEXT NOT NULL,
            invalidated_revisions INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
    """)


def digest(content):

    return hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()


def source_name(vault_id, path):

    identity = hashlib.sha256(
        path.encode("utf-8")
    ).hexdigest()[:32]

    return f"vault_{vault_id}_{identity}.md"


def api_request(method, endpoint, **kwargs):

    # Vault sync runs as an authorized local task; avoid a second HTTP identity.
    import io
    import re
    from fastapi import UploadFile
    from knowledge_api import list_documents, upload_document, delete_document
    match=re.fullmatch(r'/knowledge-bases/([a-z0-9_-]+)/documents',endpoint)
    if match:
        kb=match.group(1)
        if method=='GET': return list_documents(kb)
        if method=='POST':
            filename,content,_=kwargs['files']['file']
            return upload_document(
                kb,
                UploadFile(
                    file=io.BytesIO(content),
                    filename=filename,
                ),
                overwrite=(
                    kwargs.get('params', {}).get('overwrite')
                    == 'true'
                ),
                metadata_json="{}",
            )
        if method=='DELETE': return delete_document(kb,source=kwargs['params']['source'])

    response = requests.request(
        method,
        API_BASE + endpoint,
        timeout=(5, 300),
        **kwargs,
    )

    if not response.ok:
        raise RuntimeError(
            f"API {response.status_code}: "
            f"{response.text[:500]}"
        )

    return response.json()


def get_registry(db, vault_id):

    registry = db.execute("""
        SELECT *
        FROM vault_registry
        WHERE id = ?
    """, (vault_id,)).fetchone()

    if registry is None:
        raise ValueError("知识来源不存在")

    root = Path(
        registry["root_path"]
    ).resolve(strict=True)

    export_root = (
        WIKI_DIR / "exports"
    ).resolve()

    # 禁止将系统自身导出的知识作为独立原始资料
    if root.is_relative_to(export_root):

        raise ValueError(
            "该 Vault 是系统自身导出的知识，"
            "禁止循环导入 RAG"
        )

    manifest = root / "manifest.json"

    if manifest.is_file():

        try:
            data = json.loads(
                manifest.read_text(
                    encoding="utf-8-sig"
                )
            )
        except (ValueError, OSError):
            data = {}

        if (
            isinstance(data, dict)
            and data.get("format")
            == "universal-knowledge-markdown"
        ):
            raise ValueError(
                "检测到系统生成的知识导出目录"
            )

    return dict(registry)


def read_registered_notes(db, vault_id):

    rows = db.execute("""
        SELECT *
        FROM vault_notes
        WHERE vault_id = ?
        ORDER BY path
    """, (vault_id,)).fetchall()

    notes = {}

    for row in rows:

        content = row["content"]

        # 防止复制到其他目录的系统知识再次编译
        if content.startswith("---"):

            parts = content.split("---", 2)

            if len(parts) >= 3 and re.search(
                r"(?m)^type:\s*knowledge-(claim|index)\s*$",
                parts[1],
            ):
                raise ValueError(
                    f"检测到派生知识文件: {row['path']}"
                )

        if not content.strip():

            raise ValueError(
                f"不能同步空笔记: {row['path']}"
            )

        notes[row["path"]] = {
            "content": content,
            "fingerprint": digest(content),
        }

    return notes


def read_mapping(db, vault_id):

    rows = db.execute("""
        SELECT *
        FROM vault_index_map
        WHERE vault_id = ?
    """, (vault_id,)).fetchall()

    return {
        row["path"]: dict(row)
        for row in rows
    }


def file_digest(path):

    if path.is_symlink():

        raise RuntimeError(
            f"拒绝处理符号链接: {path.name}"
        )

    if not path.exists():
        return None

    if not path.is_file():
        raise RuntimeError("目标不是普通文件")

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def get_indexed_documents(knowledge_base):

    result = api_request(
        "GET",
        f"/knowledge-bases/{knowledge_base}/documents",
    )

    return {
        item["source"]: item
        for item in result["documents"]
    }


def build_plan(db, vault_id):

    registry = get_registry(db, vault_id)

    kb = registry["knowledge_base"]

    directory = get_directory(kb)

    notes = read_registered_notes(db, vault_id)

    mapping = read_mapping(db, vault_id)

    indexed = get_indexed_documents(kb)

    operations = []

    for path in sorted(set(notes) | set(mapping)):

        note = notes.get(path)
        previous = mapping.get(path)

        source = (
            previous["source"]
            if previous
            else source_name(vault_id, path)
        )

        target = directory / source

        actual_hash = file_digest(target)

        is_indexed = indexed.get(
            source, {}
        ).get("indexed", False)

        reason = None

        if previous is None:

            if actual_hash is not None or source in indexed:
                action = "blocked"
                reason = "目标文件已存在，归属未确认"

            else:
                action = "added"

        elif actual_hash != previous["fingerprint"]:

            action = "blocked"
            reason = "目标文件缺失或被外部修改"

        elif note is None:

            action = "deleted"

        elif note["fingerprint"] != previous["fingerprint"]:

            action = "modified"

        elif not is_indexed:

            action = "blocked"
            reason = "原始文件存在，但向量索引未同步"

        else:

            action = "unchanged"

        operations.append({
            "path": path,
            "source": source,
            "action": action,
            "reason": reason,
        })

    return registry, notes, operations


def summarize(registry, operations):

    result = {
        "vault_id": registry["id"],
        "knowledge_base": registry["knowledge_base"],
        "total": len(operations),
    }

    for action in [
        "added",
        "modified",
        "deleted",
        "unchanged",
        "blocked",
    ]:

        result[action] = sum(
            item["action"] == action
            for item in operations
        )

    result["operations"] = operations

    return result


def preview_sync(vault_id):

    with closing(connect()) as db:

        init_sync(db)

        registry, _, operations = build_plan(
            db, vault_id
        )

        return {
            "status": "preview",
            **summarize(registry, operations),
        }


def invalidate_knowledge(
    db,
    knowledge_base,
    source,
):

    cursor = db.execute("""
        UPDATE revisions
        SET state = 'stale'

        WHERE knowledge_base = ?
          AND source = ?
          AND state = 'current'
    """, (
        knowledge_base,
        source,
    ))

    return cursor.rowcount


def record_sync(
    db,
    vault_id,
    knowledge_base,
    item,
    invalidated,
):

    db.execute("""
        INSERT INTO sync_events (
            vault_id,
            knowledge_base,
            path,
            source,
            action,
            invalidated_revisions,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        vault_id,
        knowledge_base,
        item["path"],
        item["source"],
        item["action"],
        invalidated,
        now(),
    ))


def _apply_sync_unlocked(
    vault_id,
    allow_delete=False,
):

    with closing(connect()) as db:

        init_sync(db)

        registry, notes, operations = build_plan(
            db, vault_id
        )

        summary = summarize(
            registry, operations
        )

        if summary["blocked"]:

            return {
                "status": "blocked",
                **summary,
            }

        if summary["deleted"] and not allow_delete:

            return {
                "status": "confirmation_required",
                "message": "存在删除操作，需要显式授权",
                **summary,
            }

        kb = registry["knowledge_base"]

        completed = []
        invalidated_total = 0

        for item in operations:

            action = item["action"]

            if action == "unchanged":
                continue

            path = item["path"]
            source = item["source"]

            try:

                # HTTP 调用前不得持有 Wiki 数据库写锁.

                # 每次写入前重新检查归属及变化状态
                fresh_registry, fresh_notes, fresh_plan = (
                    build_plan(db, vault_id)
                )

                fresh = next(
                    (
                        entry for entry in fresh_plan
                        if entry["path"] == path
                    ),
                    None,
                )

                if (
                    fresh_registry["knowledge_base"] != kb
                    or fresh != item
                    or fresh_notes.get(path) != notes.get(path)
                ):
                    raise RuntimeError(
                        "同步计划已变化，请重新预览"
                    )

                previous_revision_ids = [
                    row["id"]
                    for row in db.execute("""
                        SELECT id FROM revisions
                        WHERE knowledge_base = ?
                          AND source = ?
                          AND state = 'current'
                    """, (kb, source))
                ]

                target = get_directory(kb) / source

                if action in {"added", "modified"}:

                    note = notes[path]

                    api_request(
                        "POST",
                        f"/knowledge-bases/{kb}/documents",
                        params={
                            "overwrite": (
                                "true"
                                if action == "modified"
                                else "false"
                            )
                        },
                        files={
                            "file": (
                                source,
                                note["content"].encode("utf-8"),
                                "text/markdown",
                            )
                        },
                    )

                    indexed = get_indexed_documents(kb)

                    if not indexed.get(
                        source, {}
                    ).get("indexed", False):

                        raise RuntimeError(
                            "文档已上传，但索引未确认"
                        )

                    if (
                        file_digest(target)
                        != note["fingerprint"]
                    ):
                        raise RuntimeError(
                            "上传后的文件指纹不匹配"
                        )

                    db.execute("""
                        INSERT INTO vault_index_map (
                            vault_id,
                            path,
                            source,
                            fingerprint,
                            updated_at
                        )

                        VALUES (?, ?, ?, ?, ?)

                        ON CONFLICT(vault_id, path)
                        DO UPDATE SET
                            fingerprint =
                                excluded.fingerprint,
                            updated_at =
                                excluded.updated_at
                    """, (
                        vault_id,
                        path,
                        source,
                        note["fingerprint"],
                        now(),
                    ))

                elif action == "deleted":

                    api_request(
                        "DELETE",
                        f"/knowledge-bases/{kb}/documents",
                        params={"source": source},
                    )

                    if target.exists():
                        raise RuntimeError(
                            "目标文件删除未完成"
                        )

                    db.execute("""
                        DELETE FROM vault_index_map
                        WHERE vault_id = ?
                          AND path = ?
                    """, (
                        vault_id,
                        path,
                    ))

                invalidated = 0

                for revision_id in previous_revision_ids:

                    revision = db.execute("""
                        SELECT state
                        FROM revisions
                        WHERE id = ?
                    """, (revision_id,)).fetchone()

                    if (
                        revision is None
                        or revision["state"] != "current"
                    ):
                        invalidated += 1

                if (
                    action in {"modified", "deleted"}
                    and invalidated != len(previous_revision_ids)
                ):
                    raise RuntimeError(
                        "原始文档已变化，但旧知识版本尚未全部失效"
                    )

                record_sync(
                    db,
                    vault_id,
                    kb,
                    item,
                    invalidated,
                )

                db.commit()

                invalidated_total += invalidated

                completed.append({
                    **item,
                    "invalidated_revisions": invalidated,
                })

            except Exception as exc:

                db.rollback()

                return {
                    "status": "partial_failure",
                    "completed": completed,
                    "failed": item,
                    "error": str(exc),
                    "message": (
                        "已停止后续同步，"
                        "请核对文件与索引状态"
                    ),
                }

        return {
            "status": "success",
            "knowledge_base": kb,
            "completed_count": len(completed),
            "invalidated_revisions": invalidated_total,
            "completed": completed,
        }




def apply_sync(vault_id, allow_delete=False):

    import sqlite3

    lock_path = WIKI_DIR / "vault_sync_lock.sqlite3"

    lock_db = sqlite3.connect(
        lock_path,
        timeout=2,
    )

    try:

        try:

            lock_db.execute("BEGIN IMMEDIATE")

        except sqlite3.OperationalError as exc:

            if "locked" not in str(exc).lower():
                raise

            return {
                "status": "blocked",
                "reason": "another_sync_running",
                "message": "已有知识同步任务正在执行",
            }

        return _apply_sync_unlocked(
            vault_id,
            allow_delete,
        )

    finally:

        lock_db.close()


def list_pending_compilation(vault_id):

    with closing(connect()) as db:

        init_sync(db)

        registry = get_registry(db, vault_id)

        rows = db.execute("""
            SELECT
                m.path,
                m.source,
                m.fingerprint

            FROM vault_index_map m

            WHERE m.vault_id = ?

              AND NOT EXISTS (
                  SELECT 1
                  FROM revisions r
                  WHERE r.knowledge_base = ?
                    AND r.source = m.source
                    AND r.state = 'current'
              )

            ORDER BY m.path
        """, (
            vault_id,
            registry["knowledge_base"],
        )).fetchall()

        return {
            "knowledge_base": registry["knowledge_base"],
            "pending": [
                dict(row) for row in rows
            ],
        }


def sync_history(vault_id):

    with closing(connect()) as db:

        init_sync(db)

        rows = db.execute("""
            SELECT *
            FROM sync_events

            WHERE vault_id = ?

            ORDER BY id DESC
            LIMIT 200
        """, (vault_id,)).fetchall()

        return [dict(row) for row in rows]


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=[
            "preview",
            "apply",
            "pending",
            "history",
        ],
    )

    parser.add_argument(
        "--id",
        type=int,
        required=True,
    )

    parser.add_argument(
        "--allow-delete",
        action="store_true",
    )

    args = parser.parse_args()

    if args.command == "preview":

        result = preview_sync(args.id)

    elif args.command == "apply":

        result = apply_sync(
            args.id,
            args.allow_delete,
        )

    elif args.command == "pending":

        result = list_pending_compilation(
            args.id
        )

    else:

        result = sync_history(args.id)

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
