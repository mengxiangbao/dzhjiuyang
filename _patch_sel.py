import sys
sys.stdout.reconfigure(encoding='utf-8')
path = r"D:\量化\dzhjiuyang\dzhjiuyang\selection.py"
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# Find the stock selection block start
marker = '    stock_snaps: list[FactorSnapshot] = []'
pos = content.find(marker)
if pos < 0:
    print('ERROR: stock_snaps marker not found')
    sys.exit(1)

# Find the end - "expected_stock_count"
end_marker = '    expected_stock_count = SELECTED_BOARD_COUNT * STOCKS_PER_BOARD'
end_pos = content.find(end_marker, pos)
if end_pos < 0:
    print('ERROR: expected_stock_count not found')
    sys.exit(1)
end_pos2 = content.find('\n    if not stock_snaps:', end_pos)
if end_pos2 < 0:
    end_pos2 = content.find('\n    if len(stock_snaps)', end_pos)
if end_pos2 < 0:
    end_pos2 = content.find('\n    if not all_board_snaps:', end_pos)
if end_pos2 > 0:
    end_pos = end_pos2

print(f'Stock block: {pos}..{end_pos}')
print('Old block snippet:', repr(content[pos:pos+80]))

old_block = content[pos:end_pos]

new_block = """    stock_snaps: list[FactorSnapshot] = []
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
                uzzjc_1 = stock_uzzjc(engine, snap.object_code, t1_date)
                uzzjc_2 = stock_uzzjc(engine, snap.object_code, t2_date)
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{snap.object_code}: {exc}")
                continue
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.a <= abs(uzzjc_1 + uzzjc_2):
                continue
            used_stock_codes.add(snap.object_code)
            stock_rank += 1
            decorated = FactorSnapshot(
                date=snap.date,
                object_type=snap.object_type,
                object_code=snap.object_code,
                name=f"{mapping.concept.name}:{snap.name}",
                data_source=snap.data_source,
                ddxl=snap.ddxl,
                ddxb=snap.ddxb,
                ddxs=snap.ddxs,
                amo=snap.amo,
                amo_yi=snap.amo_yi,
                a=snap.a,
                a_1=snap.a_1,
                a_2=snap.a_2,
                a_3=snap.a_3,
                a_4=snap.a_4,
                b=snap.b,
                market_turnover_yi=snap.market_turnover_yi,
                threshold_yi=snap.threshold_yi,
                passed=snap.a > board_snapshot.threshold_yi,
            )
            object.__setattr__(decorated, "board_code", mapping.block_object_code)
            object.__setattr__(decorated, "board_rank", board_rank)
            object.__setattr__(decorated, "stock_rank_in_board", stock_rank)
            stock_snaps.append(decorated)

"""

content = content[:pos] + new_block + content[end_pos:]
with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print('Stock selection block replaced OK')