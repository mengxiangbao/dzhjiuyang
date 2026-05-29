import sys, re
sys.stdout.reconfigure(encoding='utf-8')

def patch_file(filepath, replacements):
    """Apply a list of (old, new) replacements to a file."""
    with open(filepath, encoding='utf-8') as f:
        content = f.read()
    changed = False
    for old, new in replacements:
        if old in content:
            content = content.replace(old, new)
            changed = True
        else:
            print(f"  WARN: not found: {old[:60]}...")
    if changed:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"  OK: {filepath}")
    else:
        print(f"  NO CHANGES: {filepath}")

base = r"D:\量化\dzhjiuyang"

# ============================================================
# 1. models.py - rename FactorSnapshot fields
# ============================================================
patch_file(base + r"\dzhjiuyang\models.py", [
    # Field declarations
    ("    a: float\n", "    uzzjd: float\n"),
    ("    a_1: float\n", "    uzzjd_1: float\n"),
    ("    a_2: float\n", "    uzzjd_2: float\n"),
    ("    a_3: float\n", "    uzzjd_3: float\n"),
    ("    a_4: float\n", "    uzzjd_4: float\n"),
    ("    b: float\n", "    uzzjc: float\n"),
    # to_row references
    ('round(self.a, 6)', 'round(self.uzzjd, 6)'),
    ('round(self.a_1, 6)', 'round(self.uzzjd_1, 6)'),
    ('round(self.a_2, 6)', 'round(self.uzzjd_2, 6)'),
    ('round(self.a_3, 6)', 'round(self.uzzjd_3, 6)'),
    ('round(self.a_4, 6)', 'round(self.uzzjd_4, 6)'),
    ('round(self.b, 6)', 'round(self.uzzjc, 6)'),
    # Any remaining self.b not already changed
    ('self.b,', 'self.uzzjc,'),
    ('self.b)', 'self.uzzjc)'),
])
print("--- models.py done ---")

# ============================================================
# 2. factors.py - rename functions, methods, and local vars
# ============================================================
patch_file(base + r"\dzhjiuyang\factors.py", [
    # Method name
    ("def a_value(self,", "def uzzjd_value(self,"),
    # Method call sites within the file
    ("self.a_value(", "self.uzzjd_value("),
    # Local variable a in snapshot
    ("        a = self.a_value(object_code, trade_date)\n", "        uzzjd = self.uzzjd_value(object_code, trade_date)\n"),
    ("        b = calculate_b(a, *a_values)\n", "        uzzjc = calculate_uzzjc(uzzjd, *uzzjd_values)\n"),
    # a_values variable
    ("a_values = [", "uzzjd_values = ["),
    ("*a_values)", "*uzzjd_values)"),
    # a_values index access (a_values[0], etc.) - already handled by rename
    # snapshot return keys
    ("            a=a,\n", "            uzzjd=uzzjd,\n"),
    ("            a_1=a_values[0],\n", "            uzzjd_1=uzzjd_values[0],\n"),
    ("            a_2=a_values[1],\n", "            uzzjd_2=uzzjd_values[1],\n"),
    ("            a_3=a_values[2],\n", "            uzzjd_3=uzzjd_values[2],\n"),
    ("            a_4=a_values[3],\n", "            uzzjd_4=uzzjd_values[3],\n"),
    ("            b=b,\n", "            uzzjc=uzzjc,\n"),
    # passed check in snapshot
    ("            passed=b > threshold_yi if object_type == \"姒傚康鏉垮潡\" else a > threshold_yi,\n",
     "            passed=uzzjc > threshold_yi if object_type == \"姒傚康鏉垮潡\" else uzzjd > threshold_yi,\n"),
    # calculate_b function
    ("def calculate_b(a: float, a_1: float, a_2: float, a_3: float, a_4: float) -> float:\n",
     "def calculate_uzzjc(uzzjd: float, uzzjd_1: float, uzzjd_2: float, uzzjd_3: float, uzzjd_4: float) -> float:\n"),
    ("    return a - 0.618 * a_1 - 0.71 * a_2 - 0.63 * a_3 - 0.38 * a_4\n",
     "    return uzzjd - 0.618 * uzzjd_1 - 0.71 * uzzjd_2 - 0.63 * uzzjd_3 - 0.38 * uzzjd_4\n"),
    # stock_uzzjc: snap.b
    ("    return snap.b\n", "    return snap.uzzjc\n"),
])
print("--- factors.py done ---")

# ============================================================
# 3. selection.py - all snap.a/b/a_1..4 references
# ============================================================
patch_file(base + r"\dzhjiuyang\selection.py", [
    # Import: calculate_b -> calculate_uzzjc
    ("from .factors import FactorEngine, calculate_b, stock_uzzjc",
     "from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc"),
    # snap.b / snap.a / snap.a_1..4 / snap.a > / snap.b >
    ("snap.b > snap.threshold_yi", "snap.uzzjc > snap.threshold_yi"),
    ("item[1].b,", "item[1].uzzjc,"),
    ("snap.a,", "snap.uzzjd,"),
    ("snap.a)", "snap.uzzjd)"),
    ("snap.a ", "snap.uzzjd "),
    ("snap.a_1", "snap.uzzjd_1"),
    ("snap.a_2", "snap.uzzjd_2"),
    ("snap.a_3", "snap.uzzjd_3"),
    ("snap.a_4", "snap.uzzjd_4"),
    ("snap.b", "snap.uzzjc"),
    # FactorSnapshot constructor calls with a= and b=
    ("                a=snap.a,\n", "                uzzjd=snap.uzzjd,\n"),
    ("                a_1=snap.a_1,\n", "                uzzjd_1=snap.uzzjd_1,\n"),
    ("                a_2=snap.a_2,\n", "                uzzjd_2=snap.uzzjd_2,\n"),
    ("                a_3=snap.a_3,\n", "                uzzjd_3=snap.uzzjd_3,\n"),
    ("                a_4=snap.a_4,\n", "                uzzjd_4=snap.uzzjd_4,\n"),
    ("                b=snap.b,\n", "                uzzjc=snap.uzzjc,\n"),
    # passed=snap.a
    ("                passed=snap.a > board_snapshot.threshold_yi,\n",
     "                passed=snap.uzzjd > board_snapshot.threshold_yi,\n"),
    # aggregate_concept_snapshot: a_values, a, b locals
    ("    a_values: dict[date, float] = {}", "    uzzjd_values: dict[date, float] = {}"),
    ("        a_values[item_date] = (coef * record.ddxl + record.ddxb - 0.07 * record.ddxs) * record.amo / 100_000_000.0",
     "        uzzjd_values[item_date] = (coef * record.ddxl + record.ddxb - 0.07 * record.ddxs) * record.amo / 100_000_000.0"),
    ("    a = a_values[trade_date]", "    uzzjd = uzzjd_values[trade_date]"),
    ("    b = calculate_b(a, a_values[prior[0]], a_values[prior[1]], a_values[prior[2]], a_values[prior[3]])",
     "    uzzjc = calculate_uzzjc(uzzjd, uzzjd_values[prior[0]], uzzjd_values[prior[1]], uzzjd_values[prior[2]], uzzjd_values[prior[3]])"),
    # aggregate snapshot return values
    ("        a=a,\n", "        uzzjd=uzzjd,\n"),
    ("        a_1=a_values[prior[0]],\n", "        uzzjd_1=uzzjd_values[prior[0]],\n"),
    ("        a_2=a_values[prior[1]],\n", "        uzzjd_2=uzzjd_values[prior[1]],\n"),
    ("        a_3=a_values[prior[2]],\n", "        uzzjd_3=uzzjd_values[prior[2]],\n"),
    ("        a_4=a_values[prior[3]],\n", "        uzzjd_4=uzzjd_values[prior[3]],\n"),
    ("        b=b,\n", "        uzzjc=uzzjc,\n"),
    # passed in aggregate
    ("        passed=b > threshold_yi,\n", "        passed=uzzjc > threshold_yi,\n"),
    # reverse stock selection  (snap.a access)
])
print("--- selection.py done ---")

# ============================================================
# 4. backtest.py - all snap.a/b references
# ============================================================
patch_file(base + r"\dzhjiuyang\backtest.py", [
    # Import
    ("from .factors import FactorEngine, stock_uzzjc as _stock_uzzjc",
     "from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc as _stock_uzzjc"),
    # snap.a / snap.b / snap.a_1..4
    ("snap.a,", "snap.uzzjd,"),
    ("snap.a ", "snap.uzzjd "),
    ("snap.a)", "snap.uzzjd)"),
    ("snap.a_1", "snap.uzzjd_1"),
    ("snap.a_2", "snap.uzzjd_2"),
    ("snap.a_3", "snap.uzzjd_3"),
    ("snap.a_4", "snap.uzzjd_4"),
    ("snap.b", "snap.uzzjc"),
    # passes_gc1_factor_filter body
    ("return snapshot.a > 0 and uzzjc_1 < 0 and uzzjc_2 < 0 and snapshot.a > abs(uzzjc_1 + uzzjc_2)",
     "return snapshot.uzzjd > 0 and uzzjc_1 < 0 and uzzjc_2 < 0 and snapshot.uzzjd > abs(uzzjc_1 + uzzjc_2)"),
    # build_gc1 threshold
    ("snap.a >= stock_threshold_yi", "snap.uzzjd >= stock_threshold_yi"),
    # item[1].b
    ("item[1].b,", "item[1].uzzjc,"),
    # decorate_stock_snapshot FactorSnapshot constructor
    ("        a=snapshot.a,\n", "        uzzjd=snapshot.uzzjd,\n"),
    ("        a_1=snapshot.a_1,\n", "        uzzjd_1=snapshot.uzzjd_1,\n"),
    ("        a_2=snapshot.a_2,\n", "        uzzjd_2=snapshot.uzzjd_2,\n"),
    ("        a_3=snapshot.a_3,\n", "        uzzjd_3=snapshot.uzzjd_3,\n"),
    ("        a_4=snapshot.a_4,\n", "        uzzjd_4=snapshot.uzzjd_4,\n"),
    ("        b=snapshot.b,\n", "        uzzjc=snapshot.uzzjc,\n"),
    ("        passed=snapshot.a > board_threshold_yi,\n", "        passed=snapshot.uzzjd > board_threshold_yi,\n"),
])
print("--- backtest.py done ---")

# ============================================================
# 5. board_ui.py - all snap.a/b references
# ============================================================
patch_file(base + r"\dzhjiuyang\board_ui.py", [
    # Import
    ("from .factors import FactorEngine, stock_uzzjc as stock_uzzjc_f",
     "from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc as stock_uzzjc_f"),
    # snap.a / snap.b
    ("snap.a,", "snap.uzzjd,"),
    ("snap.a ", "snap.uzzjd "),
    ("snap.a)", "snap.uzzjd)"),
    ("snap.a_1", "snap.uzzjd_1"),
    ("snap.a_2", "snap.uzzjd_2"),
    ("snap.a_3", "snap.uzzjd_3"),
    ("snap.a_4", "snap.uzzjd_4"),
    ("snap.b", "snap.uzzjc"),
    # top_concept_boards: BoardUiRow constructor
    ("            uzzjd=snap.a,\n", "            uzzjd=snap.uzzjd,\n"),
    ("            uzzjc=snap.b,\n", "            uzzjc=snap.uzzjc,\n"),
    # passed checks
    ("passed=snap.b > snap.threshold_yi", "passed=snap.uzzjc > snap.threshold_yi"),
    ("uzzjd_passed=snap.a > snap.market_turnover_yi / 500.0", "uzzjd_passed=snap.uzzjd > snap.market_turnover_yi / 500.0"),
    # filtered_board_stocks BoardUiStockRow
    ("            uzzjd=snap.a,\n", "            uzzjd=snap.uzzjd,\n"),
    ("            uzzjd_1=snap.a_1,\n", "            uzzjd_1=snap.uzzjd_1,\n"),
    ("            uzzjd_2=snap.a_2,\n", "            uzzjd_2=snap.uzzjd_2,\n"),
    ("            uzzjd_3=snap.a_3,\n", "            uzzjd_3=snap.uzzjd_3,\n"),
    ("            uzzjd_4=snap.a_4,\n", "            uzzjd_4=snap.uzzjd_4,\n"),
    ("            uzzjc=snap.b,\n", "            uzzjc=snap.uzzjc,\n"),
    # item[1].b
    ("item[1].b,", "item[1].uzzjc,"),
    # B fallback in row_to_api_dict
    ('row.get("UZZJC", row.get("B"))', 'row.get("UZZJC")'),
])
print("--- board_ui.py done ---")

# ============================================================
# 6. output.py - check if any a/b references
# ============================================================
# Already uses "UZZJD"/"UZZJC" strings, should be fine
print("--- output.py: no changes needed ---")

# ============================================================
# 7. tests - update test references
# ============================================================
patch_file(base + r"\tests\test_backtest.py", [
    ("make_snapshot(a=9.0, a_1=-3.0, a_2=-4.0)", "make_snapshot(uzzjd=9.0, uzzjd_1=-3.0, uzzjd_2=-4.0)"),
    ("make_snapshot(a=6.9, a_1=-3.0, a_2=-4.0)", "make_snapshot(uzzjd=6.9, uzzjd_1=-3.0, uzzjd_2=-4.0)"),
    ("make_snapshot(a=9.0, a_1=1.0, a_2=-4.0)", "make_snapshot(uzzjd=9.0, uzzjd_1=1.0, uzzjd_2=-4.0)"),
    ("make_snapshot(a=0.0, a_1=-3.0, a_2=-4.0)", "make_snapshot(uzzjd=0.0, uzzjd_1=-3.0, uzzjd_2=-4.0)"),
    ("def make_snapshot(a: float, a_1: float, a_2: float) -> FactorSnapshot:",
     "def make_snapshot(uzzjd: float, uzzjd_1: float, uzzjd_2: float) -> FactorSnapshot:"),
    ("        a=a_1,", "        uzzjd=uzzjd_1,"),  # careful: old code had a=a_1 which was wrong? let me check
])
# Wait, I need to look at the test file more carefully
print("--- test_backtest.py: partial, need manual review ---")

print("\n==== DONE ====")