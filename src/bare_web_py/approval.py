"""Bind the developer's implementation request to a file snapshot.

The MVP records approval when the developer invokes `bare-web-py implement` directly
or explicitly requests it through the implementation skill. The invocation is
a workflow convention, not authentication of the caller. The HMAC protects
the saved input snapshot and is stored outside the project.

Approved inputs include the current and target graphs, the change artifacts
other than task progress, and the base OpenSpec specifications.
"""

import getpass
import hashlib
import hmac
import json
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bare_web_py.errors import ApprovalError
from bare_web_py.project import DRAFT_GRAPH_PATH, GRAPH_PATH, Project
from bare_web_py.snapshot import fingerprint, manifest

RECORD_VERSION = 2
# Task progress, not approved content.
UNAPPROVED_FILES = {"tasks.md"}


def config_dir() -> Path:
    if directory := os.environ.get("BARE_CONFIG_DIR"):
        return Path(directory)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "bare"


def approved_inputs(project: Project, change_id: str) -> dict[str, str]:
    """sha256 per approved input file, keyed by its path relative to the project."""
    change_dir = project.change_dir(change_id)
    paths = [project.graph_path, project.draft_graph_path]
    paths += [path for path in change_dir.rglob("*") if path.is_file() and path.name not in UNAPPROVED_FILES]
    paths += [path for path in project.specs_dir.rglob("*") if path.is_file()]
    return {
        path.relative_to(project.root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(paths)
        if path.is_file() and not path.name.startswith(".DS_Store")
    }


def is_approved_input(path: str, change_id: str) -> bool:
    change = f"openspec/changes/{change_id}/"
    return (
        path in {GRAPH_PATH.as_posix(), DRAFT_GRAPH_PATH.as_posix(), GRAPH_PATH.name, DRAFT_GRAPH_PATH.name}
        or path.startswith("openspec/specs/")
        or (path.startswith(change) and Path(path).name not in UNAPPROVED_FILES)
    )


@dataclass(frozen=True)
class Approval:
    change: str
    baseline: str
    files: dict[str, str]
    approved_at: str
    approved_by: str

    def payload(self, repository: Path) -> dict[str, Any]:
        return {
            "version": RECORD_VERSION,
            "repository": str(repository),
            "change": self.change,
            "baseline": self.baseline,
            "files": self.files,
            "approved_at": self.approved_at,
            "approved_by": self.approved_by,
        }


class Approvals:
    def __init__(self, project: Project, *, directory: Path | None = None):
        self.project = project
        self.directory = directory or config_dir()
        self.repository = project.root.resolve()

    def record_path(self, change_id: str) -> Path:
        repository = hashlib.sha256(str(self.repository).encode()).hexdigest()[:16]
        return self.directory / "approvals" / repository / f"{change_id}.json"

    def approve(
        self,
        change_id: str,
        *,
        out: Callable[[str], None] = print,
    ) -> Approval:
        baseline = fingerprint(manifest(self.project.root))
        files = approved_inputs(self.project, change_id)
        out(f"Approving change {change_id!r} at {baseline[:12]} ({len(files)} approved input files).")
        if fingerprint(manifest(self.project.root)) != baseline or approved_inputs(self.project, change_id) != files:
            raise ApprovalError(
                "the project changed while recording approval; review it and run bare-web-py implement again"
            )
        approval = Approval(
            change=change_id,
            baseline=baseline,
            files=files,
            approved_at=datetime.now(UTC).isoformat(timespec="seconds"),
            approved_by=getpass.getuser(),
        )
        payload = approval.payload(self.repository)
        record = {**payload, "hmac": self._sign(payload)}
        path = self.record_path(change_id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        return approval

    def load(self, change_id: str) -> Approval:
        """The valid approval record; raises ApprovalError if missing or forged."""
        path = self.record_path(change_id)
        if not path.is_file():
            raise ApprovalError(
                f"change {change_id!r} is not approved: a developer must invoke `bare-web-py implement {change_id}`"
            )
        try:
            record = json.loads(path.read_text())
            signature = record.pop("hmac")
            approval = Approval(
                change=record["change"],
                baseline=record["baseline"],
                files=record["files"],
                approved_at=record["approved_at"],
                approved_by=record["approved_by"],
            )
        except (ValueError, KeyError, TypeError):
            raise ApprovalError(f"invalid approval record {path}") from None
        if not (
            isinstance(signature, str)
            and hmac.compare_digest(signature, self._sign(record, create=False))
            and approval.payload(self.repository) == record
            and approval.change == change_id
        ):
            raise ApprovalError(f"approval record {path} has an invalid signature")
        return approval

    def verify(self, change_id: str) -> Approval:
        """The approval, if the approved inputs on disk are unchanged since."""
        approval = self.load(change_id)
        current = approved_inputs(self.project, change_id)
        changed = sorted(
            path for path in approval.files.keys() | current.keys() if approval.files.get(path) != current.get(path)
        )
        if changed:
            raise ApprovalError(
                f"the approved inputs of {change_id!r} changed since approval: rerun `bare-web-py design {change_id}` "
                f"and run `bare-web-py implement {change_id}` to approve again",
                details=changed,
            )
        return approval

    def status(self, change_id: str) -> dict[str, Any]:
        try:
            approval = self.verify(change_id)
        except ApprovalError as error:
            return {"approved": False, "reason": str(error), "changed": error.details}
        return {
            "approved": True,
            "baseline": approval.baseline,
            "approved_at": approval.approved_at,
            "approved_by": approval.approved_by,
        }

    def _key(self, *, create: bool = True) -> bytes:
        path = self.directory / "key"
        if not path.exists():
            if not create:
                raise ApprovalError(f"no approval key at {path}")
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(descriptor, "w") as file:
                    file.write(secrets.token_hex(32))
        return path.read_bytes().strip()

    def _sign(self, payload: dict[str, Any], *, create: bool = True) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self._key(create=create), canonical, hashlib.sha256).hexdigest()
