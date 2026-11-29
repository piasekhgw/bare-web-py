"""OpenSpec requirements and the effective specs of a change: the main specs
with the change's delta specs applied (RENAMED, REMOVED, MODIFIED, ADDED, the
order OpenSpec archives them in)."""

from dataclasses import dataclass, replace
from typing import Any

from bare_web_py.errors import ValidationError

OPERATIONS = ("RENAMED", "REMOVED", "MODIFIED", "ADDED")


@dataclass(frozen=True)
class Scenario:
    name: str
    text: str


@dataclass(frozen=True)
class Requirement:
    name: str
    text: str
    scenarios: tuple[Scenario, ...] = ()


@dataclass(frozen=True)
class Spec:
    id: str
    purpose: str
    requirements: tuple[Requirement, ...] = ()

    def scenarios(self) -> set[tuple[str, str]]:
        """(requirement, scenario) pairs: what the spec tests must trace."""
        return {
            (requirement.name, scenario.name) for requirement in self.requirements for scenario in requirement.scenarios
        }

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "purpose": self.purpose,
            "requirements": [
                {
                    "name": requirement.name,
                    "text": requirement.text,
                    "scenarios": [{"name": scenario.name, "text": scenario.text} for scenario in requirement.scenarios],
                }
                for requirement in self.requirements
            ],
        }


@dataclass(frozen=True)
class Delta:
    spec: str
    operation: str
    requirement: Requirement | None = None
    rename: tuple[str, str] | None = None


def requirement_from_json(raw: dict[str, Any]) -> Requirement:
    return Requirement(
        name=str(raw["name"]),
        text=str(raw.get("text", "")),
        scenarios=tuple(Scenario(str(item["name"]), str(item.get("rawText", ""))) for item in raw.get("scenarios", [])),
    )


def spec_from_json(raw: dict[str, Any]) -> Spec:
    return Spec(
        id=str(raw["id"]),
        purpose=str(raw.get("overview", "")),
        requirements=tuple(requirement_from_json(item) for item in raw.get("requirements", [])),
    )


def delta_from_json(raw: dict[str, Any]) -> Delta:
    operation = str(raw["operation"])
    if operation == "RENAMED":
        return Delta(spec=str(raw["spec"]), operation=operation, rename=(raw["rename"]["from"], raw["rename"]["to"]))
    return Delta(spec=str(raw["spec"]), operation=operation, requirement=requirement_from_json(raw["requirement"]))


def apply(spec: Spec | None, spec_id: str, deltas: list[Delta]) -> Spec:
    """The spec after its deltas; raises ValidationError if a delta does not fit."""
    errors: list[str] = []
    requirements = {requirement.name: requirement for requirement in (spec.requirements if spec else ())}
    for operation in OPERATIONS:
        for delta in (delta for delta in deltas if delta.operation == operation):
            if delta.rename:
                old, new = delta.rename
                if old not in requirements:
                    errors.append(f"{spec_id}: cannot rename missing requirement {old!r}")
                elif new in requirements:
                    errors.append(f"{spec_id}: cannot rename {old!r} to existing requirement {new!r}")
                else:
                    requirements = {
                        (new if name == old else name): (replace(value, name=new) if name == old else value)
                        for name, value in requirements.items()
                    }
                continue
            assert delta.requirement is not None
            name = delta.requirement.name
            if operation == "REMOVED":
                if requirements.pop(name, None) is None:
                    errors.append(f"{spec_id}: cannot remove missing requirement {name!r}")
            elif operation == "MODIFIED":
                if name not in requirements:
                    errors.append(f"{spec_id}: cannot modify missing requirement {name!r}")
                requirements[name] = delta.requirement
            elif name in requirements:
                errors.append(f"{spec_id}: cannot add existing requirement {name!r}")
            else:
                requirements[name] = delta.requirement
    if errors:
        raise ValidationError(f"delta specs of {spec_id} do not apply", details=errors)
    return Spec(id=spec_id, purpose=spec.purpose if spec else "", requirements=tuple(requirements.values()))


def effective(main: dict[str, Spec], deltas: list[Delta]) -> dict[str, Spec]:
    """Every spec after the change: main specs with their deltas applied, plus new specs."""
    result = dict(main)
    for spec_id in sorted({delta.spec for delta in deltas}):
        result[spec_id] = apply(main.get(spec_id), spec_id, [delta for delta in deltas if delta.spec == spec_id])
    return result
