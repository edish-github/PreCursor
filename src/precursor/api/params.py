"""Query parameters shared by several endpoints."""

from __future__ import annotations

from typing import Annotated, Literal, get_args

from fastapi import Query

ANY_MONTH = "9999-12"

AsOf = Annotated[
    str | None,
    Query(
        pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$",
        description="Show only what was public by the end of this month",
    ),
]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]
State = Literal["FLAGGED", "WATCH", "ABSTAINED"]
STATES: tuple[State, ...] = get_args(State)
Outcome = Literal["COUNTED", "NOT_REPORTED", "UNCLEAR"]
Kind = Literal["PRODUCT", "BENCHMARK"]
