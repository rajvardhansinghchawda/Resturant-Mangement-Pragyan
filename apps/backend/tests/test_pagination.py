"""Every list endpoint is paginated (PRD §15.3, build plan §6.7)."""

from collections.abc import Iterator

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework import generics, viewsets
from rest_framework.mixins import ListModelMixin
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from common.pagination import LedgerCursorPagination, StandardPagination

URLCONFS = ["config.urls_tenant", "config.urls_public"]


def _walk(patterns, prefix="") -> Iterator[tuple[str, object]]:
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern), p.callback


def _view_class(callback):
    return getattr(callback, "cls", None) or getattr(callback, "view_class", None)


def _is_list_view(callback) -> bool:
    cls = _view_class(callback)
    if cls is None:
        return False
    if issubclass(cls, viewsets.ViewSetMixin):
        actions = getattr(callback, "actions", {}) or {}
        return "list" in actions.values()
    return issubclass(cls, ListModelMixin)


@pytest.mark.parametrize("urlconf", URLCONFS)
def test_every_list_route_has_a_paginator(urlconf):
    missing = [
        route
        for route, callback in _walk(get_resolver(urlconf).url_patterns)
        if _is_list_view(callback) and _view_class(callback).pagination_class is None
    ]
    assert missing == [], f"List routes without pagination: {missing}"


def test_walker_detects_list_views():
    """Guard the guard: the walker must actually recognise a list view."""

    class Unpaginated(generics.ListAPIView):
        pagination_class = None

    assert _is_list_view(Unpaginated.as_view())


def _page_size(paginator, query: str) -> int:
    request = Request(APIRequestFactory().get(f"/x/{query}"))
    return int(paginator.get_page_size(request))


def test_standard_defaults_and_clamp():
    p = StandardPagination()
    assert _page_size(p, "") == 25
    assert _page_size(p, "?page_size=50") == 50
    assert _page_size(p, "?page_size=100000") == 100


def test_ledger_cursor_defaults_and_clamp():
    p = LedgerCursorPagination()
    assert _page_size(p, "") == 50
    assert _page_size(p, "?page_size=100000") == 200
    assert p.ordering == ("-created_at", "-id")
