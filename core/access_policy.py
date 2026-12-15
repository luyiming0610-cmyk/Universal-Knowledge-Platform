"""Explicit method/template access policies for the V1.1 API.

No route inherits permissions merely because its URL contains a known word.
The middleware selects a declared policy; a global FastAPI dependency verifies
that the dispatched route has the same policy. Public framework docs are GET-only.
"""
from dataclasses import dataclass
import re

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.routing import compile_path

from config import settings
from core import auth


@dataclass(frozen=True)
class Policy:
    role: str = "Viewer"
    scope: str = "none"  # none, name, kb, query, body, body_default
    public: bool = False
    service: bool = False


POLICIES: dict[tuple[str, str], Policy] = {}


def declare(method, path, role="Viewer", scope="none", *, public=False, service=False):
    key = (method, path)
    if key in POLICIES:
        raise RuntimeError(f"Duplicate access policy: {key}")
    POLICIES[key] = Policy(role, scope, public, service)


for path in ("/health", "/auth/registration", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"):
    declare("GET", path, public=True)
for path in ("/auth/login", "/auth/register"):
    declare("POST", path, public=True)

for method, path in (("GET", "/me"), ("POST", "/logout"), ("POST", "/password")):
    declare(method, "/auth" + path)
for method, path in (
    ("POST", "/users"), ("POST", "/grants"), ("POST", "/service-keys"),
    ("GET", "/service-keys"), ("DELETE", "/service-keys/{key_hash}"),
):
    declare(method, "/auth" + path, "Administrator")

for method, path in (
    ("GET", "/platform/backups"), ("POST", "/platform/backups"),
    ("GET", "/platform/backups/{backup_id}"),
    ("POST", "/platform/backups/{backup_id}/schedule-restore"),
):
    declare(method, path, "Administrator")

declare("GET", "/knowledge-bases", service=True)
declare("POST", "/knowledge-bases", "Administrator")
for method, suffix, role in (
    ("GET", "/documents", "Viewer"), ("GET", "/documents/preview", "Viewer"),
    ("PUT", "/documents/metadata", "Editor"), ("POST", "/web", "Editor"),
    ("GET", "/rules", "Editor"), ("PUT", "/rules", "Administrator"),
    ("DELETE", "", "Administrator"), ("POST", "/documents", "Editor"),
    ("POST", "/sync", "Editor"), ("DELETE", "/documents", "Editor"),
):
    declare(method, "/knowledge-bases/{name}" + suffix, role, "name")

declare("POST", "/search", scope="body_default", service=True)
declare("POST", "/ask", scope="body_default")
for method, suffix, scope in (
    ("GET", "", "query"), ("POST", "", "body"),
    ("GET", "/{session_id}", "query"), ("PATCH", "/{session_id}", "body"),
    ("DELETE", "/{session_id}", "query"),
):
    declare(method, "/conversations" + suffix, scope=scope)
for method, suffix, scope in (
    ("GET", "/datasets", "query"), ("POST", "/datasets", "body"),
    ("GET", "/datasets/{dataset_id}", "query"), ("POST", "", "body"),
):
    declare(method, "/evaluation" + suffix, "Editor", scope)

for method, suffix, role in (
    ("GET", "/overview", "Viewer"), ("GET", "/graph", "Viewer"),
    ("GET", "/graph/neighbors/{entity_id}", "Viewer"),
    ("POST", "/graph/build", "Editor"), ("GET", "/graph/impact", "Viewer"),
    ("POST", "/graph/dependencies", "Editor"), ("POST", "/graph/merges", "Editor"),
    ("POST", "/graph/entities/{entity_id}/aliases", "Editor"),
    ("POST", "/graph/merges/{review_id}/review", "Reviewer"),
    ("POST", "/vaults/{vault_id}/resolve-links", "Editor"),
    ("GET", "/vaults/{vault_id}/links", "Viewer"),
    ("GET", "/feedback", "Viewer"), ("POST", "/feedback", "Viewer"),
    ("POST", "/feedback/strategy-suggestion", "Viewer"),
    ("POST", "/feedback/{item_id}/apply-strategy", "Administrator"),
    ("POST", "/feedback/{item_id}/review", "Reviewer"),
    ("GET", "/feedback/{item_id}/history", "Viewer"),
    ("POST", "/feedback/{item_id}/reopen", "Reviewer"),
    ("GET", "/profiles", "Viewer"), ("GET", "/profiles/export", "Viewer"),
    ("POST", "/profiles/import", "Administrator"),
    ("POST", "/profiles/preview", "Administrator"),
    ("POST", "/profiles/apply", "Administrator"),
    ("POST", "/profiles/restore/{version}", "Administrator"),
    ("GET", "/tasks", "Editor"), ("POST", "/tasks", "Editor"),
    ("GET", "/tasks/{task_id}", "Editor"),
    ("POST", "/tasks/{task_id}/cancel", "Editor"),
    ("POST", "/tasks/{task_id}/retry", "Editor"),
    ("POST", "/graph/impacts/{impact_id}/resolve", "Reviewer"),
    ("GET", "/graph/impact-history", "Viewer"),
    ("POST", "/graph/impacts/{impact_id}/revalidate", "Reviewer"),
    ("GET", "/graph/dependency-history", "Viewer"),
    ("GET", "/graph/claims/{claim_id}/dependencies", "Viewer"),
):
    declare(method, "/platform/{kb}" + suffix, role, "kb")

for method, suffix, role in (
    ("POST", "/vaults/preview-import", "Editor"),
    ("POST", "/vaults/import", "Editor"), ("POST", "/export", "Editor"),
    ("GET", "/claims", "Viewer"), ("POST", "/claims/{claim_id}/review", "Reviewer"),
    ("GET", "/versions", "Viewer"), ("GET", "/versions/compare", "Viewer"),
    ("POST", "/versions/restore", "Editor"), ("GET", "/conflicts", "Viewer"),
    ("GET", "/vaults", "Viewer"), ("GET", "/vaults/{vault_id}/preview", "Viewer"),
):
    declare(method, "/wiki/{kb}" + suffix, role, "kb")


COMPILED = [(key, compile_path(key[1])[0], policy) for key, policy in POLICIES.items()]


def resolve(method, path, raw_path=b""):
    """Reject ambiguous path spellings before policy matching."""
    if ("//" in path or "\\" in path or "\x00" in path or
            any(part in {".", ".."} for part in path.split("/")) or
            re.search(rb"%(?:2f|5c|00|25)", raw_path or b"", re.I)):
        return None
    for key, pattern, policy in COMPILED:
        if method == key[0] and (match := pattern.fullmatch(path)):
            return key, policy, match.groupdict()
    return None


def denied(status, detail):
    return JSONResponse({"detail": detail}, status_code=status)


async def enforce_access(request: Request, call_next):
    selected = resolve(request.method, request.scope["path"], request.scope.get("raw_path", b""))
    if selected is None:
        return denied(403, "Route has no access policy")
    key, policy, params = selected
    request.state.access_policy_key = key
    from core.backup import maintenance
    if maintenance() and request.method not in {"GET", "HEAD"} and key[1] != "/platform/backups":
        return denied(503, "Maintenance in progress")
    if policy.public:
        return await call_next(request)
    header = request.headers.get("authorization", "")
    try:
        if not header.startswith("Bearer "):
            raise ValueError("Bearer token required")
        user = auth.identity(header[7:])
    except ValueError as exc:
        return denied(401, str(exc))
    if user["role"] == "Service" and not policy.service:
        return denied(403, "Service credential is read-only")
    request.state.identity = user
    kb = None
    query_values = request.query_params.getlist("knowledge_base")
    if len(query_values) > 1:
        return denied(400, "Ambiguous knowledge base")
    query_kb = query_values[0] if query_values else None
    if policy.scope in {"name", "kb"}:
        kb = params[policy.scope]
    elif policy.scope == "query":
        kb = query_kb
    elif policy.scope in {"body", "body_default"}:
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            return denied(400, "Invalid JSON body")
        if not isinstance(body, dict):
            return denied(400, "Invalid JSON body")
        kb = body.get("knowledge_base", settings.knowledge_base if policy.scope == "body_default" else None)
    if policy.scope != "none":
        if not isinstance(kb, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", kb):
            return denied(400, "Invalid or missing knowledge base")
        if query_kb is not None and query_kb != kb:
            return denied(400, "Knowledge base mismatch")
    if policy.role == "Administrator" and user["role"] != "Administrator":
        return denied(403, "Administrator required")
    if kb is not None and not auth.permitted(user, kb, policy.role):
        return denied(403, "Knowledge base access denied")
    response = await call_next(request)
    if (request.method in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 400
            and key[1].split("/")[1] in {"knowledge-bases", "platform", "wiki", "auth"}):
        auth.audit(user["id"], request.method + " " + request.url.path, kb)
    return response


async def require_declared_route(request: Request):
    """Verify the policy used by middleware is for the actual dispatched route."""
    route = request.scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    actual = (request.method, template)
    if actual not in POLICIES or getattr(request.state, "access_policy_key", None) != actual:
        raise HTTPException(403, "Dispatched route has no matching access policy")


class BoundedBodyMiddleware:
    """Reject oversized HTTP bodies before a handler can change state.

    The 24 MiB ceiling accommodates the existing 20 MiB document upload limit
    and multipart overhead. Chunked requests are counted as well. This is a
    per-request bound, not a concurrency/rate limit.
    """
    def __init__(self, app, max_bytes=24 * 1024 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        lengths = [value for name, value in scope.get("headers", []) if name.lower() == b"content-length"]
        if lengths:
            if len(lengths) != 1 or not re.fullmatch(rb"[0-9]+", lengths[0]) or len(lengths[0]) > 20:
                await denied(400, "Invalid Content-Length")(scope, receive, send)
                return
            if int(lengths[0]) > self.max_bytes:
                await denied(413, "Request body too large")(scope, receive, send)
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            part = message.get("body", b"")
            if len(body) + len(part) > self.max_bytes:
                await denied(413, "Request body too large")(scope, receive, send)
                return
            body.extend(part)
            if not message.get("more_body", False):
                break
        payload = bytes(body)
        del body
        if lengths and len(payload) != int(lengths[0]):
            await denied(400, "Content-Length mismatch")(scope, receive, send)
            return
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}

        await self.app(scope, replay, send)
