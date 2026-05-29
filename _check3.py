import sys, re
sys.stdout.reconfigure(encoding='utf-8')
base = r"D:\量化\dzhjiuyang"
files = [
    r"\dzhjiuyang\models.py", r"\dzhjiuyang\factors.py",
    r"\dzhjiuyang\selection.py", r"\dzhjiuyang\backtest.py",
    r"\dzhjiuyang\board_ui.py", r"\dzhjiuyang\cli.py",
    r"\dzhjiuyang\output.py", r"\dzhjiuyang\backtest_report.py",
    r"\tests\test_backtest.py", r"\tests\test_board_ui.py",
    r"\tests\test_factors.py", r"\tests\test_backtest_report.py",
]
found_any = False
for rel in files:
    try:
        with open(base + rel, encoding='utf-8') as f:
            lines = f.readlines()
    except FileNotFoundError:
        continue
    for i, line in enumerate(lines, 1):
        s = line.rstrip()
        if not s or s.strip().startswith('#') or s.strip().startswith('"""'):
            continue
        # Look for a= or b= in constructor context (not string/comment)
        if re.search(r'\b(a|b|a_[1-4])=[\w.]+', s):
            # Exclude known good patterns
            if any(good in s for good in ['uzzjd=', 'uzzjc=', 'UZZJD', 'UZZJC', 'param=', 'key=', '**', 'f"', "f'"]):
                continue
            # Exclude common Python patterns
            if re.search(r'\bfor\s+\w+\s+in\b', s):  # for loop
                continue
            if re.search(r'\bdef\s+\w+\(', s):  # function def
                continue
            if re.search(r'\bimport\b', s):
                continue
            print(f"{rel}:{i}: {s[:130]}")
            found_any = True
    # Also check for "calculate_b" references
    with open(base + rel, encoding='utf-8') as f:
        content = f.read()
    if 'calculate_b' in content and 'calculate_uzzjc' not in content:
        # Check each occurrence
        for m in re.finditer(r'calculate_b', content):
            line_no = content[:m.start()].count('\n') + 1
            print(f"{rel}:{line_no}: contains calculate_b")
            found_any = True

if not found_any:
    print("ALL CLEAN - no remaining a/b quant references found!")