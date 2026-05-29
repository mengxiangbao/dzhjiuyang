import sys, re
sys.stdout.reconfigure(encoding='utf-8')
base = r"D:\量化\dzhjiuyang"
for rel in [r"\dzhjiuyang\selection.py", r"\dzhjiuyang\backtest.py", r"\dzhjiuyang\board_ui.py", r"\dzhjiuyang\factors.py"]:
    with open(base + rel, encoding='utf-8') as f:
        lines = f.readlines()
    for i, line in enumerate(lines, 1):
        s = line.rstrip()
        # Look for keyword args that map old names
        for pat in [r'^\s+a=', r'^\s+b=', r'^\s+a_1=', r'^\s+a_2=', r'^\s+a_3=', r'^\s+a_4=']:
            if re.search(pat, s):
                # Skip if it's in a comment or string
                if s.strip().startswith('#'):
                    continue
                print(f"{rel}:{i}: {s[:130]}")