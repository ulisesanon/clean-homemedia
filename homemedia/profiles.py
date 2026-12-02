"""Manage app profiles from the server's command line.

The installer uses this to create the first admin profile. It's also the way
back in if the admin password is forgotten.

    sudo -u homemedia /opt/homemedia/venv/bin/python -m homemedia.profiles list
    ... -m homemedia.profiles create-admin "Your name"     (asks for a password)
    ... -m homemedia.profiles reset-password "Your name"   (asks for a new password)
    ... -m homemedia.profiles set-household-pin            (asks for a PIN)
    ... -m homemedia.profiles has-admin                    (exit code 0 if one exists)

Passwords are read from the keyboard (or one line of standard input when
piped), never from the command line, so they don't end up in shell history.
"""

from __future__ import annotations

import getpass
import os
import sys

from . import auth, config, db


def _read_secret(prompt: str) -> str:
    if sys.stdin.isatty():
        first = getpass.getpass(prompt)
        if getpass.getpass("Type it again: ") != first:
            raise SystemExit("They didn't match. Nothing was changed.")
        return first
    return sys.stdin.readline().rstrip("\n")


def _find(conn, name: str):
    rows = conn.execute("SELECT * FROM profiles WHERE LOWER(name) = LOWER(?) OR id = ?", (name, name)).fetchall()
    if len(rows) != 1:
        raise SystemExit(f"No single profile called {name!r}. See the names with: list")
    return rows[0]


def main(argv: list[str]) -> int:
    cfg = config.load(os.environ.get("HOMEMEDIA_CONFIG", config.DEFAULT_PATH))
    db.init(cfg.db_path)
    conn = db.connect(cfg.db_path)
    cmd, args = (argv[0], argv[1:]) if argv else ("list", [])
    try:
        if cmd == "list":
            for r in conn.execute("SELECT * FROM profiles ORDER BY created"):
                print(f"{r['name']:<20} {r['kind']:<7} login: {auth.needs(r)}")
            if auth.household_pin_hash(conn) is None:
                print("(no household PIN set)")
        elif cmd == "has-admin":
            return 0 if conn.execute("SELECT 1 FROM profiles WHERE kind = 'admin'").fetchone() else 1
        elif cmd == "create-admin":
            name = args[0] if args else "You"
            auth.create_profile(conn, name, "admin", password=_read_secret("Password for the app: "))
            print(f"Created the admin profile {name!r}.")
        elif cmd == "reset-password":
            if not args:
                raise SystemExit("Which profile? e.g.  reset-password \"Your name\"")
            row = _find(conn, args[0])
            auth.update_profile(conn, row["id"], {"password": _read_secret("New password: ")})
            print(f"Password changed for {row['name']!r}. It's logged out everywhere.")
        elif cmd == "set-household-pin":
            auth.set_household_pin(conn, _read_secret("Household PIN (4-8 digits): "))
            print("Household PIN set.")
        else:
            print(__doc__)
            return 2
    except auth.AuthError as e:
        raise SystemExit(e.message)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
