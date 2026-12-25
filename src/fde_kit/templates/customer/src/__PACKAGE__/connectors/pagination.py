"""Pagination strategies. Pick the one the customer's API actually uses.

Page/offset/cursor strategies need dict params; Link-header pagination also
accepts a list of (key, value) pairs, since the next URL carries everything.

A paginator answers three questions: what params start the walk, where the
items are in a page payload, and what request comes next (or None to stop).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx


def dig(payload: Any, path: str | None) -> Any:
    """Follow a dotted path ("data.items") into nested dicts. None -> payload."""
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


NextRequest = tuple[str, dict[str, Any]] | None


class Paginator:
    items_path: str | None = None

    def first(self, params: Any) -> Any:
        # Lists of (key, value) pairs pass through untouched (repeated keys); dicts are copied.
        return dict(params) if isinstance(params, Mapping) else list(params)

    def items(self, payload: Any) -> list[Any]:
        found = dig(payload, self.items_path)
        if found is None:
            return []
        if not isinstance(found, list):
            raise TypeError(f"Expected a list at {self.items_path!r}, got {type(found).__name__}")
        return found

    def next(self, response: httpx.Response, url: str, params: dict[str, Any], payload: Any) -> NextRequest:
        return None


class NoPagination(Paginator):
    def __init__(self, items_path: str | None = None) -> None:
        self.items_path = items_path


class LinkHeaderPagination(Paginator):
    """RFC 8288 ``Link: <...>; rel="next"`` (GitHub, Hugging Face). The next URL carries all params."""

    def __init__(self, items_path: str | None = None) -> None:
        self.items_path = items_path

    def next(self, response, url, params, payload) -> NextRequest:
        nxt = response.links.get("next", {}).get("url")
        return (nxt, {}) if nxt else None


class CursorPagination(Paginator):
    """Cursor in the body (``{"data": [...], "next_cursor": "abc"}``) sent back as a query param."""

    def __init__(
        self, items_path: str = "data", cursor_path: str = "next_cursor", cursor_param: str = "cursor"
    ) -> None:
        self.items_path = items_path
        self.cursor_path = cursor_path
        self.cursor_param = cursor_param

    def next(self, response, url, params, payload) -> NextRequest:
        cursor = dig(payload, self.cursor_path)
        if not cursor:
            return None
        return url, {**params, self.cursor_param: cursor}


class PageNumberPagination(Paginator):
    """``?page=1&per_page=100``; stops on an empty page.

    Many servers cap the page size below what you ask for, so a short page does not
    mean the end. Set ``stop_on_short_page=True`` only if the API documents that it
    always honours ``page_size``: it saves the final empty request.
    """

    def __init__(
        self,
        items_path: str | None = None,
        page_param: str = "page",
        size_param: str = "per_page",
        page_size: int = 100,
        start: int = 1,
        stop_on_short_page: bool = False,
    ) -> None:
        self.items_path = items_path
        self.page_param = page_param
        self.size_param = size_param
        self.page_size = page_size
        self.start = start
        self.stop_on_short_page = stop_on_short_page

    def first(self, params):
        return {**params, self.page_param: self.start, self.size_param: self.page_size}

    def next(self, response, url, params, payload) -> NextRequest:
        received = len(self.items(payload))
        if received == 0 or (self.stop_on_short_page and received < self.page_size):
            return None
        return url, {**params, self.page_param: int(params[self.page_param]) + 1}


class OffsetPagination(Paginator):
    """``?offset=0&limit=100``; stops on an empty page.

    The offset advances by the number of items actually received, so a server that
    returns fewer than ``limit`` items per page never causes skipped rows. See
    ``PageNumberPagination`` for ``stop_on_short_page``.
    """

    def __init__(
        self,
        items_path: str | None = None,
        offset_param: str = "offset",
        limit_param: str = "limit",
        limit: int = 100,
        stop_on_short_page: bool = False,
    ) -> None:
        self.items_path = items_path
        self.offset_param = offset_param
        self.limit_param = limit_param
        self.limit = limit
        self.stop_on_short_page = stop_on_short_page

    def first(self, params):
        return {**params, self.offset_param: 0, self.limit_param: self.limit}

    def next(self, response, url, params, payload) -> NextRequest:
        received = len(self.items(payload))
        if received == 0 or (self.stop_on_short_page and received < self.limit):
            return None
        return url, {**params, self.offset_param: int(params[self.offset_param]) + received}
