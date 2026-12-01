"""Tamper-evident record: SHA-256 of each snapshot, committed to a public repo (hash only)."""

import hashlib
import subprocess
from pathlib import Path


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit_hash(path: Path, repo_dir: Path, push: bool = True) -> str:
    """Append `date,book,sha256` to <repo>/hashes.csv (once), commit, and push if a remote exists.
    The snapshot itself never leaves this PC."""
    path, repo_dir = Path(path), Path(repo_dir)
    book, day = path.stem.split("_", 1)
    h = sha256_file(path)
    csv = repo_dir / "hashes.csv"
    lines = csv.read_text().splitlines() if csv.exists() else ["date,book,sha256"]
    line = f"{day},{book},{h}"
    if line not in lines:
        lines.append(line)
        csv.write_text("\n".join(lines) + "\n", newline="\n")
        _git(repo_dir, "add", "hashes.csv")
        _git(repo_dir, "commit", "-q", "-m", f"{book} {day} {h[:12]}")
    if push and _git(repo_dir, "remote"):
        _git(repo_dir, "push", "-q", "origin", "HEAD")
    return h


def push_pending(con, repo_dir: Path) -> list[str]:
    """Commit and push every snapshot hash not yet published (host step: uses host git login).
    Refuses if a snapshot file no longer matches its recorded hash."""
    rows = con.execute("select book, snap_date, path, sha256 from live_snapshots "
                       "where not pushed order by snap_date").fetchall()
    done = []
    for book, day, path, h in rows:
        if sha256_file(Path(path)) != h:
            raise RuntimeError(f"snapshot {path} changed since it was hashed; not publishing")
        commit_hash(Path(path), repo_dir, push=True)
        con.execute("update live_snapshots set pushed = true where book = ? and snap_date = ?",
                    [book, day])
        done.append(f"{day},{book},{h}")
    return done
