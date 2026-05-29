import sys
sys.stdout.reconfigure(encoding='utf-8')
path = r"D:\量化\dzhjiuyang\dzhjiuyang\backtest.py"
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# 1. Update passes_gc1_factor_filter to accept prior UZZJC values
old_func = 'def passes_gc1_factor_filter(snapshot: FactorSnapshot) -> bool:\n    return snapshot.a > 0 and snapshot.a_1 < 0 and snapshot.a_2 < 0 and snapshot.a > (-snapshot.a_1 - snapshot.a_2)'
new_func = 'def passes_gc1_factor_filter(snapshot: FactorSnapshot, uzzjc_1: float = 0.0, uzzjc_2: float = 0.0) -> bool:\n    return snapshot.a > 0 and uzzjc_1 < 0 and uzzjc_2 < 0 and snapshot.a > abs(uzzjc_1 + uzzjc_2)'
if old_func in content:
    content = content.replace(old_func, new_func)
    print('passes_gc1_factor_filter updated')
else:
    print('WARNING: old passes_gc1_factor_filter not found!')

# 2. Update build_gc1 to compute prior UZZJC and pass to filter
# The build_gc1 calls passes_gc1_factor_filter(snap)
# We need to change it to compute uzzjc_1/uzzjc_2 and pass them
old_build = '''    factor = [snap for snap in threshold if passes_gc1_factor_filter(snap)]'''
new_build = '''    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    factor: list[FactorSnapshot] = []
    for snap in threshold:
        try:
            uzzjc_1 = stock_uzzjc_f(engine, snap.object_code, t1_date)
            uzzjc_2 = stock_uzzjc_f(engine, snap.object_code, t2_date)
            if passes_gc1_factor_filter(snap, uzzjc_1, uzzjc_2):
                factor.append(snap)
        except MissingDataError:
            continue'''
if old_build in content:
    content = content.replace(old_build, new_build)
    print('build_gc1 factor filter updated')
else:
    print('WARNING: old build_gc1 factor block not found!')

# 3. Add import for stock_uzzjc
content = content.replace(
    'from .factors import FactorEngine',
    'from .factors import FactorEngine as _FactorEngine, stock_uzzjc as stock_uzzjc_f'
)
# Fix: FactorEngine is used as FactorEngine in the code, so we need to alias
# Actually let me just import stock_uzzjc alongside FactorEngine
# But I renamed FactorEngine to _FactorEngine to add stock_uzzjc_f
# Let me fix: import FactorEngine and stock_uzzjc separately
content = content.replace(
    'from .factors import FactorEngine as _FactorEngine, stock_uzzjc as stock_uzzjc_f',
    'from .factors import FactorEngine, stock_uzzjc as _stock_uzzjc'
)
# Now rename _stock_uzzjc to stock_uzzjc_f
content = content.replace('stock_uzzjc_f', '_stock_uzzjc')

# 4. Update select_positive_signal_stocks to use new filter
# The current code sorts candidates by a and picks top 3 per board
# Need to replace with new filter logic
old_sel_start = '    stock_snaps: list[FactorSnapshot] = []\n    used_stock_codes: set[str] = set()\n    for board_rank, (mapping, board_snapshot) in enumerate(selected_boards, start=1):'
old_sel_end = '    expected_stock_count = SELECTED_BOARD_COUNT * STOCKS_PER_BOARD'
    
start_pos = content.find(old_sel_start)
end_pos = content.find(old_sel_end)

if start_pos >= 0 and end_pos >= 0:
    # Find the actual end (after the error block)
    next_section = content.find('\n\n\n', end_pos)
    if next_section > 0:
        end_pos = content.rfind('\n', 0, next_section)
    
    new_stock_sel = '''    stock_snaps: list[FactorSnapshot] = []
    used_stock_codes: set[str] = set()
    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    for board_rank, (mapping, board_snapshot) in enumerate(selected_boards, start=1):
        candidates: list[FactorSnapshot] = []
        for member in sorted(mapping.members):
            if not is_hushen_a_share(member):
                continue
            try:
                candidates.append(engine.snapshot(member, "\u4e2a\u80a1", data_source.stock_name(member), trade_date))
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{member}: {exc}")
        candidates.sort(key=lambda snap: snap.a, reverse=True)
        stock_rank = 0
        for snap in candidates:
            if snap.object_code in used_stock_codes:
                continue
            if snap.a <= 0:
                continue
            try:
                uzzjc_1 = _stock_uzzjc(engine, snap.object_code, t1_date)
                uzzjc_2 = _stock_uzzjc(engine, snap.object_code, t2_date)
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{snap.object_code}: {exc}")
                continue
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.a <= abs(uzzjc_1 + uzzjc_2):
                continue
            used_stock_codes.add(snap.object_code)
            stock_rank += 1
            decorated = decorate_stock_snapshot(snap, mapping, board_rank, stock_rank, board_snapshot.threshold_yi)
            stock_snaps.append(decorated)

'''
    content = content[:start_pos] + new_stock_sel + content[end_pos:]
    print('select_positive_signal_stocks updated')
else:
    print(f'WARNING: stock selection block not found start={start_pos} end={end_pos}')

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print('backtest.py fully updated')