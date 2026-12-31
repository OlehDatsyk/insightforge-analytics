"""Turns an uploaded file into rows of text. Nothing inside a file is ever executed.

CSV is decoded and split with Python's csv module. Excel cells are read as stored values by
calamine, a parser without any support for macros, formulas or external links.
"""

import codecs
import csv
import datetime as dt
import io
import itertools
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import python_calamine as calamine

from app.errors import DataError

KINDS = {".csv": "csv", ".xlsx": "xlsx", ".xls": "xls"}
MAX_CELL_CHARS = 32_767
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX_ZIP_ENTRIES = 2_000
_MAX_ZIP_RATIO = 200
_DELIMITERS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "vertical bar"}

csv.field_size_limit(MAX_CELL_CHARS * 8)


@dataclass
class Source:
    """An opened file: `rows` yields lists of cell texts, the first of them the header candidate."""

    rows: Iterator[list[str]]
    info: dict[str, object] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def check_kind(path: Path, filename: str) -> str:
    """Checks the extension and the real content; a browser's MIME type is never trusted."""
    extension = Path(filename.replace("\\", "/")).suffix.lower()
    kind = KINDS.get(extension)
    if kind is None:
        raise DataError("This file type is not supported. Upload a CSV, XLSX or XLS file.", 415)
    size = path.stat().st_size
    if size == 0:
        raise DataError("The file is empty.")
    with path.open("rb") as file:
        head = file.read(4096)
    is_zip, is_ole = head.startswith(b"PK\x03\x04"), head.startswith(_OLE)
    if kind == "xlsx":
        if is_ole:
            raise DataError("This workbook is password-protected or is an old .xls file with a wrong name.")
        if not is_zip:
            raise DataError("The file is not a valid XLSX workbook. It may be damaged or have a wrong name.")
    if kind == "xls" and not is_ole:
        raise DataError("The file is not a valid XLS workbook. It may be damaged or have a wrong name.")
    if kind == "csv":
        utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
        if is_zip or is_ole or head.startswith((b"%PDF", b"\x1f\x8b", b"\x89PNG", b"MZ")):
            raise DataError("The file is named .csv but contains another file type.")
        if b"\x00" in head and not utf16:
            raise DataError("The file contains binary data and is not a text CSV file.")
    return kind


# ---------------------------------------------------------------- CSV


def _encoding(path: Path) -> tuple[str, bool]:
    """Returns the encoding and whether it was guessed."""
    with path.open("rb") as file:
        head = file.read(4)
        if head.startswith(b"\xef\xbb\xbf"):
            return "utf-8-sig", False
        if head.startswith((b"\xff\xfe", b"\xfe\xff")):
            return "utf-16", False
        file.seek(0)
        decoder = codecs.getincrementaldecoder("utf-8")()
        try:
            while data := file.read(1 << 20):
                decoder.decode(data)
            decoder.decode(b"", final=True)
            return "utf-8", False
        except UnicodeDecodeError:
            pass
        file.seek(0)
        sample = file.read(200_000)
    return guess_code_page(sample), True


def guess_code_page(sample: bytes) -> str:
    """For files saved by older Windows programs. Such files do not say which alphabet they use."""
    high = [i for i, byte in enumerate(sample) if byte >= 0x80]
    if not high:
        return "cp1252"
    # In Cyrillic words the letters above 0x80 follow each other; accented Latin letters stand alone.
    pairs = sum(1 for a, b in itertools.pairwise(high) if b == a + 1)
    if pairs > len(high) * 0.4:
        lower_1251 = sum(1 for i in high if sample[i] >= 0xE0)
        lower_koi8 = sum(1 for i in high if 0xC0 <= sample[i] < 0xE0)
        return "cp1251" if lower_1251 >= lower_koi8 else "koi8-r"
    # These bytes are Polish, Czech or Hungarian letters in cp1250, but symbols or rare letters in cp1252.
    central = sum(1 for i in high if sample[i] in b"\x9a\x9c\x9e\x9f\xb3\xb9\xbe\xbf" and sample[i - 1 : i].isalpha())
    return "cp1250" if central > len(high) * 0.05 else "cp1252"


def _delimiter(sample: str) -> str:
    """Picks the separator that splits the first lines most consistently."""
    best, best_score = ",", 0.0
    for delimiter in _DELIMITERS:
        rows = [r for r in itertools.islice(csv.reader(io.StringIO(sample), delimiter=delimiter), 50) if r]
        rows = rows[:-1] if len(rows) > 2 else rows  # the sample may end in the middle of a line
        widths = [len(r) for r in rows]
        if not widths or max(widths) < 2:
            continue
        common = max(set(widths), key=widths.count)
        if common < 2:
            continue
        score = widths.count(common) / len(widths) + min(common, 50) / 1000
        if score > best_score:
            best, best_score = delimiter, score
    return best


def _open_csv(path: Path, chosen: str | None) -> Source:
    encoding, guessed = (chosen, False) if chosen else _encoding(path)
    with path.open("r", encoding=encoding, errors="replace", newline="") as file:
        delimiter = _delimiter(file.read(64_000))
    source = Source(rows=iter(()), info={"encoding": encoding, "delimiter": _DELIMITERS[delimiter]}, warnings=[])
    if guessed:
        source.warnings.append(
            f"The file is not UTF-8. It was read as {encoding}. If letters look wrong, choose another encoding."
        )

    def rows() -> Iterator[list[str]]:
        replaced = 0
        with path.open("r", encoding=encoding, errors="replace", newline="") as file:
            reader = csv.reader((line.replace("\x00", "") for line in file), delimiter=delimiter)
            try:
                for row in reader:
                    if any("�" in cell for cell in row):
                        replaced += 1
                    yield row
            except csv.Error as error:
                raise DataError(
                    f"The CSV file is damaged near line {reader.line_num:,}: {error}. "
                    "A missing closing quote is a common cause."
                ) from None
            except UnicodeError:
                raise DataError(f"The text encoding is damaged near line {reader.line_num:,}.") from None
        if replaced:
            source.warnings.append(f"{replaced:,} rows contain characters that could not be decoded.")

    source.rows = rows()
    return source


# ---------------------------------------------------------------- Excel


def check_archive(path: Path, max_unpacked: int) -> None:
    """Stops ZIP bombs. Entries are really unpacked in small pieces, as declared sizes can lie."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_ZIP_ENTRIES:
                raise DataError("The workbook contains too many internal files.")
            if any(e.flag_bits & 0x1 for e in entries):
                raise DataError("The workbook is encrypted. Remove the password and upload it again.")
            names = {e.filename for e in entries}
            if "[Content_Types].xml" not in names or not any(n.startswith("xl/") for n in names):
                raise DataError("The file is a ZIP archive but not an Excel workbook.")
            total = 0
            with path.open("rb") as raw:
                for entry in entries:
                    unpacked = _unpacked_size(raw, entry, max_unpacked - total)
                    total += unpacked
                    suspicious = unpacked > 10_000_000 and unpacked > entry.compress_size * _MAX_ZIP_RATIO
                    if total > max_unpacked or suspicious:
                        raise DataError("The workbook unpacks to far more data than is allowed.", 413)
                    if unpacked != entry.file_size:
                        raise DataError("The workbook is damaged: its internal sizes do not match.")
    except (zipfile.BadZipFile, zlib.error, OSError, EOFError, ValueError):
        raise DataError("The workbook is damaged and cannot be opened.") from None


def _unpacked_size(raw: io.BufferedReader, entry: zipfile.ZipInfo, limit: int) -> int:
    raw.seek(entry.header_offset)
    header = raw.read(30)
    if len(header) < 30 or header[:4] != b"PK\x03\x04":
        raise zipfile.BadZipFile
    raw.seek(int.from_bytes(header[26:28], "little") + int.from_bytes(header[28:30], "little"), 1)
    if entry.compress_type == zipfile.ZIP_STORED:
        return entry.compress_size
    if entry.compress_type != zipfile.ZIP_DEFLATED:
        raise DataError("The workbook uses an unsupported compression method.")
    unpacker, left, size = zlib.decompressobj(-15), entry.compress_size, 0
    while left > 0 and not unpacker.eof:
        data = raw.read(min(65_536, left))
        if not data:
            raise EOFError
        left -= len(data)
        while data:
            size += len(unpacker.decompress(data, 1 << 20))
            if size > limit:
                return size
            data = unpacker.unconsumed_tail
    return size


def _cell_text(value: object) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        # Excel stores every number as a double; 5.0 is shown as 5. Longer ones keep all digits.
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)
    if isinstance(value, dt.datetime):
        if value.time() == dt.time():
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, calamine.CellError):
        return ""  # #N/A, #DIV/0! and similar: there is no value
    return str(value)


def _open_excel(path: Path, kind: str, sheet: str | None, max_unpacked: int) -> Source:
    if kind == "xlsx":
        check_archive(path, max_unpacked)
    try:
        workbook = calamine.load_workbook(path)
        visible = [
            s.name
            for s in workbook.sheets_metadata
            if s.typ == calamine.SheetTypeEnum.WorkSheet and s.visible == calamine.SheetVisibleEnum.Visible
        ]
        if not visible:
            raise DataError("The workbook has no visible worksheet.")
        if sheet is not None and sheet not in visible:
            raise DataError(f"The workbook has no sheet named “{sheet}”.")
        candidates = [sheet] if sheet is not None else visible
        for name in candidates:
            chosen = workbook.get_sheet_by_name(name)
            if chosen.height:
                break
        else:
            raise DataError("The worksheet is empty." if sheet else "Every worksheet is empty.")
    except calamine.PasswordError:
        raise DataError("The workbook is password-protected. Remove the password and upload it again.") from None
    except (calamine.CalamineError, OSError) as error:
        if isinstance(error, DataError):
            raise
        raise DataError("The workbook is damaged and cannot be read.") from None
    source = Source(rows=iter(()), info={"sheet": chosen.name, "sheets": visible})
    if len(visible) > 1 and sheet is None:
        source.warnings.append(
            f"The workbook has {len(visible)} sheets. “{chosen.name}” was used; you can switch the sheet."
        )

    def rows() -> Iterator[list[str]]:
        for row in chosen.iter_rows():
            yield [_cell_text(value) for value in row]

    source.rows = rows()
    return source


def open_source(path: Path, kind: str, sheet: str | None, encoding: str | None, max_unpacked: int) -> Source:
    if kind == "csv":
        return _open_csv(path, encoding)
    return _open_excel(path, kind, sheet, max_unpacked)
