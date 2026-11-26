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

from bare.errors import ToolError
from bare.project import Project, validate_change_id

Event = dict[str, Any]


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


def render_event(event: Event) -> str | None:
    match event.get("event"):
        case "run_started":
            return f"{event['change']}: running"
        case "plan":
            lines = [f"  {id}: {status}" for id, status in event["modules"].items()]
            if baseline := event.get("baseline"):
                lines.insert(0, f"Approved baseline {baseline[:12]}")
            return "\n".join(lines) or None
        case "phase":
            return _phase(event)
        case "task_started" | "task_finished":
            return _with_detail(
                f"  {event['module']} / {event['role']} (attempt {event['attempt']}): {event['status']}",
                event.get("detail", ""),
            )
        case "check_started" | "check_finished":
            module = event.get("module") or "project"
            return _with_detail(f"  {module} / {event['stage']}: {event['status']}", event.get("detail", ""))
        case "module_finished":
            return _with_detail(f"  {event['module']}: {event['status']}", event.get("detail", ""))
        case "run_finished":
            if event["status"] == "done" and event.get("archived"):
                return f"Implemented and archived {event['change']}."
            return _with_detail(f"{event['change']}: {event['status']}", event.get("detail", ""))
    return None


def render_snapshot(state: dict[str, Any]) -> Iterator[str]:
    yield _with_detail(f"{state['change']}: {state['status']}", state.get("detail", ""))
    if "phase" in state:
        yield _phase(state)
    if check := state.get("check"):
        yield f"  project / {check['stage']}: {check['status']}"
    for id, module in state["modules"].items():
        yield _with_detail(f"  {id}: {module['status']}", module.get("detail", ""))
        for role, task in module["tasks"].items():
            text = f"    {role} (attempt {task['attempt']}): {task['status']}"
            yield _with_detail(text, task["detail"])
        if check := module.get("check"):
            yield f"    {check['stage']}: {check['status']}"


def _phase(data: Event) -> str:
    phase = data["phase"]
    return f"== {phase}, level {data['level']}" if data.get("level") is not None else f"== {phase}"
