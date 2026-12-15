"""Typed semantic graph and knowledge dependency management."""

import json
from collections import deque
from contextlib import closing

from core.wiki_engine import connect, now
from core.wiki_governance import normalize


# ==================================================
# 1. 数据库初始化
# ==================================================

def init(db):

    db.executescript("""
        CREATE TABLE IF NOT EXISTS graph_entities (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            name TEXT NOT NULL,
            canonical TEXT NOT NULL,
            kind TEXT NOT NULL,
            merged_into INTEGER,
            UNIQUE(knowledge_base, canonical, kind)
        );

        CREATE TABLE IF NOT EXISTS graph_aliases (
            knowledge_base TEXT NOT NULL,
            alias TEXT NOT NULL,
            entity_id INTEGER NOT NULL,
            PRIMARY KEY(knowledge_base, alias)
        );

        CREATE TABLE IF NOT EXISTS graph_merge_reviews (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            reviewer TEXT,
            reason TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS graph_relations (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            relation_type TEXT NOT NULL,
            evidence_claim_id INTEGER NOT NULL,
            revision_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'approved',

            UNIQUE(
                knowledge_base,
                source_id,
                target_id,
                relation_type,
                evidence_claim_id
            )
        );

        CREATE TABLE IF NOT EXISTS knowledge_dependencies (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            from_kind TEXT NOT NULL,
            from_id TEXT NOT NULL,
            to_kind TEXT NOT NULL,
            to_id TEXT NOT NULL,
            evidence TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'valid',

            UNIQUE(
                knowledge_base,
                from_kind,
                from_id,
                to_kind,
                to_id
            )
        );

        CREATE TABLE IF NOT EXISTS graph_impact (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            claim_id INTEGER NOT NULL,
            source TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_revalidation',
            created_at TEXT NOT NULL,

            UNIQUE(
                knowledge_base,
                claim_id,
                source,
                reason
            )
        );

        CREATE TABLE IF NOT EXISTS vault_link_resolution (
            id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            vault_id INTEGER NOT NULL,
            source_path TEXT NOT NULL,
            raw TEXT NOT NULL,
            target_path TEXT,
            status TEXT NOT NULL,
            candidates_json TEXT NOT NULL
        );
    """)


# ==================================================
# 2. 知识实体
# ==================================================

def entity(db, kb, name, kind="concept"):

    canonical = normalize(name)

    if not canonical:
        raise ValueError("Empty entity")

    db.execute("""
        INSERT OR IGNORE INTO graph_entities (
            knowledge_base,
            name,
            canonical,
            kind
        )
        VALUES (?, ?, ?, ?)
    """, (
        kb,
        name,
        canonical,
        kind,
    ))

    row = db.execute("""
        SELECT id
        FROM graph_entities
        WHERE knowledge_base = ?
          AND canonical = ?
          AND kind = ?
    """, (
        kb,
        canonical,
        kind,
    )).fetchone()

    return row[0]


# ==================================================
# 3. 实体合并申请
# ==================================================

def propose_merge(kb, source_id, target_id):

    with closing(connect()) as db:

        init(db)

        rows = db.execute("""
            SELECT id
            FROM graph_entities
            WHERE knowledge_base = ?
              AND id IN (?, ?)
              AND merged_into IS NULL
        """, (
            kb,
            source_id,
            target_id,
        )).fetchall()

        if len(rows) != 2 or source_id == target_id:
            raise ValueError("Invalid merge")

        cursor = db.execute("""
            INSERT INTO graph_merge_reviews (
                knowledge_base,
                source_id,
                target_id,
                status,
                created_at
            )
            VALUES (?, ?, ?, 'pending', ?)
        """, (
            kb,
            source_id,
            target_id,
            now(),
        ))

        db.commit()

        return cursor.lastrowid


# ==================================================
# 4. 实体别名管理
# ==================================================

def add_alias(kb, entity_id, alias):

    canonical = normalize(alias)

    if not canonical:
        raise ValueError("Empty alias")

    with closing(connect()) as db:

        init(db)

        target = db.execute("""
            SELECT id
            FROM graph_entities
            WHERE knowledge_base = ?
              AND id = ?
              AND merged_into IS NULL
        """, (
            kb,
            entity_id,
        )).fetchone()

        if not target:
            raise ValueError("Entity not found")

        existing = db.execute("""
            SELECT entity_id
            FROM graph_aliases
            WHERE knowledge_base = ?
              AND alias = ?
        """, (
            kb,
            canonical,
        )).fetchone()

        if existing and existing[0] != entity_id:

            raise ValueError(
                "Alias belongs to another entity"
            )

        db.execute("""
            INSERT OR IGNORE INTO graph_aliases (
                knowledge_base,
                alias,
                entity_id
            )
            VALUES (?, ?, ?)
        """, (
            kb,
            canonical,
            entity_id,
        ))

        db.commit()

        return {
            "entity_id": entity_id,
            "alias": canonical,
        }


# ==================================================
# 5. 实体合并审核
# ==================================================

def review_merge(
    kb,
    review_id,
    approve,
    reviewer,
    reason,
):

    if not reviewer.strip() or not reason.strip():

        raise ValueError(
            "Reviewer and reason required"
        )

    with closing(connect()) as db:

        init(db)

        row = db.execute("""
            SELECT *
            FROM graph_merge_reviews
            WHERE knowledge_base = ?
              AND id = ?
              AND status = 'pending'
        """, (
            kb,
            review_id,
        )).fetchone()

        if not row:
            raise ValueError("Pending merge not found")

        if approve:

            db.execute("""
                UPDATE graph_entities
                SET merged_into = ?
                WHERE id = ?
                  AND knowledge_base = ?
            """, (
                row["target_id"],
                row["source_id"],
                kb,
            ))

            source = db.execute("""
                SELECT canonical
                FROM graph_entities
                WHERE id = ?
                  AND knowledge_base = ?
            """, (
                row["source_id"],
                kb,
            )).fetchone()[0]

            db.execute("""
                INSERT OR REPLACE INTO graph_aliases (
                    knowledge_base,
                    alias,
                    entity_id
                )
                VALUES (?, ?, ?)
            """, (
                kb,
                source,
                row["target_id"],
            ))

            db.execute("""
                UPDATE graph_relations
                SET source_id = ?
                WHERE knowledge_base = ?
                  AND source_id = ?
            """, (
                row["target_id"],
                kb,
                row["source_id"],
            ))

            db.execute("""
                UPDATE graph_relations
                SET target_id = ?
                WHERE knowledge_base = ?
                  AND target_id = ?
            """, (
                row["target_id"],
                kb,
                row["source_id"],
            ))

        db.execute("""
            UPDATE graph_merge_reviews
            SET status = ?,
                reviewer = ?,
                reason = ?
            WHERE id = ?
              AND knowledge_base = ?
        """, (
            "approved" if approve else "rejected",
            reviewer,
            reason,
            review_id,
            kb,
        ))

        db.commit()


# ==================================================
# 6. 根据已审核知识构建图谱
# ==================================================

def build_from_approved(kb):

    with closing(connect()) as db:

        init(db)

        claims = db.execute("""
            SELECT
                c.*,
                r.source,
                r.state

            FROM claims c

            JOIN revisions r
                ON c.revision_id = r.id

            WHERE r.knowledge_base = ?
              AND r.state = 'current'
              AND c.review_status = 'approved'
        """, (kb,)).fetchall()

        count = 0

        for claim in claims:

            source_id = entity(
                db,
                kb,
                claim["subject"],
            )

            target_id = entity(
                db,
                kb,
                claim["value"],
            )

            db.execute("""
                INSERT OR IGNORE INTO graph_relations (
                    knowledge_base,
                    source_id,
                    target_id,
                    relation_type,
                    evidence_claim_id,
                    revision_id
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                kb,
                source_id,
                target_id,
                claim["predicate"],
                claim["id"],
                claim["revision_id"],
            ))

            db.execute("""
                INSERT OR IGNORE
                INTO knowledge_dependencies (
                    knowledge_base,
                    from_kind,
                    from_id,
                    to_kind,
                    to_id,
                    evidence
                )
                VALUES (
                    ?, 'claim', ?, 'document', ?, ?
                )
            """, (
                kb,
                str(claim["id"]),
                claim["source"],
                claim["evidence"],
            ))

            count += 1

        db.commit()

        return {
            "approved_claims": count,
        }


# ==================================================
# 7. 建立知识依赖关系
# ==================================================

def add_dependency(
    kb,
    from_claim,
    to_claim,
    evidence,
):

    if from_claim == to_claim or not evidence.strip():

        raise ValueError("Invalid dependency")

    with closing(connect()) as db:

        init(db)
        db.execute("BEGIN IMMEDIATE")

        valid = db.execute("""
            SELECT c.id

            FROM claims c

            JOIN revisions r
                ON c.revision_id = r.id

            WHERE r.knowledge_base = ?
              AND r.state = 'current'
              AND c.review_status = 'approved'
              AND c.id IN (?, ?)
        """, (
            kb,
            from_claim,
            to_claim,
        )).fetchall()

        if len(valid) != 2:

            raise ValueError(
                "Only current approved claims may be linked"
            )

        # Check complete reachability inside the same write transaction.
        # UNION deduplicates visited nodes, including legacy cyclic data.
        reachable = db.execute("""
            WITH RECURSIVE downstream(id) AS (
                SELECT ?
                UNION
                SELECT d.from_id
                FROM knowledge_dependencies d
                JOIN downstream x ON d.to_id = x.id
                WHERE d.knowledge_base = ?
                  AND d.from_kind = 'claim'
                  AND d.to_kind = 'claim'
                  AND d.status != 'superseded'
            )
            SELECT 1 FROM downstream WHERE id = ? LIMIT 1
        """, (str(from_claim), kb, str(to_claim))).fetchone()
        if reachable:
            raise ValueError("Dependency cycle")

        db.execute("""
            INSERT OR IGNORE
            INTO knowledge_dependencies (
                knowledge_base,
                from_kind,
                from_id,
                to_kind,
                to_id,
                evidence
            )
            VALUES (?, 'claim', ?, 'claim', ?, ?)
        """, (
            kb,
            str(from_claim),
            str(to_claim),
            evidence,
        ))

        db.commit()


# ==================================================
# 8. 知识依赖影响分析
# 支持 BFS / DFS，排除已替代的历史依赖
# ==================================================

def impact(
    kb,
    kind,
    identifier,
    depth=4,
    traversal="bfs",
):

    if (
        depth < 0
        or depth > 20
        or traversal not in {"bfs", "dfs"}
    ):
        raise ValueError("Invalid traversal")

    with closing(connect()) as db:

        init(db)

        queue = deque([
            (kind, str(identifier), 0)
        ])

        seen = set()

        edges = []

        while queue:

            if traversal == "bfs":

                node_kind, node_id, level = (
                    queue.popleft()
                )

            else:

                node_kind, node_id, level = (
                    queue.pop()
                )

            if (node_kind, node_id) in seen:
                continue

            seen.add((node_kind, node_id))

            if level >= depth:
                continue

            # 排除已经替代的依赖，以及已完成处理的
            # 历史知识与原始文档之间的旧依赖。
            rows = db.execute("""
                SELECT d.*

                FROM knowledge_dependencies d

                WHERE d.knowledge_base = ?
                  AND d.to_kind = ?
                  AND d.to_id = ?
                  AND d.status != 'superseded'

                  AND NOT (
                      d.from_kind = 'claim'
                      AND d.to_kind = 'document'

                      AND EXISTS (
                          SELECT 1

                          FROM graph_impact i

                          WHERE i.knowledge_base =
                                d.knowledge_base

                            AND CAST(i.claim_id AS TEXT) =
                                d.from_id

                            AND i.source = d.to_id

                            AND i.status = 'resolved'
                      )
                  )
            """, (
                kb,
                node_kind,
                node_id,
            )).fetchall()

            for row in rows:

                edges.append(dict(row))

                next_node = (
                    row["from_kind"],
                    row["from_id"],
                )

                if next_node not in seen:

                    queue.append((
                        row["from_kind"],
                        row["from_id"],
                        level + 1,
                    ))

        return {
            "visited": sorted(
                node_id
                for node_kind, node_id in seen
                if node_kind == "claim"
            ),
            "edges": edges,
        }


# ==================================================
# 9. 原始资料变化后的知识失效传播
# ==================================================

def invalidate_source(
    kb,
    source,
    reason="source_changed",
):

    with closing(connect()) as db:

        init(db)

        from core.feedback import init as init_feedback

        init_feedback(db)

        affected = impact(
            kb,
            "document",
            source,
            depth=20,
        )

        for claim_id in affected["visited"]:

            # 同一条当前知识再次受到影响时，
            # 允许重新进入待验证状态。
            # 已经处理的历史知识不会被重新激活。
            db.execute("""
                INSERT INTO graph_impact (
                    knowledge_base,
                    claim_id,
                    source,
                    reason,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT (
                    knowledge_base,
                    claim_id,
                    source,
                    reason
                )

                DO UPDATE SET
                    status = 'pending_revalidation',
                    created_at = excluded.created_at

                WHERE graph_impact.status = 'resolved'

                  AND EXISTS (
                      SELECT 1

                      FROM claims c

                      JOIN revisions r
                          ON c.revision_id = r.id

                      WHERE c.id = graph_impact.claim_id

                        AND r.knowledge_base =
                            graph_impact.knowledge_base

                        AND r.state = 'current'
                  )
            """, (
                kb,
                int(claim_id),
                source,
                reason,
                now(),
            ))

        db.execute("""
            UPDATE knowledge_dependencies

            SET status = 'pending_revalidation'

            WHERE knowledge_base = ?
              AND to_kind = 'document'
              AND to_id = ?
              AND status != 'superseded'
        """, (
            kb,
            source,
        ))

        db.execute("""
            UPDATE curated_knowledge

            SET status = 'pending_revalidation'

            WHERE knowledge_base = ?
              AND evidence_source = ?
              AND status = 'approved'
        """, (
            kb,
            source,
        ))

        db.commit()

        return len(affected["visited"])


# ==================================================
# 10. 获取当前知识图谱
# ==================================================

def graph(kb, relation_type=None):

    with closing(connect()) as db:

        init(db)

        nodes = [
            dict(row)

            for row in db.execute("""
                SELECT *

                FROM graph_entities

                WHERE knowledge_base = ?
            """, (kb,))
        ]

        sql = """
            SELECT gr.*

            FROM graph_relations gr

            JOIN revisions r
                ON r.id = gr.revision_id

            JOIN claims c
                ON c.id = gr.evidence_claim_id

            WHERE gr.knowledge_base = ?
              AND gr.status = 'approved'
              AND r.state = 'current'
              AND c.review_status = 'approved'

              AND NOT EXISTS (
                  SELECT 1

                  FROM graph_impact i

                  WHERE i.knowledge_base =
                        gr.knowledge_base

                    AND i.claim_id = c.id

                    AND i.status = 'pending_revalidation'
              )
        """

        args = [kb]

        if relation_type:

            sql += " AND gr.relation_type = ?"

            args.append(relation_type)

        edges = [
            dict(row)
            for row in db.execute(sql, args)
        ]

        active = (
            {edge["source_id"] for edge in edges}
            |
            {edge["target_id"] for edge in edges}
        )

        for node in nodes:

            if node["merged_into"]:

                node["state"] = "merged"

            elif node["id"] in active:

                node["state"] = "approved"

            else:

                node["state"] = "historical"

        impacts = [
            dict(row)

            for row in db.execute("""
                SELECT *

                FROM graph_impact

                WHERE knowledge_base = ?

                  AND status = 'pending_revalidation'
            """, (kb,))
        ]

        return {
            "nodes": nodes,
            "edges": edges,
            "impacts": impacts,
        }


# ==================================================
# 11. 实体邻接关系查询
# ==================================================

def neighbors(
    kb,
    entity_id,
    direction="both",
):

    if direction not in {
        "in",
        "out",
        "both",
    }:

        raise ValueError("Invalid direction")

    data = graph(kb)

    edges = [

        edge

        for edge in data["edges"]

        if (
            direction in {"out", "both"}
            and edge["source_id"] == entity_id
        )
        or (
            direction in {"in", "both"}
            and edge["target_id"] == entity_id
        )
    ]

    ids = (
        {entity_id}
        |
        {edge["source_id"] for edge in edges}
        |
        {edge["target_id"] for edge in edges}
    )

    return {
        "nodes": [
            node

            for node in data["nodes"]

            if node["id"] in ids
        ],
        "edges": edges,
    }


# ==================================================
# 12. Obsidian 链接解析
# ==================================================

def resolve_vault_links(kb, vault_id):

    with closing(connect()) as db:

        init(db)

        notes = db.execute("""
            SELECT path, links_json

            FROM vault_notes

            WHERE vault_id = ?
        """, (vault_id,)).fetchall()

        paths = [
            note["path"]
            for note in notes
        ]

        db.execute("""
            DELETE FROM vault_link_resolution

            WHERE knowledge_base = ?
              AND vault_id = ?
        """, (
            kb,
            vault_id,
        ))

        for note in notes:

            for link in json.loads(note["links_json"]):

                target = (
                    link.get("target", "")
                    .removesuffix(".md")
                    .casefold()
                )

                candidates = [

                    path

                    for path in paths

                    if (
                        path.removesuffix(".md")
                        .casefold() == target
                    )

                    or (
                        path.rsplit("/", 1)[-1]
                        .removesuffix(".md")
                        .casefold() == target
                    )
                ]

                if len(candidates) == 1:

                    status = "resolved"

                    target_path = candidates[0]

                elif not candidates:

                    status = "unresolved"

                    target_path = None

                else:

                    status = "ambiguous"

                    target_path = None

                db.execute("""
                    INSERT INTO vault_link_resolution (
                        knowledge_base,
                        vault_id,
                        source_path,
                        raw,
                        target_path,
                        status,
                        candidates_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    kb,
                    vault_id,
                    note["path"],
                    link.get("raw", ""),
                    target_path,
                    status,
                    json.dumps(
                        candidates,
                        ensure_ascii=False,
                    ),
                ))

        db.commit()

        return [
            dict(row)

            for row in db.execute("""
                SELECT *

                FROM vault_link_resolution

                WHERE knowledge_base = ?
                  AND vault_id = ?
            """, (
                kb,
                vault_id,
            ))
        ]


# ==================================================
# 13. Obsidian 链接查询
# ==================================================

def vault_links(
    kb,
    vault_id,
    target_path=None,
):

    with closing(connect()) as db:

        init(db)

        sql = """
            SELECT *

            FROM vault_link_resolution

            WHERE knowledge_base = ?
              AND vault_id = ?
        """

        args = [
            kb,
            vault_id,
        ]

        if target_path:

            sql += " AND target_path = ?"

            args.append(target_path)

        return [
            dict(row)

            for row in db.execute(
                sql,
                args,
            )
        ]


# ==================================================
# 14. 知识影响处理历史表
# ==================================================

def init_impact_resolution(db):

    db.execute("""
        CREATE TABLE IF NOT EXISTS impact_resolution_events (
            impact_id INTEGER PRIMARY KEY,
            knowledge_base TEXT NOT NULL,
            old_claim_id INTEGER NOT NULL,
            replacement_claim_id INTEGER NOT NULL,
            reviewer TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)


# ==================================================
# 15. 历史知识替代审核
# ==================================================

def resolve_historical_impact(
    kb,
    impact_id,
    replacement_claim_id,
    reviewer,
    reason,
):

    if not reviewer.strip() or not reason.strip():

        raise ValueError(
            "Reviewer and reason required"
        )

    import chromadb

    from config import VECTOR_DB_DIR
    from core.vector_store import collection_name_for

    with closing(connect()) as db:

        init(db)

        init_impact_resolution(db)

        db.commit()

        db.execute("BEGIN IMMEDIATE")

        impact_row = db.execute("""
            SELECT *

            FROM graph_impact

            WHERE knowledge_base = ?
              AND id = ?
              AND status = 'pending_revalidation'
        """, (
            kb,
            impact_id,
        )).fetchone()

        if not impact_row:

            raise ValueError(
                "Pending impact not found"
            )

        old = db.execute("""
            SELECT
                c.*,
                r.source,
                r.state,
                r.version

            FROM claims c

            JOIN revisions r
                ON c.revision_id = r.id

            WHERE r.knowledge_base = ?
              AND c.id = ?
        """, (
            kb,
            impact_row["claim_id"],
        )).fetchone()

        new = db.execute("""
            SELECT
                c.*,
                r.source,
                r.state,
                r.version

            FROM claims c

            JOIN revisions r
                ON c.revision_id = r.id

            WHERE r.knowledge_base = ?
              AND c.id = ?
        """, (
            kb,
            replacement_claim_id,
        )).fetchone()

        if not old or not new:

            raise ValueError("Claim not found")

        # 当前知识需要单独重新验证。
        if old["state"] == "current":

            raise ValueError(
                "Current claims require separate revalidation"
            )

        # 间接影响不能通过历史替代接口直接解除。
        if old["source"] != impact_row["source"]:

            raise ValueError(
                "Indirect impact requires separate review"
            )

        if new["source"] != old["source"]:

            raise ValueError(
                "Replacement source mismatch"
            )

        if new["version"] <= old["version"]:

            raise ValueError(
                "Replacement must be a newer version"
            )

        if (
            new["state"] != "current"
            or new["review_status"] != "approved"
        ):

            raise ValueError(
                "Replacement must be current and approved"
            )

        pending = db.execute("""
            SELECT id

            FROM graph_impact

            WHERE knowledge_base = ?
              AND claim_id = ?
              AND status = 'pending_revalidation'
        """, (
            kb,
            replacement_claim_id,
        )).fetchone()

        if pending:

            raise ValueError(
                "Replacement has unresolved impacts"
            )

        # 检查当前有效原始证据。
        client = chromadb.PersistentClient(
            path=str(VECTOR_DB_DIR)
        )

        collection = client.get_collection(
            collection_name_for(kb)
        )

        records = collection.get(
            ids=[new["chunk_id"]],
            include=[
                "documents",
                "metadatas",
            ],
        )

        if not records["ids"]:

            raise ValueError(
                "Original evidence missing"
            )

        metadata = records["metadatas"][0]

        content = records["documents"][0]

        if (
            metadata.get("knowledge_base") != kb

            or metadata.get("source") != new["source"]

            or not new["evidence"]

            or new["evidence"] not in (content or "")
        ):

            raise ValueError(
                "Original evidence invalid"
            )

        # 保留人工确认的新旧知识替代关系。
        db.execute("""
            INSERT INTO impact_resolution_events (
                impact_id,
                knowledge_base,
                old_claim_id,
                replacement_claim_id,
                reviewer,
                reason,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            impact_id,
            kb,
            old["id"],
            new["id"],
            reviewer,
            reason,
            now(),
        ))

        db.execute("""
            UPDATE graph_impact

            SET status = 'resolved'

            WHERE id = ?
              AND knowledge_base = ?
        """, (
            impact_id,
            kb,
        ))

        db.commit()

        return {
            "status": "resolved",
            "impact_id": impact_id,
            "old_claim_id": old["id"],
            "replacement_claim_id": new["id"],
            "old_version": old["version"],
            "new_version": new["version"],
            "history_preserved": True,
        }


# ==================================================
# 16. 查询知识影响处理历史
# ==================================================

def impact_resolution_history(kb):

    with closing(connect()) as db:

        init(db)

        init_impact_resolution(db)

        db.commit()

        rows = db.execute("""
            SELECT *

            FROM impact_resolution_events

            WHERE knowledge_base = ?

            ORDER BY created_at DESC
        """, (kb,)).fetchall()

        return [
            dict(row)
            for row in rows
        ]