import sys
sys.stdout.reconfigure(encoding='utf-8')

def fix_constructor_named_args(filepath):
    with open(filepath, encoding='utf-8') as f:
        content = f.read()
    
    # Fix FactorSnapshot constructor keyword arguments
    # These are the named params passed to FactorSnapshot(...)
    replacements = [
        ("                a=snap.uzzjd,", "                uzzjd=snap.uzzjd,"),
        ("                a_1=snap.uzzjd_1,", "                uzzjd_1=snap.uzzjd_1,"),
        ("                a_2=snap.uzzjd_2,", "                uzzjd_2=snap.uzzjd_2,"),
        ("                a_3=snap.uzzjd_3,", "                uzzjd_3=snap.uzzjd_3,"),
        ("                a_4=snap.uzzjd_4,", "                uzzjd_4=snap.uzzjd_4,"),
        ("                b=snap.uzzjc,", "                uzzjc=snap.uzzjc,"),
        # Also match different indent levels
        ("            a=snap.uzzjd,", "            uzzjd=snap.uzzjd,"),
        ("            a_1=snap.uzzjd_1,", "            uzzjd_1=snap.uzzjd_1,"),
        ("            a_2=snap.uzzjd_2,", "            uzzjd_2=snap.uzzjd_2,"),
        ("            a_3=snap.uzzjd_3,", "            uzzjd_3=snap.uzzjd_3,"),
        ("            a_4=snap.uzzjd_4,", "            uzzjd_4=snap.uzzjd_4,"),
        ("            b=snap.uzzjc,", "            uzzjc=snap.uzzjc,"),
    ]
    
    changed = False
    for old, new in replacements:
        if old in content:
            content = content.replace(old, new)
            changed = True
            print(f"  Fixed: {old.strip()}")
    
    if changed:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"  OK: {filepath}")
    else:
        print(f"  No changes needed: {filepath}")

base = r"D:\量化\dzhjiuyang"
fix_constructor_named_args(base + r"\dzhjiuyang\selection.py")
fix_constructor_named_args(base + r"\dzhjiuyang\backtest.py")
fix_constructor_named_args(base + r"\dzhjiuyang\board_ui.py")
fix_constructor_named_args(base + r"\dzhjiuyang\factors.py")
print("Done")