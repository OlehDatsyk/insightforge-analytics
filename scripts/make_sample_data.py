"""Creates the synthetic demo files in sample-data/. No real company or customer is behind them.

Run it with the backend's Python (needs openpyxl): python scripts/make_sample_data.py
"""

import csv
import datetime as dt
import math
import random
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).resolve().parents[1] / "sample-data"
PRODUCTS = {
    "Desk Lamp": ("Lighting", 39.90, 1.0), "Floor Lamp": ("Lighting", 119.00, 0.45),
    "Office Chair": ("Furniture", 189.00, 0.7), "Standing Desk": ("Furniture", 429.00, 0.35),
    "Bookshelf": ("Furniture", 99.50, 0.5), "Notebook Set": ("Supplies", 14.90, 1.8),
    "Pen Pack": ("Supplies", 8.50, 2.0), "Monitor Arm": ("Accessories", 74.90, 0.6),
    "Cable Box": ("Accessories", 24.90, 0.9),
}  # fmt: skip
REGIONS = {"North": 1.0, "South": 0.8, "East": 0.65, "West": 1.25}
CHANNELS = {"Online": 0.6, "Store": 0.3, "Partner": 0.1}
HEADER = [
    "Order ID", "Order Date", "Region", "Channel", "Product", "Category", "Units", "Unit Price", "Discount %",
    "Revenue", "Cost", "Customer Rating",
]  # fmt: skip


def rows() -> list[list[object]]:
    rng = random.Random(20260101)  # noqa: S311 - generated example data
    result: list[list[object]] = []
    day, number = dt.date(2023, 1, 1), 100_001
    while day <= dt.date(2025, 12, 31):
        months = (day.year - 2023) * 12 + day.month - 1
        season = 1 + 0.35 * math.cos((day.month - 11.5) / 12 * 2 * math.pi)
        demand = 4.2 * (1 + 0.012 * months) * season * (0.7 if day.weekday() >= 5 else 1.1)
        if day.year == 2025 and day.month == 7:
            demand *= 0.35  # a deliberately unusual month
        for _ in range(int(demand + rng.random())):
            product = rng.choices(list(PRODUCTS), [p[2] for p in PRODUCTS.values()])[0]
            category, price, _weight = PRODUCTS[product]
            region = rng.choices(list(REGIONS), list(REGIONS.values()))[0]
            channel = rng.choices(list(CHANNELS), list(CHANNELS.values()))[0]
            units = 1 + int(rng.expovariate(0.6 if price < 50 else 1.6))
            discount = rng.choice([0, 0, 0, 5, 10, 15])
            revenue = round(units * price * (100 - discount) / 100, 2)
            cost = round(units * price * rng.uniform(0.52, 0.66), 2)
            rating = None if rng.random() < 0.12 else max(1, min(5, round(rng.gauss(4.1, 0.8))))
            result.append(
                [number, day, region, channel, product, category, units, price, discount, revenue, cost, rating]
            )
            number += 1
        day += dt.timedelta(days=1)
    result += [list(result[i]) for i in (120, 870, 1500)]  # three repeated rows for the quality check
    return result


def main() -> None:
    OUT.mkdir(exist_ok=True)
    data = rows()
    with (OUT / "demo-retail-sales.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows([["" if v is None else v for v in row] for row in data])
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Orders 2025")
    sheet.append(HEADER)
    for row in data:
        if row[1].year == 2025:  # type: ignore[attr-defined]
            sheet.append(row)
    notes = book.create_sheet("About")
    notes.append(["Note"])
    notes.append(["Synthetic demonstration data. No real company or customer."])
    book.save(OUT / "demo-retail-sales-2025.xlsx")
    print(f"{len(data):,} rows written to {OUT}")


if __name__ == "__main__":
    main()
