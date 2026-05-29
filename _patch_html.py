import sys
sys.stdout.reconfigure(encoding='utf-8')
path = r"D:\量化\dzhjiuyang\dzhjiuyang\board_ui.py"
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# Find and replace the HTML stock title description
old_title = '<div class="stock-title">满足条件个股：UZZJD&gt;0、UZZJD_1&lt;0、UZZJD_2&lt;0、UZZJD&gt;ABS(UZZJD_1+UZZJD_2)、5/20/30日均线多头排列</div>'
new_title = '<div class="stock-title">满足条件个股：UZZJD&gt;0、前1日UZZJC&lt;0、前2日UZZJC&lt;0、UZZJD&gt;ABS(前1日UZZJC+前2日UZZJC)、5/20/30日均线多头排列</div>'

if old_title in content:
    content = content.replace(old_title, new_title)
    print('HTML stock title updated')
else:
    print('WARNING: stock title not found, searching...')
    idx = content.find('stock-title')
    if idx >= 0:
        print('Found at', idx)
        print(content[idx:idx+300])

# Also check for the static HTML template (no JS dynamic render)
old_static_title = '满足条件个股：UZZJD>0、UZZJD_1<0、UZZJD_2<0、UZZJD>ABS(UZZJD_1+UZZJD_2)、5/20/30日均线多头排列'
if old_static_title in content:
    content = content.replace(old_static_title,
        '满足条件个股：UZZJD>0、前1日UZZJC<0、前2日UZZJC<0、UZZJD>ABS(前1日UZZJC+前2日UZZJC)、5/20/30日均线多头排列')
    print('Static HTML stock title also updated')

# Update the board column headers description
old_col_headers = 'UZZJC&gt;沪深成交额/400'
# These might already be correct, just verify
if 'uzzjc_pass' in content and 'uzzjd_pass' in content:
    print('uzzjc_pass/uzzjd_pass flags present')

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print('board_ui.py HTML updated')