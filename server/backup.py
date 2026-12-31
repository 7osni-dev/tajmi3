"""Safe SQLite backup, keeps the last 14 copies.

A copy counts only after it was opened again and passed SQLite's own check. When a backup fails, the older copies
stay, this script ends with an error, and GET /health says so after 36 hours."""
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

base = Path(__file__).resolve().parent
KEEP = 14


def setting(name: str) -> str:
    """From the environment or .env: cron starts this script without the service's settings."""
    if name in os.environ:
        return os.environ[name].strip()
    try:
        for line in (base / ".env").read_text("utf-8").splitlines():
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def trim(folder: Path):
    for old in sorted(folder.glob("tajmi3-*.db"))[:-KEEP]:
        old.unlink()


def main():
    src = Path(setting("TAJMI3_DB") or base / "data" / "tajmi3.db")
    out = Path(setting("TAJMI3_BACKUPS") or base / "backups")
    if not src.is_file():
        raise SystemExit(f"no database at {src}")  # connecting would quietly make an empty one
    os.umask(0o077)  # the copies hold everyone's data: only this user may read them
    out.mkdir(parents=True, exist_ok=True)
    dst = out / time.strftime("tajmi3-%Y%m%d-%H%M.db")
    part = dst.with_suffix(".part")
    part.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(src, timeout=30)) as s, closing(sqlite3.connect(part)) as d:
            s.backup(d)
        with closing(sqlite3.connect(part)) as d:
            if d.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise SystemExit("the copy is damaged")
            n = d.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        part.replace(dst)
    finally:
        for x in (part, Path(f"{part}-wal"), Path(f"{part}-shm")):
            x.unlink(missing_ok=True)
    trim(out)
    print(f"backup -> {dst} (accounts: {n})")
    # a second place, such as a USB disk, for the day this disk dies. The folder must exist: when the disk is not
    # plugged in, nothing may be written in its place
    second = setting("BACKUP_COPY_DIR")
    if second:
        if not Path(second).is_dir():
            raise SystemExit(f"second folder is not there: {second}")
        tmp = Path(second) / (dst.name + ".part")
        shutil.copyfile(dst, tmp)
        tmp.replace(Path(second) / dst.name)
        trim(Path(second))
        print("copied to", second)


if __name__ == "__main__":
    main()
