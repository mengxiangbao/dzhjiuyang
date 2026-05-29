import sys
sys.stdout.reconfigure(encoding='utf-8')
base = r"D:\量化\dzhjiuyang"

# Fix test_backtest.py
path = base + r"\tests\test_backtest.py"
with open(path, encoding='utf-8') as f:
    content = f.read()
content = content.replace("        a=a,\n", "        uzzjd=uzzjd,\n")
content = content.replace("        a_1=a_1,\n", "        uzzjd_1=uzzjd_1,\n")
content = content.replace("        a_2=a_2,\n", "        uzzjd_2=uzzjd_2,\n")
content = content.replace("        a_3=0.0,\n", "        uzzjd_3=0.0,\n")
content = content.replace("        a_4=0.0,\n", "        uzzjd_4=0.0,\n")
content = content.replace("        b=0.0,\n", "        uzzjc=0.0,\n")
with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print("test_backtest.py fixed")

# Fix test_factors.py - replace calculate_b with calculate_uzzjc
path2 = base + r"\tests\test_factors.py"
with open(path2, encoding='utf-8') as f:
    content2 = f.read()
content2 = content2.replace("calculate_b", "calculate_uzzjc")
with open(path2, 'w', encoding='utf-8') as f:
    f.write(content2)
print("test_factors.py fixed")