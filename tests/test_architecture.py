import shutil

import pytest
from conftest import FakeOpenSpec

from bare_web_py import architecture
from bare_web_py import graph as graphs

HOME_TEST = "tests/features/home/test_home.py"


@pytest.fixture
def graph(project):
    return graphs.load(project / "app/dependencies.json")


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


def test_module_tests_use_the_same_import_boundaries(project, graph):
    write(project, "tests/features/home/test_undeclared.py", "from app.capabilities.mail import send\n")
    write(project, "tests/features/home/test_private.py", "from app.capabilities.ui.components import card\n")
    write(project, "tests/features/home/test_public.py", "from app.capabilities.ui import not_found_page\n")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert len(problems) == 2
    assert any("capabilities/mail is not a declared dependency" in problem for problem in problems)
    assert any("private submodule" in problem for problem in problems)


def test_all_requires_unique_valid_defined_names(project, graph):
    write(
        project,
        "app/capabilities/mail/__init__.py",
        'def send(): ...\nname_only: str\n__all__ = ["send", "send", "name_only", "missing", "not-valid"]\n',
    )

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert problems == [
        "app/capabilities/mail/__init__.py: __all__ contains duplicate exports",
        "app/capabilities/mail/__init__.py: __all__ export 'missing' is not defined",
        "app/capabilities/mail/__init__.py: __all__ export 'name_only' is not defined",
        "app/capabilities/mail/__init__.py: invalid __all__ export name 'not-valid'",
    ]


def test_capability_must_define_a_literal_all(project, graph):
    write(project, "app/capabilities/mail/__init__.py", "send = base_url = None\n")

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert problems == [
        "app/capabilities/mail/__init__.py: define a non-empty literal __all__ listing the public exports"
    ]


def test_feature_roots_hold_only_directories(project, graph):
    write(project, "app/features/home/flat.py", "")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == ["app/features/home/flat.py: features use directories (routes/, services/, ...), not flat files"]


def test_feature_needs_the_package_of_each_entrypoint(project, graph):
    shutil.rmtree(project / "app/features/home/routes")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert "app/features/home: define at least one entrypoint in routes/ or scheduled_jobs/" in problems


def test_entrypoint_packages_define_a_literal_all(project, graph):
    write(project, "app/features/home/routes/__init__.py", "router = None\n")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert problems == [
        "app/features/home/routes/__init__.py: define a non-empty literal __all__ listing the public exports"
    ]


def test_scheduled_jobs_come_from_their_own_package(project, graph):
    shutil.rmtree(project / "app/features/home/routes")
    write(project, "app/features/home/scheduled_jobs/__init__.py", "def cleanup(): ...\n\n__all__ = ['cleanup']\n")

    assert architecture.check(project, graph, modules={"features/home"}) == []


def test_whole_project_structure(project, graph):
    write(project, "app/features/stray/__init__.py", "")
    write(project, "app/features/home/migrations/env.py", "")
    write(project, "app/entrypoints.py", "ROUTERS = []\n")

    problems = architecture.check(project, graph)

    assert "app/features/stray: no module of this ID in app/dependencies.json" in problems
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


def test_consumer_can_import_any_public_symbol_of_a_declared_dependency(project, graph):
    write(
        project,
        "app/features/home/views/home.py",
        "from app.capabilities.ui import layout as render\n"
        "import app.capabilities.ui as other_ui\n"
        "other_ui.not_found_page()\n",
    )

    assert architecture.check(project, graph, modules={"features/home"}) == []


def test_capability_binding_outside_all_is_private(project, graph):
    path = project / "app/capabilities/ui/__init__.py"
    path.write_text(path.read_text() + "\nprivate_view = layout\n")
    write(project, "app/features/home/services/extra.py", "from app.capabilities.ui import private_view\n")

    problems = architecture.check(project, graph, modules={"features/home"})

    assert len(problems) == 1
    assert "private_view: not a public export of capabilities/ui" in problems[0]


def test_all_cannot_hide_nonliteral_items(project, graph):
    write(
        project,
        "app/capabilities/mail/__init__.py",
        "send = base_url = None\n__all__ = ['send', 'base_url', *extra]\n",
    )

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert any("define a non-empty literal __all__" in problem for problem in problems)


def test_all_cannot_be_extended_after_declaration(project, graph):
    file = project / "app/capabilities/mail/__init__.py"
    file.write_text(file.read_text() + '\n__all__.append("deliver")\n')

    problems = architecture.check(project, graph, modules={"capabilities/mail"})

    assert any("define a non-empty literal __all__" in problem for problem in problems)
