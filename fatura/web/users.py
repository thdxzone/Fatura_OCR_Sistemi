"""Kullanıcı yönetimi komut satırı (ilk Admin ve unutulan Admin şifresi için).

  python -m fatura.web.users ekle <kullanici_adi> --ad "Ad Soyad" --rol admin
  python -m fatura.web.users sifre <kullanici_adi>
  python -m fatura.web.users liste

FATURA_DATABASE_URL tanımlıysa Supabase'e, değilse --data-dir altındaki yerel
SQLite'a yazar. Şifre ekrandan gizli sorulur (getpass); argüman veya log'a yazılmaz.
"""

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys

from fatura.auth import ROLES, Auth, PgAuthRepo, SqliteAuthRepo, check_password, clean_username
from fatura.paths import DATA_DIR


def repository(data_dir):
    url = os.environ.get("FATURA_DATABASE_URL")
    if url:
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(url, min_size=1, max_size=1, kwargs={"prepare_threshold": None}, open=True)
        pool.wait(timeout=30)
        return PgAuthRepo(pool)
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    return SqliteAuthRepo(Path(data_dir) / "auth.sqlite3")


def ask_password():
    first = getpass("Yeni şifre: ")
    if first != getpass("Yeni şifre (tekrar): "):
        raise ValueError("Şifreler aynı değil.")
    return check_password(first)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("ekle", help="Kullanıcı ekle")
    add.add_argument("username")
    add.add_argument("--ad", required=True, help="Ad soyad")
    add.add_argument("--rol", choices=list(ROLES), default="admin")
    reset = commands.add_parser("sifre", help="Şifre sıfırla")
    reset.add_argument("username")
    commands.add_parser("liste", help="Kullanıcıları listele")
    args = parser.parse_args(argv)

    auth = Auth(repository(args.data_dir))
    cli = {"id": None, "username": "komut-satiri"}
    try:
        if args.command == "liste":
            for user in auth.users():
                state = "aktif" if user["active"] else "pasif"
                print(f"{user['username']:<24} {user['role_label']:<14} {state}")
        elif args.command == "ekle":
            user = auth.create_user(
                cli,
                {"username": args.username, "name": args.ad, "role": args.rol, "password": ask_password()},
            )
            print(f"Kullanıcı eklendi: {user['username']} ({user['role_label']})")
        else:
            row = auth.repo.user_by_name(clean_username(args.username))
            if not row:
                raise ValueError("Kullanıcı bulunamadı.")
            auth.reset_password(cli, row["id"], ask_password())
            print("Şifre değiştirildi; kullanıcının açık oturumları kapatıldı.")
    except (ValueError, FileNotFoundError) as error:
        print(f"Hata: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
