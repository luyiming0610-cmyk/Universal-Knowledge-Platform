
"""Offline, verified backup and recovery for the knowledge platform."""

import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import DATA_DIR


BASE_DIR = DATA_DIR
ROOT = BASE_DIR / "backups"
ROOT.mkdir(parents=True, exist_ok=True)

GATE = BASE_DIR / ".maintenance"
LOCK = threading.RLock()

DIRS = (
    "documents",
    "knowledge_bases",
    "vector_db",
    "wiki_data",
)

DBS = (
    "conversations.sqlite3",
    "tasks.sqlite3",
    "auth.sqlite3",
)

ALLOWED = set(DIRS + DBS)


class RecoveryRequired(RuntimeError):
    pass


def maintenance():
    return GATE.exists()


def digest(path):

    h = hashlib.sha256()

    with path.open("rb") as stream:

        for block in iter(
            lambda: stream.read(1024 * 1024),
            b"",
        ):
            h.update(block)

    return h.hexdigest()


def running_tasks():

    path = BASE_DIR / "tasks.sqlite3"

    if not path.exists():
        return 0

    with closing(sqlite3.connect(path, timeout=10)) as db:

        table = db.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='tasks'"
        ).fetchone()

        if not table:
            return 0

        return db.execute(
            "SELECT COUNT(*) FROM tasks "
            "WHERE status='running'"
        ).fetchone()[0]


def ensure_offline():

    for port in (8000, 8001, 8501):

        try:

            connection = socket.create_connection(
                ("127.0.0.1", port),
                timeout=0.5,
            )

        except OSError:
            continue

        else:

            connection.close()

            raise RuntimeError(
                f"Service on port {port} is running. "
                "Stop all platform services first."
            )


def ensure_safe(path):

    if path.is_symlink() or (
        hasattr(path, "is_junction")
        and path.is_junction()
    ):

        raise ValueError(
            f"Symbolic link or junction is forbidden: {path}"
        )


def inspect_tree(folder):

    ensure_safe(folder)

    files = {}
    directories = []

    for path in sorted(folder.rglob("*")):

        ensure_safe(path)

        if not path.resolve().is_relative_to(
            folder.resolve()
        ):
            raise ValueError("Unsafe file path")

        relative = path.relative_to(folder).as_posix()

        if path.is_dir():
            directories.append(relative)

        elif path.is_file():
            files[relative] = path

        else:
            raise ValueError("Unsupported file type")

    return files, directories


def safe_sqlite_copy(source, target):

    target.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with closing(
        sqlite3.connect(source, timeout=30)
    ) as original:

        with closing(
            sqlite3.connect(target, timeout=30)
        ) as destination:

            original.backup(destination)

            result = destination.execute(
                "PRAGMA quick_check"
            ).fetchone()[0]

            if result != "ok":
                raise RuntimeError(
                    f"SQLite backup failed: {source.name}"
                )


def is_database(path):

    return path.suffix.lower() in {
        ".sqlite3",
        ".db",
        ".sqlite",
    }


def is_database_sidecar(path):

    for suffix in ("-wal", "-shm", "-journal"):

        if path.name.endswith(suffix):

            original = path.with_name(
                path.name[:-len(suffix)]
            )

            if original.is_file() and is_database(original):
                return True

    return False


def copy_file(source, target):

    ensure_safe(source)

    target.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if is_database(source):
        safe_sqlite_copy(source, target)
    else:
        shutil.copy2(source, target)


@contextmanager
def maintenance_gate(action):

    try:

        with GATE.open("x", encoding="utf-8") as stream:
            stream.write(action)

    except FileExistsError:

        raise RuntimeError(
            "Maintenance already active. Inspect .maintenance."
        )

    preserve_gate = False

    try:

        yield

    except RecoveryRequired:

        preserve_gate = True
        raise

    finally:

        if not preserve_gate:
            GATE.unlink(missing_ok=True)


def snapshot(label=None):

    ensure_safe(ROOT)

    name = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + os.urandom(4).hex()
    )

    destination = ROOT / name
    destination.mkdir()

    included = []

    try:

        for dirname in DIRS:

            source = BASE_DIR / dirname

            if not source.exists():
                continue

            ensure_safe(source)

            target = destination / dirname
            target.mkdir()

            included.append(dirname)

            files, directories = inspect_tree(source)

            for relative in directories:

                (target / relative).mkdir(
                    parents=True,
                    exist_ok=True,
                )

            for relative, file in files.items():

                if is_database_sidecar(file):
                    continue

                copy_file(
                    file,
                    target / relative,
                )

        for filename in DBS:

            source = BASE_DIR / filename

            if source.exists():

                copy_file(
                    source,
                    destination / filename,
                )

                included.append(filename)

        files, directories = inspect_tree(destination)

        manifest = {
            "version": 2,
            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "label": label or "",
            "roots": included,
            "directories": directories,
            "files": {
                name: {
                    "sha256": digest(file),
                    "size": file.stat().st_size,
                }
                for name, file in files.items()
            },
        }

        (destination / "manifest.json").write_text(
            json.dumps(
                manifest,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        return {
            "backup_id": name,
            "files": len(files),
            "manifest": manifest,
        }

    except Exception:

        shutil.rmtree(
            destination,
            ignore_errors=True,
        )

        raise


def create(label=None):

    with LOCK:

        ensure_offline()

        with maintenance_gate("backup"):
            return snapshot(label)


def backup_folder(backup_id):

    if not isinstance(backup_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,100}",
        backup_id,
    ):
        raise ValueError("Invalid backup ID")

    ensure_safe(ROOT)

    folder = ROOT / backup_id

    ensure_safe(folder)

    if not folder.is_dir():
        raise ValueError("Backup not found")

    return folder


def validate_relative(name):

    if (
        not isinstance(name, str)
        or "\\" in name
        or ":" in name
        or name.startswith("/")
    ):
        raise ValueError("Unsafe manifest path")

    parts = name.split("/")

    if (
        not parts
        or any(part in {"", ".", ".."} for part in parts)
        or parts[0] not in ALLOWED
        or (
            parts[0] in DBS
            and len(parts) != 1
        )
    ):
        raise ValueError("Unsafe manifest path")

    return parts


def validate(backup_id):

    folder = backup_folder(backup_id)

    manifest_path = folder / "manifest.json"
    ensure_safe(manifest_path)

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    if manifest.get("version") != 2:

        raise ValueError(
            "Legacy backup format. "
            "Do not restore automatically."
        )

    roots = manifest.get("roots")
    expected = manifest.get("files")
    directories = manifest.get("directories")

    if (
        not isinstance(roots, list)
        or not set(roots).issubset(ALLOWED)
        or len(roots) != len(set(roots))
        or not isinstance(expected, dict)
        or not isinstance(directories, list)
    ):
        raise ValueError("Invalid manifest")

    actual, actual_dirs = inspect_tree(folder)
    actual.pop("manifest.json", None)

    if (
        set(actual) != set(expected)
        or set(actual_dirs) != set(directories)
    ):
        raise ValueError("Backup file inventory mismatch")

    for name in directories:

        parts = validate_relative(name)

        if parts[0] not in roots:
            raise ValueError("Unexpected backup directory")

    for name, entry in expected.items():

        parts = validate_relative(name)

        if parts[0] not in roots:
            raise ValueError("Unexpected backup file")

        path = actual[name]

        if (
            digest(path) != entry["sha256"]
            or path.stat().st_size != entry["size"]
        ):
            raise ValueError(
                f"Backup checksum mismatch: {name}"
            )

    for root in roots:

        path = folder / root

        if root in DIRS and not path.is_dir():
            raise ValueError("Missing directory")

        if root in DBS and not path.is_file():
            raise ValueError("Missing database")

    return {
        "backup_id": backup_id,
        "created_at": manifest["created_at"],
        "files": len(expected),
        "verified": True,
    }


def list_backups():

    items = []

    for folder in sorted(
        ROOT.iterdir(),
        reverse=True,
    ):

        if not folder.is_dir() or folder.is_symlink():
            continue

        try:

            ensure_safe(folder)

            path = folder / "manifest.json"
            ensure_safe(path)

            manifest = json.loads(
                path.read_text(encoding="utf-8")
            )

            items.append({
                "backup_id": folder.name,
                "created_at": manifest.get("created_at"),
                "files": len(manifest.get("files", {})),
                "version": manifest.get("version"),
                "verified": False,
            })

        except (ValueError, OSError):

            items.append({
                "backup_id": folder.name,
                "invalid": True,
            })

    return items


def restore(backup_id):

    with LOCK:

        ensure_offline()

        with maintenance_gate("restore"):

            validate(backup_id)

            folder = backup_folder(backup_id)

            manifest = json.loads(
                (folder / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

            # 恢复前先备份当前全部运行数据。

            safety = snapshot("pre-restore")

            stage = Path(
                tempfile.mkdtemp(
                    prefix=".restore-",
                    dir=BASE_DIR,
                )
            )

            incoming = stage / "incoming"
            parked = stage / "original"

            incoming.mkdir()
            parked.mkdir()

            moved = []
            installed = []

            try:

                for name in manifest["roots"]:

                    source = folder / name
                    target = incoming / name

                    if source.is_dir():
                        shutil.copytree(source, target)
                    else:
                        shutil.copy2(source, target)

                # 确认恢复暂存区的全部文件没有发生变化。

                for name, info in manifest["files"].items():

                    path = incoming / name

                    if digest(path) != info["sha256"]:
                        raise RuntimeError(
                            f"Restore staging mismatch: {name}"
                        )

                # 恢复后要求重新登录并重新签发 MCP 凭据，
                # 防止历史会话及旧服务凭据被重新激活。

                auth_path = incoming / "auth.sqlite3"

                if auth_path.exists():

                    with closing(
                        sqlite3.connect(auth_path)
                    ) as db:

                        tables = {
                            row[0]
                            for row in db.execute(
                                "SELECT name FROM sqlite_master "
                                "WHERE type='table'"
                            )
                        }

                        if "sessions" in tables:
                            db.execute(
                                "UPDATE sessions SET revoked=1"
                            )

                        if "service_keys" in tables:
                            db.execute(
                                "UPDATE service_keys SET revoked=1"
                            )

                        db.commit()

                # 先移动现有数据，不直接删除。

                old_names = list(DIRS + DBS)

                for filename in DBS:

                    for suffix in (
                        "-wal",
                        "-shm",
                        "-journal",
                    ):
                        old_names.append(filename + suffix)

                for name in old_names:

                    target = BASE_DIR / name

                    if not target.exists():
                        continue

                    ensure_safe(target)

                    os.replace(
                        target,
                        parked / name,
                    )

                    moved.append(name)

                # 安装已经验证的恢复数据。

                for name in manifest["roots"]:

                    os.replace(
                        incoming / name,
                        BASE_DIR / name,
                    )

                    installed.append(name)

            except Exception as original_error:

                try:

                    for name in reversed(installed):

                        os.replace(
                            BASE_DIR / name,
                            incoming / name,
                        )

                    for name in reversed(moved):

                        os.replace(
                            parked / name,
                            BASE_DIR / name,
                        )

                except Exception as rollback_error:

                    raise RecoveryRequired(
                        f"Rollback failed. Preserve {stage}. "
                        f"Safety backup: {safety['backup_id']}"
                    ) from rollback_error

                shutil.rmtree(
                    stage,
                    ignore_errors=True,
                )

                raise RuntimeError(
                    "Restore failed; original data restored."
                ) from original_error

            shutil.rmtree(
                stage,
                ignore_errors=True,
            )

            return {
                "restored": backup_id,
                "safety_backup": safety["backup_id"],
                "sessions_revoked": True,
                "service_keys_revoked": True,
            }


if __name__ == "__main__":

    import argparse

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["create", "list", "verify", "restore"],
    )

    parser.add_argument(
        "backup_id",
        nargs="?",
    )

    args = parser.parse_args()

    if args.command == "create":

        result = create()

    elif args.command == "list":

        result = list_backups()

    elif args.command == "verify":

        result = validate(args.backup_id)

    else:

        result = restore(args.backup_id)

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )
