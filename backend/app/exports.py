"""CSV files that are safe to open in a spreadsheet program."""

import csv
import io
import re
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import quote

from fastapi.responses import StreamingResponse

_NUMBER = re.compile(r"[+-]?\d+([.,]\d+)?")


def safe_cell(value: Any) -> Any:
    """Excel would run text that starts like a formula. A leading apostrophe turns it into plain text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠"):
        return value if _NUMBER.fullmatch(value) else f"'{value}"
    return "" if value is None else value


def csv_lines(header: Iterable[Any], rows: Iterable[Iterable[Any]]) -> Iterator[str]:
    out = io.StringIO()
    writer = csv.writer(out)
    out.write("\ufeff")  # tells Excel that the file is UTF-8
    writer.writerow([safe_cell(h) for h in header])
    for index, row in enumerate(rows, start=1):
        writer.writerow([safe_cell(v) for v in row])
        if index % 1000 == 0:
            yield out.getvalue()
            out.seek(0)
            out.truncate()
    yield out.getvalue()


def attachment(name: str, extension: str) -> dict[str, str]:
    """A download header; the name cannot break out of it or contain a path."""
    base = re.sub(r"[^\w\- ]+", "_", name).strip(" _.")[:80] or "export"
    ascii_name = base.encode("ascii", "replace").decode().replace("?", "_")
    return {
        "Content-Disposition": f'attachment; filename="{ascii_name}.{extension}"; '
        f"filename*=UTF-8''{quote(f'{base}.{extension}')}",
        "Cache-Control": "private, no-store",
    }


def csv_response(name: str, header: Iterable[Any], rows: Iterable[Iterable[Any]]) -> StreamingResponse:
    return StreamingResponse(
        csv_lines(header, rows), media_type="text/csv; charset=utf-8", headers=attachment(name, "csv")
    )
