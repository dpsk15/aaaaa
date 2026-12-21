"""Small operator CLI for managing CMP users outside the web request path."""
import argparse
from getpass import getpass
from pathlib import Path

from sqlalchemy import select

from app.main import Base, SessionLocal, User, engine, password_digest

ROLES = ("admin", "operator", "viewer")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage NCP CMP local users")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Create a user")
    create.add_argument("username")
    create.add_argument("--role", choices=ROLES, default="viewer")
    role = commands.add_parser("set-role", help="Change a user's role")
    role.add_argument("username")
    role.add_argument("role", choices=ROLES)
    reset = commands.add_parser("reset-password", help="Set a user's password")
    reset.add_argument("username")
    args = parser.parse_args()
    if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (None, ":memory:"):
        Path(engine.url.database).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.username))
        if args.command == "create":
            if user:
                parser.error("user already exists")
            password = getpass("Password (minimum 14 characters): ")
            confirm = getpass("Confirm password: ")
            if password != confirm or len(password) < 14:
                parser.error("passwords must match and have at least 14 characters")
            db.add(User(username=args.username, password_hash=password_digest(password), role=args.role))
            db.commit()
            print(f"Created {args.username} with role {args.role}")
        elif not user:
            parser.error("user not found")
        elif args.command == "set-role":
            user.role = args.role
            db.commit()
            print(f"Updated {args.username} to role {args.role}")
        else:
            password = getpass("New password (minimum 14 characters): ")
            confirm = getpass("Confirm password: ")
            if password != confirm or len(password) < 14:
                parser.error("passwords must match and have at least 14 characters")
            user.password_hash = password_digest(password)
            db.commit()
            print(f"Password reset for {args.username}")


if __name__ == "__main__":
    main()
