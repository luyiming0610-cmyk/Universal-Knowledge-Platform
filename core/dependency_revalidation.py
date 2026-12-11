import json
from contextlib import closing

import chromadb

from config import VECTOR_DB_DIR
from core.vector_store import collection_name_for
from core.wiki_engine import connect, now
from core.knowledge_graph import (
    init,
    init_impact_resolution,
)


def init_events(db):

    db.execute("""
        CREATE TABLE IF NOT EXISTS dependency_review_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_base TEXT NOT NULL,
            impact_id INTEGER NOT NULL,
            claim_id INTEGER NOT NULL,
            replacements_json TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)


def get_claim(db, kb, claim_id):

    row = db.execute("""
        SELECT c.*, r.source, r.state, r.version
        FROM claims c
        JOIN revisions r ON c.revision_id = r.id
        WHERE r.knowledge_base = ?
          AND c.id = ?
    """, (kb, claim_id)).fetchone()

    if row is None:
        raise ValueError("Claim not found")

    return dict(row)


def validate_evidence(collection, kb, claim):

    if (
        claim["state"] != "current"
        or claim["review_status"] != "approved"
    ):
        raise ValueError(
            "Claim must be current and approved"
        )

    records = collection.get(
        ids=[claim["chunk_id"]],
        include=["documents", "metadatas"],
    )

    if not records["ids"]:
        raise ValueError("Original evidence missing")

    metadata = records["metadatas"][0]
    content = records["documents"][0]

    if (
        metadata.get("knowledge_base") != kb
        or metadata.get("source") != claim["source"]
        or not claim["evidence"]
        or claim["evidence"] not in (content or "")
    ):
        raise ValueError("Original evidence invalid")


def has_pending_impact(db, kb, claim_id):

    return db.execute("""
        SELECT 1
        FROM graph_impact
        WHERE knowledge_base = ?
          AND claim_id = ?
          AND status = 'pending_revalidation'
    """, (kb, claim_id)).fetchone() is not None


def creates_cycle(db, kb, dependent_id, target_id):

    row = db.execute("""
        WITH RECURSIVE upstream(id) AS (
            SELECT ?

            UNION

            SELECT d.to_id
            FROM knowledge_dependencies d
            JOIN upstream u ON d.from_id = u.id

            WHERE d.knowledge_base = ?
              AND d.from_kind = 'claim'
              AND d.to_kind = 'claim'
              AND d.status != 'superseded'
        )

        SELECT 1
        FROM upstream
        WHERE id = ?
    """, (
        str(target_id),
        kb,
        str(dependent_id),
    )).fetchone()

    return row is not None


def revalidate(
    kb,
    impact_id,
    replacements,
    reviewer,
    reason,
):

    if not reviewer.strip() or not reason.strip():
        raise ValueError("Reviewer and reason required")

    replacements = {
        int(old): int(new)
        for old, new in replacements.items()
    }

    client = chromadb.PersistentClient(
        path=str(VECTOR_DB_DIR)
    )

    collection = client.get_collection(
        collection_name_for(kb)
    )

    with closing(connect()) as db:

        init(db)
        init_impact_resolution(db)
        init_events(db)

        db.commit()
        db.execute("BEGIN IMMEDIATE")

        impact = db.execute("""
            SELECT *
            FROM graph_impact
            WHERE knowledge_base = ?
              AND id = ?
              AND status = 'pending_revalidation'
        """, (kb, impact_id)).fetchone()

        if impact is None:
            raise ValueError("Pending impact not found")

        dependent = get_claim(
            db,
            kb,
            impact["claim_id"],
        )

        dependent_id = dependent["id"]

        if dependent["source"] == impact["source"]:
            raise ValueError(
                "Direct impact requires version replacement"
            )

        # 原始文档没有变化，重新验证现有知识证据。
        validate_evidence(collection, kb, dependent)

        dependencies = db.execute("""
            SELECT *
            FROM knowledge_dependencies
            WHERE knowledge_base = ?
              AND from_kind = 'claim'
              AND from_id = ?
              AND to_kind = 'claim'
              AND status != 'superseded'
        """, (kb, str(dependent_id))).fetchall()

        if not dependencies:
            raise ValueError("No active dependencies")

        existing_ids = {
            int(row["to_id"])
            for row in dependencies
        }

        if set(replacements) - existing_ids:
            raise ValueError("Unknown replacement target")

        validated = []

        # 检查全部依赖知识，而不是只检查其中一条。
        for dependency in dependencies:

            old_id = int(dependency["to_id"])
            new_id = replacements.get(old_id, old_id)

            target = get_claim(db, kb, new_id)

            validate_evidence(collection, kb, target)

            if has_pending_impact(db, kb, new_id):
                raise ValueError(
                    "Upstream knowledge requires revalidation"
                )

            if new_id != old_id:

                # 必须存在已经确认的新旧版本替代关系。
                resolved = db.execute("""
                    SELECT 1
                    FROM impact_resolution_events
                    WHERE knowledge_base = ?
                      AND old_claim_id = ?
                      AND replacement_claim_id = ?
                """, (kb, old_id, new_id)).fetchone()

                if not resolved:
                    raise ValueError(
                        "Replacement has not been reviewed"
                    )

            if creates_cycle(
                db,
                kb,
                dependent_id,
                new_id,
            ):
                raise ValueError("Dependency cycle detected")

            validated.append((
                dict(dependency),
                old_id,
                new_id,
            ))

        # 所有验证通过后才修改依赖。
        for dependency, old_id, new_id in validated:

            if old_id != new_id:

                db.execute("""
                    UPDATE knowledge_dependencies
                    SET status = 'superseded'
                    WHERE id = ?
                      AND knowledge_base = ?
                """, (dependency["id"], kb))

            db.execute("""
                INSERT INTO knowledge_dependencies (
                    knowledge_base,
                    from_kind,
                    from_id,
                    to_kind,
                    to_id,
                    evidence,
                    status
                )
                VALUES (?, 'claim', ?, 'claim', ?, ?, 'valid')

                ON CONFLICT (
                    knowledge_base,
                    from_kind,
                    from_id,
                    to_kind,
                    to_id
                )
                DO UPDATE SET
                    evidence = excluded.evidence,
                    status = 'valid'
            """, (
                kb,
                str(dependent_id),
                str(new_id),
                dependency["evidence"],
            ))

        db.execute("""
            UPDATE graph_impact
            SET status = 'resolved'
            WHERE knowledge_base = ?
              AND id = ?
        """, (kb, impact_id))

        db.execute("""
            INSERT INTO dependency_review_events (
                knowledge_base,
                impact_id,
                claim_id,
                replacements_json,
                reviewer,
                reason,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            kb,
            impact_id,
            dependent_id,
            json.dumps(replacements),
            reviewer,
            reason,
            now(),
        ))

        still_pending = has_pending_impact(
            db,
            kb,
            dependent_id,
        )

        db.commit()

        return {
            "status": "resolved",
            "impact_id": impact_id,
            "claim_id": dependent_id,
            "replacements": replacements,
            "still_pending": still_pending,
            "history_preserved": True,
        }


def history(kb):

    with closing(connect()) as db:

        init_events(db)
        db.commit()

        rows = db.execute("""
            SELECT *
            FROM dependency_review_events
            WHERE knowledge_base = ?
            ORDER BY id DESC
        """, (kb,)).fetchall()

        return [dict(row) for row in rows]