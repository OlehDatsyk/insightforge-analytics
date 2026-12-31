"""Reading CSV and Excel files, including damaged and hostile ones."""

import io
import struct
import time
import zipfile
import zlib
from typing import Any

import openpyxl
import pytest
import xlwt

from app.datasets import readers
from app.errors import DataError
from tests.helpers import SAMPLES, load, load_file


def types(result: Any) -> dict[str, str]:
    return {c["name"]: c["dtype"] for c in result.columns}


def workbook(rows: list[list[Any]], **more: list[list[Any]]) -> bytes:
    book = openpyxl.Workbook()
    book.active.title = "Data"
    for sheet, content in ({"Data": rows} | more).items():
        target = book["Data"] if sheet == "Data" else book.create_sheet(sheet)
        for row in content:
            target.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ---------------------------------------------------------------- CSV


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("name;value\nA;1,5\nB;2,25\n", ("semicolon", [1.5, 2.25])),
        ("name\tvalue\nA\t1.5\nB\t2.25\n", ("tab", [1.5, 2.25])),
        ("name|value\nA|1.5\nB|2.25\n", ("vertical bar", [1.5, 2.25])),
        ('name,value\n"A, B",1.5\n"say ""hi""",2.25\n', ("comma", [1.5, 2.25])),
        ("name,value\r\nA,1.5\r\nB,2.25\r\n", ("comma", [1.5, 2.25])),
    ],
)
def test_separators(tmp_path, content, expected):
    table, result = load(tmp_path, content)
    assert result.info["delimiter"] == expected[0]
    assert table.scan().collect()["c1"].to_list() == expected[1]


WORDS = {
    "cp1252": ["Zürich", "Genève", "São Paulo", "Málaga", "Øresund"],
    "cp1250": ["Łódź", "Kraków", "Częstochowa", "Plzeň"],
    "koi8-u": ["Львов", "Одесса", "Харьков"],
}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1251", "koi8-u", "cp1252", "cp1250"])
@pytest.mark.parametrize("repeat", [1, 30])
def test_encodings(tmp_path, encoding, repeat):
    words = WORDS.get(encoding, ["Київ", "Львів", "Запоріжжя"])
    text = "city,visitors\n" + "".join(f"{w},{i}\n" for i, w in enumerate(words * repeat))
    table, result = load(tmp_path, text.encode(encoding))
    assert table.scan().collect()["c0"].to_list()[: len(words)] == words
    assert table.columns[0].name == "city"
    assert any("not UTF-8" in w for w in result.warnings) == encoding.startswith(("cp", "koi"))
    corrected, result = load(tmp_path, text.encode("cp1251", "replace"), encoding="cp1251")
    assert corrected.rows == len(words) * repeat
    assert not any("not UTF-8" in w for w in result.warnings)


def test_uneven_rows_blank_lines_and_column_names(tmp_path):
    table, result = load(tmp_path, "\n\na,A,,a\n1,2\n\n3,4,5,6,7\n  ,,,\n8,9,10,11\n")
    assert [c.name for c in table.columns] == ["a", "A (2)", "Column 3", "a (3)"]
    assert (result.rows, result.missing_cells) == (3, 2)
    text = " ".join(result.warnings)
    for part in ("1 rows had fewer cells", "1 rows had more cells", "Repeated column names", "1 columns had no name"):
        assert part in text


def test_numbers_without_a_header_are_not_lost(tmp_path):
    table, _ = load(tmp_path, "1,2\n3,4\n")
    assert (table.rows, table.columns[0].name) == (2, "Column 1")


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("data.csv", b"", "empty"),
        ("data.csv", b"\n \n\n", "no data"),
        ("data.csv", b"a,b\n", "no data rows"),
        ("data.csv", b"a,b\n\x00\x01\x02\x03", "binary"),
        ("data.csv", b"PK\x03\x04rest", "another file type"),
        ("data.csv", b"MZ\x90\x00", "another file type"),
        ("data.csv", b"%PDF-1.7", "another file type"),
        ("data.xlsx", b"a,b\n1,2\n", "not a valid XLSX"),
        ("data.xlsx", b"PK\x03\x04 but broken", "damaged"),
        ("data.xls", b"a,b\n1,2\n", "not a valid XLS"),
        ("data.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600, "damaged"),
        ("data.exe", b"MZ", "not supported"),
        ("data.xlsm", b"PK\x03\x04", "not supported"),
        ("data.csv.html", b"<script>", "not supported"),
    ],
)
def test_unusable_files_are_refused_with_a_reason(tmp_path, name, content, reason):
    with pytest.raises(DataError) as error:
        load(tmp_path, content, name)
    assert reason in error.value.message


def test_limits(tmp_path):
    with pytest.raises(DataError, match="limit"):
        load(tmp_path, ",".join(f"c{i}" for i in range(51)) + "\n" + ",".join("1" * 51))
    with pytest.raises(DataError, match="more than 100,000 rows"):
        load(tmp_path, "a,b\n" + "1,2\n" * 100_001)


def test_missing_markers_and_mixed_types(tmp_path):
    rows = ["1,yes,2025-01-01", "N/A,no,", "3,,2025-02-30", "x,yes,2025-03-01"] + ["5,no,2025-04-01"] * 60
    table, result = load(tmp_path, "number,flag,day\n" + "\n".join(rows))
    assert types(result) == {"number": "integer", "flag": "boolean", "day": "date"}
    by_name = {c.name: c for c in table.columns}
    assert (by_name["number"].missing, by_name["number"].invalid) == (2, 1)
    assert (by_name["day"].missing, by_name["day"].invalid) == (2, 1)
    assert any("“2025-02-30”" in w for w in result.warnings)


# ---------------------------------------------------------------- Excel


def test_excel_and_csv_give_the_same_result(tmp_path):
    """The workbook holds the 2025 part of the demonstration CSV."""
    csv_table, _ = load_file(tmp_path, SAMPLES / "demo-retail-sales.csv")
    xlsx_table, result = load_file(tmp_path, SAMPLES / "demo-retail-sales-2025.xlsx")
    assert result.info["sheet"] == "Orders 2025"
    assert [(c.name, c.dtype) for c in csv_table.columns] == [(c.name, c.dtype) for c in xlsx_table.columns]
    date = next(c.key for c in csv_table.dates)
    data = csv_table.scan().collect()
    data = data.filter(data[date].dt.year() == 2025)
    assert data.sort(data.columns).equals(xlsx_table.scan().collect().sort(data.columns))


def test_excel_values(tmp_path):
    import datetime as dt

    data = workbook(
        [
            ["day", "at", "n", "amount", "ok", "code", "formula"],
            [dt.date(2025, 1, 2), dt.datetime(2025, 1, 2, 13, 5), 5, 10.25, True, "007", "=1+1"],
            [dt.date(2025, 1, 3), dt.datetime(2025, 1, 3, 13, 5), 6, 0.1, False, "008", '=HYPERLINK("http://x")'],
        ]
    )
    table, result = load(tmp_path, data, "book.xlsx")
    assert types(result) | {"formula": ""} == {
        "day": "date", "at": "datetime", "n": "integer", "amount": "decimal", "ok": "boolean", "code": "text",
        "formula": "",
    }  # fmt: skip
    frame = table.scan().collect()
    assert frame["c5"].to_list() == ["007", "008"]
    assert frame["c6"].null_count() == 2, "formulas are never calculated; only stored results are read"


def test_sheets_can_be_chosen(tmp_path):
    data = workbook([["a"], [1]], Second=[["b"], ["x"], ["y"]])
    first, result = load(tmp_path, data, "book.xlsx")
    assert (first.columns[0].name, result.info["sheets"]) == ("a", ["Data", "Second"])
    assert any("2 sheets" in w for w in result.warnings)
    second, _ = load(tmp_path, data, "book.xlsx", sheet="Second")
    assert (second.columns[0].name, second.rows) == ("b", 2)
    with pytest.raises(DataError, match="no sheet named"):
        load(tmp_path, data, "book.xlsx", sheet="Third")


def test_old_excel_files(tmp_path):
    book = xlwt.Workbook()
    sheet = book.add_sheet("Old")
    for r, row in enumerate([["city", "n"], ["Київ", 1], ["Lviv", 2.5]]):
        for c, value in enumerate(row):
            sheet.write(r, c, value)
    out = io.BytesIO()
    book.save(out)
    table, _ = load(tmp_path, out.getvalue(), "old.xls")
    assert table.scan().collect().rows() == [("Київ", 1.0), ("Lviv", 2.5)]


def repack(data: bytes, **changes: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for entry in old.namelist():
            new.writestr(entry, changes.pop(entry, old.read(entry)))
        for name, content in changes.items():
            new.writestr(name, content)
    return out.getvalue()


def test_zip_bombs_are_stopped_quickly(tmp_path):
    bomb = repack(workbook([["a"], [1]]), **{"xl/media/bomb.bin": b"\x00" * 60_000_000})
    assert len(bomb) < 100_000
    started = time.monotonic()
    with pytest.raises(DataError, match="unpacks to far more"):
        load(tmp_path, bomb, "bomb.xlsx")
    assert time.monotonic() - started < 3


def test_a_zip_with_false_sizes_is_refused(tmp_path):
    """The directory claims 10 bytes, but the entry unpacks to 60 MB."""
    bomb = bytearray(repack(workbook([["a"], [1]]), **{"xl/media/bomb.bin": b"\x00" * 60_000_000}))
    for signature, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        position = -1
        while (position := bomb.find(signature, position + 1)) != -1:
            if struct.unpack_from("<I", bomb, position + offset)[0] == 60_000_000:
                struct.pack_into("<I", bomb, position + offset, 10)
    with pytest.raises(DataError):
        load(tmp_path, bytes(bomb), "bomb.xlsx")


def test_xml_entities_are_not_expanded(tmp_path):
    """The "billion laughs" attack and references to local files."""
    entities = b'<!DOCTYPE x [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;"><!ENTITY f SYSTEM "file:///etc/passwd">]>'
    sheet = (
        b'<?xml version="1.0"?>'
        + entities
        + b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>name</t></is></c></row>'
        b'<row r="2"><c r="A2" t="inlineStr"><is><t>v&f;&b;</t></is></c></row></sheetData></worksheet>'
    )
    data = repack(workbook([["a"], [1]]), **{"xl/worksheets/sheet1.xml": sheet})
    try:
        table, _ = load(tmp_path, data, "xxe.xlsx")
    except DataError:
        return
    assert "root:" not in str(table.scan().collect().rows())
    assert "haha" not in str(table.scan().collect().rows())


def test_encrypted_and_macro_content(tmp_path):
    data = repack(workbook([["a"], [1]]), **{"xl/vbaProject.bin": b"macro code"})
    table, _ = load(tmp_path, data, "macro.xlsx")  # the macro is data that nobody reads
    assert table.rows == 1
    encrypted = bytearray(data)
    position = encrypted.find(b"PK\x01\x02")
    encrypted[position + 8] |= 1
    with pytest.raises(DataError, match="encrypted"):
        load(tmp_path, bytes(encrypted), "locked.xlsx")


def test_other_archives_are_not_workbooks(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("../../evil.txt", "x")
    with pytest.raises(DataError, match="not an Excel workbook"):
        load(tmp_path, out.getvalue(), "archive.xlsx")


def test_damaged_compression_is_reported(tmp_path):
    data = bytearray(workbook([["a"] * 30] + [[i] * 30 for i in range(300)]))
    middle = len(data) // 3
    data[middle : middle + 200] = bytes(200)
    with pytest.raises(DataError):
        load(tmp_path, bytes(data), "damaged.xlsx")
    assert zlib and readers
