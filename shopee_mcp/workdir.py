"""MCP files are confined to SHOPEEAM_WORKDIR; no seller state is retained."""
import os
import tempfile
from pathlib import Path

from .workbook import MAX_BYTES, WorkbookError


class WorkDir:
    def __init__(self):
        self.root = Path(os.environ.get("SHOPEEAM_WORKDIR") or os.getcwd()).resolve()
        if not self.root.is_dir():
            raise WorkbookError("WORKDIR_MISSING", "SHOPEEAM_WORKDIR must be an existing directory.")

    def resolve(self, path):
        if not isinstance(path, str) or not path.strip():
            raise WorkbookError("INVALID_PATH", "Provide a workbook path.")
        given = Path(path)
        if ".." in given.parts or any(":" in part for part in given.parts[1:] if given.drive) or (not given.drive and ":" in path):
            raise WorkbookError("PATH_OUTSIDE_WORKDIR", "Use a path inside SHOPEEAM_WORKDIR.")
        resolved = (given if given.is_absolute() else self.root / given).resolve()
        if not resolved.is_relative_to(self.root):
            raise WorkbookError("PATH_OUTSIDE_WORKDIR", "Use a path inside SHOPEEAM_WORKDIR.")
        if resolved.suffix.lower() != ".xlsx":
            raise WorkbookError("INVALID_PATH", "Workbook paths must end in .xlsx.")
        return resolved

    def read(self, path):
        real = self.resolve(path)
        with real.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise WorkbookError("FILE_TOO_LARGE", "Template exceeds 16 MB.")
        return raw

    def write(self, template_path, output_path, raw, overwrite=False):
        source, target = self.resolve(template_path), self.resolve(output_path)
        if source == target or (target.exists() and os.path.samefile(source, target)):
            raise WorkbookError("TEMPLATE_OVERWRITE", "Choose an output different from the source template.")
        if target.exists() and not overwrite:
            raise WorkbookError("OUTPUT_EXISTS", "Output exists; choose another path or set overwrite=true.")
        if not target.parent.is_dir():
            raise WorkbookError("OUTPUT_FOLDER_MISSING", "The output directory must already exist.")
        descriptor, temporary = tempfile.mkstemp(prefix=".shopee-", suffix=".xlsx", dir=target.parent)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(raw)
            if overwrite:
                os.replace(temporary, target)
            else:
                try:
                    os.link(temporary, target)
                except FileExistsError as exc:
                    raise WorkbookError("OUTPUT_EXISTS", "Output already exists.") from exc
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return target.relative_to(self.root).as_posix()
