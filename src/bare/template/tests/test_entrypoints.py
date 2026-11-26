from importlib import invalidate_caches

import pytest
from fastapi import APIRouter

from app import features
from app.entrypoint_loader import feature_entrypoints


def test_developing_feature_loads_as_its_entrypoints_appear(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "__path__", [str(tmp_path), *features.__path__])

    assert feature_entrypoints(("registry_example",), developing="registry_example") == ([], [])
    with pytest.raises(ModuleNotFoundError):
        feature_entrypoints(("registry_example",))

    feature = tmp_path / "registry_example"
    feature.mkdir()
    (feature / "__init__.py").write_text("")
    invalidate_caches()
    with pytest.raises(RuntimeError, match="has no entrypoints"):
        feature_entrypoints(("registry_example",))

    routes = feature / "routes"
    routes.mkdir()
    (routes / "__init__.py").write_text(
        "from fastapi import APIRouter\n"
        "primary = APIRouter()\n"
        "secondary = APIRouter()\n"
        "private = APIRouter()\n"
        "__all__ = ['primary', 'secondary']\n"
    )
    scheduled = feature / "scheduled_jobs"
    scheduled.mkdir()
    (scheduled / "__init__.py").write_text("def cleanup(): ...\n__all__ = ['cleanup']\n")

    invalidate_caches()
    routers, jobs = feature_entrypoints(("registry_example",), developing="registry_example")
    assert len(routers) == 2
    assert all(isinstance(router, APIRouter) for router in routers)
    assert len(jobs) == 1
    assert callable(jobs[0])
    assert jobs[0].__name__ == "cleanup"
    assert feature_entrypoints(("registry_example",)) == (routers, jobs)
