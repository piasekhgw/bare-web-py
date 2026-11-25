"""Human approval of a change: the only manual gate before `bare implement`.

`bare approve <change-id>` must run in an interactive terminal and the human
types the change id. The record (baseline revision and a hash of every
approved input) is signed with HMAC by a key outside the repository
($BARE_CONFIG_DIR, else $XDG_CONFIG_HOME/bare, else ~/.config/bare; mode 0600),
so agents with write access to the repository cannot forge it. An agent that
can write to that directory could; keep agents' write permissions away from it.

Approved inputs: the change directory (except tasks.md, whose task progress
does not matter), the current and draft dependency graphs, and openspec/specs/.
Any change to them invalidates the approval.
"""

import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bare.errors import ApprovalError, UsageError
from bare.git import Git
from bare.project import DRAFT_GRAPH_FILENAME, GRAPH_FILENAME, Project

RECORD_VERSION = 1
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
        path in {GRAPH_FILENAME, DRAFT_GRAPH_FILENAME}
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
        is_interactive: Callable[[], bool] = lambda: sys.stdin.isatty() and sys.stdout.isatty(),
        prompt: Callable[[str], str] = input,
        out: Callable[[str], None] = print,
    ) -> Approval:
        if not is_interactive():
            raise ApprovalError("bare approve needs a human at an interactive terminal; agents cannot approve")
        git = Git(self.project.root)
        if not git.is_clean():
            raise UsageError("commit the design first: approval records the committed baseline", details=git.status())
        files = approved_inputs(self.project, change_id)
        out(f"Approving change {change_id!r} at {git.head()[:12]} ({len(files)} approved input files).")
        try:
            answer = prompt(f"Type {change_id} to approve: ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip() != change_id:
            raise ApprovalError("not approved: the typed change id did not match")
        approval = Approval(
            change=change_id,
            baseline=git.head(),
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
            raise ApprovalError(f"change {change_id!r} is not approved: a human runs `bare approve {change_id}`")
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
                f"the approved inputs of {change_id!r} changed since approval: rerun `bare design {change_id}` "
                f"and have a human run `bare approve {change_id}` again",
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
