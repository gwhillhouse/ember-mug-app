"""SQLite is owned by the tracker thread. Legacy source files are never rewritten."""
import json
import logging
import sqlite3
import tempfile
import time
import uuid
from pathlib import Path

log = logging.getLogger("ember-mug")


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(json.dumps(value))
            f.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def enqueue(root, command):
    name = f"{time.time_ns():020}-{uuid.uuid4().hex}.json"
    atomic_json(root / "commands" / name, command)


def commands(root, limit=32):
    """One consumer, many producers. Never replay stale heater commands on restart."""
    folder = root / "commands"
    paths = [root / "command.json", *sorted(folder.glob("*.json"))]
    for path in paths[:limit + 1]:
        try:
            age = time.time() - path.stat().st_mtime
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or not isinstance(data.get("cmd"), str):
                raise ValueError("invalid command")
            path.unlink()
            if age <= 60:
                yield data
            else:
                log.warning("Expired command %s", data["cmd"])
        except FileNotFoundError:
            continue
        except ValueError:
            log.warning("Invalid command %s", path)
            path.unlink(missing_ok=True)
        except OSError:
            log.exception("Cannot read command %s", path)


def legacy_rows(path):
    if path.exists():
        with path.open() as f:
            for n, line in enumerate(f, 1):
                if line.strip():
                    try:
                        yield json.loads(line)
                    except ValueError as exc:
                        raise ValueError(f"Invalid JSON in {path.name} line {n}") from exc


class Store:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "ember.sqlite3", timeout=10)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self._migrate()
            elif version != 1:
                raise RuntimeError(f"Unsupported Ember database version {version}")
        except Exception:
            self.db.close()
            raise

    def _migrate(self):
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0]:
                return
            db.execute("CREATE TABLE samples(ts REAL NOT NULL, data TEXT NOT NULL)")
            db.execute("CREATE TABLE drinks(id TEXT PRIMARY KEY, poured REAL, data TEXT NOT NULL)")
            db.execute("CREATE TABLE active(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)")
            db.executemany("INSERT INTO samples VALUES (?,?)",
                           ((r["ts"], json.dumps(r)) for r in legacy_rows(self.root / "history.jsonl")))
            for row in legacy_rows(self.root / "drinks.jsonl"):
                db.execute("INSERT INTO drinks VALUES (?,?,?)", (row["id"], row.get("poured_ts"), json.dumps(row)))
            db.execute("CREATE INDEX samples_time ON samples(ts)")
            db.execute("CREATE INDEX drinks_time ON drinks(poured)")
            current = self.root / "current-drink.json"
            if current.exists():
                row = json.loads(current.read_text())
                if row.get("in_progress") and not db.execute(
                        "SELECT 1 FROM drinks WHERE id=?", (row["id"],)).fetchone():
                    self.checkpoint(row)
            db.execute("PRAGMA user_version=1")

    def samples(self, since=0):
        return [json.loads(r[0]) for r in self.db.execute(
            "SELECT data FROM samples WHERE ts>=? ORDER BY ts", (since,))]

    def append(self, row):
        with self.db:
            self.db.execute("INSERT INTO samples VALUES (?,?)", (row["ts"], json.dumps(row)))

    def drinks(self):
        return [json.loads(r[0]) for r in self.db.execute("SELECT data FROM drinks ORDER BY COALESCE(poured, 0)")]

    def put_drink(self, row):
        self.db.execute("INSERT OR REPLACE INTO drinks VALUES (?,?,?)",
                        (row["id"], row.get("poured_ts"), json.dumps(row)))

    def active(self):
        row = self.db.execute("SELECT data FROM active").fetchone()
        return json.loads(row[0]) if row else None

    def checkpoint(self, row):
        if row is None:
            self.db.execute("DELETE FROM active")
        else:
            self.db.execute("INSERT OR REPLACE INTO active VALUES (1,?)", (json.dumps(row),))

    def close(self):
        self.db.close()


def append_capture(path, row, limit=8_000_000, backups=3):
    if path.exists() and path.stat().st_size >= limit:
        for i in reversed(range(1, backups + 1)):
            src = Path(f"{path}.{i-1}") if i > 1 else path
            if src.exists():
                src.replace(Path(f"{path}.{i}"))
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


def capture_rows(path):
    for i in (3, 2, 1, 0):
        yield from legacy_rows(Path(f"{path}.{i}") if i else path)
