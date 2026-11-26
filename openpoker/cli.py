"""Administration commands:  python -m openpoker.cli <command>

    create-user NAME [--admin] [--chips N]   create an account (asks for the password)
    set-password NAME                        reset a password
    set-chips NAME AMOUNT                    set a bankroll
    make-admin NAME                          let a user delete any table
    import-nablapoker OLD_DATABASE           import the users of a NablaPoker database

Stop the server before changing chips, it owns the database while it runs.
"""
import argparse
import getpass
import sqlite3
import sys

from . import auth, config, db


def _user(conn, name):
    row = conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone()
    if not row:
        sys.exit(f"No user named {name!r}")
    return row


def _ask_password() -> str:
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat: "):
        sys.exit("The passwords do not match")
    return first


def import_nablapoker(conn, path: str) -> None:
    """Old accounts stored plain-text passwords; they are hashed on the way in."""
    old = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    imported = skipped = 0
    for row in old.execute("SELECT username, password, email FROM users"):
        try:
            auth.create_user(conn, row["username"], row["password"], row["email"])
            imported += 1
        except auth.AuthError as exc:
            print(f"  skipped {row['username']!r}: {exc}")
            skipped += 1
    print(f"{imported} users imported with {config.STARTING_CHIPS} chips each, {skipped} skipped")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-user"); p.add_argument("name"); p.add_argument("--admin", action="store_true")
    p.add_argument("--chips", type=int)
    p = sub.add_parser("set-password"); p.add_argument("name")
    p = sub.add_parser("set-chips"); p.add_argument("name"); p.add_argument("amount", type=int)
    p = sub.add_parser("make-admin"); p.add_argument("name")
    p = sub.add_parser("import-nablapoker"); p.add_argument("database")
    args = parser.parse_args()

    conn = db.connect(config.DB_PATH)
    try:
        if args.command == "create-user":
            auth.create_user(conn, args.name, _ask_password(), chips=args.chips, is_admin=args.admin)
            print(f"Created {args.name}")
        elif args.command == "set-password":
            auth.set_password(conn, _user(conn, args.name)["id"], _ask_password())
            print("Password changed")
        elif args.command == "set-chips":
            conn.execute("UPDATE users SET chips = ? WHERE id = ?", (args.amount, _user(conn, args.name)["id"]))
            print(f"{args.name} now has {args.amount} chips")
        elif args.command == "make-admin":
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (_user(conn, args.name)["id"],))
            print(f"{args.name} is now an administrator")
        elif args.command == "import-nablapoker":
            import_nablapoker(conn, args.database)
    except auth.AuthError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
