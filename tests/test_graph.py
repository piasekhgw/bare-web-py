import json

import pytest

from bare_web_py import graph as graphs
from bare_web_py.errors import ValidationError
from bare_web_py.project_generator import TEMPLATE_DIR

TEMPLATE_GRAPH = TEMPLATE_DIR / "app/dependencies.json"


def node(name, *dependencies):
    return {"name": name, "dependencies": list(dependencies)}


def parse(capabilities=(), features=(), **extra):
    return graphs.parse(json.dumps({"capabilities": list(capabilities), "features": list(features), **extra}))


def test_template_graph_is_valid():
    graph = graphs.load(TEMPLATE_GRAPH)

    assert [node.name for node in graph.capabilities] == ["database", "mail", "security", "ui"]
    assert [node.name for node in graph.features] == ["home"]
    assert graphs.parse(graph.dumps()) == graph
    assert TEMPLATE_GRAPH.read_text() == graph.dumps()
    assert set(graph.to_json()) == {"capabilities", "features"}
    assert all(set(module) == {"name", "dependencies"} for modules in graph.to_json().values() for module in modules)


def test_levels_are_one_above_the_highest_dependency():
    graph = parse(
        [node("a"), node("b", "a"), node("c", "a", "b"), node("d")],
        [node("x", "c")],
    )

    assert graph.levels()["capabilities/c"] == 2
    assert graph.capability_levels() == [["capabilities/a", "capabilities/d"], ["capabilities/b"], ["capabilities/c"]]
    assert graph.dependents({"capabilities/a"}) == {"capabilities/b", "capabilities/c", "features/x"}


@pytest.mark.parametrize(
    ("capabilities", "features", "message"),
    [
        ([node("Bad")], [], "capabilities.0.name: String should match pattern"),
        ([node("class")], [], "a Python keyword cannot be used as a name"),
        ([node("a", "zz")], [], "unknown capability dependency capabilities/zz"),
        ([node("a", "a")], [], "depends on itself"),
        ([{"name": "a"}], [], "capabilities.0.dependencies: Field required"),
        ([node("a"), node("a")], [], "duplicate capability name 'a'"),
        ([], [node("a"), node("a")], "duplicate feature name 'a'"),
        ([node("a")], [node("a", "a", "a")], "duplicate features/a: dependency 'capabilities/a'"),
        ([node("a", "x")], [node("x")], "unknown capability dependency capabilities/x"),
        ([], [node("x"), node("y", "x")], "unknown capability dependency capabilities/x"),
        ([], [node("a", {"capability": "a", "imports": ["symbol"]})], "Input should be a valid string"),
        ([], [node("a", "features/b")], "String should match pattern"),
    ],
)
def test_rejects_invalid_graphs(capabilities, features, message):
    with pytest.raises(ValidationError) as caught:
        parse(capabilities, features)
    assert any(message in detail for detail in caught.value.details), caught.value.details


@pytest.mark.parametrize("field", ["description", "exports", "entrypoints"])
def test_rejects_specification_fields(field):
    with pytest.raises(ValidationError) as caught:
        parse([{**node("a"), field: []}])
    assert f"capabilities.0.{field}: Extra inputs are not permitted" in caught.value.details


def test_rejects_package_requirements_in_the_graph():
    with pytest.raises(ValidationError) as caught:
        parse(packages=["httpx"])
    assert "packages: Extra inputs are not permitted" in caught.value.details


def test_rejects_module_cycle():
    with pytest.raises(ValidationError) as caught:
        parse([node("a", "b"), node("b", "a")])

    assert caught.value.details == ["dependency cycle: capabilities/a -> capabilities/b -> capabilities/a"]


@pytest.mark.parametrize("text", ['{"features": [], "features": []}', "[]", '{"version": 1, "modules": {}}'])
def test_rejects_duplicate_keys_wrong_root_type_and_legacy_format(text):
    with pytest.raises(ValidationError):
        graphs.parse(text)


def test_plan_of_a_change():
    current = parse([node("a"), node("b", "a"), node("old")], [node("x", "b"), node("y")])
    target = parse([node("a"), node("b", "a"), node("new", "a")], [node("x", "b"), node("y")])

    plan = graphs.plan(current, target, spec_modules={"capabilities/a", "features/y"})

    assert plan.added == ["capabilities/new"]
    assert plan.changed == []
    assert plan.removed == ["capabilities/old"]
    assert plan.levels == [["capabilities/a"], ["capabilities/new"]]
    assert plan.features == ["features/y"]
    assert plan.recheck == ["capabilities/b", "features/x"]


def test_dependency_change_affects_the_consumer_and_rechecks_its_dependents():
    providers = [node("a"), node("b")]
    current = parse([*providers, node("c", "a")], [node("x", "c")])
    target = parse([*providers, node("c", "b")], [node("x", "c")])

    plan = graphs.plan(current, target, spec_modules=set())

    assert plan.changed == plan.affected == ["capabilities/c"]
    assert plan.recheck == ["features/x"]
