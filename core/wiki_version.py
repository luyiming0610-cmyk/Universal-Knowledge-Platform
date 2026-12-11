import argparse
import json

from contextlib import closing

from core.wiki_engine import (
    connect,
    now,
    read_source,
    fingerprint,
)


def init_versions(db):

    db.executescript("""
        CREATE TABLE IF NOT EXISTS version_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_base TEXT NOT NULL,
            source TEXT NOT NULL,
            action TEXT NOT NULL,
            from_version INTEGER,
            to_version INTEGER NOT NULL,
            operator TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_version_events
        ON version_events(knowledge_base, source);
    """)


def list_versions(
    knowledge_base="default",
    source=None,
):

    with closing(connect()) as db:

        sql = """
            SELECT
                r.*,
                COUNT(c.id) AS claim_count,
                SUM(
                    CASE WHEN c.review_status = 'approved'
                    THEN 1 ELSE 0 END
                ) AS approved_count
            FROM revisions r
            LEFT JOIN claims c
                ON c.revision_id = r.id
            WHERE r.knowledge_base = ?
        """

        params = [knowledge_base]

        if source:
            sql += " AND r.source = ?"
            params.append(source)

        sql += """
            GROUP BY r.id
            ORDER BY r.source, r.version DESC
        """

        rows = db.execute(
            sql,
            params,
        ).fetchall()

        return [dict(row) for row in rows]


def get_revision(
    db,
    knowledge_base,
    source,
    version,
):

    row = db.execute("""
        SELECT *
        FROM revisions
        WHERE knowledge_base = ?
          AND source = ?
          AND version = ?
    """, (
        knowledge_base,
        source,
        version,
    )).fetchone()

    if row is None:
        raise ValueError(
            f"版本不存在: {source} v{version}"
        )

    return dict(row)


def get_revision_claims(
    db,
    revision_id,
):

    rows = db.execute("""
        SELECT *
        FROM claims
        WHERE revision_id = ?
        ORDER BY id
    """, (revision_id,)).fetchall()

    return [dict(row) for row in rows]


def claim_identity(claim):

    return (
        claim["subject"],
        claim["predicate"],
        claim["value"],
        claim["evidence"],
        claim["chunk_id"],
    )


def compare_versions(
    knowledge_base,
    source,
    old_version,
    new_version,
):

    with closing(connect()) as db:

        old = get_revision(
            db,
            knowledge_base,
            source,
            old_version,
        )

        new = get_revision(
            db,
            knowledge_base,
            source,
            new_version,
        )

        old_claims = get_revision_claims(
            db,
            old["id"],
        )

        new_claims = get_revision_claims(
            db,
            new["id"],
        )

    old_map = {
        claim_identity(c): c
        for c in old_claims
    }

    new_map = {
        claim_identity(c): c
        for c in new_claims
    }

    old_keys = set(old_map)
    new_keys = set(new_map)

    added = [
        new_map[key]
        for key in sorted(new_keys - old_keys)
    ]

    removed = [
        old_map[key]
        for key in sorted(old_keys - new_keys)
    ]

    shared = old_keys & new_keys

    review_changes = []

    for key in sorted(shared):

        before = old_map[key]
        after = new_map[key]

        if (
            before["review_status"]
            != after["review_status"]
        ):
            review_changes.append({
                "subject": before["subject"],
                "predicate": before["predicate"],
                "value": before["value"],
                "before": before["review_status"],
                "after": after["review_status"],
            })

    return {
        "knowledge_base": knowledge_base,
        "source": source,
        "old_version": old_version,
        "new_version": new_version,
        "source_changed": (
            old["fingerprint"]
            != new["fingerprint"]
        ),
        "added_count": len(added),
        "removed_count": len(removed),
        "unchanged_count": len(shared),
        "review_changed_count": len(review_changes),
        "added": added,
        "removed": removed,
        "review_changes": review_changes,
    }


def restore_version(
    knowledge_base,
    source,
    target_version,
    operator,
    reason,
):

    operator = operator.strip()
    reason = reason.strip()

    if not operator or not reason:
        raise ValueError("操作人和原因不能为空")

    with closing(connect()) as db:

        init_versions(db)

        try:

            db.execute("BEGIN IMMEDIATE")

            target = get_revision(
                db,
                knowledge_base,
                source,
                target_version,
            )

            current = db.execute("""
                SELECT *
                FROM revisions
                WHERE knowledge_base = ?
                  AND source = ?
                  AND state = 'current'
                ORDER BY version DESC
                LIMIT 1
            """, (
                knowledge_base,
                source,
            )).fetchone()

            # 原始证据必须仍与目标版本匹配
            chunks = read_source(
                knowledge_base,
                source,
            )

            if (
                not chunks
                or fingerprint(chunks)
                != target["fingerprint"]
            ):
                raise ValueError(
                    "当前索引与历史版本不一致，"
                    "必须先恢复对应原始资料并同步索引"
                )

            if (
                current
                and current["id"] == target["id"]
            ):
                db.rollback()

                return {
                    "status": "unchanged",
                    "version": target_version,
                }

            claims = get_revision_claims(
                db,
                target["id"],
            )

            new_version = db.execute("""
                SELECT COALESCE(MAX(version), 0) + 1
                FROM revisions
                WHERE knowledge_base = ?
                  AND source = ?
            """, (
                knowledge_base,
                source,
            )).fetchone()[0]

            db.execute("""
                UPDATE revisions
                SET state = 'superseded'
                WHERE knowledge_base = ?
                  AND source = ?
                  AND state = 'current'
            """, (
                knowledge_base,
                source,
            ))

            cursor = db.execute("""
                INSERT INTO revisions (
                    knowledge_base,
                    source,
                    fingerprint,
                    version,
                    state,
                    created_at
                )
                VALUES (?, ?, ?, ?, 'current', ?)
            """, (
                knowledge_base,
                source,
                target["fingerprint"],
                new_version,
                now(),
            ))

            revision_id = cursor.lastrowid

            for claim in claims:

                db.execute("""
                    INSERT INTO claims (
                        revision_id,
                        subject,
                        predicate,
                        value,
                        evidence,
                        chunk_id,
                        review_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'pending')
                """, (
                    revision_id,
                    claim["subject"],
                    claim["predicate"],
                    claim["value"],
                    claim["evidence"],
                    claim["chunk_id"],
                ))

            db.execute("""
                INSERT INTO version_events (
                    knowledge_base,
                    source,
                    action,
                    from_version,
                    to_version,
                    operator,
                    reason,
                    created_at
                )
                VALUES (?, ?, 'restore', ?, ?, ?, ?, ?)
            """, (
                knowledge_base,
                source,
                target_version,
                new_version,
                operator,
                reason,
                now(),
            ))

            db.commit()

            return {
                "status": "success",
                "restored_from": target_version,
                "previous_version": (
                    current["version"]
                    if current else None
                ),
                "new_version": new_version,
                "claim_count": len(claims),
                "review_status": "pending",
            }

        except Exception:

            db.rollback()
            raise


def list_version_events(
    knowledge_base,
    source,
):

    with closing(connect()) as db:

        init_versions(db)

        rows = db.execute("""
            SELECT *
            FROM version_events
            WHERE knowledge_base = ?
              AND source = ?
            ORDER BY id DESC
        """, (
            knowledge_base,
            source,
        )).fetchall()

        return [dict(row) for row in rows]


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--knowledge-base",
        default="default",
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    listing = commands.add_parser("list")
    listing.add_argument("--source")

    compare = commands.add_parser("compare")
    compare.add_argument("--source", required=True)
    compare.add_argument("--old", type=int, required=True)
    compare.add_argument("--new", type=int, required=True)

    restore = commands.add_parser("restore")
    restore.add_argument("--source", required=True)
    restore.add_argument("--version", type=int, required=True)
    restore.add_argument("--operator", required=True)
    restore.add_argument("--reason", required=True)

    history = commands.add_parser("history")
    history.add_argument("--source", required=True)

    args = parser.parse_args()

    kb = args.knowledge_base

    if args.command == "list":

        result = list_versions(
            kb,
            args.source,
        )

    elif args.command == "compare":

        result = compare_versions(
            kb,
            args.source,
            args.old,
            args.new,
        )

    elif args.command == "restore":

        result = restore_version(
            kb,
            args.source,
            args.version,
            args.operator,
            args.reason,
        )

    else:

        result = list_version_events(
            kb,
            args.source,
        )

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()