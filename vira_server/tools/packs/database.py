"""Read-only database schema and query tools."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from vira_server.core.contracts import StrictModel, ValidationError
from vira_server.platform.settings import ServerSettings
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.tool import BaseTool

_READ_ONLY = re.compile(r"^\s*(SELECT|WITH|PRAGMA|EXPLAIN)\b", re.IGNORECASE)
_TABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DatabaseService:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        if not self.path.exists():
            raise ValidationError(f"database does not exist: {self.path}")
        connection = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def tables(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT name, type FROM sqlite_master "
                "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
        return [{"name": row["name"], "type": row["type"]} for row in rows]

    def schema(self, table: str) -> list[dict[str, Any]]:
        if not _TABLE_NAME.match(table):
            raise ValidationError("invalid table name")
        known = {item["name"] for item in self.tables()}
        if table not in known:
            raise ValidationError(f"unknown table: {table}")
        with self._connect() as connection:
            rows = connection.execute(
                f'PRAGMA table_info("{table}")'
            ).fetchall()
        return [
            {
                "name": row["name"],
                "type": row["type"],
                "notnull": bool(row["notnull"]),
                "pk": bool(row["pk"]),
                "default": row["dflt_value"],
            }
            for row in rows
        ]

    def query(self, sql: str, limit: int = 100) -> dict[str, Any]:
        statement = sql.strip().rstrip(";")
        if not statement:
            raise ValidationError("query is required")
        if not _READ_ONLY.match(statement):
            raise ValidationError("only read-only SQL is allowed")
        if ";" in statement:
            raise ValidationError("only one SQL statement is allowed")
        with self._connect() as connection:
            cursor = connection.execute(statement)
            rows = cursor.fetchmany(max(1, min(int(limit), 1000)))
            columns = [item[0] for item in cursor.description or []]
        return {
            "columns": columns,
            "rows": [dict(row) for row in rows],
            "count": len(rows),
        }

    def examples(self) -> list[dict[str, str]]:
        examples = []
        for item in self.tables()[:5]:
            name = item["name"]
            examples.append({
                "table": name,
                "sql": f'SELECT * FROM "{name}" LIMIT 10;',
            })
        return examples


class TablesInput(StrictModel):
    pass


class TableInfo(StrictModel):
    name: str
    type: str = "table"


class TablesOutput(StrictModel):
    tables: list[TableInfo]


class TablesTool(BaseTool[TablesInput, TablesOutput]):
    metadata = ToolMetadata(
        name="database.tables",
        title="List database tables",
        description="List tables and views in the configured database.",
        when_to_use="Use to discover what data is available before querying.",
        capabilities=("database.read",),
    )
    input_model = TablesInput
    output_model = TablesOutput

    def __init__(self, database: DatabaseService) -> None:
        self.database = database

    async def execute(self, value: TablesInput, context: ToolContext) -> TablesOutput:
        return TablesOutput(tables=[TableInfo(**item) for item in self.database.tables()])


class SchemaInput(StrictModel):
    table: str


class ColumnInfo(StrictModel):
    name: str
    type: str = ""
    notnull: bool = False
    pk: bool = False
    default: Any = None


class SchemaOutput(StrictModel):
    columns: list[ColumnInfo]


class SchemaTool(BaseTool[SchemaInput, SchemaOutput]):
    metadata = ToolMetadata(
        name="database.schema",
        title="Describe database table",
        description="Return the columns of a database table.",
        when_to_use="Use before writing a query for an unfamiliar table.",
        capabilities=("database.read",),
    )
    input_model = SchemaInput
    output_model = SchemaOutput

    def __init__(self, database: DatabaseService) -> None:
        self.database = database

    async def execute(self, value: SchemaInput, context: ToolContext) -> SchemaOutput:
        return SchemaOutput(columns=[
            ColumnInfo(**item) for item in self.database.schema(value.table)
        ])


class QueryInput(StrictModel):
    sql: str
    limit: int = 100


class QueryOutput(StrictModel):
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    count: int = 0


class QueryTool(BaseTool[QueryInput, QueryOutput]):
    metadata = ToolMetadata(
        name="database.query",
        title="Query database",
        description="Run a read-only SQL query against the configured database.",
        when_to_use="Use for precise answers that require structured data.",
        capabilities=("database.read",),
    )
    input_model = QueryInput
    output_model = QueryOutput

    def __init__(self, database: DatabaseService) -> None:
        self.database = database

    async def execute(self, value: QueryInput, context: ToolContext) -> QueryOutput:
        return QueryOutput(**self.database.query(value.sql, value.limit))


class ExamplesInput(StrictModel):
    pass


class ExampleQuery(StrictModel):
    table: str
    sql: str


class ExamplesOutput(StrictModel):
    examples: list[ExampleQuery]


class ExamplesTool(BaseTool[ExamplesInput, ExamplesOutput]):
    metadata = ToolMetadata(
        name="database.examples",
        title="Database query examples",
        description="Return starter queries for available tables.",
        when_to_use="Use when learning the database shape.",
        capabilities=("database.read",),
    )
    input_model = ExamplesInput
    output_model = ExamplesOutput

    def __init__(self, database: DatabaseService) -> None:
        self.database = database

    async def execute(self, value: ExamplesInput, context: ToolContext) -> ExamplesOutput:
        return ExamplesOutput(examples=[
            ExampleQuery(**item) for item in self.database.examples()
        ])


def service(settings: ServerSettings) -> DatabaseService:
    path = settings.tool_database_path or str(
        settings.data_dir / "vira-server.sqlite3"
    )
    return DatabaseService(path)


def tools(database: DatabaseService):
    return (
        TablesTool(database),
        SchemaTool(database),
        QueryTool(database),
        ExamplesTool(database),
    )


MANIFEST = ToolPackManifest(
    pack_id="database",
    title="Database",
    description="Read-only schema and query access.",
    tools=(
        "database.tables",
        "database.schema",
        "database.query",
        "database.examples",
    ),
    read_only_tools=(
        "database.tables",
        "database.schema",
        "database.query",
        "database.examples",
    ),
)
