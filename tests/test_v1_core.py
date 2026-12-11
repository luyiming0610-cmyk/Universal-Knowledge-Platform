
import sqlite3
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from core import auth, backup


class V1CoreTests(unittest.TestCase):

    # ==========================================
    # 1. API 身份认证及权限测试
    # ==========================================

    def test_api_requires_authentication(self):

        from fastapi.testclient import TestClient
        from api import app

        with tempfile.TemporaryDirectory() as directory:

            db_path = Path(directory) / "auth.sqlite3"

            with patch.object(auth, "DB", db_path):

                auth.bootstrap(
                    "admin",
                    "correct horse battery staple",
                    migrate_legacy=False,
                )

                user_id = auth.create_user(
                    "reader",
                    "long unique password 123",
                    "Viewer",
                )

                auth.grant(
                    user_id,
                    "default",
                    "Viewer",
                )

                client = TestClient(app)

                try:

                    # 未登录用户不得访问知识库。

                    self.assertEqual(
                        client.get(
                            "/knowledge-bases"
                        ).status_code,
                        401,
                    )

                    token = auth.login(
                        "reader",
                        "long unique password 123",
                    )["access_token"]

                    headers = {
                        "Authorization": f"Bearer {token}"
                    }

                    # 已登录且授权的用户可以访问知识库。

                    self.assertEqual(
                        client.get(
                            "/knowledge-bases",
                            headers=headers,
                        ).status_code,
                        200,
                    )

                    # Viewer 不得访问管理任务接口。

                    self.assertEqual(
                        client.get(
                            "/platform/default/tasks",
                            headers=headers,
                        ).status_code,
                        403,
                    )

                finally:

                    client.close()

    # ==========================================
    # 2. 知识库权限隔离及会话撤销
    # ==========================================

    def test_auth_scope_and_revocation(self):

        with tempfile.TemporaryDirectory() as directory:

            db_path = Path(directory) / "auth.sqlite3"

            with patch.object(auth, "DB", db_path):

                auth.bootstrap(
                    "admin",
                    "correct horse battery staple",
                    migrate_legacy=False,
                )

                user_id = auth.create_user(
                    "reader",
                    "long unique password 123",
                    "Viewer",
                )

                auth.grant(
                    user_id,
                    "kb-a",
                    "Viewer",
                )

                token = auth.login(
                    "reader",
                    "long unique password 123",
                )["access_token"]

                user = auth.identity(token)

                # 验证知识库访问权限。

                self.assertTrue(
                    auth.permitted(
                        user,
                        "kb-a",
                    )
                )

                self.assertFalse(
                    auth.permitted(
                        user,
                        "kb-b",
                    )
                )

                self.assertFalse(
                    auth.permitted(
                        user,
                        "kb-a",
                        "Editor",
                    )
                )

                # 撤销会话后，原令牌必须失效。

                auth.revoke(token)

                with self.assertRaises(ValueError):

                    auth.identity(token)

    # ==========================================
    # 3. 离线备份、完整性校验及恢复
    # ==========================================

    def test_backup_manifest_and_offline_restore(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)

            documents = root / "documents"
            documents.mkdir()

            note = documents / "note.txt"

            note.write_text(
                "before",
                encoding="utf-8",
            )

            db = root / "conversations.sqlite3"

            # 创建临时 SQLite 数据库。
            # 必须显式关闭连接，避免 Windows 文件锁。

            connection = sqlite3.connect(db)

            try:

                connection.execute(
                    "CREATE TABLE records(value TEXT)"
                )

                connection.execute(
                    "INSERT INTO records(value) VALUES (?)",
                    ("before",),
                )

                connection.commit()

            finally:

                connection.close()

            # 所有备份及恢复操作限定在临时测试目录。

            with (
                patch.object(
                    backup,
                    "BASE_DIR",
                    root,
                ),
                patch.object(
                    backup,
                    "ROOT",
                    root / "backups",
                ),
                patch.object(
                    backup,
                    "GATE",
                    root / ".maintenance",
                ),
                patch.object(
                    backup.socket,
                    "create_connection",
                    side_effect=OSError,
                ),
            ):

                backup.ROOT.mkdir()

                # 创建备份。

                item = backup.create()

                backup_id = item["backup_id"]

                # 校验备份文件完整性。

                verified = backup.validate(backup_id)

                self.assertEqual(
                    verified["files"],
                    2,
                )

                # 模拟备份之后文档发生变化。

                note.write_text(
                    "after",
                    encoding="utf-8",
                )

                # 模拟数据库内容发生变化。

                connection = sqlite3.connect(db)

                try:

                    connection.execute(
                        "UPDATE records SET value = ?",
                        ("after",),
                    )

                    connection.commit()

                finally:

                    connection.close()

                # 执行离线恢复。

                result = backup.restore(backup_id)

                self.assertEqual(
                    result["restored"],
                    backup_id,
                )

                # 验证原始文档恢复成功。

                self.assertEqual(
                    note.read_text(encoding="utf-8"),
                    "before",
                )

                # 验证 SQLite 数据恢复成功。

                connection = sqlite3.connect(db)

                try:

                    row = connection.execute(
                        "SELECT value FROM records"
                    ).fetchone()

                    self.assertEqual(
                        row[0],
                        "before",
                    )

                finally:

                    connection.close()

                # 恢复成功后不应残留维护标记。

                self.assertFalse(
                    backup.GATE.exists()
                )


if __name__ == "__main__":

    unittest.main()
