# dzhjiuyang

大智慧 Level2/ACE 资金强度选股工具。

## 选股规则

- 按概念板块 `B > 沪深成交额/400` 过滤后，以 `B` 降序取前 2 个最强资金板块。
- 每个最强资金板块内按个股 `A` 降序取前 3 只，共 6 只信号股。
- 信号股仍显示 `A` 是否大于 `沪深成交额/400`。
- `select` 输出为 `.csv` 时会同时生成同名 `.xlsx`，Excel 中 `正向` sheet 为强资金筛选结果，`反向` sheet 为最弱资金板块及其 A 最小的前 8 只个股。

## 命令

```powershell
python -m dzhjiuyang check-ab --dzh-root D:\dzh2 --date latest
python -m dzhjiuyang select --dzh-root D:\dzh2 --date latest --out reports\signals.csv
python -m dzhjiuyang board-ui --dzh-root D:\dzh2 --data-source tushare --date 2026-05-22 --out reports\board_top5_2026-05-22.html
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --range 1y --initial-cash 1000000 --out reports\backtest.csv
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --data-source tushare --range 2y --price-adjustment qfq --initial-cash 1000000 --out reports\backtest_tushare_2y.xlsx
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --data-source tushare --range 3m --price-adjustment qfq --initial-cash 1000000 --out reports\backtest_tushare_3m.xlsx
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --data-source tushare --range 2m --initial-cash 1000000 --out reports\backtest_tushare_2m.xlsx
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --data-source tushare --range 2m --initial-cash 1000000 --out reports\backtest_tushare_2m.csv
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --range 1y --initial-cash 1000000 --price-csv reports\prices.csv --out reports\backtest.csv
python -m dzhjiuyang select --dzh-root D:\dzh2 --data-source tushare --date latest --out reports\signals_tushare.csv
python -m dzhjiuyang backtest --dzh-root D:\dzh2 --data-source tushare --range 1y --initial-cash 1000000 --out reports\backtest_tushare.csv
```

`backtest --out` 写成 `.xlsx` 时，会按“回测汇总、交易记录、收益率曲线、信号明细、收益率曲线图”五张表输出，便于和日线回测结果文件对照查看。

如果 `latest` 提示板块资金数据不足，可以先指定最近一个板块数据完整的交易日，例如：

```powershell
python -m dzhjiuyang select --dzh-root D:\dzh2 --date 2026-05-21 --out reports\signals_2026-05-21.csv
```

## 字段口径

- `AMO`：当日对应板块或个股成交额，单位为元；`AMO_亿元` 为展示用换算。
- `DDXL`：特大单净额占比，内部计算使用比例值，例如 `0.070425` 表示 `7.0425%`。
- `DDXB`：大单净额占比，内部计算使用比例值。
- `DDXS`：中单净额占比，内部计算使用比例值。
- `DDXL_百分比/DDXB_百分比/DDXS_百分比`：同一占比的百分比展示字段，仅用于查看中间过程，不参与 A/B 计算。
- `A`：
  - 沪深成交额条件 `< 25000` 亿元：`(0.6*DDXL+DDXB-0.07*DDXS)*AMO/100000000`
  - 沪深成交额条件 `>= 25000` 亿元：`(0.96*DDXL+DDXB-0.07*DDXS)*AMO/100000000`
- `B`：`A-0.618*A_1-0.71*A_2-0.63*A_3-0.38*A_4`。

## 缺数据提示

- 缺 `DDXL/DDXB/DDXS`：在大智慧下载沪深 A 股和板块指数的 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据。
- 缺 `AMO` 或板块 A/B：下载板块资料、概念板块、板块指数数据，以及板块指数 Level2/ACE 历史数据。
- 回测缺开盘价/收盘价：下载沪深 A 股日线历史行情，并保持大智慧本地服务运行；近一年回测还需要额外 44 个交易日预热数据。

## 正向回测策略

- 回测近一年，初始资金默认 100 万；Tushare 数据源默认使用前复权价格。
- 资金因子 A/B 的 AMO 仍使用原始成交额；买卖价、持仓市值、开高低收、MA5/10/15/20/30 和收益率曲线使用前复权价格。
- 买入条件：
  1. 每天收盘后重新计算正向信号：前 2 个最强资金概念板块，每个板块按 A 取前 3 只，共 6 只。
  2. 个股 A 必须大于等于 `沪深成交额/500`。
  3. 个股�