# 数据接口与计算口径

## 输入文件

以下路径均相对于传给 `render_report` 的输入目录。CSV 和 JSON 使用 UTF-8；日期为 YYYY-MM-DD。收益与换手用小数，例如 0.01 表示 1%。CSV 的缺失值留空，JSON 使用 null。

| 文件 | 字段和约定 |
| --- | --- |
| `global_nav.csv` | date 加 12 个净值列，分别为 eq_Q1 至 eq_Q5、mv_Q1 至 mv_Q5、risk_G5、benchmark100002。净值按交易日唯一递增排列；已知净值须为正，账户初始尺度为 1。 |
| `turnover_daily.csv` | date、eq_Q5，日期逐日与净值表相同。按（买入额＋卖出额）÷（2×调仓前开盘净值）计算日度单边换手。 |
| `account_daily_audit.csv` | date、account、nav、holding_count、buy_notional、sell_notional。11 个策略账户每账户每日一行，净值与总表一致。区分已投入与空仓等待要依靠持仓及成交记录。 |
| `ic/{sample1,sample2,sample3,oos}.csv` | 每段各一份，首列 date，之后为 rank_1 … rank_60、rank_120、rank_250，以及 pearson_1、5、10、20、60、120、250（每列均带 pearson_ 前缀）。每格是该日股票截面的因子值与前瞻收益的相关系数，范围 [−1, 1]。 |
| `correlation/correlation.json` | kind 取 same_date_raw_factor_cross_section（兼容 real_same_date_raw_factor_cross_section）。date 和 sample 指明截面；names 是四个不重复的列名，factor_values 是股票数 × 4 的原值数组。correlation、pair_counts 是同序的 4 × 4 矩阵。引擎对下三角六对数据各自剔除缺失并与重新计算的结果核对。 |
| `run_metadata.json` | main_group 填 5 或 G5；benchmark 字符串包含 100002，对应基准列。建议提供 factor_name、factor_parameters、strategy_horizon、data_cutoff、data_description、执行口径及数据局限。 |
| `continuous_engine_metadata.json`（可选） | first_valid_target_dates 可按账户提供首次有效目标日期，用于解释尚在等待目标的风险账户。 |

真实研究可直接将上游结果导出为这些文件。报告入口不访问数据库，也不从报告元数据重算行情、成交或目标权重。分组数、G5 主组合、基准列名和四段区间是当前接口约定。

## 样本与指标

- 固定区间分别为 2005-01-04 至 2009-12-31、2010-01-04 至 2018-12-31、2019-01-02 至 2024-08-31、2024-09-02 起。每段实际日期取自输入；全局账户跨段延续。分段展示用前一段最后一个账户净值作为归一化基数，首段基数为 1。
- 前瞻标签在上游计算。参考口径为收盘时点 T 形成信号，标签取 close[T+H]/open[T+1]−1，T、T+1、T+H 同属一段。不足期限留空。H 是交易日数。
- RankIC 使用 Spearman 相关；Pearson IC 是线性相关对照。ICIR 为日 IC 均值除以日 IC 样本标准差。统计检验用 Bartlett 权重的 Newey–West 标准误，滞后阶取 H−1 与自适应阶数的较大者。有效观测 n 须满足 n≥30 且 n>2L+1，否则 t 值留空。
- 半衰期从 1 日平均 RankIC 的绝对值起算，寻找 1 至 60 日首次降到一半的位置，在相邻期限间线性插值。缺少必要观测或未达到半值时按相应状态展示。
- CAGR =（期末净值 / 期初净值）^(252 / 收益日数) − 1。期初锚点不计为收益日。波动率、Sharpe、IR 使用日收益样本标准差，Sharpe 的无风险利率取 0。年化净超额为策略与基准 CAGR 之差；最大回撤是净值自此前高点的最大跌幅，相对回撤对策略净值与基准净值之比取相同公式。整段净值缺失会使相应绩效缺失。
- 分组单调性为组号 1 至 5 与五组 CAGR 的 Spearman 相关系数。月度换手先在样本内按月合计日度单边换手，再计算滚动均值。

## 合成示例的口径

`examples/make_demo.py` 固定随机种子 206，在每个样本区间起始处模拟 300 个工作日，另设 70 日预热。工作日历按周一至周五生成，四个短窗口之间跳过的年份没有收益记录。虚构证券的开盘价等于前收盘价，每 20 个观测日用前一日五日反转值排序分五组，组内等权或按模拟市值加权，风险账户按 G5 证券的截面秩除以历史波动率赋权。权重随每日收益漂移，账户财富在四段之间承接，费用设为零。基准取虚构股票的每日等权收益。真实研究应传入自身交易可行性、费用、估值和交易日历假设下的结果。
