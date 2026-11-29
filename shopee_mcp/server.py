"""Stateless stdio MCP. Local workbook output, no account access or network writes."""
import hashlib
import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations

from . import __version__
from .listings import build, validate
from .workbook import BasicWorkbook, WorkbookError, workbook_rows
from .workdir import WorkDir

server = MCPServer(
    name="shopee-anuncios-em-massa",
    version=__version__,
    instructions=(
        "Prepare local Shopee drafts with one product per product_id and a complete Color x Size grid. "
        "Without template_path, validate_rows and build_listings use draft-v1 product rows. "
        "With template_path, validate_rows takes Excel column/value rows; build_listings maps draft-v1 "
        "products into those rows and can write output_path. inspect_template reads the verified basic "
        "template; fill_workbook writes validated column/value rows to a new XLSX. "
        "Paths are confined to SHOPEEAM_WORKDIR. No upload, authentication or publication. "
        "Category attributes and fiscal/shipping applicability require seller review."
    ),
)

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)
LOCAL_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True,
                              idempotent_hint=False, open_world_hint=False)


def answer(work):
    try:
        return work()
    except (WorkbookError, OSError) as exc:
        body = {"code": exc.code, "detail": str(exc)} if isinstance(exc, WorkbookError) else {
            "code": "FILE_ERROR", "detail": "Cannot access workbook. Check paths and permissions inside SHOPEEAM_WORKDIR."}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(body))],
                              structured_content=body, is_error=True)


@server.tool(annotations=READ_ONLY)
def inspect_template(template_path: str) -> dict[str, Any]:
    """Read columns, constraints and options of the verified Shopee basic template."""
    return answer(lambda: BasicWorkbook(WorkDir().read(template_path)).inspect())


@server.tool(annotations=READ_ONLY)
def validate_rows(rows: list[dict[str, Any]], template_path: str | None = None) -> dict[str, Any]:
    """With template_path validate Excel column rows; otherwise validate draft-v1 products."""
    return answer(lambda: BasicWorkbook(WorkDir().read(template_path)).validate(rows)) if template_path else validate(rows)


@server.tool(annotations=LOCAL_WRITE)
def build_listings(rows: list[dict[str, Any]], template_path: str | None = None,
                   output_path: str | None = None, overwrite: bool = False) -> dict[str, Any]:
    """Preview draft-v1 products, or map to the basic template and optionally write XLSX."""
    def run():
        if not template_path:
            if output_path:
                raise WorkbookError("TEMPLATE_REQUIRED", "Pass template_path to generate an XLSX.")
            return build(rows)
        mapped, result = workbook_rows(rows)
        if mapped is None:
            return result
        workbook = BasicWorkbook(WorkDir().read(template_path))
        result.update(workbook.validate(mapped))
        if not result["ok"]:
            return result
        if output_path:
            result.update(_fill(template_path, output_path, mapped, overwrite, workbook))
        else:
            result.update({"rows": mapped, "mode": "preview", "row_count": len(mapped)})
        return result
    return answer(run)


def _fill(template_path, output_path, rows, overwrite, workbook=None):
    work = WorkDir()
    workbook = workbook or BasicWorkbook(work.read(template_path))
    raw, result = workbook.fill(rows)
    if raw is None:
        return result
    path = work.write(template_path, output_path, raw, overwrite)
    return {**result, "output_path": path, "sha256": hashlib.sha256(raw).hexdigest(),
            "template_sha256": workbook.sha256, "row_count": len(rows),
            "mode": "workbook", "ready_for_upload": False}


@server.tool(annotations=LOCAL_WRITE)
def fill_workbook(template_path: str, output_path: str, rows: list[dict[str, Any]],
                  overwrite: bool = False) -> dict[str, Any]:
    """Write column/value rows to a new local XLSX, preserving the empty template."""
    return answer(lambda: _fill(template_path, output_path, rows, overwrite))


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
