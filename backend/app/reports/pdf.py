"""Draws a report snapshot as a PDF. Charts are vector graphics made from the stored values."""

import datetime as dt
import io
import math
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONTS = Path(__file__).parent / "fonts"
INK, MUTED, GRID, AXIS = (colors.HexColor(c) for c in ("#191919", "#666666", "#e7e7e7", "#c2c2c2"))
# The same colours in the same order as in the web app (frontend/src/charts/theme.ts).
SERIES = [
    colors.HexColor(c) for c in ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
]
CRITICAL = colors.HexColor("#dc3c3d")
WIDTH = A4[0] - 40 * mm - 12  # the page frame has a padding of 6 points on each side


@lru_cache
def _styles() -> dict[str, ParagraphStyle]:
    pdfmetrics.registerFont(TTFont("Sans", FONTS / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("Sans-Bold", FONTS / "DejaVuSans-Bold.ttf"))
    pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")
    body = ParagraphStyle("body", fontName="Sans", fontSize=9, leading=13.5, textColor=INK)
    styles = {
        "body": body,
        "title": ParagraphStyle("title", body, fontName="Sans-Bold", fontSize=20, leading=25, spaceAfter=4),
        "h2": ParagraphStyle("h2", body, fontName="Sans-Bold", fontSize=12.5, leading=17, spaceBefore=16, spaceAfter=5),
        "h3": ParagraphStyle("h3", body, fontName="Sans-Bold", fontSize=9.5, leading=13, spaceBefore=6, spaceAfter=3),
        "muted": ParagraphStyle("muted", body, fontSize=8, leading=11.5, textColor=MUTED),
        "cell": ParagraphStyle("cell", body, fontSize=7.5, leading=10),
        "right": ParagraphStyle("right", body, fontSize=7.5, leading=10, alignment=TA_RIGHT),
        "head": ParagraphStyle("head", body, fontName="Sans-Bold", fontSize=7.5, leading=10, textColor=MUTED),
        "head_right": ParagraphStyle(
            "head_right", body, fontName="Sans-Bold", fontSize=7.5, leading=10, textColor=MUTED, alignment=TA_RIGHT
        ),
        "value": ParagraphStyle("value", body, fontName="Sans-Bold", fontSize=13, leading=17),
    }
    for name in ("cell", "right", "head", "head_right"):
        styles[f"{name}_small"] = ParagraphStyle(f"{name}_small", styles[name], fontSize=6.3, leading=8.5)
    return styles


def text(value: Any) -> str:
    """User data is escaped, as ReportLab paragraphs understand markup."""
    return escape("".join(c for c in str(value) if c.isprintable() or c in " \n"))


def number(value: Any, kind: str = "number") -> str:
    if value is None:
        return "–"
    if isinstance(value, bool | str):
        return str(value)
    if kind == "percent":
        return f"{value:,.1f}%"
    if float(value).is_integer() and abs(value) < 1e15:
        return f"{int(value):,}"
    if abs(value) >= 1e15 or 0 < abs(value) < 0.01:
        return f"{value:.3g}"
    return f"{value:,.2f}"


def compact(value: float) -> str:
    for size, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size and (size > 1e3 or abs(value) >= 1e4):
            return f"{value / size:.3g}{unit}"
    return f"{value:,.6g}"


def render_pdf(content: dict[str, Any]) -> bytes:
    st = _styles()
    about = content["dataset"]
    created = dt.datetime.fromisoformat(content["created_at"])
    story: list[Any] = [Paragraph(text(content["title"]), st["title"])]
    line = f"{about['name']} · {about['rows']:,} rows · created {created.day} {created:%B %Y, %H:%M} UTC"
    story.append(Paragraph(text(line), st["muted"]))
    if about["is_demo"]:
        story.append(Paragraph("<b>Demonstration data:</b> generated, not from a real company.", st["muted"]))
    if content["filters"]:
        story.append(Paragraph(f"<b>Filters:</b> {text(content['filters'])}", st["muted"]))

    label = " (written by AI from the calculated results)" if content["summary"]["by_ai"] else ""
    story += [Paragraph("Executive summary", st["h2"]), Paragraph(text(content["summary"]["text"]), st["body"])]
    if label:
        story.append(Paragraph(text(label.strip(" ()")).capitalize() + ".", st["muted"]))
    if content["ai"] and (content["ai"]["interpretations"] or content["ai"]["recommendations"]):
        for key, title in (("interpretations", "Possible interpretations"), ("recommendations", "Recommendations")):
            if content["ai"][key]:
                story.append(Paragraph(title, st["h3"]))
                story += _bullets(content["ai"][key])
        story.append(
            Paragraph(f"Generated by AI ({text(content['ai']['source'])}). Check before you rely on it.", st["muted"])
        )

    for result in content["results"]:
        story += _result(result)
    for chart in content["charts"]:
        story += _chart_block(chart["name"], chart["data"], "h2")
    story.append(Paragraph("Dataset", st["h2"]))
    if about["description"]:
        story.append(Paragraph(text(about["description"]), st["body"]))
    story.append(
        _table(
            [
                {"key": "name", "label": "Column", "kind": "text"}, {"key": "type", "label": "Type", "kind": "text"},
                {"key": "missing", "label": "Missing", "kind": "integer"},
                {"key": "distinct", "label": "Distinct values", "kind": "integer"},
            ],
            content["columns"][:60],
        )
    )  # fmt: skip
    if content["limitations"]:
        story.append(Paragraph("Limitations", st["h2"]))
        story += _bullets(content["limitations"])

    out = io.BytesIO()
    document = SimpleDocTemplate(
        out, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
        title=content["title"], author="InsightForge AI", creator="InsightForge AI",
    )  # fmt: skip

    def footer(canvas: Any, doc: Any) -> None:
        canvas.setFont("Sans", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, "InsightForge AI")
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Page {doc.page}")

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def _bullets(items: list[str]) -> list[Any]:
    st = _styles()
    style = ParagraphStyle("bullet", st["body"], leftIndent=10, bulletIndent=0, spaceAfter=2)
    return [Paragraph(text(item), style, bulletText="•") for item in items]


def _result(result: dict[str, Any]) -> list[Any]:
    st = _styles()
    story: list[Any] = [Paragraph(text(result["title"]), st["h2"])]
    if result["facts"]:
        story.append(_facts(result["facts"]))
    story += _bullets(result["observations"])
    head = [KeepTogether(story)]
    if result["chart_data"] and result["chart_data"]["type"] != "kpi":
        head += _chart_block(None, result["chart_data"], "h3")
    for table in (result["table"], result.get("extra_table")):
        if table and table["rows"]:
            if table.get("title"):
                head.append(Paragraph(text(table["title"]), st["h3"]))
            head += [Spacer(1, 5), _table(table["columns"], table["rows"][:25])]
            if len(table["rows"]) > 25:
                head.append(Paragraph(f"First 25 of {len(table['rows']):,} rows. The CSV export has all.", st["muted"]))
    if result["method"]:
        head.append(Paragraph(text(f"Method: {result['method']}"), st["muted"]))
    return head


def _facts(facts: list[dict[str, Any]]) -> Table:
    st = _styles()
    cells = [
        [Paragraph(text(f["label"]), st["muted"]), Paragraph(text(number(f["value"], f["kind"])), st["value"])]
        for f in facts[:8]
    ]
    rows = [cells[i : i + 4] for i in range(0, len(cells), 4)]
    rows = [row + [""] * (4 - len(row)) for row in rows]  # type: ignore[list-item]
    grid = Table(rows, colWidths=[WIDTH / 4] * 4, hAlign="LEFT")
    grid.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return grid


def _table(columns: list[dict[str, str]], rows: list[dict[str, Any]]) -> Table:
    st = _styles()
    columns = columns[:10]
    wide = len(columns) > 7
    suffix = "_small" if wide else ""
    texts = [c["kind"] == "text" for c in columns]
    head = [
        Paragraph(text(c["label"]), st[("head" if is_text else "head_right") + suffix])
        for c, is_text in zip(columns, texts, strict=True)
    ]
    body = [
        [
            Paragraph(
                text(str(number(row.get(c["key"]), c["kind"]))[:300]), st[("cell" if is_text else "right") + suffix]
            )
            for c, is_text in zip(columns, texts, strict=True)
        ]
        for row in rows
    ]
    weights = [(1.3 if wide else 1.6) if is_text else 1 for is_text in texts]
    grid = Table([head, *body], colWidths=[WIDTH * w / sum(weights) for w in weights], repeatRows=1, hAlign="LEFT")
    grid.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, AXIS), ("LINEBELOW", (0, 1), (-1, -1), 0.4, GRID),
                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
            ]
        )
    )  # fmt: skip
    return grid


# ---------------------------------------------------------------- charts


def _chart_block(name: str | None, data: dict[str, Any], style: str) -> list[Any]:
    st = _styles()
    parts: list[Any] = [Paragraph(text(name), st[style])] if name else [Spacer(1, 6)]
    if data["type"] == "kpi" and data["kpi"]:
        kpi = data["kpi"]
        facts = [
            {
                "label": f"{kpi['label']}{', ' + kpi['period'] if 'period' in kpi else ''}",
                "value": kpi["value"],
                "kind": kpi["kind"],
            }
        ]
        if kpi.get("change_percent") is not None:
            facts.append(
                {"label": f"Change since {kpi['previous_period']}", "value": kpi["change_percent"], "kind": "percent"}
            )
        parts.append(_facts(facts))
    elif data["type"] == "table":
        parts.append(_table(data["columns"], data["rows"][:25]))
    elif data["rows"]:
        if len(data["series"]) > 1:
            parts.append(_legend(data["series"]))
        parts.append(_draw(data))
    if data.get("notes"):
        parts.append(Paragraph(text(" ".join(data["notes"])), st["muted"]))
    return [KeepTogether(parts)]


def _legend(series: list[dict[str, str]]) -> Paragraph:
    items = [
        f'<font color="{SERIES[i % 8].hexval().replace("0x", "#")}">■</font> {text(s["label"])}'
        for i, s in enumerate(series)
    ]
    return Paragraph("   ".join(items), _styles()["muted"])


def ticks(low: float, high: float, count: int = 5) -> list[float]:
    if low == high:
        low, high = min(low, 0), max(high, 0) or 1
    raw = (high - low) / count
    size = 10 ** math.floor(math.log10(raw))
    step = next(m * size for m in (1, 2, 2.5, 5, 10) if m * size >= raw)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [round(i * step, 12) for i in range(first, last + 1)]


class _Plot:
    """A drawing with a value axis on the left."""

    def __init__(self, low: float, high: float, height: float = 170, bottom: float = 24):
        self.d = Drawing(WIDTH, height)
        self.marks = ticks(low, high)
        self.left, self.right, self.bottom, self.top = 46.0, WIDTH - 6, bottom, height - 8
        for mark in self.marks:
            y = self.y(mark)
            self.d.add(Line(self.left, y, self.right, y, strokeColor=AXIS if mark == 0 else GRID, strokeWidth=0.6))
            self.label(self.left - 5, y - 2.5, compact(mark), "end")

    def y(self, value: float) -> float:
        low, high = self.marks[0], self.marks[-1]
        return float(self.bottom + (value - low) / (high - low) * (self.top - self.bottom))

    def label(self, x: float, y: float, value: str, anchor: str = "middle") -> None:
        self.d.add(String(x, y, value, fontName="Sans", fontSize=6.5, fillColor=MUTED, textAnchor=anchor))

    def x_labels(self, labels: list[str], places: list[float]) -> None:
        widest = max(pdfmetrics.stringWidth(v, "Sans", 6.5) for v in labels) + 8
        gap = (places[-1] - places[0]) / max(len(places) - 1, 1)
        every = max(1, math.ceil(widest / gap)) if gap else 1
        for i in range(0, len(labels), every):
            half = pdfmetrics.stringWidth(labels[i], "Sans", 6.5) / 2
            self.label(min(max(places[i], half), WIDTH - half), self.bottom - 12, labels[i])


def _draw(data: dict[str, Any]) -> Drawing:
    kind = data["type"]
    if kind == "pie":
        return _bars_horizontal(data, share=True)
    if kind == "bar" and data["x"]["kind"] == "category" and len(data["series"]) == 1:
        return _bars_horizontal(data)
    if kind == "scatter":
        return _scatter(data)
    if kind in ("bar", "histogram"):
        return _columns(data)
    return _lines(data)


def _shorten(value: str, width: float) -> str:
    while pdfmetrics.stringWidth(value, "Sans", 7) > width and len(value) > 2:
        value = value[:-2].rstrip("…") + "…"
    return value


def _bars_horizontal(data: dict[str, Any], share: bool = False) -> Drawing:
    rows = data["rows"][:25]
    key = data["series"][0]["key"]
    values = [r[key] or 0 for r in rows]
    low, high = min(0, *values), max(0, *values)
    span = (high - low) or 1
    row_height, label_width = 16, 130.0
    d = Drawing(WIDTH, row_height * len(rows) + 6)
    room = WIDTH - label_width - 90
    zero = label_width - low / span * room
    for i, (row, value) in enumerate(zip(rows, values, strict=True)):
        y = d.height - 4 - (i + 1) * row_height
        name = _shorten(str(row["label"]), label_width - 10)
        d.add(String(label_width - 8, y + 4, name, fontName="Sans", fontSize=7, fillColor=INK, textAnchor="end"))
        size = abs(value) / span * room
        d.add(Rect(zero if value >= 0 else zero - size, y + 1.5, size, 10, fillColor=SERIES[0], strokeColor=None))
        shown = number(row[key], data["series"][0]["kind"])
        if share and row.get("share") is not None:
            shown += f" ({row['share']:.1f}%)"
        d.add(String(zero + (size if value >= 0 else 0) + 5, y + 4, shown, fontName="Sans", fontSize=7, fillColor=INK))
    d.add(Line(zero, 2, zero, d.height - 4, strokeColor=AXIS, strokeWidth=0.6))
    return d


def _columns(data: dict[str, Any]) -> Drawing:
    rows, series = data["rows"], data["series"]
    stacked = len(series) > 1 and data.get("stacked") and data["type"] == "bar"
    if stacked:
        tops = [sum(max(r[s["key"]] or 0, 0) for s in series) for r in rows]
        lows = [sum(min(r[s["key"]] or 0, 0) for s in series) for r in rows]
    else:
        tops = [max(r[s["key"]] or 0 for s in series) for r in rows]
        lows = [min(r[s["key"]] or 0 for s in series) for r in rows]
    plot = _Plot(min(0, *lows), max(0, *tops))
    band = (plot.right - plot.left) / len(rows)
    thick = min(band * 0.8, 24 if data["type"] == "bar" else band - 1)
    places = [plot.left + band * (i + 0.5) for i in range(len(rows))]
    for row, center in zip(rows, places, strict=True):
        up = down = 0.0
        for j, s in enumerate(series):
            value = row[s["key"]]
            if not value:
                continue
            if stacked:
                start = up if value > 0 else down
                up, down = (up + value, down) if value > 0 else (up, down + value)
                x, width = center - thick / 2, thick
            else:
                start, width = 0.0, thick / len(series)
                x = center - thick / 2 + j * width
            bottom, top = sorted((plot.y(start), plot.y(start + value)))
            gap = 0.6 if stacked or len(series) > 1 else 0
            plot.d.add(
                Rect(
                    x,
                    bottom + gap / 2,
                    max(width - gap, 0.3),
                    max(top - bottom - gap, 0.3),
                    fillColor=SERIES[j % 8],
                    strokeColor=None,
                )
            )
    plot.x_labels([str(r["label"]) for r in rows], places)
    return plot.d


def _lines(data: dict[str, Any]) -> Drawing:
    rows, series = data["rows"], data["series"]
    stacked = data["type"] == "area" and len(series) > 1 and data.get("stacked")
    levels = [[r.get(s["key"]) for s in series] for r in rows]
    if stacked:
        for level in levels:
            total = 0.0
            for j, value in enumerate(level):
                total += value or 0
                level[j] = total
    values = [v for level in levels for v in level if v is not None]
    values += [r[k] for r in rows for k in ("low", "high") if r.get(k) is not None]
    if data["type"] == "area":
        values.append(0)
    if not values:
        return Drawing(WIDTH, 1)
    plot = _Plot(min(values), max(values))
    gap = (plot.right - plot.left) / max(len(rows) - 1, 1)
    places = [plot.left + gap * i for i in range(len(rows))]
    band = [(x, r) for x, r in zip(places, rows, strict=True) if r.get("low") is not None]
    if band:
        edge = [c for x, r in band for c in (x, plot.y(r["high"]))] + [
            c for x, r in reversed(band) for c in (x, plot.y(r["low"]))
        ]
        plot.d.add(Polygon(edge, fillColor=colors.Color(0.96, 0.45, 0.19, 0.18), strokeColor=None))
    for j in reversed(range(len(series))):
        parts: list[list[tuple[float, float]]] = [[]]
        for x, level in zip(places, levels, strict=True):
            if level[j] is None:
                parts.append([])
            else:
                parts[-1].append((x, plot.y(level[j])))
        for part in parts:
            points = [c for point in part for c in point]
            if data["type"] == "area" and len(part) > 1:
                base = plot.y(0)
                color = SERIES[j % 8].clone(alpha=1 if stacked else 0.15)
                plot.d.add(Polygon([part[0][0], base, *points, part[-1][0], base], fillColor=color, strokeColor=None))
            if len(part) > 1:
                plot.d.add(PolyLine(points, strokeColor=SERIES[j % 8], strokeWidth=1.4, strokeLineJoin=1))
            elif part:
                plot.d.add(Circle(*part[0], 1.6, fillColor=SERIES[j % 8], strokeColor=None))
    for x, row, level in zip(places, rows, levels, strict=True):
        if row.get("x") in data.get("marks", []) and level[0] is not None:
            plot.d.add(Circle(x, plot.y(level[0]), 3, fillColor=CRITICAL, strokeColor=colors.white, strokeWidth=1))
    plot.x_labels([str(r["label"]) for r in rows], places)
    return plot.d


def _scatter(data: dict[str, Any]) -> Drawing:
    rows = data["rows"]
    xs, ys = [r["x"] for r in rows], [r["y"] for r in rows]
    plot = _Plot(min(ys), max(ys), bottom=32)
    marks = ticks(min(xs), max(xs))

    def place(x: float) -> float:
        return float(plot.left + (x - marks[0]) / (marks[-1] - marks[0]) * (plot.right - plot.left))

    keys = [s["key"] for s in data["series"]]
    for row in rows:
        color = SERIES[keys.index(row["series"]) % 8].clone(alpha=0.55)
        plot.d.add(Circle(place(row["x"]), plot.y(row["y"]), 1.7, fillColor=color, strokeColor=None))
    plot.x_labels([compact(m) for m in marks], [place(m) for m in marks])
    plot.label((plot.left + plot.right) / 2, 4, str(data["x"]["label"]))
    return plot.d
