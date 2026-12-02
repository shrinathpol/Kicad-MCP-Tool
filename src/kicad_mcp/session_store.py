from __future__ import annotations

from contextlib import contextmanager
import difflib
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import uuid
from typing import Any, Iterator

from .core import project_path, workspace_root

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def assert_safe_workspace_path(target: Path, ws_root: Path | None = None) -> Path:
    """Enforce strict workspace confinement; reject UNC paths, symlinks, and Windows device names."""
    raw_str = str(target)
    if raw_str.startswith(("\\\\", "//")):
        raise ValueError(f"UNC network paths are prohibited: {raw_str}")
    root = (ws_root or workspace_root()).resolve()
    resolved = target.expanduser().resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path '{resolved}' escapes workspace root '{root}'.")
    for part in resolved.relative_to(root).parts:
        stem = part.split(".")[0].upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"Reserved Windows device name prohibited in path: {part}")
    if target.is_symlink():
        raise ValueError(f"Symlink targets are prohibited: {target}")
    return resolved


def atomic_write_bytes(target: Path, data: bytes, *, max_retries: int = 6) -> None:
    """Atomically write bytes with fsync + exponential backoff for Windows Defender locks."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(max_retries):
            try:
                os.replace(tmp_path, target)
                return
            except PermissionError:
                if attempt + 1 >= max_retries:
                    raise
                time.sleep(0.08 * (2 ** attempt))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SessionStore:
    """SQLite-backed transaction journal and SHA-256 file snapshot manager for KiCad projects."""

    def __init__(self, ws_root: Path | None = None) -> None:
        self.ws_root = (ws_root or workspace_root()).resolve()
        self.journal_dir = self.ws_root / ".kicad_mcp" / "journal"
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.journal_dir / "session.db"
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    project_name TEXT NOT NULL,
                    label TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    checkpoint_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    content BLOB NOT NULL,
                    PRIMARY KEY (checkpoint_id, rel_path)
                )
                """
            )
            conn.commit()

    def create_checkpoint(self, project_name: str, label: str = "manual") -> dict[str, Any]:
        """Snapshot all tracked KiCad design files in ``project_name`` with SHA-256 digests."""
        proj_dir = assert_safe_workspace_path(project_path(project_name), self.ws_root)
        if not proj_dir.is_dir():
            raise FileNotFoundError(f"Project directory does not exist: {proj_dir}")

        checkpoint_id = f"cp_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        tracked_suffixes = {".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_dru", ".kicad_sym", ".kicad_mod"}
        snapped: list[dict[str, str]] = []

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO checkpoints (checkpoint_id, project_name, label, created_at) VALUES (?, ?, ?, ?)",
                (checkpoint_id, proj_dir.name, label.strip() or "checkpoint", time.time()),
            )
            for item in sorted(proj_dir.rglob("*")):
                if not item.is_file() or item.is_symlink() or item.suffix.lower() not in tracked_suffixes:
                    continue
                rel = item.relative_to(proj_dir).as_posix()
                data = item.read_bytes()
                digest = _sha256_bytes(data)
                conn.execute(
                    "INSERT INTO snapshots (checkpoint_id, rel_path, sha256, content) VALUES (?, ?, ?, ?)",
                    (checkpoint_id, rel, digest, sqlite3.Binary(data)),
                )
                snapped.append({"file": rel, "sha256": digest})
            conn.commit()

        return {
            "ok": True,
            "checkpoint_id": checkpoint_id,
            "project_name": proj_dir.name,
            "label": label,
            "file_count": len(snapped),
            "files": snapped,
        }

    def rollback_checkpoint(self, project_name: str, checkpoint_id: str | None = None) -> dict[str, Any]:
        """Restore byte-identical pre-state files from a checkpoint (defaults to latest)."""
        proj_dir = assert_safe_workspace_path(project_path(project_name), self.ws_root)
        with self._connect() as conn:
            if checkpoint_id:
                row = conn.execute(
                    "SELECT * FROM checkpoints WHERE checkpoint_id = ? AND project_name = ?",
                    (checkpoint_id, proj_dir.name),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM checkpoints WHERE project_name = ? ORDER BY created_at DESC LIMIT 1",
                    (proj_dir.name,),
                ).fetchone()
            if row is None:
                raise LookupError(f"No checkpoint found for project '{proj_dir.name}'.")
            cid = str(row["checkpoint_id"])
            snaps = conn.execute(
                "SELECT rel_path, sha256, content FROM snapshots WHERE checkpoint_id = ?",
                (cid,),
            ).fetchall()

        restored: list[dict[str, str]] = []
        for snap in snaps:
            target = assert_safe_workspace_path(proj_dir / snap["rel_path"], self.ws_root)
            data = bytes(snap["content"])
            atomic_write_bytes(target, data)
            actual_sha = _sha256_bytes(target.read_bytes())
            if actual_sha != snap["sha256"]:
                raise RuntimeError(f"SHA-256 verification failed restoring {target}")
            restored.append({"file": str(snap["rel_path"]), "sha256": actual_sha})

        return {
            "ok": True,
            "checkpoint_id": cid,
            "project_name": proj_dir.name,
            "restored_count": len(restored),
            "restored_files": restored,
        }

    def get_session_diff(self, project_name: str, checkpoint_id: str | None = None) -> dict[str, Any]:
        """Compare current project files against a stored checkpoint."""
        proj_dir = assert_safe_workspace_path(project_path(project_name), self.ws_root)
        with self._connect() as conn:
            if checkpoint_id:
                row = conn.execute(
                    "SELECT * FROM checkpoints WHERE checkpoint_id = ? AND project_name = ?",
                    (checkpoint_id, proj_dir.name),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM checkpoints WHERE project_name = ? ORDER BY created_at DESC LIMIT 1",
                    (proj_dir.name,),
                ).fetchone()
            if row is None:
                return {"ok": False, "error": f"No checkpoint found for project '{proj_dir.name}'."}
            cid = str(row["checkpoint_id"])
            snaps = conn.execute(
                "SELECT rel_path, sha256, content FROM snapshots WHERE checkpoint_id = ?",
                (cid,),
            ).fetchall()

        diffs: list[dict[str, Any]] = []
        for snap in snaps:
            target = proj_dir / snap["rel_path"]
            if not target.is_file():
                diffs.append({"file": str(snap["rel_path"]), "status": "deleted"})
                continue
            current_bytes = target.read_bytes()
            current_sha = _sha256_bytes(current_bytes)
            if current_sha == snap["sha256"]:
                continue
            before = bytes(snap["content"]).decode("utf-8", errors="replace").splitlines()
            after = current_bytes.decode("utf-8", errors="replace").splitlines()
            unified = list(
                difflib.unified_diff(
                    before,
                    after,
                    fromfile=f"{snap['rel_path']}@{cid}",
                    tofile=f"{snap['rel_path']}@current",
                    n=2,
                )
            )
            diffs.append(
                {
                    "file": str(snap["rel_path"]),
                    "status": "modified",
                    "before_sha256": snap["sha256"],
                    "after_sha256": current_sha,
                    "diff_preview": "\n".join(unified[:80]),
                }
            )

        return {
            "ok": True,
            "checkpoint_id": cid,
            "project_name": proj_dir.name,
            "changed_count": len(diffs),
            "changes": diffs,
        }


def create_checkpoint(project_name: str, label: str = "manual") -> dict[str, Any]:
    return SessionStore().create_checkpoint(project_name=project_name, label=label)


def rollback_checkpoint(project_name: str, checkpoint_id: str | None = None) -> dict[str, Any]:
    return SessionStore().rollback_checkpoint(project_name=project_name, checkpoint_id=checkpoint_id)


def get_session_diff(project_name: str, checkpoint_id: str | None = None) -> dict[str, Any]:
    return SessionStore().get_session_diff(project_name=project_name, checkpoint_id=checkpoint_id)
