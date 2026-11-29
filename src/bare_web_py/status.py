"""Vendor-independent implementation events and the terminal status view."""

import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO
from uuid import uuid4

from bare_web_py.errors import ToolError
from bare_web_py.project import Project, validate_change_id

Event = dict[str, Any]
METADATA = ("runner", "requested_model", "model", "reasoning_effort", "usage", "model_usage")
ROLE_COLORS = {"tester": "36", "coder": "34", "auditor": "35"}
STATUS_COLORS = {
    "waiting": "2",
    "pending": "2",
    "running": "36",
    "done": "32",
    "passed": "32",
    "accepted": "32",
    "failed": "31",
    "rejected": "31",
    "interrupted": "33",
    "blocked": "33",
    "needs_design": "33",
}
TOKEN_LABELS = {
    "reported_total_tokens": "reported total",
    "input_tokens": "in",
    "output_tokens": "out",
    "cache_read_tokens": "cache read",
    "cache_write_tokens": "cache write",
    "reasoning_tokens": "reasoning",
}


def event_path(project: Project, change_id: str) -> Path:
    validate_change_id(change_id)
    return project.state_dir / "status" / f"{change_id}.jsonl"


def _line(event: Event) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


class Journal:
    """Publish the latest invocation. The scheduler's resume state lives separately."""

    def __init__(
        self,
        path: Path,
        change: str,
        warn: Callable[[str], None],
        *,
        on_event: Callable[[Event], None] | None = None,
    ):
        self.path = path
        self.change = change
        self.run = uuid4().hex
        self._warn = warn
        self._on_event = on_event
        self._lock = threading.Lock()
        self._available = True
        self._publish(self._event("run_started", pid=os.getpid()), start=True)

    def _event(self, event: str, **fields: Any) -> Event:
        return {
            "event": event,
            "change": self.change,
            "run": self.run,
            "time": datetime.now(UTC).isoformat(),
            **fields,
        }

    def emit(self, event: str, **fields: Any) -> None:
        with self._lock:
            self._publish(self._event(event, **fields))

    def _publish(self, event: Event, *, start: bool = False) -> None:
        self._write(event, start=start)
        if self._on_event is not None:
            self._on_event(event)

    def _write(self, event: Event, *, start: bool = False) -> None:
        if not self._available:
            return
        try:
            if not start:
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(_line(event))
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.path.parent, delete=False) as temporary:
                staged = Path(temporary.name)
                try:
                    temporary.write(_line(event).encode("utf-8"))
                    temporary.close()
                    staged.replace(self.path)
                finally:
                    staged.unlink(missing_ok=True)
        except OSError as error:
            self._available = False
            self._warn(f"Could not record implementation status: {error}")


def _events(stream: BinaryIO) -> Iterator[Event]:
    while line := stream.readline():
        if not line.endswith(b"\n"):
            stream.seek(-len(line), os.SEEK_CUR)
            return
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(event, dict):
            yield event


def _read(path: Path) -> Iterator[Event]:
    try:
        with path.open("rb") as stream:
            yield from _events(stream)
    except FileNotFoundError:
        return
    except OSError as error:
        raise ToolError(f"cannot read implementation status {path}: {error}") from None


def snapshot(path: Path, change: str) -> dict[str, Any]:
    """Reduce the latest run's events to its current status."""
    state: dict[str, Any] = {"change": change, "status": "waiting", "modules": {}}
    modules = state["modules"]
    for event in _read(path):
        if event.get("event") != "run_started" and event.get("run") != state.get("run"):
            continue
        match event.get("event"):
            case "run_started":
                state.update(status="running", run=event["run"], started_at=event["time"], pid=event["pid"])
            case "plan":
                if baseline := event.get("baseline"):
                    state["baseline"] = baseline
                for id, status in event["modules"].items():
                    modules[id] = {"status": status, "tasks": {}}
            case "phase":
                state["phase"] = event["phase"]
                state["level"] = event.get("level")
            case "task_started" | "task_finished":
                module = modules.setdefault(event["module"], {"status": "pending", "tasks": {}})
                if event["event"] == "task_started":
                    module["status"] = "running"
                role = event["role"]
                module["tasks"][role] = {
                    "attempt": event["attempt"],
                    "status": event["status"],
                    "detail": event.get("detail", ""),
                    **{key: event[key] for key in METADATA if key in event},
                }
            case "check_started" | "check_finished":
                check = {"stage": event["stage"], "status": event["status"]}
                if (id := event.get("module")) in modules:
                    modules[id]["check"] = check
                elif id is None:
                    state["check"] = check
            case "module_finished":
                module = modules.setdefault(event["module"], {"tasks": {}})
                module.update(status=event["status"], detail=event.get("detail", ""))
            case "run_finished":
                state.update(status=event["status"], detail=event.get("detail", ""), finished_at=event["time"])
                if "archived" in event:
                    state["archived"] = event["archived"]
    if state["status"] == "running" and not _alive(state["pid"]):
        state.update(status="interrupted", detail="Implementation process exited before recording a result.")
    return state


def _alive(pid: int) -> bool:
    if os.name != "posix":
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def follow(path: Path) -> Iterator[Event]:
    """Read complete records, including across replacement by a later invocation."""
    identity = None
    run = None
    offset = 0
    while True:
        try:
            with path.open("rb") as stream:
                file = os.fstat(stream.fileno())
                if (file.st_dev, file.st_ino) != identity:
                    identity = (file.st_dev, file.st_ino)
                    offset = 0
                stream.seek(offset)
                for event in _events(stream):
                    if event.get("event") == "run_started":
                        run = event["run"]
                    if run is not None and event.get("run") == run:
                        yield event
                offset = stream.tell()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise ToolError(f"cannot follow implementation status {path}: {error}") from None
        time.sleep(0.25)


def detail(text: str) -> str:
    """Keep event messages short and safe to print in a terminal."""
    return "".join(char for char in " ".join(text.split()) if char.isprintable())[:400]


def _with_detail(text: str, message: str) -> str:
    return f"{text} ({message})" if message else text


def _color(value: str, code: str | None, enabled: bool) -> str:
    return f"\x1b[{code}m{value}\x1b[0m" if enabled and code else value


def _status_line(label: str, state: str, color: bool) -> str:
    return f"{label}: {_color(state, STATUS_COLORS.get(state), color)}"


def _task_line(prefix: str, role: str, data: Event, color: bool) -> str:
    role = _color(role, ROLE_COLORS.get(role), color)
    line = _status_line(f"{prefix}{role} (attempt {data['attempt']})", data["status"], color)
    metadata = []
    if model := data.get("model"):
        effort = data.get("reasoning_effort")
        metadata.append(f"model {detail(model)}" + (f" ({detail(effort)})" if effort else ""))
    elif requested := data.get("requested_model"):
        metadata.append(f"requested model {detail(requested)}")
    elif runner := data.get("runner"):
        pending = "awaiting model info" if data["status"] == "running" else "model unavailable"
        metadata.append(f"{detail(runner)} · {pending}")
    if usage := data.get("usage"):
        counts = [f"{usage[key]:,} {label}" for key, label in TOKEN_LABELS.items() if key in usage]
        if counts:
            metadata.append(f"tokens {', '.join(counts)}")
    elif data.get("runner") and data["status"] != "running":
        metadata.append("tokens unavailable")
    if metadata:
        line += _color(f" [{'; '.join(metadata)}]", "2", color)
    return _with_detail(line, data.get("detail", ""))


def render_event(event: Event, *, color: bool = False) -> str | None:
    match event.get("event"):
        case "run_started":
            return _status_line(event["change"], "running", color)
        case "plan":
            lines = [_status_line(f"  {id}", state, color) for id, state in event["modules"].items()]
            if baseline := event.get("baseline"):
                lines.insert(0, f"Approved baseline {baseline[:12]}")
            return "\n".join(lines) or None
        case "phase":
            return _color(_phase(event), "1;36", color)
        case "task_started" | "task_finished":
            return _task_line(f"  {event['module']} / ", event["role"], event, color)
        case "check_started" | "check_finished":
            module = event.get("module") or "project"
            line = _status_line(f"  {module} / {event['stage']}", event["status"], color)
            return _with_detail(line, event.get("detail", ""))
        case "module_finished":
            return _with_detail(_status_line(f"  {event['module']}", event["status"], color), event.get("detail", ""))
        case "run_finished":
            if event["status"] == "done" and event.get("archived"):
                return _color(f"Implemented and archived {event['change']}.", "32", color)
            return _with_detail(_status_line(event["change"], event["status"], color), event.get("detail", ""))
    return None


def render_snapshot(state: dict[str, Any], *, color: bool = False) -> Iterator[str]:
    yield _with_detail(_status_line(state["change"], state["status"], color), state.get("detail", ""))
    if "phase" in state:
        yield _color(_phase(state), "1;36", color)
    if check := state.get("check"):
        yield _status_line(f"  project / {check['stage']}", check["status"], color)
    for id, module in state["modules"].items():
        yield _with_detail(_status_line(f"  {id}", module["status"], color), module.get("detail", ""))
        for role, task in module["tasks"].items():
            yield _task_line("    ", role, task, color)
        if check := module.get("check"):
            yield _status_line(f"    {check['stage']}", check["status"], color)


def _phase(data: Event) -> str:
    phase = data["phase"]
    return f"== {phase}, level {data['level']}" if data.get("level") is not None else f"== {phase}"
