import json
import shutil

import pytest
from conftest import FakeOpenSpec

from bare import architecture
from bare import graph as graphs

HOME_TEST = "tests/features/home/test_home.py"


@pytest.fixture
def graph(project):
    return graphs.load(project / "openspec" / "architecture.json")


@pytest.fixture
def specs(project):
    return FakeOpenSpec(project).specs()


def write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_template_passes(project, graph, specs):
    assert architecture.check(project, graph, specs=specs) == []
    assert (project / "app" / "entrypoints.py").read_text() == architecture.entrypoints_source(graph.features)


def test_template_specs_are_traced_completely(specs):
    assert set(specs) == {
        "capabilities/database",
        "capabilities/mail",
        "capabilities/security",
        "capabilities/ui",
        "features/home",
    }
    assert all(spec.scenarios() for spec in specs.values())


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("from app.capabilities.mail import send\n", "capabilities/mail is not a declared dependency of features/home"),
        ("from app.capabilities import mail\n", "capabilities/mail is not a declared dependency"),
        ("import app.capabilities.mail\n", "capabilities/mail is not a declared dependency"),
        ("from app.capabilities.ui.layout import layout\n", "private submodule"),
        ("from app.capabilities.ui import nothing\n", "not a public export of capabilities/ui"),
        ("from app.capabilities.ui import not_found_page\n", "'not_found_page' is not a declared import"),
        (
            "import app.capabilities.ui as other_ui\nother_ui.not_found_page()\n",
            "'not_found_page' is not a declared import",
        ),
        (
            "from app.capabilities import ui as other_ui\ngetattr(other_ui, 'not_found_page')()\n",
            "access public symbols directly on the capability package",
        ),
        (
            "from app.capabilities import ui\nui.secret()\n",
            "may not import ui.secret: not a public export of capabilities/ui",
        ),
        ("from app.config import get_settings\n", "modules never import bootstrap code"),
        ("from app.features.other import x\n", "no module features/other in the graph"),
        ("class Note:\n    __tablename__ = 'notes'\n", "ORM model Note: only capabilities/database declares models"),
    ],
)
def test_reports_import_and_model_violations(project, graph, code, message):
    write(project, "app/features/home/services/extra.py", code)

    problems = architecture.check(project, graph, modules={"features/home"})

    assert any(message in problem for problem in problems), problems
    assert all(problem.startswith("app/features/home/services/extra.py") for problem in problems)


def test_tests_may_use_public_exports_of_any_module(project, graph):
    write(project, "tests/features/home/test_extra.py", "from app.capabilities.mail import send\n")
    write(project, "tests/features/home/test_private.py", "from app.capabilities.mail.config import x\n")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == [
        "tests/features/home/test_private.py:1: tests of features/home may not import app.capabilities.mail.config: "
        "private submodule; import public exports from app.capabilities.mail"
    ]


def test_public_names_match_the_contract(project, graph):
    write(project, "app/capabilities/mail/__init__.py", 'def send(): ...\n\n__all__ = ["send", "extra"]\n')

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert "app/capabilities/mail/__init__.py: declared export 'base_url' is not defined" in problems
    assert any("__all__ must list exactly the declared exports" in problem for problem in problems)


def test_capability_must_define_a_literal_all(project, graph):
    write(project, "app/capabilities/mail/__init__.py", "send = base_url = None\n")

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert problems == [
        "app/capabilities/mail/__init__.py: define a literal __all__ listing exactly the declared exports: "
        "['base_url', 'send']"
    ]


def test_feature_roots_hold_only_directories(project, graph):
    write(project, "app/features/home/flat.py", "")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == ["app/features/home/flat.py: features use directories (routes/, services/, ...), not flat files"]


def test_feature_needs_the_package_of_each_entrypoint(project, graph):
    shutil.rmtree(project / "app/features/home/routes")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert "app/features/home/routes: missing package (routes/__init__.py)" in problems


def test_entrypoint_packages_define_a_literal_all(project, graph):
    write(project, "app/features/home/routes/__init__.py", "router = None\n")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == [
        "app/features/home/routes/__init__.py: define a literal __all__ listing exactly "
        "the declared entrypoint symbols: ['router']"
    ]


def test_scheduled_jobs_come_from_their_own_package(project, graph):
    target = graph.to_json()
    target["features"][0]["entrypoints"].append({"type": "scheduled_job", "symbol": "cleanup", "schedule": "0 * * * *"})
    graph = graphs.parse(json.dumps(target))

    problems = architecture.check(project, graph, modules={"features/home"})
    assert problems == ["app/features/home/scheduled_jobs: missing package (scheduled_jobs/__init__.py)"]

    write(project, "app/features/home/scheduled_jobs/__init__.py", "def cleanup(): ...\n\n__all__ = ['cleanup']\n")

    assert architecture.check(project, graph, modules={"features/home"}) == []


def test_whole_project_structure(project, graph):
    write(project, "app/features/stray/__init__.py", "")
    write(project, "app/features/home/migrations/env.py", "")
    write(project, "app/entrypoints.py", "ROUTERS = []\n")

    problems = architecture.check(project, graph)

    assert "app/features/stray: no module of this ID in openspec/architecture.json" in problems
    assert "app/features/home/migrations: only capabilities/database owns migrations" in problems
    assert any(problem.startswith("app/entrypoints.py: does not match") for problem in problems)


def test_traceability(project, graph, specs):
    write(
        project,
        "tests/features/home/test_home.py",
        "import pytest\n\n"
        "@pytest.mark.spec('Home page', 'Nope')\ndef test_a(): ...\n\n"
        "@pytest.mark.spec(NAME, 'Showcase')\ndef test_b(): ...\n",
    )

    problems = architecture.check(project, graph, specs=specs, modules={"features/home"})

    assert problems == [
        f"{HOME_TEST}:3: test_a: no scenario 'Nope' of requirement 'Home page' in features/home",
        f'{HOME_TEST}:6: test_b: use @pytest.mark.spec("<Requirement>", "<Scenario>") with string literals',
        "tests/features/home: no test traces scenario 'Showcase' of requirement 'Home page'",
    ]


def test_module_level_markers_trace(project, graph, specs):
    write(
        project,
        "tests/features/home/test_home.py",
        "import pytest\n\npytestmark = [pytest.mark.spec('Home page', 'Showcase')]\n\ndef test_a(): ...\n",
    )

    assert architecture.check(project, graph, specs=specs, modules={"features/home"}) == []


def test_entrypoints_source_lists_routes_and_jobs():
    graph = graphs.parse(
        """{"capabilities": [], "features": [
          {"name": "b", "description": "B.", "dependencies": [],
            "entrypoints": [{"type": "scheduled_job", "symbol": "cleanup", "schedule": "0 * * * *"},
                            {"type": "route", "protocol": "http", "method": "GET", "path": "/b"},
                            {"type": "route", "protocol": "websocket", "path": "/b/live"}]},
          {"name": "a", "description": "A.", "dependencies": [],
            "entrypoints": [{"type": "route", "protocol": "http", "method": "GET", "path": "/a"}]}]}"""
    )

    source = architecture.entrypoints_source(graph.features)

    assert (
        "from app.features.a.routes import router as a_router\n"
        "from app.features.b.scheduled_jobs import cleanup as b_cleanup\n"
        "from app.features.b.routes import router as b_router\n"
    ) in source
    assert "ROUTERS: list[APIRouter] = [\n    a_router,\n    b_router,\n]\n" in source
    assert source.endswith("SCHEDULED_JOBS: list[object] = [\n    b_cleanup,\n]\n")


def test_source_must_import_every_declared_symbol(project, graph):
    write(
        project,
        "app/features/home/views/home.py",
        "from app.capabilities.ui import layout as render\nfrom app.capabilities import ui\nui.button()\n",
    )

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == [
        f"app/features/home: declared import {symbol!r} from capabilities/ui is missing from source"
        for symbol in ["APP_NAME", "badge", "card", "input_field", "modal"]
    ]


def test_all_cannot_hide_nonliteral_items(project, graph):
    write(
        project,
        "app/capabilities/mail/__init__.py",
        "send = base_url = None\n__all__ = ['send', 'base_url', *extra]\n",
    )

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert any("define a literal __all__" in problem for problem in problems)
