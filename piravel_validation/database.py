"""How exists and unique ask the database. Any connection with Laravel's `table()` builder works;
Piravel passes SnakeORM's DB.connection at boot."""

from __future__ import annotations

from typing import Any, Callable


class DatabasePresenceVerifier:
    def __init__(this, connectionResolver: Callable[[str | None], Any]) -> None:
        this.connectionResolver = connectionResolver
        this.connectionName: str | None = None

    def setConnection(this, name: str | None) -> "DatabasePresenceVerifier":
        this.connectionName = name
        return this

    def getCount(this, table: str, column: str, value: Any, excludeId: Any = None, idColumn: str | None = None,
                 extra: dict[str, Any] | None = None) -> int:
        query = this.table(table).where(column, value)
        if excludeId is not None and str(excludeId).upper() != "NULL":
            query = query.where(idColumn or "id", "!=", excludeId)
        return this._addConditions(query, extra or {}).count()

    def getMultiCount(this, table: str, column: str, values: list[Any], extra: dict[str, Any] | None = None) -> int:
        query = this.table(table).whereIn(column, list(values))
        return this._addConditions(query, extra or {}).count()

    def table(this, table: str) -> Any:
        connectionName = this.connectionName
        if "." in table:
            connectionName, table = table.split(".", 1)
        return this.connectionResolver(connectionName).table(table)

    def _addConditions(this, query: Any, extra: dict[str, Any]) -> Any:
        for operator, column, value in extra.get("wheres", []):
            if operator == "=":
                query = query.whereNull(column) if value is None else query.where(column, value)
            elif operator == "!=":
                query = query.where(column, "!=", value)
            elif operator == "null":
                query = query.whereNull(column)
            elif operator == "notnull":
                query = query.whereNotNull(column) if hasattr(query, "whereNotNull") else query.whereNull(column, "and", True)
            elif operator == "in":
                query = query.whereIn(column, value)
            elif operator == "notin":
                query = query.whereNotIn(column, value) if hasattr(query, "whereNotIn") else query.whereIn(column, value, "and", True)
        using = extra.get("using")
        if using is not None:
            returned = using(query)
            if returned is not None:
                query = returned
        return query


class MemoryPresenceVerifier:
    """For tests without a database: MemoryPresenceVerifier({'users': [{'id': 1, 'email': 'a@b.c'}]})."""

    def __init__(this, tables: dict[str, list[dict[str, Any]]] | None = None) -> None:
        this.tables = tables or {}

    def getCount(this, table: str, column: str, value: Any, excludeId: Any = None, idColumn: str | None = None,
                 extra: dict[str, Any] | None = None) -> int:
        rows = [row for row in this.tables.get(table.split(".")[-1], []) if str(row.get(column)) == str(value)]
        if excludeId is not None and str(excludeId).upper() != "NULL":
            rows = [row for row in rows if str(row.get(idColumn or "id")) != str(excludeId)]
        return len(this._filter(rows, extra or {}))

    def getMultiCount(this, table: str, column: str, values: list[Any], extra: dict[str, Any] | None = None) -> int:
        wanted = {str(value) for value in values}
        rows = [row for row in this.tables.get(table.split(".")[-1], []) if str(row.get(column)) in wanted]
        return len(this._filter(rows, extra or {}))

    def _filter(this, rows: list[dict[str, Any]], extra: dict[str, Any]) -> list[dict[str, Any]]:
        for operator, column, value in extra.get("wheres", []):
            if operator == "=":
                rows = [row for row in rows if row.get(column) == value]
            elif operator == "!=":
                rows = [row for row in rows if row.get(column) != value]
            elif operator == "null":
                rows = [row for row in rows if row.get(column) is None]
            elif operator == "notnull":
                rows = [row for row in rows if row.get(column) is not None]
            elif operator == "in":
                rows = [row for row in rows if row.get(column) in value]
            elif operator == "notin":
                rows = [row for row in rows if row.get(column) not in value]
        return rows
