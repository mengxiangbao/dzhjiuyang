import sys
sys.stdout.reconfigure(encoding='utf-8')
path = r"D:\量化\dzhjiuyang\dzhjiuyang\board_ui.py"
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# 1. Update filtered_board_stocks to use new criteria
old_filtered = '''def filtered_board_stocks(
    engine: FactorEngine,
    data_source: Any,
    mapping: Any,
    trade_date: date,
) -> list[BoardUiStockRow]:
    stocks: list[BoardUiStockRow] = []
    for member in sorted(mapping.members):
        if not is_hushen_a_share(member):
            continue
        try:
            snap = engine.snapshot(member, "\u4e2a\u80a1", data_source.stock_name(member), trade_date)
            if not passes_gc1_factor_filter(snap):
                continue
            if not passes_ma_filter(data_source, member, trade_date):
                continue
            stocks.append(
                BoardUiStockRow(
                    object_code=member,
                    name=data_source.stock_name(member),
                    uzzjd=snap.a,
                    uzzjd_1=snap.a_1,'''

new_filtered = '''def filtered_board_stocks(
    engine: FactorEngine,
    data_source: Any,
    mapping: Any,
    trade_date: date,
) -> list[BoardUiStockRow]:
    stocks: list[BoardUiStockRow] = []
    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    for member in sorted(mapping.members):
        if not is_hushen_a_share(member):
            continue
        try:
            snap = engine.snapshot(member, "\u4e2a\u80a1", data_source.stock_name(member), trade_date)
            if snap.a <= 0:
                continue
            uzzjc_1 = stock_uzzjc_f(engine, member, t1_date)
            uzzjc_2 = stock_uzzjc_f(engine, member, t2_date)
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.a <= abs(uzzjc_1 + uzzjc_2):
                continue
            if not passes_ma_filter(data_source, member, trade_date):
                continue
            stocks.append(
                BoardUiStockRow(
                    object_code=member,
                    name=data_source.stock_name(member),
                    uzzjd=snap.a,
                    uzzjd_1=snap.a_1,'''

if old_filtered in content:
    content = content.replace(old_filtered, new_filtered)
    print('filtered_board_stocks updated')
else:
    print('WARNING: old filtered_board_stocks not found!')
    # Debug: find the function
    idx = content.find('def filtered_board_stocks')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+200]))

# 2. Add import for stock_uzzjc from factors
content = content.replace(
    'from .factors import FactorEngine',
    'from .factors import FactorEngine, stock_uzzjc as stock_uzzjc_f'
)

# 3. Now also remove the old passes_gc1_factor_filter import since we inline the logic
# Actually we still import it from backtest for other uses, let me check
# The board_ui.py imports: from .backtest import passes_gc1_factor_filter, passes_ma_filter
# We'll keep passes_ma_filter but passes_gc1_factor_filter is no longer used here
# Let me just leave it for now since it's imported but might still be referenced
# Wait, the filtered_board_stocks no longer calls passes_gc1_factor_filter, so the import is unused
content = content.replace(
    'from .backtest import passes_gc1_factor_filter, passes_ma_filter',
    'from .backtest import passes_ma_filter'
)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print('board_ui.py updated')