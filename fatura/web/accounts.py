"""Giriş, oturum, yetki merkezi ve işlem kaydı uçları (yerel HTTP ve WSGI ortak)."""

from http.cookies import CookieError, SimpleCookie
import json
from urllib.parse import parse_qs, urlparse

from fatura.auth import COOKIE, PERMISSIONS, ROLES, SESSION_DAYS, AuthError

# Giriş gerektirmeyen API uçları.
PUBLIC = {("POST", "/api/login"), ("GET", "/api/session")}


def permission_for(method, path):
    """Uç → gereken izin. Onaylama ayrıca kayıt sırasında (approve=true) denetlenir."""
    parts = path.strip("/").split("/")
    if parts[:2] == ["api", "users"]:
        return "users"
    if path == "/api/audit":
        return "logs"
    if method in ("GET", "HEAD"):
        return "view"
    if path in ("/api/logout", "/api/password"):
        return None
    # Yeni hizmet açmak veri girişinin parçasıdır; var olan hizmeti düzenlemek ayrı yetkidir.
    if path == "/api/services":
        return "enter"
    if parts[:2] == ["api", "services"]:
        return "services"
    if parts[:2] == ["api", "documents"] and len(parts) == 4 and parts[3] == "delete":
        return "delete"
    return "enter"


def roles_info():
    return {
        "roles": [
            {"id": key, "label": label, "permissions": list(perms)}
            for key, (label, perms) in ROLES.items()
        ],
        "permissions": PERMISSIONS,
    }


class AccountEndpoints:
    """InvoiceEndpoints ile birlikte kullanılır: self.app.auth, self.headers, self.send, self.body."""

    secure_cookies = False
    user = None

    def session_token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie") or "")
        except CookieError:
            return None
        morsel = cookie.get(COOKIE)
        return morsel.value if morsel else None

    def cookie_header(self, token, max_age):
        parts = [f"{COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Strict", f"Max-Age={max_age}"]
        if self.secure_cookies:
            parts.append("Secure")
        return "; ".join(parts)

    def authorize(self, method):
        """API isteğinde kullanıcıyı bulur ve izni denetler; statik dosyalar herkese açık."""
        path = urlparse(self.path).path
        if not path.startswith("/api/") or (method, path) in PUBLIC:
            return
        self.user = self.app.auth.user_for(self.session_token())
        self.require(permission_for(method, path))

    def require(self, permission):
        if permission and permission not in (self.user or {}).get("permissions", ()):
            raise AuthError("Bu işlem için yetkiniz yok.", 403)

    def audit(self, action, target=None, detail=None):
        self.app.auth.log(self.user, action, target, detail)

    def account_get(self, path):
        if path == "/api/session":
            try:
                user = self.app.auth.user_for(self.session_token())
            except AuthError:
                return self.send(401, {"error": "Giriş yapmanız gerekiyor.", "login_required": True})
            return self.send(200, {"user": user, "login_required": self.app.auth.require, **roles_info()})
        if path == "/api/users":
            return self.send(200, {"users": self.app.auth.users(), **roles_info()})
        if path == "/api/audit":
            query = parse_qs(urlparse(self.path).query)
            pick = lambda key, default=None: query.get(key, [default])[0]  # noqa: E731
            try:
                limit, offset = int(pick("limit", 50)), int(pick("offset", 0))
            except ValueError:
                raise ValueError("Geçersiz sayfa bilgisi.")
            return self.send(200, self.app.auth.logs(limit, offset, pick("user"), pick("action")))
        return False

    def account_post(self, path):
        parts = path.strip("/").split("/")
        if path == "/api/login":
            payload = json.loads(self.body())
            token, user = self.app.auth.login(payload.get("username"), payload.get("password"))
            return self.send(
                200,
                {"user": user, "login_required": self.app.auth.require, **roles_info()},
                extra={"Set-Cookie": self.cookie_header(token, SESSION_DAYS * 86400)},
            )
        if path == "/api/logout":
            self.app.auth.logout(self.session_token(), self.user)
            return self.send(200, {"ok": True}, extra={"Set-Cookie": self.cookie_header("", 0)})
        if path == "/api/password":
            payload = json.loads(self.body())
            self.app.auth.change_password(self.user, payload.get("current"), payload.get("new"))
            # Şifre değişince tüm oturumlar kapanır; kullanıcı yeniden giriş yapar.
            return self.send(200, {"ok": True}, extra={"Set-Cookie": self.cookie_header("", 0)})
        if path == "/api/users":
            return self.send(201, self.app.auth.create_user(self.user, json.loads(self.body())))
        if len(parts) == 4 and parts[:2] == ["api", "users"]:
            payload = json.loads(self.body())
            if parts[3] == "save":
                return self.send(200, self.app.auth.update_user(self.user, parts[2], payload))
            if parts[3] == "password":
                self.app.auth.reset_password(self.user, parts[2], payload.get("password"))
                return self.send(200, {"ok": True})
        return False
