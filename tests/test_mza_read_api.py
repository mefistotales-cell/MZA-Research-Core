import asyncio
import hashlib
import hmac
import io
import json
import logging
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import duckdb
from fastapi import HTTPException

from app import mza_read_api
from tests.fixture_schema import KNOWLEDGE_DDL as DDL


TOKEN = "a" * 40
OTHER = "b" * 40


def _invoke(method, path, headers=None, query=None, raw_query=None, raw_headers=None, server=("127.0.0.1", 8788)):
    if raw_headers is None:
        raw_headers = []
        for key, value in (headers or {}).items():
            raw_headers.append((key.lower().encode("latin-1"), str(value).encode("latin-1")))
    if raw_query is None:
        raw_query = urlencode(query, doseq=True).encode("ascii") if query else b""
    elif isinstance(raw_query, str):
        raw_query = raw_query.encode("ascii")
    sent = {"status": None, "headers": {}, "body": b""}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]
            sent["headers"] = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in message.get("headers", [])}
        elif message["type"] == "http.response.body":
            sent["body"] += message.get("body") or b""

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii", "ignore"),
        "query_string": raw_query,
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": server,
    }
    asyncio.run(mza_read_api.app(scope, receive, send))
    text = sent["body"].decode("utf-8", "replace")
    payload = json.loads(text) if text else None
    return sent["status"], payload, sent["headers"], text


def _snapshot(folder, payload='{"title":"damla sulama"}'):
    path = str(Path(folder) / "snapshot.duckdb")
    db = duckdb.connect(path)
    db.execute(DDL)
    db.execute(
        "INSERT INTO knowledge_entries VALUES (?, ?, ?, ?, ?, ?, current_date)",
        ["technology", "irrigation", "v1", payload, '["https://example.org/test"]', "test"],
    )
    db.close()
    return path


class ReadBridgeTests(unittest.TestCase):
    def test_real_archive_query(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _snapshot(folder)
            before = Path(path).read_bytes()
            with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": path}):
                result = mza_read_api.knowledge("sulama", 5)
                self.assertEqual(result["results"][0]["sources"], ["https://example.org/test"])
                self.assertEqual(result["mode"], "read_only_snapshot")
                status = mza_read_api.status()
                self.assertEqual(status["knowledge_versions"], 1)
                self.assertFalse(status["publish_enabled"])
                self.assertEqual(mza_read_api.knowledge("' OR 1=1 --", 5)["results"], [])
                self.assertEqual(Path(path).read_bytes(), before)

    def test_missing_archive(self):
        with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": ""}):
            with self.assertRaises(HTTPException) as error:
                mza_read_api.status()
            self.assertEqual(error.exception.status_code, 503)
            self.assertNotIn("/", str(error.exception.detail))

    def test_auth(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            mza_read_api.auth(TOKEN)
            with self.assertRaises(HTTPException) as error:
                mza_read_api.auth("bad")
            self.assertEqual(error.exception.status_code, 401)
            self.assertNotIn("bad", str(error.exception.detail))
            self.assertNotIn(TOKEN, str(error.exception.detail))

    def test_token_fail_closed_when_unset_empty_or_weak(self):
        cases = [{}, {"MZA_READ_TOKEN": ""}, {"MZA_READ_TOKEN": "short"}, {"MZA_READ_TOKEN": " " * 40}, {"MZA_READ_TOKEN": "a" * 39}, {"MZA_READ_TOKEN": "a" * 513}, {"MZA_READ_TOKEN": "a" * 39 + "\n"}]
        for env in cases:
            with self.subTest(env=env):
                with patch.dict(os.environ, env, clear=False):
                    os.environ.pop("MZA_READ_TOKEN", None) if "MZA_READ_TOKEN" not in env else None
                    with self.assertRaises(HTTPException) as error:
                        mza_read_api.auth(TOKEN)
                    self.assertEqual(error.exception.status_code, 401)
                    self.assertEqual(error.exception.detail, "Yetki gerekli")

    def test_comparison_uses_hmac_compare_digest(self):
        real = hmac.compare_digest
        seen = []

        def spy(left, right):
            seen.append((left, right))
            self.assertIsInstance(left, bytes)
            self.assertIsInstance(right, bytes)
            self.assertEqual(len(left), len(right))
            self.assertNotIn(TOKEN.encode(), left + right)
            return real(left, right)

        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            with patch("app.mza_read_api.hmac.compare_digest", spy):
                mza_read_api.auth(TOKEN)
            self.assertTrue(seen)
            with patch("app.mza_read_api.hmac.compare_digest", return_value=False):
                with self.assertRaises(HTTPException) as error:
                    mza_read_api.auth(TOKEN)
                self.assertEqual(error.exception.status_code, 401)

    def test_http_token_scenarios_do_not_leak_or_open_archive(self):
        opened = {"count": 0}
        real_archive = mza_read_api.archive

        def counting():
            opened["count"] += 1
            return real_archive()

        def codes(env, headers):
            with patch.dict(os.environ, env, clear=False):
                if "MZA_READ_TOKEN" not in env:
                    os.environ.pop("MZA_READ_TOKEN", None)
                with patch("app.mza_read_api.archive", counting):
                    before = opened["count"]
                    status, payload, response_headers, text = _invoke("GET", "/v1/status", headers=headers)
            self.assertEqual(opened["count"], before)
            self.assertEqual(status, 401)
            self.assertEqual(payload, {"detail": "Yetki gerekli"})
            self.assertEqual(response_headers.get("www-authenticate"), "Bearer")
            self.assertNotIn(TOKEN, text)
            self.assertNotIn(OTHER, text)
            self.assertNotIn("Traceback", text)
            return text

        bodies = [
            codes({}, None),
            codes({"MZA_READ_TOKEN": ""}, {"X-MZA-Token": TOKEN}),
            codes({"MZA_READ_TOKEN": TOKEN}, None),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": ""}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": "bad"}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": TOKEN + "x"}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": OTHER}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "Basic " + TOKEN}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "Token " + TOKEN}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "Bearer"}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "Bearer "}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "Bearer  " + TOKEN}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"Authorization": "bearer"}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": TOKEN, "Authorization": "Basic " + TOKEN}),
            codes({"MZA_READ_TOKEN": TOKEN}, {"X-MZA-Token": OTHER, "Authorization": "Bearer " + TOKEN}),
        ]
        self.assertEqual(len(set(bodies)), 1)

    def test_duplicate_headers_are_rejected(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            raw = [
                (b"x-mza-token", TOKEN.encode()),
                (b"x-mza-token", TOKEN.encode()),
            ]
            status, payload, _, text = _invoke("GET", "/v1/engines", raw_headers=raw)
            self.assertEqual(status, 401)
            self.assertEqual(payload["detail"], "Yetki gerekli")
            self.assertNotIn(TOKEN, text)
            raw = [
                (b"authorization", f"Bearer {TOKEN}".encode()),
                (b"authorization", f"Bearer {TOKEN}".encode()),
            ]
            status, _, _, text = _invoke("GET", "/v1/engines", raw_headers=raw)
            self.assertEqual(status, 401)
            self.assertNotIn(TOKEN, text)

    def test_valid_header_and_bearer_grant_same_read_only_view(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _snapshot(folder)
            with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN, "MZA_ARCHIVE_SNAPSHOT": path}):
                for headers in ({"X-MZA-Token": TOKEN}, {"Authorization": "Bearer " + TOKEN}, {"X-MZA-Token": TOKEN, "Authorization": "Bearer " + TOKEN}):
                    status, payload, response_headers, text = _invoke("GET", "/v1/status", headers=headers)
                    self.assertEqual(status, 200, text)
                    self.assertEqual(payload["knowledge_versions"], 1)
                    self.assertFalse(payload["publish_enabled"])
                    self.assertEqual(payload["mode"], "read_only_snapshot")
                    self.assertNotIn(TOKEN, text)
                    self.assertEqual(response_headers.get("cache-control"), "no-store")
                    self.assertNotIn("server", response_headers)
                status, payload, _, text = _invoke("GET", "/v1/engines", headers={"X-MZA-Token": TOKEN})
                self.assertEqual(status, 200, text)
                self.assertTrue(payload["engines"])
                self.assertNotIn(TOKEN, text)
                status, payload, _, text = _invoke(
                    "GET", "/v1/knowledge", headers={"Authorization": "bearer " + TOKEN}, query={"q": "sulama", "limit": "5"}
                )
                self.assertEqual(status, 200, text)
                self.assertEqual(payload["results"][0]["key"], "irrigation")
                self.assertEqual(payload["query"], "sulama")

    def test_methods_and_unknown_paths_are_rejected(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            opened = {"count": 0}

            def counting():
                opened["count"] += 1
                raise AssertionError("archive opened")

            with patch("app.mza_read_api.archive", counting):
                for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"):
                    status, payload, headers, text = _invoke(method, "/v1/status", headers={"X-MZA-Token": TOKEN})
                    self.assertEqual(status, 405, method)
                    self.assertEqual(payload["detail"], "Yöntem desteklenmiyor")
                    self.assertEqual(headers.get("allow"), "GET")
                    self.assertNotIn(TOKEN, text)
                for path in ("/v1/admin", "/docs", "/redoc", "/openapi.json", "/metrics", "/v1", "/v1/knowledge/export", "/etc/passwd", "/v1/status/", "/V1/status"):
                    status, payload, headers, text = _invoke("GET", path, headers={"X-MZA-Token": TOKEN})
                    self.assertEqual(status, 404, path)
                    self.assertEqual(payload["detail"], "Bulunamadı")
                    self.assertNotIn("location", headers)
                    self.assertNotIn("passwd", text.lower())
                status, _, _, _ = _invoke("POST", "/nowhere")
                self.assertEqual(status, 404)
            self.assertEqual(opened["count"], 0)
            routes = {route.path for route in mza_read_api.app.routes if getattr(route, "methods", None)}
            self.assertTrue(routes <= mza_read_api.ALLOWED_PATHS)
            self.assertEqual(routes, mza_read_api.ALLOWED_PATHS)

    def test_path_traversal_and_query_abuse_are_rejected_without_disclosure(self):
        marker = "QUERYMARKER-SECRET"
        with tempfile.TemporaryDirectory() as folder:
            canary = Path(folder) / "canary.txt"
            canary.write_text("root:x:0:0:canary-secret", encoding="utf-8")
            path = _snapshot(folder)
            env = {"MZA_READ_TOKEN": TOKEN, "MZA_ARCHIVE_SNAPSHOT": path}
            with patch.dict(os.environ, env):
                attacks = [
                    {"q": "../../etc/passwd"},
                    {"q": "..\\windows\\win.ini"},
                    {"q": "/etc/passwd"},
                    {"q": "~/.ssh/id_rsa"},
                    {"q": "%2e%2e/%2e%2e/etc/passwd"},
                    {"q": "sulama", "limit": "21"},
                    {"q": "sulama", "limit": "0"},
                    {"q": "sulama", "limit": "-1"},
                    {"q": "sulama", "limit": "999999999999"},
                    {"q": "sulama", "limit": marker},
                    {"q": "sulama", "limit": "1;DROP TABLE knowledge_entries"},
                    {"q": "sulama", "limit": "01"},
                    {"q": "sulama", "limit": "+5"},
                    {"q": "sulama", "limit": "5.5"},
                    {"q": "a"},
                    {"q": "x" * 161},
                    {"q": "sulama", "offset": "0"},
                    {"q": "sulama", "filter": "kind=technology"},
                    {"q": "sulama", "path": "../../etc/passwd"},
                    {"q": "sulama", "token": TOKEN},
                    {"q": "sulama", "access_token": TOKEN},
                ]
                for query in attacks:
                    status, payload, _, text = _invoke("GET", "/v1/knowledge", headers={"X-MZA-Token": TOKEN}, query=query)
                    self.assertEqual(status, 422, query)
                    self.assertEqual(payload, {"detail": "Geçersiz istek"})
                    self.assertNotIn(TOKEN, text)
                    self.assertNotIn(marker, text)
                    self.assertNotIn("canary-secret", text)
                    self.assertNotIn("root:x", text)
                    self.assertNotIn(str(canary), text)
                status, payload, _, text = _invoke("GET", "/v1/status", headers={"X-MZA-Token": TOKEN}, query={"debug": "1"})
                self.assertEqual(status, 422)
                self.assertNotIn("debug", text)
                status, _, _, text = _invoke("GET", "/v1/knowledge", headers={"X-MZA-Token": TOKEN}, raw_query=b"q=sulama&q=other")
                self.assertEqual(status, 422)
                self.assertNotIn("other", text)
                self.assertFalse(canary.read_text(encoding="utf-8") != "root:x:0:0:canary-secret")
                self.assertEqual(mza_read_api.knowledge("sulama", 20)["results"][0]["key"], "irrigation")
                with self.assertRaises(HTTPException) as error:
                    mza_read_api.knowledge("../../etc/passwd", 5)
                self.assertEqual(error.exception.status_code, 422)
                with self.assertRaises(HTTPException):
                    mza_read_api.knowledge("sulama", 21)

    def test_sql_injection_cannot_read_or_mutate_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            leaked = Path(folder) / "leaked.txt"
            path = _snapshot(folder)
            before = Path(path).read_bytes()
            payloads = [
                "' OR 1=1 --",
                "sulama') ; DROP TABLE knowledge_entries; --",
                f"x'; COPY (SELECT 1) TO '{leaked}' --",
                "x' UNION SELECT 1,2,3,4,5,6,7 --",
            ]
            with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": path, "MZA_READ_TOKEN": TOKEN}):
                for query in payloads:
                    result = mza_read_api.knowledge(query, 5)
                    self.assertEqual(result["results"], [], query)
                    status, payload, _, text = _invoke(
                        "GET", "/v1/knowledge", headers={"X-MZA-Token": TOKEN}, query={"q": query, "limit": "5"}
                    )
                    self.assertEqual(status, 200, text)
                    self.assertEqual(payload["results"], [])
                    self.assertNotIn("sqlite", text.lower())
                    self.assertNotIn("duckdb", text.lower())
                    self.assertNotIn(str(path), text)
            self.assertFalse(leaked.exists())
            self.assertEqual(Path(path).read_bytes(), before)
            check = duckdb.connect(path, read_only=True)
            self.assertEqual(check.execute("SELECT count(*) FROM knowledge_entries").fetchone()[0], 1)
            check.close()

    def test_database_connection_is_strictly_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _snapshot(folder)
            outside = Path(folder) / "outside.txt"
            attached = Path(folder) / "other.duckdb"
            other = duckdb.connect(str(attached))
            other.execute("CREATE TABLE secret(value VARCHAR)")
            other.execute("INSERT INTO secret VALUES ('should-not-leak')")
            other.close()
            before = Path(path).read_bytes()
            with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": path}):
                with patch("app.mza_read_api.duckdb.connect", wraps=duckdb.connect) as spy:
                    with mza_read_api.archive() as db:
                        self.assertEqual(db.execute("SELECT count(*) FROM knowledge_entries").fetchone()[0], 1)
                        for statement in (
                            "INSERT INTO knowledge_entries VALUES ('t','k','d','{}','[]','o', current_date)",
                            "UPDATE knowledge_entries SET key='mutated'",
                            "DELETE FROM knowledge_entries",
                            "CREATE TABLE extra(i INTEGER)",
                            "SET enable_external_access=true",
                            f"ATTACH '{attached}' AS otherdb",
                            f"COPY (SELECT 1) TO '{outside}'",
                            "SELECT * FROM read_text('/etc/hostname')",
                        ):
                            with self.assertRaises(duckdb.Error, msg=statement):
                                db.execute(statement)
                self.assertTrue(spy.call_args.kwargs["read_only"])
                self.assertEqual(spy.call_args.kwargs["config"]["enable_external_access"], "false")
                self.assertEqual(spy.call_args.kwargs["config"]["lock_configuration"], "true")
            self.assertEqual(Path(path).read_bytes(), before)
            self.assertFalse(outside.exists())
            self.assertFalse(Path(str(path) + ".wal").exists())

    def test_snapshot_path_attacks_fail_closed_without_leaking_path(self):
        with tempfile.TemporaryDirectory() as folder:
            real = _snapshot(folder)
            link = Path(folder) / "link.duckdb"
            link.symlink_to(real)
            relative = Path("snapshot.duckdb")
            escaped = Path(folder) / "sub" / ".." / "SECRETPATHMARKER.duckdb"
            marker = Path(folder) / "SECRETPATHMARKER.duckdb"
            marker.write_bytes(b"not-a-database")
            cases = [str(link), "snapshot.duckdb", str(escaped), str(marker), "/tmp/does-not-exist-mza-read.duckdb"]
            for candidate in cases:
                with self.subTest(candidate=candidate):
                    stream = io.StringIO()
                    handler = logging.StreamHandler(stream)
                    root = logging.getLogger()
                    root.addHandler(handler)
                    try:
                        with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": candidate, "MZA_READ_TOKEN": TOKEN}):
                            with self.assertRaises(HTTPException) as error:
                                mza_read_api.status()
                            self.assertEqual(error.exception.status_code, 503)
                            status, payload, _, text = _invoke("GET", "/v1/status", headers={"X-MZA-Token": TOKEN})
                    finally:
                        root.removeHandler(handler)
                    self.assertEqual(status, 503)
                    self.assertIn(payload["detail"], mza_read_api.PUBLIC_DETAILS)
                    for secret in (candidate, "SECRETPATHMARKER", str(link), "not-a-database", "Traceback"):
                        if secret:
                            self.assertNotIn(secret, text)
                            self.assertNotIn(secret, str(error.exception.detail))
                            self.assertNotIn(secret, stream.getvalue())
            self.assertFalse(relative.exists())
            real_get = os.environ.get

            def fake_get(key, default=None):
                if key == "MZA_ARCHIVE_SNAPSHOT":
                    return "\x00/etc/passwd"
                return real_get(key, default)

            with patch("app.mza_read_api.os.environ.get", side_effect=fake_get):
                with self.assertRaises(HTTPException) as error:
                    mza_read_api.status()
            self.assertEqual(error.exception.status_code, 503)
            self.assertNotIn("passwd", str(error.exception.detail))

    def test_error_responses_and_logs_do_not_contain_the_token(self):
        token = "T" * 40
        with tempfile.TemporaryDirectory() as folder:
            payload = json.dumps({"title": f"damla {token} sulama"})
            path = _snapshot(folder, payload)
            with patch.dict(os.environ, {"MZA_READ_TOKEN": token, "MZA_ARCHIVE_SNAPSHOT": path}):
                status, body, _, text = _invoke("GET", "/v1/knowledge", headers={"X-MZA-Token": token}, query={"q": "sulama"})
                self.assertEqual(status, 200, text)
                self.assertNotIn(token, text)
                self.assertIn("[redacted]", text)
                self.assertIn("damla", text)
                stream = io.StringIO()
                handler = logging.StreamHandler(stream)
                handler.addFilter(mza_read_api.SecretRedactionFilter())
                logger = logging.getLogger("test.mza.read.redact")
                logger.handlers = [handler]
                logger.setLevel(logging.INFO)
                logger.propagate = False
                logger.info("header X-MZA-Token: %s authorization=Bearer %s", token, token)
                logger.info("GET /v1/knowledge?token=%s&access_token=%s HTTP/1.1", token, token)
                try:
                    raise RuntimeError("boom " + token)
                except RuntimeError:
                    logger.exception("failed MZA_READ_TOKEN=%s", token)
                logged = stream.getvalue()
                self.assertNotIn(token, logged)
                self.assertIn("[redacted]", logged)
                with patch("app.mza_read_api.registry", side_effect=FileNotFoundError("/secret/engines.json token " + token)):
                    status, _, _, text = _invoke("GET", "/v1/engines", headers={"X-MZA-Token": token})
                self.assertEqual(status, 503)
                self.assertNotIn(token, text)
                self.assertNotIn("/secret/engines.json", text)
                self.assertNotIn("Traceback", text)

    def test_method_override_and_query_token_are_not_credentials(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            status, payload, _, text = _invoke(
                "GET",
                "/v1/engines",
                headers={"X-HTTP-Method-Override": "DELETE", "X-MZA-Token": TOKEN},
            )
            self.assertEqual(status, 200, text)
            self.assertIn("engines", payload)
            status, _, _, text = _invoke("GET", "/v1/engines", query={"token": TOKEN, "access_token": TOKEN})
            self.assertEqual(status, 401)
            self.assertNotIn(TOKEN, text)

    def test_non_loopback_server_is_refused(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            for server in (("0.0.0.0", 8788), ("10.1.1.5", 8788), ("127.0.0.1", 80), ("localhost", 8788), None):
                status, payload, _, text = _invoke("GET", "/v1/engines", headers={"X-MZA-Token": TOKEN}, server=server)
                self.assertEqual(status, 403, server)
                self.assertEqual(payload["detail"], "Erişim reddedildi")
                self.assertNotIn(TOKEN, text)
                self.assertNotIn("0.0.0.0", text)

    def test_bind_address_is_loopback_only(self):
        source = Path(mza_read_api.__file__).read_text(encoding="utf-8")
        self.assertIn("hmac.compare_digest", source)
        self.assertNotIn("0.0.0.0", source)
        self.assertNotRegex(source, r'os\.environ\.get\(\s*"MZA_READ_TOKEN"\s*,\s*"[^"]+"\s*\)')
        self.assertEqual(mza_read_api.resolve_bind("127.0.0.1", 8788), ("127.0.0.1", 8788))
        self.assertEqual(mza_read_api.resolve_bind("127.0.0.1", "8788"), ("127.0.0.1", 8788))
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MZA_READ_HOST", None)
            os.environ.pop("MZA_READ_PORT", None)
            self.assertEqual(mza_read_api.resolve_bind(), ("127.0.0.1", 8788))
        refused = ["0.0.0.0", "::", "", "localhost", "0.0.0.0/0"]
        for host in refused:
            with self.subTest(host=host):
                with self.assertRaises(RuntimeError):
                    mza_read_api.resolve_bind(host, 8788)
                with patch.dict(os.environ, {"MZA_READ_HOST": host}):
                    with self.assertRaises(RuntimeError):
                        mza_read_api.resolve_bind()
        for port in (0, 80, 8000, 8787, 8789, "0", "eighty", "", -1, True):
            with self.subTest(port=port):
                with self.assertRaises(RuntimeError):
                    mza_read_api.resolve_bind("127.0.0.1", port)
        server = mza_read_api.build_server()
        self.assertEqual((server.config.host, server.config.port), ("127.0.0.1", 8788))
        self.assertFalse(server.config.proxy_headers)
        self.assertEqual(server.config.forwarded_allow_ips, "")
        self.assertFalse(server.config.server_header)

    def test_live_server_listens_only_on_loopback(self):
        deadline = time.time() + 3
        while _port_accepts(8788):
            if time.time() >= deadline:
                self.fail("port 8788 is still accepting connections")
            time.sleep(0.1)
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}, clear=False):
            os.environ.pop("MZA_READ_HOST", None)
            os.environ.pop("MZA_READ_PORT", None)
            server = mza_read_api.build_server()

            def runner():
                asyncio.run(server.serve())

            thread = threading.Thread(target=runner, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                self.assertTrue(server.started)
                sockname = server.servers[0].sockets[0].getsockname()
                self.assertEqual(sockname[0], "127.0.0.1")
                self.assertEqual(sockname[1], 8788)
                self.assertNotEqual(sockname[0], "0.0.0.0")
                denied = urllib.request.Request("http://127.0.0.1:8788/v1/status")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(denied, timeout=2)
                self.assertEqual(error.exception.code, 401)
                body = error.exception.read().decode()
                self.assertNotIn(TOKEN, body)
                self.assertEqual(json.loads(body)["detail"], "Yetki gerekli")
                allowed = urllib.request.Request("http://127.0.0.1:8788/v1/engines", headers={"X-MZA-Token": TOKEN})
                with urllib.request.urlopen(allowed, timeout=2) as response:
                    self.assertEqual(response.status, 200)
                    self.assertNotIn("server", {key.lower() for key in response.headers})
                    payload = json.loads(response.read().decode())
                    self.assertIn("engines", payload)
                    self.assertNotIn(TOKEN, json.dumps(payload))
                external = _external_ip()
                if external and external != "127.0.0.1":
                    remote = socket.socket()
                    remote.settimeout(0.5)
                    try:
                        with self.assertRaises(OSError):
                            remote.connect((external, 8788))
                    finally:
                        remote.close()
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())


def _port_accepts(port):
    sock = socket.socket()
    sock.settimeout(0.2)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def _external_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


class RedactionUnitTests(unittest.TestCase):
    def test_digest_comparison_rejects_length_extension(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": TOKEN}):
            self.assertTrue(mza_read_api.token_matches(TOKEN))
            self.assertFalse(mza_read_api.token_matches(TOKEN + "x"))
            self.assertFalse(mza_read_api.token_matches(TOKEN[:-1]))
            self.assertFalse(mza_read_api.token_matches(""))
            self.assertFalse(mza_read_api.token_matches(None))
            self.assertEqual(len(hashlib.sha256(TOKEN.encode()).digest()), 32)


if __name__ == "__main__":
    unittest.main()
