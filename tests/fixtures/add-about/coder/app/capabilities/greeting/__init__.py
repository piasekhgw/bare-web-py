"""Capability `greeting`: the greeting text shown to visitors."""


def greeting(name: str) -> str:
    return f"Hello, {name.strip() or 'visitor'}!"


__all__ = ["greeting"]
