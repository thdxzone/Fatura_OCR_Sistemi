"""Giriş, roller, kilitleme ve işlem kaydı. Test kullanıcıları ve şifreleri yapaydır."""

import io
import json
from pathlib import Path
import tempfile
import unittest
from wsgiref.util import setup_testing_defaults

from fatura.auth import Auth, SqliteAuthRepo, hash_password, verify_password
from fatura.web.app import Application
from fatura.web.production import ProductionApp, Settings

ADMIN_PASSWORD = "yapay-admin-sifresi-123"
PASSWORD = "yapay-sifre-12345"


class AuthWebTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = Settings("https://fatura.example.com", "admin", ADMIN_PASSWORD, Path(directory.name))
        self.app = Application(directory.name, reader="prototype", require_login=True)
        self.addCleanup(self.app.executor.shutdown)
        self.app.auth.bootstrap("admin", ADMIN_PASSWORD)
        self.wsgi = ProductionApp(self.app, settings)
        self.admin = self.login("admin", ADMIN_PASSWORD)

    def request(self, path, method="GET", payload=None, cookie=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        environ = {}
        setup_testing_defaults(environ)
        path, _, query = path.partition("?")
        environ.update(
            REQUEST_METHOD=method,
            PATH_INFO=path,
            QUERY_STRING=query,
            HTTP_HOST="fatura.example.com",
            CONTENT_LENGTH=str(len(body)),
            **{"wsgi.input": io.BytesIO(body)},
        )
        if cookie:
            environ["HTTP_COOKIE"] = cookie
        captured = {}

        def respond(status, headers):
            captured["status"] = int(status.split()[0])
            captured["headers"] = dict(headers)

        raw = b"".join(self.wsgi(environ, respond))
        captured["raw"] = raw
        captured["json"] = json.loads(raw) if raw.startswith((b"{", b"[")) else None
        return captured

    def login(self, username, password):
        result = self.request("/api/login", "POST", {"username": username, "password": password})
        self.assertEqual(result["status"], 200, result["json"])
        return result["headers"]["Set-Cookie"].split(";")[0]

    def add_user(self, username, role):
        result = self.request(
            "/api/users",
            "POST",
            {"username": username, "name": f"Test {role}", "role": role, "password": PASSWORD},
            self.admin,
        )
        self.assertEqual(result["status"], 201, result["json"])
        return result["json"], self.login(username, PASSWORD)

    def test_password_is_hashed_and_verified(self):
        stored = hash_password(PASSWORD)
        self.assertNotIn(PASSWORD, stored)
        self.assertTrue(verify_password(PASSWORD, stored))
        self.assertFalse(verify_password(PASSWORD + "x", stored))
        self.assertFalse(verify_password(PASSWORD, "bozuk"))

    def test_wrong_password_locks_account_after_five_attempts(self):
        self.add_user("veri.giris", "veri_girisi")
        for _ in range(5):
            result = self.request("/api/login", "POST", {"username": "veri.giris", "password": "yanlis-sifre-000"})
            self.assertEqual(result["status"], 401)
            self.assertEqual(result["json"]["error"], "Kullanıcı adı veya şifre hatalı.")
        locked = self.request("/api/login", "POST", {"username": "veri.giris", "password": PASSWORD})
        self.assertEqual(locked["status"], 429)
        unknown = self.request("/api/login", "POST", {"username": "olmayan", "password": PASSWORD})
        self.assertEqual(unknown["json"]["error"], "Kullanıcı adı veya şifre hatalı.")

    def test_roles_limit_endpoints_on_the_server(self):
        _, viewer = self.add_user("goruntuleyen", "goruntuleyici")
        _, clerk = self.add_user("veri.giris", "veri_girisi")
        _, approver = self.add_user("onaylayan", "onaylayici")
        _, manager = self.add_user("yonetici1", "yonetici")

        self.assertEqual(self.request("/api/documents", cookie=viewer)["status"], 200)
        self.assertEqual(self.request("/api/documents/manual", "POST", {}, viewer)["status"], 403)

        doc = self.request("/api/documents/manual", "POST", {}, clerk)
        self.assertEqual(doc["status"], 201)
        identifier, revision = doc["json"]["id"], doc["json"]["revision"]
        record = doc["json"]["edited"]
        approve = self.request(
            f"/api/documents/{identifier}/save",
            "POST",
            {"record": record, "revision": revision, "approve": True},
            clerk,
        )
        self.assertEqual(approve["status"], 403)
        draft = self.request(
            f"/api/documents/{identifier}/save", "POST", {"record": record, "revision": revision}, clerk
        )
        self.assertEqual(draft["status"], 200)
        delete = {"revision": draft["json"]["revision"]}
        self.assertEqual(self.request(f"/api/documents/{identifier}/delete", "POST", delete, clerk)["status"], 403)
        service = self.request("/api/services", "POST", {"description": "Yapay hizmet", "institution": "Yapay kurum"}, clerk)
        self.assertEqual(service["status"], 201)
        edit = self.request(f"/api/services/{service['json']['id']}/save", "POST", {"record": {}}, clerk)
        self.assertEqual(edit["status"], 403)
        self.assertEqual(self.request(f"/api/documents/{identifier}/delete", "POST", delete, approver)["status"], 200)

        self.assertEqual(self.request("/api/audit", cookie=approver)["status"], 403)
        self.assertEqual(self.request("/api/audit", cookie=manager)["status"], 200)
        self.assertEqual(self.request("/api/users", cookie=manager)["status"], 403)
        self.assertEqual(self.request("/api/users", cookie=self.admin)["status"], 200)

    def test_audit_log_records_who_did_what_without_secrets(self):
        _, clerk = self.add_user("veri.giris", "veri_girisi")
        self.request("/api/documents/manual", "POST", {}, clerk)
        self.request("/api/login", "POST", {"username": "veri.giris", "password": "yanlis-sifre-000"})
        log = self.request("/api/audit?limit=100", cookie=self.admin)["json"]
        actions = [(row["username"], row["action"]) for row in log["rows"]]
        self.assertIn(("veri.giris", "elle_fatura"), actions)
        self.assertIn(("veri.giris", "giris_basarisiz"), actions)
        self.assertIn(("admin", "kullanici_ekleme"), actions)
        self.assertNotIn(PASSWORD.encode(), json.dumps(log).encode())
        only = self.request("/api/audit?action=elle_fatura", cookie=self.admin)["json"]
        self.assertEqual(only["total"], 1)

    def test_role_change_and_deactivation_apply_immediately(self):
        user, cookie = self.add_user("veri.giris", "veri_girisi")
        self.assertEqual(self.request("/api/audit", cookie=cookie)["status"], 403)
        self.request(f"/api/users/{user['id']}/save", "POST", {"role": "yonetici"}, self.admin)
        self.assertEqual(self.request("/api/audit", cookie=cookie)["status"], 200)
        self.request(f"/api/users/{user['id']}/save", "POST", {"active": False}, self.admin)
        self.assertEqual(self.request("/api/documents", cookie=cookie)["status"], 401)
        self.assertEqual(
            self.request("/api/login", "POST", {"username": "veri.giris", "password": PASSWORD})["status"], 401
        )

    def test_admin_cannot_lock_out_the_system(self):
        admin_id = self.request("/api/session", cookie=self.admin)["json"]["user"]["id"]
        self_demote = self.request(f"/api/users/{admin_id}/save", "POST", {"role": "yonetici"}, self.admin)
        self.assertEqual(self_demote["status"], 400)
        other, _ = self.add_user("admin2", "admin")
        self.request(f"/api/users/{other['id']}/save", "POST", {"active": False}, self.admin)
        sessions = self.request("/api/session", cookie=self.admin)
        self.assertEqual(sessions["json"]["user"]["role"], "admin")

    def test_password_reset_and_change_close_sessions(self):
        user, cookie = self.add_user("veri.giris", "veri_girisi")
        reset = self.request(f"/api/users/{user['id']}/password", "POST", {"password": "baska-sifre-9876"}, self.admin)
        self.assertEqual(reset["status"], 200)
        self.assertEqual(self.request("/api/documents", cookie=cookie)["status"], 401)
        cookie = self.login("veri.giris", "baska-sifre-9876")
        wrong = self.request("/api/password", "POST", {"current": "yanlis", "new": "yeni-sifre-12345"}, cookie)
        self.assertEqual(wrong["status"], 400)
        short = self.request("/api/password", "POST", {"current": "baska-sifre-9876", "new": "kisa"}, cookie)
        self.assertEqual(short["status"], 400)
        ok = self.request("/api/password", "POST", {"current": "baska-sifre-9876", "new": "yeni-sifre-12345"}, cookie)
        self.assertEqual(ok["status"], 200)
        self.login("veri.giris", "yeni-sifre-12345")

    def test_bootstrap_runs_only_once(self):
        self.assertFalse(self.app.auth.bootstrap("baskasi", "baska-admin-sifresi-1"))
        self.assertEqual([u["username"] for u in self.app.auth.users()], ["admin"])


class LocalModeTests(unittest.TestCase):
    def test_desktop_mode_without_login_acts_as_local_admin(self):
        with tempfile.TemporaryDirectory() as directory:
            auth = Auth(SqliteAuthRepo(Path(directory) / "auth.sqlite3"), require=False)
            self.assertEqual(auth.user_for(None)["username"], "yerel")
            self.assertIn("approve", auth.user_for(None)["permissions"])


if __name__ == "__main__":
    unittest.main()
