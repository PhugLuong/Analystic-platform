"""Account management from the command line (T14a): `python -m viqa.users add admin --role admin`.

The password is read with getpass, or from VIQA_NEW_PASSWORD for scripts; it is never a command-line argument,
so it does not end up in the shell history.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from viqa.api.store import SessionStore
from viqa.auth import ROLES, AuthError, AuthStore
from viqa.config import Settings


def _password() -> str:
    from_env = os.environ.get("VIQA_NEW_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Mật khẩu: ")
    if first != getpass.getpass("Nhập lại mật khẩu: "):
        raise AuthError("Hai lần nhập mật khẩu không khớp")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m viqa.users", description="Quản lý tài khoản ViSight")
    parser.add_argument("--db", help="file SQLite của phiên (mặc định VIQA_SESSIONS_DB)")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="thêm tài khoản")
    add.add_argument("username")
    add.add_argument("--role", choices=ROLES, default="user")
    commands.add_parser("list", help="liệt kê tài khoản")
    change = commands.add_parser("passwd", help="đổi mật khẩu")
    change.add_argument("username")
    remove = commands.add_parser("remove", help="xóa tài khoản")
    remove.add_argument("username")
    args = parser.parse_args(argv)

    settings = Settings()
    store = SessionStore(args.db or settings.sessions_db)
    auth = AuthStore(store.connection, store.lock, settings.auth_ttl_h)
    try:
        if args.command == "add":
            user = auth.add_user(args.username, _password(), args.role)
            print(f"Đã tạo {user.username} ({user.role}).")
        elif args.command == "list":
            for row in auth.list_users():
                print(f"{row['username']}\t{row['role']}\t{row['status']}\t{row['created_at']}")
        elif args.command == "passwd":
            user = auth.find_user(args.username)
            auth.update_user(user.id, password=_password())
            print(f"Đã đổi mật khẩu của {user.username}; các phiên đăng nhập cũ bị hủy.")
        else:
            user = auth.find_user(args.username)
            auth.remove_user(user.id)
            print(f"Đã xóa {user.username}.")
    except KeyError:
        print("Không tìm thấy tài khoản.", file=sys.stderr)
        return 1
    except AuthError as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
