import argparse
import hashlib
import json
import os
import re
import stat

from contextlib import closing
from pathlib import Path

from core.wiki_engine import connect, now


MAX_FILES = 3000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024

WIKILINK = re.compile(
    r"\[\[([^\]\r\n]+)\]\]"
)


def init_registry(db):

    db.executescript("""
        CREATE TABLE IF NOT EXISTS vault_registry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_base TEXT NOT NULL,
            root_key TEXT NOT NULL,
            root_path TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(knowledge_base, root_key)
        );

        CREATE TABLE IF NOT EXISTS vault_notes (
            vault_id INTEGER NOT NULL,
            path TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            content TEXT NOT NULL,
            links_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,

            PRIMARY KEY(vault_id, path),

            FOREIGN KEY(vault_id)
                REFERENCES vault_registry(id)
        );

        CREATE TABLE IF NOT EXISTS vault_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vault_id INTEGER NOT NULL,
            path TEXT NOT NULL,
            action TEXT NOT NULL,
            old_fingerprint TEXT,
            new_fingerprint TEXT,
            content TEXT,
            created_at TEXT NOT NULL,

            FOREIGN KEY(vault_id)
                REFERENCES vault_registry(id)
        );

        CREATE INDEX IF NOT EXISTS idx_vault_events
        ON vault_events(vault_id, id);
    """)


def resolve_root(vault):

    root = Path(vault).expanduser().resolve(
        strict=True
    )

    if not root.is_dir():
        raise ValueError("Vault 必须是有效目录")

    return root


def is_ignored(path):

    if path.name.startswith("."):
        return True

    if path.is_symlink():
        return True

    attributes = getattr(
        path.lstat(),
        "st_file_attributes",
        0,
    )

    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400,
    )

    return bool(attributes & reparse_flag)


def extract_links(content):

    links = []

    for match in WIKILINK.finditer(content):

        raw = match.group(1).strip()

        if not raw:
            continue

        target, separator, alias = raw.partition("|")
        note, fragment_separator, fragment = (
            target.partition("#")
        )

        links.append({
            "raw": raw,
            "target": note.strip(),
            "fragment": (
                fragment.strip()
                if fragment_separator else None
            ),
            "alias": (
                alias.strip()
                if separator else None
            ),
            "embedded": (
                match.start() > 0
                and content[match.start() - 1] == "!"
            ),
        })

    return links


def raise_walk_error(error):

    raise error


def scan_vault(vault):

    root = resolve_root(vault)

    notes = {}
    total_bytes = 0

    for directory, dirs, files in os.walk(
        root,
        followlinks=False,
        onerror=raise_walk_error,
    ):

        directory = Path(directory)

        dirs[:] = sorted([
            name for name in dirs
            if not is_ignored(directory / name)
        ])

        for name in sorted(files):

            path = directory / name

            if path.suffix.lower() != ".md":
                continue

            if is_ignored(path):
                continue

            before = path.stat()

            if not stat.S_ISREG(before.st_mode):
                continue

            if before.st_size > MAX_FILE_BYTES:
                raise ValueError(
                    f"Markdown 文件过大: {path.name}"
                )

            with path.open("rb") as file:

                raw = file.read(
                    MAX_FILE_BYTES + 1
                )

            after = path.stat()

            if (
                before.st_size != after.st_size
                or before.st_mtime_ns
                != after.st_mtime_ns
                or len(raw) != after.st_size
            ):
                raise RuntimeError(
                    f"扫描期间文件发生变化: {path.name}"
                )

            if len(raw) > MAX_FILE_BYTES:
                raise ValueError(
                    "Markdown 文件超过大小限制"
                )

            total_bytes += len(raw)

            if total_bytes > MAX_TOTAL_BYTES:
                raise ValueError(
                    "Vault 超过本轮导入容量限制"
                )

            if len(notes) >= MAX_FILES:
                raise ValueError(
                    "Vault 超过本轮文件数量限制"
                )

            relative = path.relative_to(
                root
            ).as_posix()

            content = raw.decode("utf-8-sig")

            notes[relative] = {
                "path": relative,
                "fingerprint": hashlib.sha256(
                    raw
                ).hexdigest(),
                "content": content,
                "links": extract_links(content),
            }

    return root, notes


def find_vault(
    db,
    knowledge_base,
    root,
):

    root_key = os.path.normcase(
        str(root)
    )

    return db.execute("""
        SELECT *
        FROM vault_registry
        WHERE knowledge_base = ?
          AND root_key = ?
    """, (
        knowledge_base,
        root_key,
    )).fetchone()


def existing_notes(db, vault_id):

    if vault_id is None:
        return {}

    rows = db.execute("""
        SELECT path, fingerprint
        FROM vault_notes
        WHERE vault_id = ?
    """, (
        vault_id,
    )).fetchall()

    return {
        row["path"]: row["fingerprint"]
        for row in rows
    }


def calculate_changes(
    previous,
    incoming,
):

    old_paths = set(previous)
    new_paths = set(incoming)

    added = sorted(
        new_paths - old_paths
    )

    deleted = sorted(
        old_paths - new_paths
    )

    modified = []
    unchanged = []

    for path in sorted(
        old_paths & new_paths
    ):

        if (
            previous[path]
            == incoming[path]["fingerprint"]
        ):
            unchanged.append(path)

        else:
            modified.append(path)

    return {
        "added": added,
        "modified": modified,
        "deleted": deleted,
        "unchanged": unchanged,
    }


def preview_vault(
    vault,
    knowledge_base="default",
):

    root, notes = scan_vault(vault)

    with closing(connect()) as db:

        init_registry(db)

        registry = find_vault(
            db,
            knowledge_base,
            root,
        )

        previous = existing_notes(
            db,
            registry["id"] if registry else None,
        )

    changes = calculate_changes(
        previous,
        notes,
    )

    return build_result(
        root,
        knowledge_base,
        notes,
        changes,
        "preview",
    )


def build_result(
    root,
    knowledge_base,
    notes,
    changes,
    status,
):

    return {
        "status": status,
        "knowledge_base": knowledge_base,
        "vault": str(root),
        "total_notes": len(notes),
        "added": len(changes["added"]),
        "modified": len(changes["modified"]),
        "deleted": len(changes["deleted"]),
        "unchanged": len(changes["unchanged"]),
        "link_candidates": sum(
            len(note["links"])
            for note in notes.values()
        ),
        "changes": {
            key: value
            for key, value in changes.items()
            if key != "unchanged"
        },
    }


def import_vault(
    vault,
    knowledge_base="default",
    allow_empty=False,
):

    root = resolve_root(vault)

    with closing(connect()) as db:

        init_registry(db)

        try:

            db.execute("BEGIN IMMEDIATE")

            root, notes = scan_vault(root)

            registry = find_vault(
                db,
                knowledge_base,
                root,
            )

            previous = existing_notes(
                db,
                registry["id"] if registry else None,
            )

            changes = calculate_changes(
                previous,
                notes,
            )

            if previous and not notes and not allow_empty:

                raise RuntimeError(
                    "Vault 已变为空目录，"
                    "为防止意外删除，拒绝提交"
                )

            if not registry:

                cursor = db.execute("""
                    INSERT INTO vault_registry (
                        knowledge_base,
                        root_key,
                        root_path,
                        created_at
                    )
                    VALUES (?, ?, ?, ?)
                """, (
                    knowledge_base,
                    os.path.normcase(str(root)),
                    str(root),
                    now(),
                ))

                vault_id = cursor.lastrowid

            else:

                vault_id = registry["id"]

            for action in ["added", "modified"]:

                for path in changes[action]:

                    note = notes[path]

                    db.execute("""
                        INSERT INTO vault_notes (
                            vault_id,
                            path,
                            fingerprint,
                            content,
                            links_json,
                            updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?)

                        ON CONFLICT(vault_id, path)
                        DO UPDATE SET
                            fingerprint =
                                excluded.fingerprint,
                            content =
                                excluded.content,
                            links_json =
                                excluded.links_json,
                            updated_at =
                                excluded.updated_at
                    """, (
                        vault_id,
                        path,
                        note["fingerprint"],
                        note["content"],
                        json.dumps(
                            note["links"],
                            ensure_ascii=False,
                        ),
                        now(),
                    ))

                    db.execute("""
                        INSERT INTO vault_events (
                            vault_id,
                            path,
                            action,
                            old_fingerprint,
                            new_fingerprint,
                            content,
                            created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        vault_id,
                        path,
                        action,
                        previous.get(path),
                        note["fingerprint"],
                        note["content"],
                        now(),
                    ))

            for path in changes["deleted"]:

                db.execute("""
                    INSERT INTO vault_events (
                        vault_id,
                        path,
                        action,
                        old_fingerprint,
                        created_at
                    )
                    VALUES (?, ?, 'deleted', ?, ?)
                """, (
                    vault_id,
                    path,
                    previous[path],
                    now(),
                ))

                db.execute("""
                    DELETE FROM vault_notes
                    WHERE vault_id = ?
                      AND path = ?
                """, (
                    vault_id,
                    path,
                ))

            db.commit()

            result = build_result(
                root,
                knowledge_base,
                notes,
                changes,
                "success",
            )

            result["vault_id"] = vault_id

            return result

        except Exception:

            db.rollback()
            raise


def list_vaults(
    knowledge_base="default",
):

    with closing(connect()) as db:

        init_registry(db)

        rows = db.execute("""
            SELECT
                v.*,
                COUNT(n.path) AS note_count
            FROM vault_registry v

            LEFT JOIN vault_notes n
              ON n.vault_id = v.id

            WHERE v.knowledge_base = ?

            GROUP BY v.id
            ORDER BY v.id
        """, (
            knowledge_base,
        )).fetchall()

        return [dict(row) for row in rows]


def list_links(
    vault_id,
    knowledge_base="default",
):

    with closing(connect()) as db:

        init_registry(db)

        rows = db.execute("""
            SELECT n.path, n.links_json

            FROM vault_notes n

            JOIN vault_registry v
              ON n.vault_id = v.id

            WHERE v.id = ?
              AND v.knowledge_base = ?

            ORDER BY n.path
        """, (
            vault_id,
            knowledge_base,
        )).fetchall()

        return [
            {
                "source": row["path"],
                "links": json.loads(
                    row["links_json"]
                ),
            }

            for row in rows
        ]


def main():

    parser = argparse.ArgumentParser()

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    for name in [
        "preview",
        "import",
        "list",
        "links",
    ]:

        command = commands.add_parser(name)

        command.add_argument(
            "--knowledge-base",
            default="default",
        )

        if name in ["preview", "import"]:

            command.add_argument(
                "--vault",
                required=True,
            )

        if name == "import":

            command.add_argument(
                "--allow-empty",
                action="store_true",
            )

        if name == "links":

            command.add_argument(
                "--id",
                type=int,
                required=True,
            )

    args = parser.parse_args()

    if args.command == "preview":

        result = preview_vault(
            args.vault,
            args.knowledge_base,
        )

    elif args.command == "import":

        result = import_vault(
            args.vault,
            args.knowledge_base,
            args.allow_empty,
        )

    elif args.command == "links":

        result = list_links(
            args.id,
            args.knowledge_base,
        )

    else:

        result = list_vaults(
            args.knowledge_base,
        )

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()