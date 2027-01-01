#!/usr/bin/env python3
"""Generate and validate the registered FastAPI HTTP/WebSocket inventory."""

import json
import sys
from pathlib import Path

from fastapi.routing import APIRoute, APIWebSocketRoute

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app


DOCUMENTATION_ROUTES = {
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
}


class UnsupportedRouteRepresentation(RuntimeError):
    """Raised when a registered route cannot be classified safely."""


def _effective_context_descriptor(context):
    """FastAPI 0.142 private compatibility adapter."""
    if not hasattr(context, "original_route"):
        raise UnsupportedRouteRepresentation(
            f"Effective route context has no original_route: {type(context).__name__}"
        )

    original_route = context.original_route
    path = getattr(context, "path", "") or getattr(original_route, "path", "")
    name = getattr(context, "name", "") or getattr(original_route, "name", "")
    methods = getattr(context, "methods", None)
    if methods is None:
        methods = getattr(original_route, "methods", None)

    original_type = type(original_route).__name__
    if isinstance(original_route, APIWebSocketRoute) or original_type == "APIWebSocketRoute":
        return "WEBSOCKET", path, ["WEBSOCKET"], name
    if isinstance(original_route, APIRoute) or original_type == "APIRoute":
        effective_methods = sorted(set(methods or getattr(original_route, "methods", None) or []))
        if not effective_methods:
            raise UnsupportedRouteRepresentation(
                f"Effective HTTP route has no methods: {path}"
            )
        return "HTTP", path, effective_methods, name
    raise UnsupportedRouteRepresentation(
        f"Unsupported effective route type {original_type} for {path}"
    )


def _ordinary_route_descriptor(route):
    path = getattr(route, "path", "")
    name = getattr(route, "name", "")
    if isinstance(route, APIWebSocketRoute) or type(route).__name__ == "APIWebSocketRoute":
        return "WEBSOCKET", path, ["WEBSOCKET"], name
    if isinstance(route, APIRoute) or type(route).__name__ == "APIRoute":
        methods = sorted(set(getattr(route, "methods", None) or []))
        if not methods:
            raise UnsupportedRouteRepresentation(
                f"HTTP route has no methods: {path}"
            )
        return "HTTP", path, methods, name
    raise UnsupportedRouteRepresentation(
        f"Unsupported route object {type(route).__name__} for {path or '<no path>'}"
    )


def _walk_route_objects(routes):
    for route in routes:
        path = getattr(route, "path", "")
        if path in DOCUMENTATION_ROUTES:
            continue

        effective_contexts = getattr(route, "effective_route_contexts", None)
        if callable(effective_contexts):
            for context in effective_contexts():
                nested_contexts = getattr(context, "effective_route_contexts", None)
                if callable(nested_contexts):
                    yield from _walk_effective_contexts(context)
                else:
                    yield _effective_context_descriptor(context)
            continue

        yield _ordinary_route_descriptor(route)


def _walk_effective_contexts(included_router):
    effective_contexts = getattr(included_router, "effective_route_contexts", None)
    if callable(effective_contexts):
        for context in effective_contexts():
            nested_contexts = getattr(context, "effective_route_contexts", None)
            if callable(nested_contexts):
                yield from _walk_effective_contexts(context)
            else:
                yield _effective_context_descriptor(context)
        return
    raise UnsupportedRouteRepresentation(
        f"Unsupported nested router object {type(included_router).__name__}"
    )


def enumerate_registered_routes(routes):
    """Enumerate direct and deferred routes without prefix reconstruction."""
    yield from _walk_route_objects(routes)


def inventory():
    http_routes = []
    websocket_routes = []
    excluded_documentation = sorted({
        getattr(route, "path", "")
        for route in app.routes
        if getattr(route, "path", "") in DOCUMENTATION_ROUTES
    })

    for route_kind, path, methods, name in enumerate_registered_routes(app.routes):
        if route_kind == "DOCUMENTATION":
            excluded_documentation.append(path)
            continue

        if route_kind == "WEBSOCKET":
            websocket_routes.append({"path": path, "methods": ["WEBSOCKET"], "name": name})
            continue

        if methods:
            http_routes.append({"path": path, "methods": methods, "name": name})

    http_routes.sort(key=lambda item: (item["path"], item["methods"], item["name"]))
    websocket_routes.sort(key=lambda item: (item["path"], item["name"]))

    http_keys = [(item["path"], method) for item in http_routes for method in item["methods"]]
    route_entries = len(http_keys) + len(websocket_routes)

    duplicate_route_keys = sorted({
        key for key in set(http_keys) if http_keys.count(key) > 1
    })

    aliases = {}
    for item in http_routes:
        aliases.setdefault(item["path"], []).append(item["name"])
    trailing_slash_aliases = sorted({
        (item["path"].rstrip("/"), item["path"])
        for item in http_routes
        if item["path"].endswith("/")
    })

    return {
        "http_routes": len(http_routes),
        "http_method_entries": len(http_keys),
        "websocket_routes": len(websocket_routes),
        "registered_application_entries": route_entries,
        "excluded_documentation": sorted(set(excluded_documentation)),
        "duplicate_method_path_pairs": [
            {"method": method, "path": path}
            for path, method in duplicate_route_keys
        ],
        "trailing_slash_aliases": [
            {"canonical": canonical, "alias": alias}
            for canonical, alias in trailing_slash_aliases
        ],
        "http": http_routes,
        "websocket": websocket_routes,
    }


def main():
    data = inventory()
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
