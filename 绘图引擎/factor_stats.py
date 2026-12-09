"""Approved mathematical definitions; inputs are decimal returns, not percentages."""

import numpy as np
from scipy.stats import spearmanr

HORIZONS = [1, 5, 10, 20, 60, 120, 250]
SAMPLE_BOUNDS = {
    "sample1": ("2005-01-04", "2009-12-31"),
    "sample2": ("2010-01-04", "2018-12-31"),
    "sample3": ("2019-01-02", "2024-08-31"),
}
VERSION = "1.1.0"
REBALANCE_CANDIDATES = [20, 5, 1]


def hac(values, horizon):
    """Bartlett/Newey-West mean SE; internal missing trading days keep their lag positions."""
    if not isinstance(horizon, (int, np.integer)) or not 1 <= horizon <= 250:
        raise ValueError("预测期限须为1至250的整数")
    x = np.asarray(values, float)
    if np.isinf(x).any() or np.any(np.abs(x[np.isfinite(x)]) > 1):
        raise ValueError("IC must be finite or missing, and in [-1,1]")
    valid = np.flatnonzero(np.isfinite(x))
    n = len(valid)
    result = {
        "mean": None,
        "n": n,
        "lag": None,
        "se": None,
        "t": None,
        "std": None,
        "icir": None,
        "low": None,
        "high": None,
        "reason": None,
    }
    if not n:
        result["reason"] = "无有效IC"
        return result
    mean = float(x[valid].mean())
    std = float(x[valid].std(ddof=1)) if n > 1 else None
    L = max(int(horizon) - 1, int(np.floor(4 * (n / 100) ** (2 / 9))))
    result.update(mean=mean, lag=L, std=std, icir=mean / std if std and std > 0 else None)
    if n < 30 or n <= 2 * L + 1:
        result["reason"] = "HAC有效观测不足：要求n≥30且n>2L+1"
        return result
    # Missing positions contribute no observation; they are never treated as zero IC.
    a = x[valid[0] : valid[-1] + 1]
    e = np.where(np.isfinite(a), a - mean, 0.0)
    omega = float(e @ e)
    for k in range(1, min(L, len(e) - 1) + 1):
        omega += 2 * (1 - k / (L + 1)) * float(e[k:] @ e[:-k])
    if omega <= 0:
        result["reason"] = "HAC标准误不可定义"
        return result
    se = float(np.sqrt(omega / n**2))
    result.update(se=se, t=mean / se, low=mean - 1.959963984540054 * se, high=mean + 1.959963984540054 * se)
    return result


def half_life(means):
    """First half of |mean RankIC at H=1|, interpolated only between adjacent computed H."""
    base = means.get(1)
    if base is None or not np.isfinite(base):
        return {"value": None, "lower_bound": None, "reason": "1日IC缺失"}
    if base == 0:
        return {"value": None, "lower_bound": None, "reason": "1日IC为0，半衰期不可定义"}
    target = abs(base) / 2
    for h in range(2, 61):
        a, b = means.get(h - 1), means.get(h)
        if a is None or b is None or not np.isfinite(a) or not np.isfinite(b):
            return {"value": None, "lower_bound": None, "reason": "期限数据不足，未确认首个半值点"}
        if abs(a) > target and abs(b) <= target:
            return {
                "value": float(h - 1 + (target - abs(a)) / (abs(b) - abs(a))),
                "lower_bound": None,
                "reason": None,
            }
    return {"value": None, "lower_bound": 60, "reason": "1–60日内未达到半值，半衰期>60日"}


def choose_rebalance_cycle(sample3_half_life):
    """All samples share the first candidate strictly below sample 3's half-life."""
    value = sample3_half_life["value"]
    bound = sample3_half_life.get("lower_bound")
    if value is not None and np.isfinite(value):
        cycle = next((n for n in REBALANCE_CANDIDATES if n < value), None)
    elif bound == 60:
        cycle = 20  # A proved half-life >60 satisfies 20 < half-life; no default fallback.
    else:
        raise ValueError("样本3半衰期无法确定，不能选择调仓周期：" + str(sample3_half_life["reason"]))
    if cycle is None:
        raise ValueError("没有满足N<样本3半衰期的候选调仓周期")
    return {
        "source_sample": "sample3",
        "candidates": REBALANCE_CANDIDATES.copy(),
        "condition": "N < IC_half_life",
        "half_life": sample3_half_life.copy(),
        "cycle": cycle,
        "sample_cycles": dict.fromkeys(SAMPLE_BOUNDS, cycle),
    }


def cagr(nav, periods):
    a = np.asarray(nav, float)
    if periods <= 0 or not np.isfinite(a).all() or np.any(a <= 0):
        raise ValueError("CAGR needs positive finite NAV and actual return-day count")
    return float((a[-1] / a[0]) ** (252 / periods) - 1)


def cagr_rho(group_cagrs):
    a = np.asarray(group_cagrs, float)
    if len(a) != 5 or not np.isfinite(a).all() or np.ptp(a) == 0:
        return None
    return float(spearmanr(np.arange(1, 6), a).statistic)


def direction(sample3_mean_rank_ic):
    if sample3_mean_rank_ic is None or not np.isfinite(sample3_mean_rank_ic) or sample3_mean_rank_ic == 0:
        return None
    return 1 if sample3_mean_rank_ic > 0 else -1


def one_way_turnover(buy_notional, sell_notional, execution_nav):
    if min(buy_notional, sell_notional) < 0 or execution_nav <= 0:
        raise ValueError("成交金额须非负，净值须为正")
    return (buy_notional + sell_notional) / (2 * execution_nav)


def risk_weights(factors, volatility, factor_direction):
    """Fixed direction, stronger signal first; caller provides T-known volatility and stable stock order."""
    f, v = np.asarray(factors, float), np.asarray(volatility, float)
    if factor_direction not in [-1, 1] or f.ndim != 1 or f.shape != v.shape or not len(f):
        raise ValueError("方向或输入维度错误")
    if not np.isfinite(f).all() or not np.isfinite(v).all() or np.any(v < 0):
        raise ValueError("风险权重输入缺失或无效")
    if len(f) == 1:
        return np.ones(1)
    order = np.argsort(-factor_direction * f, kind="stable")
    rank = np.empty(len(f))
    rank[order] = np.arange(1, len(f) + 1)
    score = (len(f) - rank) / (len(f) - 1)
    raw = score / np.maximum(v, 1e-6)
    return raw / raw.sum()


def rating_checks(
    rank_stats, group_cagrs, portfolio_cagr, benchmark_cagr, sharpe_rf, sharpe_no_rf, benchmark="尚宸全A"
):
    """Per-sample gates; final rating additionally requires three-sample sign consistency and a verified plateau."""
    if benchmark not in ["尚宸全A", "中证1000"]:
        raise ValueError("未支持的评级基准")
    rho = cagr_rho(group_cagrs)
    excess = portfolio_cagr - benchmark_cagr

    def ok(v, t, strict=False):
        return v is not None and np.isfinite(v) and (v > t if strict else v >= t)

    out = {}
    for name, ic, ir, t, r, er, sh in [
        ("观察", 0.02, 0.3, 1.5, 0.7, 0.05 if benchmark == "尚宸全A" else 0.10, 1.0),
        ("优秀", 0.05, 0.6, 2.0, 0.9, 0.10 if benchmark == "尚宸全A" else 0.15, 1.5),
    ]:
        out[name] = {
            "IC": ok(
                abs(rank_stats["mean"]) if rank_stats["mean"] is not None else None, ic, name == "观察"
            ),
            "ICIR": ok(abs(rank_stats["icir"]) if rank_stats["icir"] is not None else None, ir, True),
            "t_HAC": ok(abs(rank_stats["t"]) if rank_stats["t"] is not None else None, t),
            "单调性": ok(abs(rho) if rho is not None else None, r, True),
            "年化净超额": ok(excess, er, True),
            "夏普": ok(sharpe_rf if name == "观察" else sharpe_no_rf, sh, True),
        }
    return out


def final_rating(sample_checks, sample_mean_rank_ic, plateau_passed, full_sample_coverage):
    """Explicit three-sample AND; no default success for missing platform or coverage."""
    if len(sample_checks) != 3 or len(sample_mean_rank_ic) != 3 or len(full_sample_coverage) != 3:
        raise ValueError("评级须包含三个独立样本")
    signs = [direction(x) for x in sample_mean_rank_ic]
    if not all(full_sample_coverage):
        return "样本不足"
    same = signs[0] is not None and len(set(signs)) == 1
    observation = same and plateau_passed is True and all(all(s["观察"].values()) for s in sample_checks)
    excellent = observation and all(all(s["优秀"].values()) for s in sample_checks)
    return "优秀" if excellent else "观察" if observation else "未达标"
