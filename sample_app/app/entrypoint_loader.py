"""Load the entrypoint exports of the features selected by the generated registry."""

from importlib import import_module
from importlib.util import find_spec

from fastapi import APIRouter


def feature_entrypoints(
    features: tuple[str, ...], *, developing: str | None = None
) -> tuple[list[APIRouter], list[object]]:
    routers: list[APIRouter] = []
    jobs: list[object] = []
    for feature in features:
        package = f"app.features.{feature}"
        if feature == developing and find_spec(package) is None:
            continue
        feature_routers = _exports(f"{package}.routes")
        feature_jobs = _exports(f"{package}.scheduled_jobs")
        if not (feature_routers or feature_jobs) and feature != developing:
            raise RuntimeError(f"{package} has no entrypoints")
        for router in feature_routers:
            if not isinstance(router, APIRouter):
                raise TypeError(f"{package}.routes must export FastAPI APIRouter instances")
            routers.append(router)
        jobs.extend(feature_jobs)
    return routers, jobs


def _exports(package: str) -> list[object]:
    if find_spec(package) is None:
        return []
    entrypoints = import_module(package)
    return [getattr(entrypoints, name) for name in entrypoints.__all__]
