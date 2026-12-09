"""Build a deterministic, synthetic four-window example for the report API."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

WINDOWS = {
    "sample1": "2005-01-04", "sample2": "2010-01-04",
    "sample3": "2019-01-02", "oos": "2024-09-02",
}
RANK_HORIZONS = [*range(1, 61), 120, 250]
PEARSON_HORIZONS = [1, 5, 10, 20, 60, 120, 250]
ACCOUNTS = [f"{scheme}_Q{g}" for scheme in ("eq", "mv") for g in range(1, 6)] + ["risk_G5"]


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def row_corr(x, y):
    left = x - x.mean(axis=1, keepdims=True)
    right = y - y.mean(axis=1, keepdims=True)
    return np.sum(left * right, axis=1) / np.sqrt(np.sum(left**2, axis=1) * np.sum(right**2, axis=1))


def ic_frame(dates, close, signal, warmup):
    columns = {}
    for h in RANK_HORIZONS:
        # Synthetic opens equal the previous close. T+H and T stay inside the window.
        x = signal[warmup:-h]
        label = close[warmup+h:] / close[warmup:-h] - 1
        columns[f"rank_{h}"] = np.r_[row_corr(rankdata(x, axis=1), rankdata(label, axis=1)), np.full(h, np.nan)]
        if h in PEARSON_HORIZONS:
            columns[f"pearson_{h}"] = np.r_[row_corr(x, label), np.full(h, np.nan)]
    return pd.DataFrame(columns, index=dates)


def target_weights(signal, cap, volatility):
    result = np.zeros((len(ACCOUNTS), len(signal)))
    for group, ids in enumerate(np.array_split(np.argsort(signal, kind="stable"), 5)):
        result[group, ids] = 1 / len(ids)
        result[5+group, ids] = cap[ids] / cap[ids].sum()
        if group == 4:
            scores = rankdata(signal)[ids] / volatility[ids]
            result[-1, ids] = scores / scores.sum()
    return result


def make_demo(output):
    output.mkdir(parents=True, exist_ok=False)
    (output / "ic").mkdir()
    (output / "correlation").mkdir()
    rng = np.random.default_rng(206)
    warmup, days, stocks = 70, 300, 40
    shares = rng.lognormal(2, 0.8, stocks)
    nav = np.ones(len(ACCOUNTS))
    weights = np.zeros((len(ACCOUNTS), stocks))
    benchmark = 1.0
    nav_rows, turnover_rows, audit_rows = [], [], []
    for sample, start in WINDOWS.items():
        dates = pd.bdate_range(start, periods=days, name="date")
        noise = rng.normal(0, 0.014, (warmup + days, stocks))
        market = rng.normal(0.0002, 0.005, (warmup + days, 1))
        returns = noise + market
        returns[1:] -= 0.08 * noise[:-1]
        close = np.cumprod(1 + returns, axis=0)
        signal = np.zeros_like(close)
        signal[5:] = 1 - close[5:] / close[:-5]
        ic_frame(dates, close, signal, warmup).to_csv(output / "ic" / f"{sample}.csv")
        for offset, ts in enumerate(dates):
            t = warmup + offset
            day = ts.date().isoformat()
            trades = np.zeros_like(weights)
            if offset % 20 == 0:
                target = target_weights(signal[t-1], close[t-1] * shares, returns[t-59:t].std(axis=0, ddof=1))
                trades = (target - weights) * nav[:, None]
                weights = target
            buy = np.maximum(trades, 0).sum(axis=1)
            sell = -np.minimum(trades, 0).sum(axis=1)
            turnover_rows.append((day, 0.5 * (buy[4] + sell[4]) / nav[4]))
            daily = weights @ returns[t]
            nav *= 1 + daily
            weights = weights * (1 + returns[t]) / (1 + daily[:, None])
            benchmark *= 1 + returns[t].mean()
            nav_rows.append([day, *nav, benchmark])
            for index, account in enumerate(ACCOUNTS):
                audit_rows.append((day, account, nav[index], np.count_nonzero(weights[index]), buy[index], sell[index]))
    pd.DataFrame(nav_rows, columns=["date", *ACCOUNTS, "benchmark100002"]).to_csv(output / "global_nav.csv", index=False)
    pd.DataFrame(turnover_rows, columns=["date", "eq_Q5"]).to_csv(output / "turnover_daily.csv", index=False)
    pd.DataFrame(audit_rows, columns=["date", "account", "nav", "holding_count", "buy_notional", "sell_notional"]).to_csv(output / "account_daily_audit.csv", index=False)
    factors = np.column_stack((signal[-1], close[-1] / close[-21] - 1, returns[-59:].std(axis=0), close[-1] * shares))
    corr = np.corrcoef(rankdata(factors, axis=0), rowvar=False)
    dump(output / "correlation" / "correlation.json", {
        "kind": "same_date_raw_factor_cross_section", "sample": "oos", "date": day,
        "names": ["5日反转", "20日收益", "59日波动", "模拟市值"], "factor_values": factors.tolist(),
        "correlation": corr.tolist(), "pair_counts": np.full((4, 4), stocks).tolist(),
    })
    dump(output / "run_metadata.json", {
        "main_group": 5, "benchmark": "模拟等权基准（接口列 100002）", "strategy_horizon": 20,
        "factor_name": "5日反转", "factor_parameters": {"N": 5}, "data_kind": "synthetic",
        "report_date": day, "data_cutoff": day, "data_description": "合成示例 · 40只虚构证券，每段300个工作日",
        "execution": "使用前一日信号，每20个模拟日按开盘价调仓，开盘价等于前收盘价，费用为零",
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="要新建的输入目录")
    make_demo(parser.parse_args().output)
