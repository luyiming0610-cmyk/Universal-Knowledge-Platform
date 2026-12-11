import argparse
import json
import unicodedata

from contextlib import closing
from itertools import combinations

from core.wiki_engine import connect, now


VALID_STATUSES = {
    "pending",
    "approved",
    "rejected",
}


def init_governance(db):

    db.executescript("""
        CREATE TABLE IF NOT EXISTS review_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id INTEGER NOT NULL,
            previous_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(claim_id) REFERENCES claims(id)
        );

        CREATE INDEX IF NOT EXISTS idx_review_events
        ON review_events(claim_id);
    """)


def normalize(value):

    value = unicodedata.normalize(
        "NFKC",
        str(value),
    )

    return " ".join(
        value.casefold().split()
    )


def list_claims(
    knowledge_base="default",
    status=None,
    current_only=True,
):

    if status and status not in VALID_STATUSES:
        raise ValueError("无效的审核状态")

    with closing(connect()) as db:

        init_governance(db)

        sql = """
            SELECT
                c.*,
                r.knowledge_base,
                r.source,
                r.version,
                r.state AS revision_state
            FROM claims c
            JOIN revisions r
              ON c.revision_id = r.id
            WHERE r.knowledge_base = ?
        """

        params = [knowledge_base]

        if current_only:
            sql += " AND r.state = 'current'"

        if status:
            sql += " AND c.review_status = ?"
            params.append(status)

        sql += " ORDER BY c.id"

        rows = db.execute(
            sql,
            params,
        ).fetchall()

        return [dict(row) for row in rows]


def review_claim(
    claim_id,
    decision,
    reviewer,
    reason,
    knowledge_base="default",
):

    if decision not in VALID_STATUSES:
        raise ValueError("无效的审核决定")

    reviewer = reviewer.strip()
    reason = reason.strip()

    if not reviewer or not reason:
        raise ValueError("审核人及审核原因不能为空")

    with closing(connect()) as db:

        init_governance(db)

        try:

            db.execute("BEGIN IMMEDIATE")

            row = db.execute("""
                SELECT
                    c.*,
                    r.state AS revision_state,
                    r.knowledge_base
                FROM claims c
                JOIN revisions r
                  ON c.revision_id = r.id
                WHERE c.id = ?
                  AND r.knowledge_base = ?
            """, (
                claim_id,
                knowledge_base,
            )).fetchone()

            if row is None:
                raise ValueError("知识条目不存在")

            if row["revision_state"] != "current":
                raise ValueError(
                    "不能审核已经失效的历史版本"
                )

            previous = row["review_status"]

            if previous == decision:
                db.rollback()

                return {
                    "status": "unchanged",
                    "claim_id": claim_id,
                    "review_status": decision,
                }

            db.execute("""
                UPDATE claims
                SET review_status = ?
                WHERE id = ?
            """, (
                decision,
                claim_id,
            ))

            db.execute("""
                INSERT INTO review_events (
                    claim_id,
                    previous_status,
                    new_status,
                    reviewer,
                    reason,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                claim_id,
                previous,
                decision,
                reviewer,
                reason,
                now(),
            ))

            db.commit()

            return {
                "status": "success",
                "claim_id": claim_id,
                "previous_status": previous,
                "review_status": decision,
                "reviewer": reviewer,
                "reason": reason,
            }

        except Exception:

            db.rollback()
            raise


def review_history(
    claim_id,
    knowledge_base="default",
):

    with closing(connect()) as db:

        init_governance(db)

        rows = db.execute("""
            SELECT e.*
            FROM review_events e
            JOIN claims c
              ON e.claim_id = c.id
            JOIN revisions r
              ON c.revision_id = r.id
            WHERE e.claim_id = ?
              AND r.knowledge_base = ?
            ORDER BY e.id
        """, (
            claim_id,
            knowledge_base,
        )).fetchall()

        return [dict(row) for row in rows]


def find_conflict_candidates(
    knowledge_base="default",
    limit=100,
):

    if not 1 <= limit <= 1000:
        raise ValueError("limit 必须在1到1000之间")

    claims = list_claims(
        knowledge_base=knowledge_base,
        current_only=True,
    )

    groups = {}

    for claim in claims:

        if claim["review_status"] == "rejected":
            continue

        key = (
            normalize(claim["subject"]),
            normalize(claim["predicate"]),
        )

        groups.setdefault(key, []).append(claim)

    candidates = []

    for group in groups.values():

        for left, right in combinations(group, 2):

            if normalize(left["value"]) == normalize(
                right["value"]
            ):
                continue

            # 同一原文包含多个值，
            # 不应直接认为存在冲突。
            if (
                left["source"] == right["source"]
                and left["chunk_id"] == right["chunk_id"]
                and normalize(left["evidence"])
                == normalize(right["evidence"])
            ):
                continue

            candidates.append({
                "subject": left["subject"],
                "predicate": left["predicate"],
                "type": "different_values",
                "status": "needs_review",
                "left": {
                    "claim_id": left["id"],
                    "value": left["value"],
                    "source": left["source"],
                    "evidence": left["evidence"],
                },
                "right": {
                    "claim_id": right["id"],
                    "value": right["value"],
                    "source": right["source"],
                    "evidence": right["evidence"],
                },
                "message": (
                    "检测到同一主体及关系存在不同值，"
                    "需要判断是否为多值属性或真实冲突"
                ),
            })

            if len(candidates) >= limit:
                return candidates

    return candidates


def get_statistics(
    knowledge_base="default",
):

    claims = list_claims(
        knowledge_base=knowledge_base,
    )

    result = {
        "knowledge_base": knowledge_base,
        "total": len(claims),
        "pending": 0,
        "approved": 0,
        "rejected": 0,
        "sources": len({
            claim["source"]
            for claim in claims
        }),
    }

    for claim in claims:
        status = claim["review_status"]

        if status in VALID_STATUSES:
            result[status] += 1

    result["conflict_candidates"] = len(
        find_conflict_candidates(
            knowledge_base=knowledge_base,
        )
    )

    return result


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

    list_parser = commands.add_parser("list")

    list_parser.add_argument(
        "--status",
        choices=sorted(VALID_STATUSES),
    )

    list_parser.add_argument(
        "--all-versions",
        action="store_true",
    )

    review_parser = commands.add_parser("review")

    review_parser.add_argument(
        "--id",
        type=int,
        required=True,
    )

    review_parser.add_argument(
        "--decision",
        choices=sorted(VALID_STATUSES),
        required=True,
    )

    review_parser.add_argument(
        "--reviewer",
        required=True,
    )

    review_parser.add_argument(
        "--reason",
        required=True,
    )

    history_parser = commands.add_parser("history")

    history_parser.add_argument(
        "--id",
        type=int,
        required=True,
    )

    commands.add_parser("conflicts")
    commands.add_parser("stats")

    args = parser.parse_args()

    kb = args.knowledge_base

    if args.command == "list":

        result = list_claims(
            knowledge_base=kb,
            status=args.status,
            current_only=not args.all_versions,
        )

    elif args.command == "review":

        result = review_claim(
            claim_id=args.id,
            decision=args.decision,
            reviewer=args.reviewer,
            reason=args.reason,
            knowledge_base=kb,
        )

    elif args.command == "history":

        result = review_history(
            claim_id=args.id,
            knowledge_base=kb,
        )

    elif args.command == "conflicts":

        result = find_conflict_candidates(kb)

    else:

        result = get_statistics(kb)

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()