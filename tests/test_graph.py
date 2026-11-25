import json

import pytest

from bare import graph as graphs
from bare.errors import ValidationError
from bare.project_generator import TEMPLATE_DIR

TEMPLATE_GRAPH = TEMPLATE_DIR / "openspec" / "architecture.json"


def dependency(capability, *imports):
    return {"capability": capability, "imports": list(imports)}


def capability(name, *dependencies, exports=("thing",)):
    return {"name": name, "description": "A capability.", "dependencies": list(dependencies), "exports": list(exports)}


def feature(name, *dependencies, entrypoints=None):
    return {
        "name": name,
        "description": "A feature.",
        "dependencies": list(dependencies),
        "entrypoints": [{"type": "route", "protocol": "http", "method": "GET", "path": "/x"}]
        if entrypoints is None
        else entrypoints,
    }


def parse(capabilities=(), features=(), **extra):
    return graphs.parse(json.dumps({"capabilities": list(capabilities), "features": list(features), **extra}))


def test_template_graph_is_valid():
    graph = graphs.load(TEMPLATE_GRAPH)

    assert [node.name for node in graph.capabilities] == ["database", "mail", "security", "ui"]
    assert [node.name for node in graph.features] == ["home"]
    assert graphs.parse(graph.dumps()) == graph
    assert TEMPLATE_GRAPH.read_text() == graph.dumps()


def test_levels_are_one_above_the_highest_dependency():
    graph = parse(
        [
            capability("a"),
            capability("b", dependency("a", "thing")),
            capability("c", dependency("a", "thing"), dependency("b", "thing")),
            capability("d"),
        ],
        [feature("x", dependency("c", "thing"))],
    )

    assert graph.levels()["capabilities/c"] == 2
    assert graph.capability_levels() == [["capabilities/a", "capabilities/d"], ["capabilities/b"], ["capabilities/c"]]
    assert graph.dependents({"capabilities/a"}) == {"capabilities/b", "capabilities/c", "features/x"}
    assert "levels" not in graph.to_json()


@pytest.mark.parametrize(
    ("capabilities", "features", "message"),
    [
        ([capability("Bad")], [], "capabilities.0.name: String should match pattern"),
        ([capability("a", dependency("zz", "thing"))], [], "unknown dependency capabilities/zz"),
        ([capability("a", dependency("a", "thing"))], [], "depends on itself"),
        ([capability("a", exports=[])], [], "capabilities.0.exports: List should have at least 1 item"),
        ([capability("a", exports=["Order.total"])], [], "capabilities.0.exports.0: String should match pattern"),
        ([capability("a", exports=["class"])], [], "a Python keyword cannot be used as a name"),
        ([{**capability("a"), "extra": 1}], [], "Extra inputs are not permitted"),
        ([{"name": "a"}], [], "capabilities.0.description: Field required"),
        ([{**capability("a"), "description": 1}], [], "capabilities.0.description: Input should be a valid string"),
        ([], [feature("a", entrypoints=[])], "features.0.entrypoints: List should have at least 1 item"),
        ([], [feature("a", entrypoints=[{"type": "route", "path": "/x"}])], "discriminator 'protocol'"),
        (
            [],
            [feature("a", entrypoints=[{"type": "route", "protocol": "http", "method": "GET", "path": "x"}])],
            "path: String should match pattern",
        ),
        (
            [],
            [feature("a", entrypoints=[{"type": "route", "protocol": "websocket", "method": "GET", "path": "/x"}])],
            "method: Extra inputs are not permitted",
        ),
        (
            [],
            [feature("a", entrypoints=[{"type": "scheduled_job", "symbol": "job", "schedule": " "}])],
            "schedule: String should match pattern",
        ),
        ([], [feature("a"), feature("b", dependency("a", "thing"))], "unknown dependency capabilities/a"),
        ([], [feature("a", "capabilities/x")], "Input should be a valid dictionary"),
        ([], [feature("a", dependency("x"))], "imports: List should have at least 1 item"),
        ([capability("a"), capability("a")], [], "duplicate capability name 'a'"),
        ([], [feature("a"), feature("a")], "duplicate feature name 'a'"),
        ([capability("a", exports=["thing", "thing"])], [], "duplicate capabilities/a: public export 'thing'"),
        ([capability("a")], [feature("a", dependency("a", "other"))], "'other' is not a public export"),
        (
            [capability("a")],
            [feature("a", dependency("a", "thing"), dependency("a", "thing"))],
            "duplicate features/a: dependency 'capabilities/a'",
        ),
        ([capability("a")], [feature("a", dependency("a", "thing", "thing"))], "duplicate features/a: import"),
    ],
)
def test_rejects_invalid_graphs(capabilities, features, message):
    with pytest.raises(ValidationError) as caught:
        parse(capabilities, features)
    assert any(message in detail for detail in caught.value.details), caught.value.details


def test_rejects_module_cycle_across_distinct_exports():
    with pytest.raises(ValidationError) as caught:
        parse(
            [
                capability("a", dependency("b", "get_b"), exports=["get_a"]),
                capability("b", dependency("a", "get_a"), exports=["get_b"]),
            ]
        )

    assert caught.value.details == ["dependency cycle: capabilities/a -> capabilities/b -> capabilities/a"]


@pytest.mark.parametrize("text", ['{"features": [], "features": []}', "[]", '{"version": 1, "modules": {}}'])
def test_rejects_duplicate_keys_wrong_root_type_and_legacy_format(text):
    with pytest.raises(ValidationError):
        graphs.parse(text)


def test_plan_of_a_change():
    current = parse(
        [
            capability("a"),
            capability("b", dependency("a", "thing")),
            capability("old"),
        ],
        [feature("x", dependency("b", "thing")), feature("y")],
        packages=["httpx"],
    )
    target = parse(
        [
            capability("a", exports=["thing", "other"]),
            capability("b", dependency("a", "thing")),
            capability("new", dependency("a", "thing")),
        ],
        [feature("x", dependency("b", "thing")), feature("y")],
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


def test_symbol_change_affects_only_the_consumer_and_its_dependents():
    capabilities = [capability("a", exports=["thing", "other"])]
    features = [feature("x", dependency("b", "thing"))]
    current = parse([*capabilities, capability("b", dependency("a", "thing"))], features)
    target = parse([*capabilities, capability("b", dependency("a", "other"))], features)

    plan = graphs.plan(current, target, spec_modules=set())

    assert plan.affected == ["capabilities/b"]
    assert plan.recheck == ["features/x"]
