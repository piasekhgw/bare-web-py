import pytest

from app.capabilities.greeting import greeting


@pytest.mark.spec("Greeting text", "Named visitor")
@pytest.mark.parametrize("name", ["Ada", "Grace"])
def test_named_visitor(name):
    assert greeting(name) == f"Hello, {name}!"


@pytest.mark.spec("Greeting text", "Blank name")
@pytest.mark.parametrize("name", ["", "  "])
def test_blank_name(name):
    assert greeting(name) == "Hello, visitor!"
