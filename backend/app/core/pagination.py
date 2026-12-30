"""Shared page/limit query parameters for list endpoints.

The response `data` stays a plain list (existing clients keep working); the page details go in `meta`.
Services fetch `limit + 1` rows so `has_more` needs no extra COUNT query.
"""

from dataclasses import dataclass
from typing import Any, TypeVar

from fastapi import Query

T = TypeVar("T")

DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 100


@dataclass(frozen=True)
class PageParams:
    page: int
    limit: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit

    @property
    def fetch_limit(self) -> int:
        return self.limit + 1


def page_params(
    page: int = Query(1, ge=1, description="1-based page number"),
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT, description="Rows per page (max 100)"),
) -> PageParams:
    return PageParams(page=page, limit=limit)


def split_page(rows: list[T], params: PageParams) -> tuple[list[T], dict[str, Any]]:
    """Trim the extra look-ahead row and describe the page for the response `meta`."""
    has_more = len(rows) > params.limit
    return rows[: params.limit], {"page": params.page, "limit": params.limit, "has_more": has_more}
