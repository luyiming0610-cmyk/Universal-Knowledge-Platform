"""Invariants for the actual FastAPI route inventory and access guard."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from core import auth
from core.access_policy import (
    BoundedBodyMiddleware,
    POLICIES,
    enforce_access,
    require_declared_route,
    resolve,
)


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        auth_patch = patch.object(auth, "DB", Path(self.folder.name) / "auth.sqlite3")
        auth_patch.start()
        self.addCleanup(auth_patch.stop)
        maintenance_patch = patch("core.backup.maintenance", return_value=False)
        maintenance_patch.start()
        self.addCleanup(maintenance_patch.stop)
        auth.bootstrap("admin", "test password long enough", migrate_legacy=False)
        viewer = auth.create_user("reader", "reader password long enough", "Viewer")
        auth.grant(viewer, "default", "Viewer")
        auth.grant(viewer, "other", "Viewer")
        self.reader = {"Authorization": "Bearer " + auth.login("reader", "reader password long enough")["access_token"]}
        self.admin = {"Authorization": "Bearer " + auth.login("admin", "test password long enough")["access_token"]}
        self.service = {"Authorization": "Bearer " + auth.service_key("test-service", "other")}
        from api import app
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_all_openapi_routes_are_explicit(self):
        from api import app
        operations = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
        actual = {(method.upper(), path) for path, methods in app.openapi()["paths"].items() for method in methods if method in operations}
        docs = {( "GET", path) for path in ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc")}
        self.assertEqual(actual, set(POLICIES) - docs)

    def test_missing_authentication(self):
        self.assertEqual(self.client.get("/knowledge-bases").status_code, 401)

    def test_viewer_cannot_manage_tasks_or_accounts(self):
        self.assertEqual(self.client.get("/platform/default/tasks", headers=self.reader).status_code, 403)
        self.assertEqual(self.client.post("/auth/users", headers=self.reader, json={}).status_code, 403)

    def test_service_can_only_use_scoped_read_routes(self):
        self.assertEqual(self.client.get("/knowledge-bases", headers=self.service).status_code, 200)
        for method, path in (("POST", "/ask"), ("POST", "/knowledge-bases"), ("GET", "/auth/me"), ("GET", "/platform/other/graph")):
            self.assertEqual(self.client.request(method, path, headers=self.service, json={}).status_code, 403)

    def test_service_cannot_use_query_kb_to_override_body_default(self):
        with patch("api.retrieve") as retrieval:
            response = self.client.post("/search?knowledge_base=other", headers=self.service, json={"question": "x"})
            self.assertEqual(response.status_code, 400)
            retrieval.assert_not_called()

    def test_cross_kb_access_rejected_before_retrieval(self):
        with patch("api.retrieve") as retrieval:
            response = self.client.post("/search", headers=self.service, json={"question": "x", "knowledge_base": "default"})
            self.assertEqual(response.status_code, 403)
            retrieval.assert_not_called()

    def test_query_and_body_conflict_and_duplicates(self):
        for path in ("/search?knowledge_base=other", "/search?knowledge_base=default&knowledge_base=other"):
            response = self.client.post(path, headers=self.reader, json={"question": "x", "knowledge_base": "default"})
            self.assertEqual(response.status_code, 400)

    def test_unknown_and_ambiguous_paths(self):
        for path in ("/unknown", "/PLATFORM/default/tasks", "/platform//default/tasks", "/platform%2Fdefault/tasks", "/platform/default/tasks/"):
            response = self.client.get(path, headers=self.admin, follow_redirects=False)
            self.assertEqual(response.status_code, 403, path)

    def test_revoked_token_is_denied(self):
        auth.revoke(self.reader["Authorization"].split()[1])
        self.assertEqual(self.client.get("/knowledge-bases", headers=self.reader).status_code, 401)

    def test_no_inherited_policy_for_future_route(self):
        fixture = FastAPI(dependencies=[Depends(require_declared_route)])
        fixture.middleware("http")(enforce_access)

        @fixture.get("/platform/default/overview")
        def accidental_static_route():
            raise AssertionError("Route must not inherit dynamic policy")

        with TestClient(fixture) as client:
            self.assertEqual(client.get("/platform/default/overview", headers=self.reader).status_code, 403)

    def test_path_policy_matches_actual_expected_template(self):
        self.assertEqual(resolve("GET", "/platform/backups/overview")[0], ("GET", "/platform/backups/{backup_id}"))
        self.assertIsNone(resolve("GET", "/platform/default/unknown"))


class BodyLimitTests(unittest.TestCase):
    def test_declared_length_and_actual_stream_size(self):
        fixture = FastAPI()
        fixture.add_middleware(BoundedBodyMiddleware, max_bytes=16)

        @fixture.post("/upload")
        async def upload():
            return {"ok": True}

        with TestClient(fixture) as client:
            self.assertEqual(client.post("/upload", content=b"x" * 17).status_code, 413)
            self.assertEqual(client.post("/upload", content=iter([b"a" * 10, b"b" * 10])).status_code, 413)
            self.assertEqual(client.post("/upload", content=b"ok").status_code, 200)
