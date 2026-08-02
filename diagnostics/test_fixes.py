"""
Quick smoke-test for the three critical helper functions that were fixed.
Run from the project root:
    .venv/Scripts/python.exe test_fixes.py
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scraper", "src"))

from parser.extractor import parse_price, clean_date_string, _detect_columns

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"

def check(label, got, expected):
    ok = got == expected
    print(f"  [{PASS if ok else FAIL}] {label}")
    if not ok:
        print(f"         got:      {got!r}")
        print(f"         expected: {expected!r}")
    return ok

errors = 0

print("\n=== parse_price ===")
cases = [
    ("Rs. 40",          40),
    ("Rs.40",           40),
    ("Rs. 40/Kg",       40),
    ("Rs. 1,234",       1234),
    ("40/Kg",           40),
    ("1234",            1234),
    ("0",               0),
    ("",                None),
    (None,              None),
]
for raw, expected in cases:
    errors += not check(repr(raw), parse_price(raw), expected)

print("\n=== clean_date_string ===")
date_cases = [
    ("25-07-2026",  "2026-07-25"),
    ("25/07/2026",  "2026-07-25"),
    ("2026-07-25",  "2026-07-25"),
    ("",            None),
    (None,          None),
]
for raw, expected in date_cases:
    errors += not check(repr(raw), clean_date_string(raw), expected)

print("\n=== _detect_columns  (NEW  5-col detail table) ===")
# Live diagnostic: ['City', 'Category', 'Date', 'Price', 'Units']
date_i, price_i, unit_i = _detect_columns(["City", "Category", "Date", "Price", "Units"])
errors += not check("date_idx  = 2", date_i, 2)
errors += not check("price_idx = 3", price_i, 3)
errors += not check("unit_idx  = 4", unit_i, 4)

print("\n=== _detect_columns  (OLD  2-col detail table) ===")
# Old format: ['Date', 'Price/Units']
date_i, price_i, unit_i = _detect_columns(["Date", "Price/Units"])
errors += not check("date_idx  = 0", date_i, 0)
errors += not check("price_idx = 1", price_i, 1)

print("\n=== _detect_columns  (6-col listing table) ===")
# ['Category', 'District', 'City', 'Date', 'Price', 'Units']
date_i, price_i, unit_i = _detect_columns(["Category", "District", "City", "Date", "Price", "Units"])
errors += not check("date_idx  = 3", date_i, 3)
errors += not check("price_idx = 4", price_i, 4)
errors += not check("unit_idx  = 5", unit_i, 5)

print(f"\n{'All tests passed!' if not errors else f'{errors} test(s) FAILED'}\n")
sys.exit(errors)
