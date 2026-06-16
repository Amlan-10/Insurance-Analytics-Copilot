"""
Schema Route — /api/v1/schema

Allows frontend to browse available tables and columns
without exposing raw database credentials.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.db.schema_loader import load_schema
from backend.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


class ColumnSummary(BaseModel):
    name: str
    data_type: str
    nullable: bool
    comment: str | None


class TableSummary(BaseModel):
    table_name: str
    table_type: str
    comment: str | None
    column_count: int
    columns: list[ColumnSummary]


class SchemaResponse(BaseModel):
    tables: list[TableSummary]
    table_count: int


@router.get("/schema", response_model=SchemaResponse, summary="Browse database schema")
async def get_schema() -> SchemaResponse:
    """
    Return a summary of all available tables and their columns.
    Useful for exploring what data is available.
    """
    try:
        schema = await load_schema()
        tables = []
        for name, info in sorted(schema.items()):
            tables.append(
                TableSummary(
                    table_name=info.table_name,
                    table_type=info.table_type,
                    comment=info.comment,
                    column_count=len(info.columns),
                    columns=[
                        ColumnSummary(
                            name=c.name,
                            data_type=c.data_type,
                            nullable=c.is_nullable,
                            comment=c.comment,
                        )
                        for c in info.columns
                    ],
                )
            )
        return SchemaResponse(tables=tables, table_count=len(tables))
    except Exception as exc:
        logger.error("Schema endpoint failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/schema/{table_name}", summary="Get details for a specific table")
async def get_table_schema(table_name: str):
    """Return full schema details for a specific table."""
    schema = await load_schema()
    if table_name not in schema:
        raise HTTPException(
            status_code=404,
            detail=f"Table '{table_name}' not found. "
                   f"Available tables: {', '.join(sorted(schema.keys()))}",
        )
    return schema[table_name].to_dict()
