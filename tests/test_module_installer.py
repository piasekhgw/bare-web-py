from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bare import module_installer
from bare.module_installer import ModuleInstaller, Error

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "modules"
TIME = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("")
    (tmp_path / "alembic" / "versions").mkdir(parents=True)
    return tmp_path


def installer(project: Path, *, name="demo", owner="default", time=TIME) -> ModuleInstaller:
    if owner == "default":
        owner = "accounts"
    return ModuleInstaller(name=name, owner=owner, project_root=project, time=time, templates_dir=FIXTURES_DIR)


def install(project: Path, **options) -> list[str]:
    return installer(project, **options).install()


def write(project: Path, relative: str, content: str) -> None:
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def migrations(project: Path) -> list[str]:
    return sorted(path.name for path in (project / "alembic" / "versions").iterdir())


def test_available_lists_module_directories():
    assert module_installer.available(FIXTURES_DIR) == ["demo"]


def test_copies_files_and_timestamps_migrations(project):
    created = install(project)

    assert created == [
        "app/demo/router.py",
        "tests/demo/test_demo.py",
        "alembic/versions/20260102030405_create_demo_items.py",
        "alembic/versions/20260102030406_create_demo_tags.py",
    ]
    fixture = FIXTURES_DIR / "demo" / "project" / "tests" / "demo" / "test_demo.py"
    assert (project / "tests" / "demo" / "test_demo.py").read_text() == fixture.read_text()
    for path in created:
        assert (project / path).is_file(), path


def test_chains_migrations_after_the_current_head(project):
    write(project, "alembic/versions/20200101000000_first.py", 'revision = "20200101000000"\ndown_revision = None\n')

    install(project)

    items = (project / "alembic/versions/20260102030405_create_demo_items.py").read_text()
    tags = (project / "alembic/versions/20260102030406_create_demo_tags.py").read_text()
    assert 'revision = "20260102030405"\ndown_revision = "20200101000000"\n' in items
    assert 'revision = "20260102030406"\ndown_revision = "20260102030405"\n' in tags


def test_chains_after_a_migration_made_by_alembic_revision(project):
    write(
        project,
        "alembic/versions/20260101000000_add_x.py",
        "revision: str = '8f2c1d4e7a90'\ndown_revision: Union[str, Sequence[str], None] = None\n",
    )

    install(project)

    items = (project / "alembic/versions/20260102030405_create_demo_items.py").read_text()
    assert 'down_revision = "8f2c1d4e7a90"\n' in items


def test_migrations_follow_the_latest_existing_one(project):
    """Two installs within the same second still get unique, ordered revisions."""
    write(project, "alembic/versions/20260102030406_mine.py", 'revision = "20260102030406"\ndown_revision = None\n')

    created = install(project)

    assert created[-2:] == [
        "alembic/versions/20260102030407_create_demo_items.py",
        "alembic/versions/20260102030408_create_demo_tags.py",
    ]
    items = (project / created[-2]).read_text()
    assert 'revision = "20260102030407"\ndown_revision = "20260102030406"\n' in items


def test_first_migration_has_no_down_revision(project):
    install(project)

    items = (project / "alembic/versions/20260102030405_create_demo_items.py").read_text()
    assert 'revision = "20260102030405"\ndown_revision = None\n' in items


def test_refuses_several_heads(project):
    write(project, "alembic/versions/1_a.py", 'revision = "1"\ndown_revision = None\n')
    write(project, "alembic/versions/2_b.py", 'revision = "2"\ndown_revision = "1"\n')
    write(project, "alembic/versions/3_c.py", 'revision: str = "3"\ndown_revision: str | None = "1"\n')

    with pytest.raises(Error, match="several heads \\(2, 3\\).*alembic merge heads"):
        install(project)
    assert not (project / "app" / "demo").exists()

    write(project, "alembic/versions/4_merge.py", 'revision = "4"\ndown_revision = ("2", "3")\n')
    install(project)
    assert 'down_revision = "4"' in (project / "alembic/versions/20260102030405_create_demo_items.py").read_text()


def test_replaces_owner_placeholder_with_owner_table(project):
    install(project, owner="organizations")

    content = (project / "alembic/versions/20260102030405_create_demo_items.py").read_text()
    assert 'sa.ForeignKey("organizations.id")' in content


def test_requires_owner_when_template_has_owner_table(project):
    with pytest.raises(Error, match="`bare add demo --owner accounts`"):
        install(project, owner=None)
    assert not (project / "app" / "demo").exists()


@pytest.mark.parametrize("owner", ["Accounts", "accounts; drop", "1accounts", "", "accounts\n"])
def test_rejects_invalid_owner_table(project, owner):
    with pytest.raises(Error, match="Invalid owner table"):
        install(project, owner=owner)
    assert not (project / "app" / "demo").exists()


def test_rejects_owner_when_template_has_no_owner_table(project, tmp_path_factory):
    templates = tmp_path_factory.mktemp("templates")
    write(templates, "plain/router.py", "router = object()\n")

    with pytest.raises(Error, match="plain has no owner table"):
        ModuleInstaller(name="plain", owner="accounts", project_root=project, time=TIME, templates_dir=templates).install()


def test_refuses_existing_file_without_writing_anything(project):
    write(project, "tests/demo/test_demo.py", "# mine")

    with pytest.raises(Error, match="tests/demo/test_demo.py"):
        install(project)

    assert (project / "tests" / "demo" / "test_demo.py").read_text() == "# mine"
    assert not (project / "app" / "demo").exists()
    assert migrations(project) == []


def test_refuses_existing_module_directory(project):
    (project / "app" / "demo").mkdir(parents=True)

    with pytest.raises(Error, match="app/demo/"):
        install(project)


def test_refuses_migration_installed_earlier(project):
    write(project, "alembic/versions/20250101000000_create_demo_tags.py", "")

    with pytest.raises(Error, match="alembic/versions/20250101000000_create_demo_tags.py"):
        install(project)


def test_refuses_second_install(project):
    install(project)

    with pytest.raises(Error):
        install(project, time=TIME + timedelta(hours=1))


def test_unknown_module(project):
    with pytest.raises(Error, match="available: demo"):
        install(project, name="../demo")


def test_requires_bare_project(tmp_path):
    with pytest.raises(Error, match="not a bare-py project"):
        install(tmp_path)


def test_installed(project):
    assert not installer(project).installed()
    install(project)
    assert installer(project).installed()


def test_template_migration_needs_placeholders(project, tmp_path_factory):
    templates = tmp_path_factory.mktemp("templates")
    write(templates, "broken/project/alembic/versions/create_broken.py", 'revision = "x"\n')

    with pytest.raises(Error, match="must contain the line `revision = \"revision_placeholder\"`"):
        ModuleInstaller(name="broken", project_root=project, time=TIME, templates_dir=templates).install()
    assert not (project / "app" / "broken").exists()
