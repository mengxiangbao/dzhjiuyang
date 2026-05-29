import sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
root = r"D:\量化\dzhjiuyang"
for dirpath, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache", "reports", ".git")]
    for fn in files:
        if not fn.endswith((".py", ".toml")):
            continue
        fpath = os.path.join(dirpath, fn)
        with open(fpath, encoding="utf-8") as f:
            lines = f.readlines()
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            patterns = [r"\.a\b", r"\.b\b", r"\ba_1\b", r"\ba_2\b", r"\ba_3\b", r"\ba_4\b", r'"UZZJD"', r'"UZZJC"']
            for pat in patterns:
                if re.search(pat, s):
                    rel = os.path.relpath(fpath, root)
                    print(rel + ":" + str(i) + ": " + s[:130])
                    break