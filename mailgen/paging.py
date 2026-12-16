"""Pagination shared by every list endpoint.

Each list answer is the same envelope: {"items": [...], "total": N, "limit": L, "offset": O}.
A page and its total come from one query (`COUNT(*) OVER ()`), so paging costs no extra
round trip to the database.
"""
from typing import Callable, NamedTuple

from fastapi import Query

PAGE_SIZE = 5          # items per page unless the client asks for another `limit`
MAX_PAGE_SIZE = 100    # upper bound for `limit` (e.g. filling a dropdown in one call)
TOTAL = "total_rows_"  # helper column added to paged queries, removed from the rows


class Paged(NamedTuple):
    items: list[dict]
    total: int


class PageParams(NamedTuple):
    limit: int
    offset: int


def page_params(limit: int = Query(PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
                offset: int = Query(0, ge=0)) -> PageParams:
    """FastAPI dependency: `?limit=&offset=` with the shared defaults and bounds."""
    return PageParams(limit, offset)


def envelope(page: Paged, params: PageParams, **extra) -> dict:
    return {"items": page.items, "total": page.total, "limit": params.limit, "offset": params.offset, **extra}


def paginate(c, sql: str, args, limit: int | None = None, offset: int = 0,
             convert: Callable = dict) -> Paged:
    """Run `sql` (a SELECT with its ORDER BY) for one page. `limit=None` returns every row."""
    args = list(args)
    if limit is None:
        items = [convert(r) for r in c.execute(sql, args)]
        return Paged(items, len(items))
    assert sql.lstrip().upper().startswith("SELECT "), sql
    head, rest = sql.lstrip()[:7], sql.lstrip()[7:]
    rows = c.execute(f"{head}COUNT(*) OVER () AS {TOTAL}, {rest} LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
    if rows:
        total = rows[0][TOTAL]
    elif offset:   # past the last page: the window count has no row to ride on
        total = c.execute(f"SELECT COUNT(*) AS n FROM ({sql}) AS t", args).fetchone()["n"]  # noqa: S608
    else:
        total = 0
    return Paged([convert({k: r[k] for k in r.keys() if k != TOTAL}) for r in rows], total)
