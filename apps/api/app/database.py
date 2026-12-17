from collections.abc import Iterator
from os import getenv
from typing import Annotated, Any

import psycopg
from fastapi import Depends, HTTPException
from psycopg.rows import dict_row

Row = dict[str, Any]
Connection = psycopg.Connection[Row]


def connect() -> Connection:
    url = getenv("DATABASE_URL", "postgresql://chargelink:chargelink@localhost:5432/chargelink")
    return psycopg.connect(
        url.replace("postgresql+psycopg://", "postgresql://", 1),
        row_factory=dict_row, connect_timeout=5,
    )


def get_db() -> Iterator[Connection]:
    try:
        connection = connect()
    except psycopg.OperationalError as exc:
        raise HTTPException(503, "Database unavailable.") from exc

    with connection:
        yield connection


Db = Annotated[Connection, Depends(get_db)]
