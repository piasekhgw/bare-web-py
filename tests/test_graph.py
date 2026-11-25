import json

import pytest

from bare import graph as graphs
from bare.errors import ValidationError
from bare.project_generator import TEMPLATE_DIR

TEMPLATE_GRAPH = TEMPLATE_DIR / "openspec" / "architecture.json"


def capability(dependencies=(), exports=("thing",)):
    return {"type": "capability", "responsibility": "R.", "dependencies": list(dependencies), "exports": list(exports)}


def feature(dependencies=(), entrypoints=None):
    return {
        "type": "feature",
        "responsibility": "R.",
        "dependencies": list(dependencies),
        "entrypoints": [{"type": "route", "symbol": "router", "routes": ["GET /x"]}]
        if entrypoints is None
        else entrypoints,
    }


def parse(modules, **extra):
    return graphs.parse(json.dumps({"version": 1, "modules": modules, **extra}))


def errors(modules, **extra):
    with pytest.raises(ValidationError) as caught:
        parse(modules, **extra)
    return caught.value.details


def test_template_graph_is_valid():
    graph = graphs.load(TEMPLATE_GRAPH)

    assert graph.capabilities == [
        "capabilities/database",
        "capabilities/mail",
        "capabilities/security",
        "capabilities/ui",
    ]
    assert graph.features == ["features/home"]
    assert graphs.parse(graph.dumps()) == graph


def test_levels_are_one_above_the_highest_dependency():
    graph = parse(
        {
            "capabilities/a": capability(),
            "capabilities/b": capability(["capabilities/a"]),
            "capabilities/c": capability(["capabilities/a", "capabilities/b"]),
            "capabilities/d": capability(),
            "features/x": feature(["capabilities/c"]),
        }
    )

    assert graph.levels()["capabilities/c"] == 2
    assert graph.capability_levels() == [["capabilities/a", "capabilities/d"], ["capabilities/b"], ["capabilities/c"]]
    assert graph.dependents({"capabilities/a"}) == {"capabilities/b", "capabilities/c", "features/x"}


@pytest.mark.parametrize(
    ("modules", "message"),
    [
        ({"capabilities/Bad": capability()}, "module IDs are"),
        ({"stuff/a": capability()}, "module IDs are"),
        ({"capabilities/a": {**capability(), "type": "feature"}}, "type must be 'capability'"),
        ({"capabilities/a": capability(["capabilities/zz"])}, "unknown dependency capabilities/zz"),
        ({"capabilities/a": capability(["capabilities/a"])}, "depends on itself"),
        ({"capabilities/a": capability(exports=[])}, "exports must be a non-empty list"),
        ({"capabilities/a": capability(exports=["not-python"])}, "not a Python identifier"),
        ({"capabilities/a": {**capability(), "extra": 1}}, "unknown key 'extra'"),
        ({"capabilities/a": {"type": "capability"}}, "missing key 'responsibility'"),
        ({"features/a": feature(entrypoints=[])}, "at least one entrypoint"),
        ({"features/a": feature(entrypoints=[{"type": "route", "symbol": "router", "routes": ["/x"]}])}, "route '/x'"),
        ({"features/a": feature(entrypoints=[{"type": "cron", "symbol": "x"}])}, "type 'route' or 'scheduled_job'"),
        (
            {"features/a": feature(entrypoints=[{"type": "scheduled_job", "symbol": "job", "schedule": ""}])},
            "schedule must be a non-empty string",
        ),
        ({"features/a": feature(), "features/b": feature(["features/a"])}, "may not depend on the feature"),
    ],
)
def test_rejects_invalid_graphs(modules, message):
    assert any(message in error for error in errors(modules)), errors(modules)


def test_rejects_cycles():
    details = errors(
        {"capabilities/a": capability(["capabilities/b"]), "capabilities/b": capability(["capabilities/a"])}
    )

    assert details == ["dependency cycle: capabilities/a -> capabilities/b -> capabilities/a"]


def test_rejects_duplicate_keys_and_bad_versions():
    with pytest.raises(ValidationError, match="duplicate key"):
        graphs.parse('{"version": 1, "version": 1, "modules": {}}')
    assert "version must be 1" in errors({}, version=2)
    assert "packages must be a list of unique requirement strings" in errors({}, packages=["x", "x"])


def test_plan_of_a_change():
    current = parse(
        {
            "capabilities/a": capability(),
            "capabilities/b": capability(["capabilities/a"]),
            "capabilities/old": capability(),
            "features/x": feature(["capabilities/b"]),
            "features/y": feature(),
        },
        packages=["httpx"],
    )
    target = parse(
        {
            "capabilities/a": capability(exports=["thing", "other"]),
            "capabilities/b": capability(["capabilities/a"]),
            "capabilities/new": capability(["capabilities/a"]),
            "features/x": feature(["capabilities/b"]),
            "features/y": feature(),
        },
        packages=["httpx", "stripe>=12"],
    )

    plan = graphs.plan(current, target, spec_modules={"features/y"})

    assert plan.added == ["capabilities/new"]
    assert plan.changed == ["capabilities/a"]
    assert plan.removed == ["capabilities/old"]
    assert plan.levels == [["capabilities/a"], ["capabilities/new"]]
    assert plan.features == ["features/y"]
    assert plan.recheck == ["capabilities/b", "features/x"]
    assert plan.packages == ["stripe>=12"]
