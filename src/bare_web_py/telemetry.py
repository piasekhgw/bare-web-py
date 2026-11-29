"""Model and token metadata read from the coding agents' own output."""

import json
import re
from typing import Any

CLAUDE_COUNTERS = {
    "inputTokens": "input_tokens",
    "outputTokens": "output_tokens",
    "cacheReadInputTokens": "cache_read_tokens",
    "cacheCreationInputTokens": "cache_write_tokens",
    "thinkingTokens": "reasoning_tokens",
}
COPILOT_COUNTERS = {
    **CLAUDE_COUNTERS,
    "cacheReadTokens": "cache_read_tokens",
    "cacheWriteTokens": "cache_write_tokens",
    "reasoningTokens": "reasoning_tokens",
}
CODEX_COUNTERS = {
    "input_tokens": "input_tokens",
    "cached_input_tokens": "cache_read_tokens",
    "cache_write_input_tokens": "cache_write_tokens",
    "output_tokens": "output_tokens",
    "reasoning_output_tokens": "reasoning_tokens",
}
CODEX_SESSION_METADATA = "bare.codex_session_metadata"
CODEX_THREAD_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
CODEX_MODEL = re.compile(r"^model:\s*([^\s]+)[ \t]*$", re.MULTILINE)
CODEX_TOTAL = re.compile(r"^tokens used\s*\n[ \t]*([0-9][\d,]{0,31})[ \t]*$", re.MULTILINE)


def _records(output: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(output)
    except ValueError:
        records = []
        for line in output.splitlines():
            if line.startswith("{"):
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    records.append(data)
        return records
    if isinstance(data, dict):
        return [data]
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def codex_thread_id(stdout: str) -> str | None:
    for record in _records(stdout):
        if record.get("type") != "thread.started":
            continue
        thread_id = record.get("thread_id")
        if isinstance(thread_id, str) and CODEX_THREAD_ID.fullmatch(thread_id):
            return thread_id
    return None


def _count(value: Any) -> bool:
    return type(value) is int and value >= 0


def agent_metrics(agent: str, stdout: str, stderr: str) -> dict[str, Any]:
    if agent == "codex":
        metrics: dict[str, Any] = {}
        if models := CODEX_MODEL.findall(stderr):
            metrics["model"] = models[0]
        for event in _records(stdout):
            if event.get("type") == CODEX_SESSION_METADATA:
                model = event.get("model")
                if isinstance(model, str) and re.fullmatch(r"[\w./:+-]{1,128}", model):
                    metrics["model"] = model
                    effort = event.get("reasoning_effort")
                    if isinstance(effort, str) and re.fullmatch(r"[a-z][a-z_-]{0,31}", effort):
                        metrics["reasoning_effort"] = effort
            usage = event.get("usage")
            if event.get("type") == "turn.completed" and isinstance(usage, dict):
                counters = {
                    target: usage[source] for source, target in CODEX_COUNTERS.items() if _count(usage.get(source))
                }
                if counters:
                    metrics["usage"] = counters
        if "usage" not in metrics and (totals := CODEX_TOTAL.findall(stderr)):
            metrics["usage"] = {"reported_total_tokens": int(totals[-1].replace(",", ""))}
        return metrics

    metrics = {}
    for event in _records(stdout):
        if agent == "claude" and event.get("type") == "result":
            metrics = _model_metrics(event.get("modelUsage"), CLAUDE_COUNTERS)
        elif agent == "copilot" and event.get("type") == "session.shutdown":
            data = event.get("data")
            if isinstance(data, dict):
                metrics = _model_metrics(data.get("modelMetrics"), COPILOT_COUNTERS, nested=True)
                if not metrics and isinstance(model := data.get("currentModel"), str):
                    metrics = {"model": model}
    return metrics


def _model_metrics(data: Any, counters: dict[str, str], *, nested: bool = False) -> dict[str, Any]:
    if not isinstance(data, dict) or not data:
        return {}
    by_model: dict[str, dict[str, int]] = {}
    for model, value in data.items():
        if not isinstance(value, dict):
            continue
        usage = value.get("usage") if nested else value
        by_model[model] = {
            target: usage[source]
            for source, target in counters.items()
            if isinstance(usage, dict) and _count(usage.get(source))
        }
    if not by_model:
        return {}
    totals: dict[str, int] = {}
    for usage in by_model.values():
        for name, count in usage.items():
            totals[name] = totals.get(name, 0) + count
    metrics: dict[str, Any] = {"model": ", ".join(by_model)}
    if totals:
        metrics.update(usage=totals, model_usage=by_model)
    return metrics
