import sys, re
sys.stdout.reconfigure(encoding='utf-8')

base = r"D:\量化\dzhjiuyang"

# Find remaining a/b quant references
files_to_check = [
    r"\dzhjiuyang\models.py",
    r"\dzhjiuyang\factors.py",
    r"\dzhjiuyang\selection.py",
    r"\dzhjiuyang\backtest.py",
    r"\dzhjiuyang\board_ui.py",
    r"\dzhjiuyang\cli.py",
    r"\tests\test_backtest.py",
    r"\tests\test_backtest_report.py",
    r"\tests\test_board_ui.py",
    r"\tests\test_factors.py",
]

for rel in files_to_check:
    fpath = base + rel
    try:
        with open(fpath, encoding='utf-8') as f:
            lines = f.readlines()
    except FileNotFoundError:
        continue
    for i, line in enumerate(lines, 1):
        s = line.rstrip()
        # Look for quant field patterns: snap.a, snap.b, .a,, .b,, a=, b=, = a_, = b_
        # But exclude: import a, from a, def a, class a, etc.
        # Focus on: .a (attribute access on quant objects), a= and b= in constructors
        if re.search(r'(snap|snapshot|self)\.a[^_a-z]', s):  # .a followed by non-alpha
            print(f"{rel}:{i}: {s[:120]}")
        if re.search(r'(snap|snapshot|self)\.b[^_a-z]', s):  # .b
            print(f"{rel}:{i}: {s[:120]}")
        if re.search(r'\ba=\w+\.a[^_a-z]', s) or re.search(r'\bb=\w+\.b[^_a-z]', s):
            print(f"{rel}:{i}: {s[:120]}")
        if re.search(r'^\s+(uzzjd|uzzjc|a|b|a_\d)=\w+\.(a|b|a_\d)\b', s):
            if 'uzzjd' not in s and 'uzzjc' not in s:
                print(f"{rel}:{i}: {s[:120]}")
        if re.search(r'\bpassed=(snap|snapshot|self)\.(a|b)\b', s):
            print(f"{rel}:{i}: {s[:120]}")