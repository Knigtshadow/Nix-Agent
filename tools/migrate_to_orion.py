"""One-time, repeatable: carry chats and settings from the old Nix names to Orion. Originals are left in place."""
import os
import re
import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
# (table, column) holding identifiers that the renamed code compares against
COLUMNS = [("conversations", "engine"), ("conversations", "model"), ("messages", "name"), ("messages_archive", "name"),
           ("agent_telemetry", "policy_decision"), ("orion_settings", "key"), ("orion_settings", "value")]


def new(text):
    if not isinstance(text, str):
        return text
    text = text.replace("Nix CLI", "Orion CLI").replace("mcp__nix__", "mcp__orion__")
    return re.sub(r"(?<![A-Za-z\\/ -])nix(?=[_-])", "orion", text)


def copy(old: str, name: str) -> Path | None:
    source, target = DATA / old, DATA / name
    if target.exists() or not source.exists():
        return None
    with sqlite3.connect(source) as a, sqlite3.connect(target) as b:
        a.backup(b)  # includes what is still in the write-ahead log
    print(f"copied data/{old} -> data/{name}")
    return target


def copy_sign_in() -> None:
    old, target = Path.home() / ".nix-mcp", Path.home() / ".orion-mcp"
    if old.is_dir() and not target.exists():
        shutil.copytree(old, target)
        print("copied ~/.nix-mcp -> ~/.orion-mcp")


def main() -> None:
    copy_sign_in()
    copy("nix_brain.db", "orion_brain.db")
    db = copy("nix.db", "orion.db")
    if not db:
        return
    with sqlite3.connect(db) as c:
        tables = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        if "nix_settings" in tables:
            c.execute('alter table nix_settings rename to orion_settings')
            tables.add("orion_settings")
        for table, column in COLUMNS:
            if table not in tables or column not in {r[1] for r in c.execute(f'pragma table_info("{table}")')}:
                continue
            for (value,) in c.execute(f'select distinct "{column}" from "{table}"').fetchall():
                if new(value) != value:
                    c.execute(f'update or ignore "{table}" set "{column}"=? where "{column}"=?', (new(value), value))


if __name__ == "__main__":
    main()
