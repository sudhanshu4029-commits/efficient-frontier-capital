"""Tamper-evident record: SHA-256 of each snapshot, committed to a public repo (hash only)."""

import hashlib
import subprocess
from pathlib import Path

LOCAL_LEDGER = "hashes_local.csv"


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
    if _git(repo_dir, "status", "--porcelain", "hashes.csv"):  # also after a commit that failed
        _git(repo_dir, "add", "hashes.csv")
        _git(repo_dir, "commit", "-q", "-m", f"{book} {day} {h[:12]}")
    if push and _git(repo_dir, "remote"):
        _git(repo_dir, "push", "-q", "origin", "HEAD")
    return h


def export_hashes(con, snap_dir: Path) -> Path:
    """Write the recorded hashes next to the snapshots, so publishing needs no database."""
    rows = con.execute("select snap_date, book, sha256 from live_snapshots "
                       "order by 1, 2").fetchall()
    out = Path(snap_dir) / LOCAL_LEDGER
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"{d},{b},{h}\n" for d, b, h in rows), newline="\n")
    return out


def push_pending(snap_dir: Path, repo_dir: Path) -> list[str]:
    """Publish every recorded hash not yet in the public repo (run on the host: it uses the host's
    git login). Refuses if any snapshot no longer matches its recorded hash."""
    snap_dir, repo_dir = Path(snap_dir), Path(repo_dir)
    lines = (snap_dir / LOCAL_LEDGER).read_text().splitlines()
    for line in lines:
        day, book, h = line.split(",")
        path = snap_dir / f"{book}_{day}.json"
        if not path.exists() or sha256_file(path) != h:
            raise RuntimeError(f"snapshot {path} is missing or changed since it was hashed")
    csv = repo_dir / "hashes.csv"
    public = csv.read_text().splitlines() if csv.exists() else []
    if csv.exists() and _git(repo_dir, "status", "--porcelain", "hashes.csv"):
        _git(repo_dir, "add", "hashes.csv")
        _git(repo_dir, "commit", "-q", "-m", "Record hashes left uncommitted")
    new = [line for line in lines if line not in public]
    for line in new:
        day, book, _ = line.split(",")
        commit_hash(snap_dir / f"{book}_{day}.json", repo_dir, push=False)
    if lines and _git(repo_dir, "remote"):  # also retries a push that failed earlier
        _git(repo_dir, "push", "-q", "origin", "HEAD")
    return new
