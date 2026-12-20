"""Independent read-only API for MZA. Serve only an atomically refreshed archive snapshot."""
import hashlib
import hmac
import json
import logging
import os
import re
import stat
import traceback
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import parse_qsl

import duckdb
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.params import Header as HeaderMarker
from fastapi.params import Query as QueryMarker
from fastapi.responses import JSONResponse

from app.engine_registry import registry

BIND_HOST = "127.0.0.1"
BIND_PORT = 8788
MIN_TOKEN_LENGTH = 40
MAX_TOKEN_LENGTH = 512
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 160
MAX_LIMIT = 20
MAX_QUERY_BYTES = 1024
ALLOWED_PATHS = frozenset({"/v1/status", "/v1/engines", "/v1/knowledge"})
ALLOWED_METHOD = "GET"
READ_ONLY_CONFIG = {
    "threads": "1",
    "memory_limit": "256MB",
    "enable_external_access": "false",
    "allow_unsigned_extensions": "false",
    "autoinstall_known_extensions": "false",
    "autoload_known_extensions": "false",
    "lock_configuration": "true",
}
_TRAVERSAL_RAW = re.compile(r"(?i)%(?:2e|5c|00)")
_FORMAT_SPEC = re.compile(r"^%(?:\([^)]*\))?[#0\- +]*\d*(?:\.\d+)?[a-zA-Z]$")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+(\S+)")
_HEADER_RE = re.compile(r"(?i)(\bX-MZA-Token\s*[:=]\s*)(\S+)")
_ENV_RE = re.compile(r"(?i)(\bMZA_READ_TOKEN\s*=\s*)(\S+)")
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:token|access_token|x-mza-token|authorization|mza_read_token)=)([^&\s]+)"
)
_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "app.mza_read_api", "fastapi", "starlette")
PUBLIC_DETAILS = frozenset({
    "Yetki gerekli",
    "Erişim reddedildi",
    "Bulunamadı",
    "Yöntem desteklenmiyor",
    "Geçersiz istek",
    "Bilgi hazinesi kopyası hazır değil",
    "Bilgi hazinesi şu anda okunamıyor",
    "Arşiv sorgusu tamamlanamadı",
    "Bilgi tablosu henüz hazır değil",
    "İstek tamamlanamadı",
})
_SECURITY_HEADERS = (
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
)


def _hide_secret(secret):
    if _FORMAT_SPEC.fullmatch(secret):
        return secret
    return "[redacted]"


def redact_secrets(value):
    if not isinstance(value, str):
        return value
    token = os.environ.get("MZA_READ_TOKEN")
    if isinstance(token, str) and len(token) >= MIN_TOKEN_LENGTH and token:
        value = value.replace(token, "[redacted]")
    value = _BEARER_RE.sub(lambda match: "Bearer " + _hide_secret(match.group(1)), value)
    value = _HEADER_RE.sub(lambda match: match.group(1) + _hide_secret(match.group(2)), value)
    value = _ENV_RE.sub(lambda match: match.group(1) + _hide_secret(match.group(2)), value)
    return _QUERY_SECRET_RE.sub(lambda match: match.group(1) + _hide_secret(match.group(2)), value)


class SecretRedactionFilter(logging.Filter):
    """Drop credential material from log records before they are formatted."""

    def filter(self, record):
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact_secrets(item) if isinstance(item, str) else item for item in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact_secrets(item) if isinstance(item, str) else item for key, item in record.args.items()}
        if record.exc_info:
            record.exc_text = redact_secrets("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        if isinstance(record.exc_text, str):
            record.exc_text = redact_secrets(record.exc_text)
        if isinstance(record.stack_info, str):
            record.stack_info = redact_secrets(record.stack_info)
        try:
            record.getMessage()
        except Exception:
            record.msg = "request failed"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True


def install_log_redaction():
    redactor = SecretRedactionFilter()
    for name in _LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(item, SecretRedactionFilter) for item in logger.filters):
            logger.addFilter(redactor)


def _digest(data):
    return hashlib.sha256(data).digest()


def _acceptable_secret(value, minimum):
    if not isinstance(value, str) or not minimum <= len(value) <= MAX_TOKEN_LENGTH:
        return False
    return value.isascii() and value.isprintable() and not any(ch.isspace() for ch in value)


def configured_token():
    """Return the configured read token, or None when the server must fail closed."""
    raw = os.environ.get("MZA_READ_TOKEN")
    if not _acceptable_secret(raw, MIN_TOKEN_LENGTH):
        return None
    return raw


def token_matches(provided):
    """Compare a presented credential with hmac.compare_digest. Never accepts a missing token."""
    expected = configured_token()
    provided_ok = _acceptable_secret(provided, 1)
    expected_bytes = expected.encode("ascii") if expected else b""
    provided_bytes = provided.encode("ascii") if provided_ok else b""
    matched = hmac.compare_digest(_digest(expected_bytes), _digest(provided_bytes))
    return bool(expected and provided_ok and matched)


def parse_bearer(value):
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    parts = value.split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None
    return parts[1]


def authorize(x_values, authorization_values):
    if len(x_values) > 1 or len(authorization_values) > 1:
        token_matches(x_values[0] if x_values else None)
        raise HTTPException(status_code=401, detail="Yetki gerekli")
    presented = []
    if x_values:
        presented.append(x_values[0])
    if authorization_values:
        bearer = parse_bearer(authorization_values[0])
        if bearer is None:
            token_matches(authorization_values[0])
            raise HTTPException(status_code=401, detail="Yetki gerekli")
        presented.append(bearer)
    if not presented:
        token_matches(None)
        raise HTTPException(status_code=401, detail="Yetki gerekli")
    accepted = True
    for candidate in presented:
        accepted = token_matches(candidate) and accepted
    if not accepted:
        raise HTTPException(status_code=401, detail="Yetki gerekli")


def _provided(value):
    if value is None or isinstance(value, (HeaderMarker, QueryMarker)):
        return None
    return value


def auth(x_mza_token: str | None = Header(default=None), authorization: str | None = Header(default=None)):
    x_value = _provided(x_mza_token)
    authorization_value = _provided(authorization)
    authorize([] if x_value is None else [x_value], [] if authorization_value is None else [authorization_value])


def _plain(value, fallback):
    return fallback if isinstance(value, QueryMarker) else value


def _is_traversal(value):
    if not isinstance(value, str):
        return True
    if "\x00" in value or ".." in value or "\\" in value or value.startswith(("/", "~")):
        return True
    return bool(_TRAVERSAL_RAW.search(value))


def validate_search(q, limit):
    q = _plain(q, "")
    limit = _plain(limit, "5")
    if not isinstance(q, str) or len(q) > MAX_QUERY_LENGTH or any(ord(ch) < 32 or ord(ch) == 127 for ch in q):
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    if _is_traversal(q):
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    cleaned = q.strip()
    if not MIN_QUERY_LENGTH <= len(cleaned) <= MAX_QUERY_LENGTH or _is_traversal(cleaned):
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    expected = configured_token()
    if expected:
        same = hmac.compare_digest(_digest(expected.encode("utf-8")), _digest(cleaned.encode("utf-8")))
        if same or expected in q or expected in cleaned:
            raise HTTPException(status_code=422, detail="Geçersiz istek")
    if isinstance(limit, bool) or limit is None:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    if isinstance(limit, int):
        limit_n = limit
    elif isinstance(limit, str) and re.fullmatch(r"[1-9]\d?", limit or ""):
        limit_n = int(limit)
    else:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    if not 1 <= limit_n <= MAX_LIMIT:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    return cleaned, limit_n


def _validate_query(path, query):
    if not isinstance(query, (bytes, bytearray)) or len(query) > MAX_QUERY_BYTES or b"\x00" in query:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    try:
        text = bytes(query).decode("ascii")
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    if _TRAVERSAL_RAW.search(text):
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    expected = configured_token()
    if expected and expected.encode("ascii") in query:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    if path in {"/v1/status", "/v1/engines"}:
        if text:
            raise HTTPException(status_code=422, detail="Geçersiz istek")
        return
    try:
        pairs = parse_qsl(
            text,
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=8,
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)) or any(key not in {"q", "limit"} for key in keys) or "q" not in keys:
        raise HTTPException(status_code=422, detail="Geçersiz istek")
    values = dict(pairs)
    validate_search(values["q"], values.get("limit", "5"))


def snapshot_file():
    raw = os.environ.get("MZA_ARCHIVE_SNAPSHOT")
    if not isinstance(raw, str) or not raw.startswith("/") or "\x00" in raw:
        raise HTTPException(status_code=503, detail="Bilgi hazinesi kopyası hazır değil")
    path = Path(raw)
    if ".." in path.parts or path.is_symlink():
        raise HTTPException(status_code=503, detail="Bilgi hazinesi kopyası hazır değil")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise HTTPException(status_code=503, detail="Bilgi hazinesi kopyası hazır değil")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise HTTPException(status_code=503, detail="Bilgi hazinesi kopyası hazır değil")
    finally:
        os.close(fd)
    return path


def _setting_disabled(value):
    return value in (False, 0, "false", "False", "0")


def _setting_enabled(value):
    return value in (True, 1, "true", "True", "1")


def _assert_read_only(db):
    mode = db.execute("SELECT current_setting('access_mode')").fetchone()[0]
    external = db.execute("SELECT current_setting('enable_external_access')").fetchone()[0]
    locked = db.execute("SELECT current_setting('lock_configuration')").fetchone()[0]
    if mode != "read_only" or not _setting_disabled(external) or not _setting_enabled(locked):
        raise HTTPException(status_code=503, detail="Bilgi hazinesi şu anda okunamıyor")


@contextmanager
def archive():
    path = snapshot_file()
    try:
        db = duckdb.connect(str(path), read_only=True, config=READ_ONLY_CONFIG)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Bilgi hazinesi şu anda okunamıyor")
    try:
        _assert_read_only(db)
        yield db
    except HTTPException:
        raise
    except duckdb.Error:
        raise HTTPException(status_code=503, detail="Arşiv sorgusu tamamlanamadı")
    finally:
        db.close()


def tables(db):
    return {row[0] for row in db.execute("SHOW TABLES").fetchall()}


def decode(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


@asynccontextmanager
async def _lifespan(_app):
    install_log_redaction()
    yield


app = FastAPI(
    title="MZA AgroEngine read bridge",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    swagger_ui_oauth2_redirect_url=None,
    redirect_slashes=False,
    debug=False,
    lifespan=_lifespan,
)


@app.get("/v1/status", dependencies=[Depends(auth)])
def status():
    with archive() as db:
        names = tables(db)
        latest = db.execute(
            "SELECT run_id, ts, summary FROM run_ledger ORDER BY ts DESC LIMIT 1"
        ).fetchone() if "run_ledger" in names else None
        server = db.execute(
            "SELECT ts, status, news_items, code_version, resources, received_at FROM server_runs ORDER BY ts DESC LIMIT 1"
        ).fetchone() if "server_runs" in names else None
        return {
            "mode": "read_only_snapshot",
            "publish_enabled": False,
            "knowledge_versions": db.execute("SELECT count(*) FROM knowledge_entries").fetchone()[0] if "knowledge_entries" in names else None,
            "last_run": {"id": latest[0], "at": str(latest[1]), "summary": decode(latest[2])} if latest else None,
            "last_server_run": {
                "at": server[0],
                "status": server[1],
                "news_items": server[2],
                "version": server[3],
                "resources": decode(server[4]),
                "received_at": str(server[5]),
            } if server else None,
        }


@app.get("/v1/engines", dependencies=[Depends(auth)])
def engines():
    try:
        data = registry()
        listed = data.get("engines")
        if not isinstance(listed, list):
            raise HTTPException(status_code=503, detail="Bilgi hazinesi şu anda okunamıyor")
        return {"mode": "registry_not_live_health", "engines": listed}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Bilgi hazinesi şu anda okunamıyor")


@app.get("/v1/knowledge", dependencies=[Depends(auth)])
def knowledge(q: str = Query(default=""), limit: str = Query(default="5")):
    cleaned, limit_n = validate_search(q, limit)
    with archive() as db:
        if "knowledge_entries" not in tables(db):
            raise HTTPException(status_code=503, detail="Bilgi tablosu henüz hazır değil")
        rows = db.execute(
            """
            SELECT kind, key, digest, payload, sources, origin, recorded
            FROM knowledge_entries
            WHERE contains(lower(key || ' ' || CAST(payload AS VARCHAR)), lower(?))
              AND kind NOT IN ('editor_correction', 'source_reliability')
            ORDER BY recorded DESC, key, digest LIMIT ?
            """,
            [cleaned, limit_n],
        ).fetchall()
        return {
            "mode": "read_only_snapshot",
            "query": cleaned,
            "results": [
                {
                    "kind": row[0],
                    "key": row[1],
                    "version": row[2],
                    "payload": decode(row[3]),
                    "sources": decode(row[4]),
                    "origin": row[5],
                    "recorded": str(row[6]),
                }
                for row in rows
            ],
        }


def _public_detail(status_code, detail):
    if isinstance(detail, str) and detail in PUBLIC_DETAILS:
        return detail
    if status_code == 401:
        return "Yetki gerekli"
    if status_code == 403:
        return "Erişim reddedildi"
    if status_code == 404:
        return "Bulunamadı"
    if status_code == 405:
        return "Yöntem desteklenmiyor"
    if status_code == 422:
        return "Geçersiz istek"
    if status_code == 503:
        return "Bilgi hazinesi şu anda okunamıyor"
    return "İstek tamamlanamadı"


def _json_bytes(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _with_security_headers(headers):
    present = {key.lower() for key, _ in headers}
    for key, value in _SECURITY_HEADERS:
        if key not in present:
            headers.append((key, value))
    return headers


async def _send_json(send, status_code, detail, extra=None):
    body = _json_bytes({"detail": _public_detail(status_code, detail)})
    headers = [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode("ascii"))]
    for key, value in (extra or {}).items():
        headers.append((key, value))
    _with_security_headers(headers)
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _header_values(scope, name):
    found = []
    for key, value in scope.get("headers") or ():
        if key.lower() == name:
            found.append(value.decode("latin-1"))
    return found


def _loopback_request(scope):
    server = scope.get("server")
    if not isinstance(server, (tuple, list)) or len(server) < 2:
        return False
    host, port = server[0], server[1]
    try:
        port_n = int(port)
    except (TypeError, ValueError):
        return False
    return host == BIND_HOST and port_n == BIND_PORT


def _canonical_path(scope):
    path = scope.get("path") or ""
    raw = scope.get("raw_path") or path.encode("ascii", "ignore")
    try:
        raw_text = raw.decode("ascii")
    except UnicodeDecodeError:
        return None
    if raw_text != path or path not in ALLOWED_PATHS or ".." in raw_text or "\\" in raw_text or "%" in raw_text or "//" in raw_text:
        return None
    return path


def _scrubbing_send(send):
    token = configured_token() or ""
    token_bytes = token.encode("ascii") if token else b""
    state = {"status": 200, "headers": [], "body": bytearray()}

    async def _flush():
        body = bytes(state["body"])
        if token_bytes:
            body = body.replace(token_bytes, b"[redacted]")
        headers = []
        for key, value in state["headers"]:
            if key.lower() == b"content-length":
                continue
            if token_bytes and token_bytes in value:
                value = value.replace(token_bytes, b"[redacted]")
            headers.append((key, value))
        headers.append((b"content-length", str(len(body)).encode("ascii")))
        _with_security_headers(headers)
        await send({"type": "http.response.start", "status": state["status"], "headers": headers})
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def _send(message):
        kind = message["type"]
        if kind == "http.response.start":
            state["status"] = message["status"]
            state["headers"] = list(message.get("headers") or [])
            return
        if kind == "http.response.body":
            state["body"].extend(message.get("body") or b"")
            if message.get("more_body"):
                return
            await _flush()
            return
        await send(message)

    return _send


class ReadOnlyGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if not _loopback_request(scope):
            await _send_json(send, 403, "Erişim reddedildi")
            return
        path = _canonical_path(scope)
        if path is None:
            await _send_json(send, 404, "Bulunamadı")
            return
        if (scope.get("method") or "").upper() != ALLOWED_METHOD:
            await _send_json(send, 405, "Yöntem desteklenmiyor", {b"allow": b"GET"})
            return
        try:
            authorize(_header_values(scope, b"x-mza-token"), _header_values(scope, b"authorization"))
        except HTTPException:
            await _send_json(send, 401, "Yetki gerekli", {b"www-authenticate": b"Bearer"})
            return
        try:
            _validate_query(path, scope.get("query_string") or b"")
        except HTTPException as exc:
            await _send_json(send, exc.status_code, exc.detail)
            return
        await self.app(scope, receive, _scrubbing_send(send))


app.add_middleware(ReadOnlyGuard)


@app.exception_handler(HTTPException)
async def _http_error(_request: Request, exc: HTTPException):
    headers = dict(exc.headers or {})
    safe_headers = {}
    if exc.status_code == 401:
        safe_headers["WWW-Authenticate"] = "Bearer"
    elif exc.status_code == 405:
        safe_headers["Allow"] = "GET"
    for key, value in headers.items():
        if key.lower() in {"www-authenticate", "allow"} and "bearer " not in str(value).lower():
            safe_headers.setdefault(key, value)
    return JSONResponse(
        {"detail": _public_detail(exc.status_code, exc.detail)},
        status_code=exc.status_code,
        headers=safe_headers,
    )


@app.exception_handler(RequestValidationError)
async def _validation_error(_request: Request, _exc: RequestValidationError):
    return JSONResponse({"detail": "Geçersiz istek"}, status_code=422)


@app.exception_handler(Exception)
async def _unhandled(_request: Request, exc: Exception):
    logging.getLogger("app.mza_read_api").warning("request failed: %s", type(exc).__name__)
    return JSONResponse({"detail": "İstek tamamlanamadı"}, status_code=500)


def resolve_bind(host=None, port=None):
    """Return the only permitted listen endpoint. Any other host or port is refused."""
    if host is None and port is None:
        host = os.environ.get("MZA_READ_HOST", BIND_HOST)
        port = os.environ.get("MZA_READ_PORT", str(BIND_PORT))
    else:
        if host is None:
            host = BIND_HOST
        if port is None:
            port = BIND_PORT
    if isinstance(port, str):
        if not port.isdigit():
            raise RuntimeError("MZA read API refused to bind")
        port = int(port)
    if type(port) is not int or host != BIND_HOST or port != BIND_PORT:
        raise RuntimeError("MZA read API refused to bind")
    return BIND_HOST, BIND_PORT


def build_server():
    host, port = resolve_bind()
    import uvicorn

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        access_log=True,
        server_header=False,
        proxy_headers=False,
        forwarded_allow_ips="",
        workers=1,
    )
    if config.host != BIND_HOST or config.port != BIND_PORT:
        raise RuntimeError("MZA read API refused to bind")
    return uvicorn.Server(config)


def main():
    install_log_redaction()
    build_server().run()


install_log_redaction()


if __name__ == "__main__":
    main()
