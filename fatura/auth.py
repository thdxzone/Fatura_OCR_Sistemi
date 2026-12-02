"""Kullanıcı girişi, roller ve işlem kaydı.

* Şifreler PBKDF2-SHA256 ile özetlenir (standart kütüphane; ek bağımlılık yok).
  Şifre ve oturum anahtarı hiçbir zaman log'a, işlem kaydına veya yanıta yazılmaz.
* Oturum anahtarı yalnızca HttpOnly çerezde durur; veritabanında SHA-256 özeti tutulur.
* Rol her istekte veritabanından okunur: rol değişikliği ve pasife alma anında geçerlidir.
* Depolar: yerel kurulumda SQLite (data/auth.sqlite3), Supabase'de fatura şeması
  (supabase/migrations/20261202090000_kullanicilar.sql).
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import uuid

COOKIE = "fatura_oturum"
SESSION_DAYS = int(os.environ.get("FATURA_SESSION_DAYS", "30"))
MAX_FAILURES = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 10
PBKDF2_ROUNDS = 600_000

PERMISSIONS = {
    "view": "Faturaları ve analizleri görüntüleme",
    "enter": "Fatura yükleme, elle giriş, taslak kaydetme ve yeni hizmet açma",
    "approve": "Fatura onaylama",
    "delete": "Fatura silme",
    "services": "Var olan hizmet tanımlarını düzenleme",
    "logs": "İşlem kayıtlarını görüntüleme",
    "users": "Kullanıcı ve yetki yönetimi",
}
ROLES = {
    "admin": ("Admin", tuple(PERMISSIONS)),
    "yonetici": ("Yönetici", ("view", "enter", "approve", "delete", "services", "logs")),
    "onaylayici": ("Onaylayıcı", ("view", "enter", "approve", "delete", "services")),
    "veri_girisi": ("Veri girişi", ("view", "enter")),
    "goruntuleyici": ("Görüntüleyici", ("view",)),
}
USERNAME = re.compile(r"[a-z0-9._-]{3,40}")


class AuthError(Exception):
    """Giriş gerekli (401) veya yetki yok (403)."""

    def __init__(self, message, status=401):
        super().__init__(message)
        self.status = status


def utcnow():
    return datetime.now(timezone.utc)


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        scheme, rounds, salt, expected = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds)
        )
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# Kullanıcı bulunmasa da aynı süre harcanır; kullanıcı adı varlığı zamanlamadan anlaşılmaz.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def token_hash(token):
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


def clean_username(value):
    value = (value or "").strip().lower()
    if not USERNAME.fullmatch(value):
        raise ValueError("Kullanıcı adı 3–40 karakter olmalı; yalnızca a-z, 0-9, nokta, tire, alt çizgi.")
    return value


def clean_name(value):
    value = " ".join((value or "").split())
    if not 2 <= len(value) <= 120:
        raise ValueError("Ad soyad 2–120 karakter olmalı.")
    return value


def clean_role(value):
    if value not in ROLES:
        raise ValueError("Geçerli bir rol seçin.")
    return value


def check_password(value):
    if not isinstance(value, str) or len(value) < MIN_PASSWORD or len(value) > 200:
        raise ValueError(f"Şifre en az {MIN_PASSWORD} karakter olmalı.")
    return value


def public_user(row):
    """Arayüze giden kullanıcı: şifre özeti ve kilit sayaçları çıkarılır."""
    label, permissions = ROLES.get(row["role"], ("?", ()))
    return {
        "id": row["id"],
        "username": row["username"],
        "name": row["name"],
        "role": row["role"],
        "role_label": label,
        "active": bool(row["active"]),
        "last_login": row.get("last_login"),
        "created_at": row.get("created_at"),
        "permissions": list(permissions),
    }


LOCAL_USER = {
    "id": None,
    "username": "yerel",
    "name": "Yerel kullanıcı",
    "role": "admin",
    "role_label": "Yerel (girişsiz)",
    "active": True,
    "permissions": list(PERMISSIONS),
}


class Auth:
    """Depodan bağımsız iş kuralları. require=False: yerel masaüstü, giriş istenmez."""

    def __init__(self, repo, require=True):
        self.repo = repo
        self.require = require

    # -- oturum ----------------------------------------------------------
    def login(self, username, password):
        """Başarılıysa (token, kullanıcı) döner. Hata mesajı hangi alanın yanlış olduğunu söylemez."""
        try:
            username = clean_username(username)
        except ValueError:
            username = ""
        row = self.repo.user_by_name(username) if username else None
        now = utcnow()
        if row and row["locked_until"] and row["locked_until"] > now:
            verify_password(password or "", _DUMMY_HASH)
            minutes = max(1, int((row["locked_until"] - now).total_seconds() // 60) + 1)
            self.log(row, "giris_kilitli", username)
            raise AuthError(f"Çok sayıda hatalı deneme. {minutes} dakika sonra tekrar deneyin.", 429)
        ok = verify_password(password or "", row["password_hash"] if row else _DUMMY_HASH)
        if not row or not ok or not row["active"]:
            if row and not ok:
                failures = row["failures"] + 1
                locked = now + timedelta(minutes=LOCK_MINUTES) if failures >= MAX_FAILURES else None
                self.repo.set_failures(row["id"], 0 if locked else failures, locked)
            self.log(row, "giris_basarisiz", username or None)
            raise AuthError("Kullanıcı adı veya şifre hatalı.")
        self.repo.login_succeeded(row["id"], now)
        token = secrets.token_urlsafe(32)
        self.repo.create_session(token_hash(token), row["id"], now + timedelta(days=SESSION_DAYS))
        self.repo.purge_sessions(now)
        self.log(row, "giris")
        return token, public_user(row)

    def user_for(self, token):
        """İstekteki çerezden kullanıcı; yerel girişsiz modda yerel kullanıcı."""
        if not self.require:
            return LOCAL_USER
        if not token:
            raise AuthError("Giriş yapmanız gerekiyor.")
        row = self.repo.session_user(token_hash(token), utcnow())
        if not row or not row["active"]:
            raise AuthError("Oturumunuz sona erdi. Lütfen yeniden giriş yapın.")
        return public_user(row)

    def logout(self, token, user):
        if token:
            self.repo.delete_session(token_hash(token))
        self.log(user, "cikis")

    def change_password(self, user, current, new):
        row = self.repo.user_by_id(user["id"]) if user.get("id") else None
        if not row or not verify_password(current or "", row["password_hash"]):
            raise ValueError("Mevcut şifre hatalı.")
        self.repo.set_password(row["id"], hash_password(check_password(new)))
        self.log(user, "sifre_degistirme", row["username"])

    # -- kullanıcı yönetimi ---------------------------------------------
    def users(self):
        return [public_user(row) for row in self.repo.list_users()]

    def create_user(self, actor, payload):
        username = clean_username(payload.get("username"))
        name = clean_name(payload.get("name"))
        role = clean_role(payload.get("role"))
        password = check_password(payload.get("password"))
        if self.repo.user_by_name(username):
            raise ValueError("Bu kullanıcı adı zaten kullanılıyor.")
        row = self.repo.create_user(username, name, hash_password(password), role)
        self.log(actor, "kullanici_ekleme", username, {"rol": role})
        return public_user(row)

    def update_user(self, actor, identifier, payload):
        row = self.repo.user_by_id(identifier)
        if not row:
            raise FileNotFoundError("Kullanıcı bulunamadı.")
        name = clean_name(payload.get("name", row["name"]))
        role = clean_role(payload.get("role", row["role"]))
        active = bool(payload.get("active", row["active"]))
        if row["id"] == actor.get("id") and (role != row["role"] or not active):
            raise ValueError("Kendi rolünüzü değiştiremez veya hesabınızı pasife alamazsınız.")
        losing_admin = row["role"] == "admin" and row["active"] and (role != "admin" or not active)
        if losing_admin and self.repo.active_admins() <= 1:
            raise ValueError("Sistemde en az bir aktif Admin kalmalı.")
        self.repo.update_user(row["id"], name, role, active)
        if not active:
            self.repo.delete_user_sessions(row["id"])
        changes = {
            k: v
            for k, v, old in (("rol", role, row["role"]), ("aktif", active, bool(row["active"])), ("ad", name, row["name"]))
            if v != old
        }
        self.log(actor, "kullanici_guncelleme", row["username"], changes or None)
        return public_user(self.repo.user_by_id(row["id"]))

    def reset_password(self, actor, identifier, password):
        row = self.repo.user_by_id(identifier)
        if not row:
            raise FileNotFoundError("Kullanıcı bulunamadı.")
        self.repo.set_password(row["id"], hash_password(check_password(password)))
        self.repo.set_failures(row["id"], 0, None)
        self.log(actor, "sifre_sifirlama", row["username"])

    def bootstrap(self, username, password, name="Sistem yöneticisi"):
        """Hiç kullanıcı yoksa ilk Admin'i oluşturur (ortam değişkeni veya CLI). Varsa dokunmaz."""
        if self.repo.count_users():
            return False
        row = self.repo.create_user(
            clean_username(username), clean_name(name), hash_password(check_password(password)), "admin"
        )
        self.log(None, "ilk_admin", row["username"])
        return True

    # -- işlem kaydı ------------------------------------------------------
    def log(self, user, action, target=None, detail=None):
        user = user or {}
        self.repo.log(user.get("id"), user.get("username"), action, target, detail)

    def logs(self, limit=50, offset=0, username=None, action=None):
        return self.repo.logs(min(max(int(limit), 1), 200), max(int(offset), 0), username or None, action or None)


# ----------------------------------------------------------------------
# Depolar: aynı arayüz; zamanlar Python'da timezone'lu datetime'dır.
# ----------------------------------------------------------------------
class SqliteAuthRepo:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                    password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
                    failures INTEGER NOT NULL DEFAULT 0, locked_until TEXT, last_login TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL, expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY, at TEXT NOT NULL, user_id TEXT, username TEXT,
                    action TEXT NOT NULL, target TEXT, detail TEXT
                );
                CREATE INDEX IF NOT EXISTS audit_log_at ON audit_log(at DESC);
                """
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _user(row):
        if row is None:
            return None
        user = dict(row)
        user["active"] = bool(user["active"])
        user["locked_until"] = datetime.fromisoformat(user["locked_until"]) if user["locked_until"] else None
        return user

    def count_users(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def active_admins(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]

    def user_by_name(self, username):
        with self.connect() as db:
            return self._user(db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone())

    def user_by_id(self, identifier):
        with self.connect() as db:
            return self._user(db.execute("SELECT * FROM users WHERE id=?", (identifier,)).fetchone())

    def list_users(self):
        with self.connect() as db:
            return [self._user(r) for r in db.execute("SELECT * FROM users ORDER BY active DESC, name")]

    def create_user(self, username, name, password_hash, role):
        identifier = uuid.uuid4().hex
        with self.connect() as db:
            db.execute(
                "INSERT INTO users (id, username, name, password_hash, role, created_at) VALUES (?,?,?,?,?,?)",
                (identifier, username, name, password_hash, role, utcnow().isoformat()),
            )
        return self.user_by_id(identifier)

    def update_user(self, identifier, name, role, active):
        with self.connect() as db:
            db.execute("UPDATE users SET name=?, role=?, active=? WHERE id=?", (name, role, int(active), identifier))

    def set_password(self, identifier, password_hash):
        with self.connect() as db:
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, identifier))
            db.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))

    def set_failures(self, identifier, failures, locked_until):
        with self.connect() as db:
            db.execute(
                "UPDATE users SET failures=?, locked_until=? WHERE id=?",
                (failures, locked_until.isoformat() if locked_until else None, identifier),
            )

    def login_succeeded(self, identifier, when):
        with self.connect() as db:
            db.execute(
                "UPDATE users SET failures=0, locked_until=NULL, last_login=? WHERE id=?",
                (when.isoformat(), identifier),
            )

    def create_session(self, hashed, user_id, expires):
        with self.connect() as db:
            db.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                (hashed, user_id, utcnow().isoformat(), expires.isoformat()),
            )

    def session_user(self, hashed, now):
        with self.connect() as db:
            row = db.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash=? AND s.expires_at > ?",
                (hashed, now.isoformat()),
            ).fetchone()
        return self._user(row)

    def delete_session(self, hashed):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (hashed,))

    def delete_user_sessions(self, identifier):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))

    def purge_sessions(self, now):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))

    def log(self, user_id, username, action, target, detail):
        with self.connect() as db:
            db.execute(
                "INSERT INTO audit_log (at, user_id, username, action, target, detail) VALUES (?,?,?,?,?,?)",
                (
                    utcnow().isoformat(),
                    user_id,
                    username,
                    action,
                    target,
                    json.dumps(detail, ensure_ascii=False) if detail is not None else None,
                ),
            )

    def logs(self, limit, offset, username, action):
        where, params = [], []
        if username:
            where.append("username = ?")
            params.append(username)
        if action:
            where.append("action = ?")
            params.append(action)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self.connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM audit_log {clause}", params).fetchone()[0]
            rows = db.execute(
                f"SELECT * FROM audit_log {clause} ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return {
            "total": total,
            "rows": [
                {
                    "at": r["at"],
                    "username": r["username"],
                    "action": r["action"],
                    "target": r["target"],
                    "detail": json.loads(r["detail"]) if r["detail"] else None,
                }
                for r in rows
            ],
        }


class PgAuthRepo:
    """Supabase: fatura.kullanicilar, fatura.oturumlar, fatura.islem_kayitlari."""

    USER = """
        select id::text, kullanici_adi as username, ad_soyad as name, sifre_ozeti as password_hash,
               rol as role, aktif as active, hatali_deneme as failures, kilit_bitis as locked_until,
               son_giris as last_login, created_at
        from fatura.kullanicilar
    """

    def __init__(self, pool):
        self.pool = pool

    @contextmanager
    def cursor(self):
        from psycopg.rows import dict_row

        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor(row_factory=dict_row) as cur:
                    yield cur

    @staticmethod
    def _user(row):
        if row is None:
            return None
        user = dict(row)
        for key in ("last_login", "created_at"):
            if user.get(key):
                user[key] = user[key].astimezone(timezone.utc).isoformat()
        return user

    def count_users(self):
        with self.cursor() as cur:
            cur.execute("select count(*) as n from fatura.kullanicilar")
            return cur.fetchone()["n"]

    def active_admins(self):
        with self.cursor() as cur:
            cur.execute("select count(*) as n from fatura.kullanicilar where rol = 'admin' and aktif")
            return cur.fetchone()["n"]

    def user_by_name(self, username):
        with self.cursor() as cur:
            cur.execute(self.USER + " where kullanici_adi = %s", (username,))
            return self._user(cur.fetchone())

    def user_by_id(self, identifier):
        try:
            uuid.UUID(str(identifier))
        except ValueError:
            return None
        with self.cursor() as cur:
            cur.execute(self.USER + " where id = %s", (str(identifier),))
            return self._user(cur.fetchone())

    def list_users(self):
        with self.cursor() as cur:
            cur.execute(self.USER + " order by aktif desc, ad_soyad")
            return [self._user(r) for r in cur.fetchall()]

    def create_user(self, username, name, password_hash, role):
        with self.cursor() as cur:
            cur.execute(
                "insert into fatura.kullanicilar (kullanici_adi, ad_soyad, sifre_ozeti, rol) "
                "values (%s, %s, %s, %s) returning id::text",
                (username, name, password_hash, role),
            )
            identifier = cur.fetchone()["id"]
        return self.user_by_id(identifier)

    def update_user(self, identifier, name, role, active):
        with self.cursor() as cur:
            cur.execute(
                "update fatura.kullanicilar set ad_soyad = %s, rol = %s, aktif = %s where id = %s",
                (name, role, active, identifier),
            )

    def set_password(self, identifier, password_hash):
        with self.cursor() as cur:
            cur.execute("update fatura.kullanicilar set sifre_ozeti = %s where id = %s", (password_hash, identifier))
            cur.execute("delete from fatura.oturumlar where kullanici_id = %s", (identifier,))

    def set_failures(self, identifier, failures, locked_until):
        with self.cursor() as cur:
            cur.execute(
                "update fatura.kullanicilar set hatali_deneme = %s, kilit_bitis = %s where id = %s",
                (failures, locked_until, identifier),
            )

    def login_succeeded(self, identifier, when):
        with self.cursor() as cur:
            cur.execute(
                "update fatura.kullanicilar set hatali_deneme = 0, kilit_bitis = null, son_giris = %s where id = %s",
                (when, identifier),
            )

    def create_session(self, hashed, user_id, expires):
        with self.cursor() as cur:
            cur.execute(
                "insert into fatura.oturumlar (token_ozeti, kullanici_id, bitis) values (%s, %s, %s)",
                (hashed, user_id, expires),
            )

    def session_user(self, hashed, now):
        with self.cursor() as cur:
            # oturumlar ile kullanicilar arasında ortak kolon adı yok; USER aynen kullanılabilir.
            cur.execute(
                self.USER.replace(
                    "from fatura.kullanicilar",
                    "from fatura.oturumlar o join fatura.kullanicilar k on k.id = o.kullanici_id",
                )
                + " where o.token_ozeti = %s and o.bitis > %s",
                (hashed, now),
            )
            return self._user(cur.fetchone())

    def delete_session(self, hashed):
        with self.cursor() as cur:
            cur.execute("delete from fatura.oturumlar where token_ozeti = %s", (hashed,))

    def delete_user_sessions(self, identifier):
        with self.cursor() as cur:
            cur.execute("delete from fatura.oturumlar where kullanici_id = %s", (identifier,))

    def purge_sessions(self, now):
        with self.cursor() as cur:
            cur.execute("delete from fatura.oturumlar where bitis <= %s", (now,))

    def log(self, user_id, username, action, target, detail):
        from psycopg.types.json import Jsonb

        with self.cursor() as cur:
            cur.execute(
                "insert into fatura.islem_kayitlari (kullanici_id, kullanici_adi, islem, hedef, ayrinti) "
                "values (%s, %s, %s, %s, %s)",
                (user_id, username, action, target, Jsonb(detail) if detail is not None else None),
            )

    def logs(self, limit, offset, username, action):
        where, params = [], []
        if username:
            where.append("kullanici_adi = %s")
            params.append(username)
        if action:
            where.append("islem = %s")
            params.append(action)
        clause = f"where {' and '.join(where)}" if where else ""
        with self.cursor() as cur:
            cur.execute(f"select count(*) as n from fatura.islem_kayitlari {clause}", params)
            total = cur.fetchone()["n"]
            cur.execute(
                f"select zaman, kullanici_adi, islem, hedef, ayrinti from fatura.islem_kayitlari {clause} "
                "order by zaman desc, id desc limit %s offset %s",
                [*params, limit, offset],
            )
            rows = cur.fetchall()
        return {
            "total": total,
            "rows": [
                {
                    "at": r["zaman"].astimezone(timezone.utc).isoformat(),
                    "username": r["kullanici_adi"],
                    "action": r["islem"],
                    "target": r["hedef"],
                    "detail": r["ayrinti"],
                }
                for r in rows
            ],
        }
