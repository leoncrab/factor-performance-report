"""Render continuous-account results with the bundled chart templates."""

from pathlib import Path
import argparse, copy, json, re
import numpy as np
import pandas as pd
from lxml import etree
from scipy.stats import spearmanr
import visual as v
import legacy_generate as old
from weight_comparison_style import update_weight_comparison
from factor_stats import hac, half_life, HORIZONS

ROOT = Path(__file__).resolve().parent
BOUNDS = {
    "sample1": ("2005-01-04", "2009-12-31"),
    "sample2": ("2010-01-04", "2018-12-31"),
    "sample3": ("2019-01-02", "2024-08-31"),
    "oos": ("2024-09-02", "2099-12-31"),
}
LABELS = {"sample1": "样本1", "sample2": "样本2", "sample3": "样本3", "oos": "样本外"}
PALETTE = ["#3b4cc0", "#8db0fe", "#dddada", "#f4987a", "#b40426"]
COLS = [f"{w}_Q{i}" for w in ["eq", "mv"] for i in range(1, 6)] + ["risk_G5", "benchmark100002"]
NODE = Path("node")
PACKAGES = ROOT.parent / "node_modules"


def read_csv(path):
    f = pd.read_csv(path, index_col=0, parse_dates=True, float_precision="round_trip")
    if f.empty:
        f.index = pd.DatetimeIndex([], name="date")
    if (
        not isinstance(f.index, pd.DatetimeIndex)
        or f.index.has_duplicates
        or not f.index.is_monotonic_increasing
    ):
        raise ValueError(f"{path.name}: 日期必须唯一递增")
    f.index = f.index.normalize()
    f = f.astype(float)
    if f.index.has_duplicates:
        raise ValueError(f"{path.name}: 必须每交易日一行")
    if np.isinf(f.to_numpy(dtype=float)).any():
        raise ValueError(f"{path.name}: 禁止无穷值")
    return f


def bounded(f, s):
    return f.loc[slice(*BOUNDS[s])]


def num(x, digits=2, percent=False):
    return "—" if x is None or not np.isfinite(x) else (f"{x:.{digits}%}" if percent else f"{x:.{digits}f}")


def safe_bounds(a, positive=False, pad=0.05):
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    if len(a) and not positive and np.all(a == 0):
        return [-0.01, 0.01]
    return v.bounds(a, positive, pad) if len(a) else ([0, 1.1] if positive else [-0.01, 0.01])


def account_reason(metadata, s, col=None):
    evidence = metadata.get("account_evidence")
    if evidence is None:
        return "运行记录未提供账户证据原因"
    obj = evidence.get(s, evidence) if isinstance(evidence, dict) else evidence
    if isinstance(obj, dict):
        obj = obj.get("accounts", obj)
    if col is not None and isinstance(obj, dict):
        obj = obj.get(col, obj)
    found = []
    dates = []
    translations = {
        "unknown_buy_status": "历史重建状态或开盘交易资料不足",
        "undetermined_target:invalid_volatility60": "风险权重所需60日价格/波动输入不完整",
        "invalid_volatility60": "风险权重所需60日价格/波动输入不完整",
    }

    def translate(value):
        return translations.get(str(value), str(value))

    def walk(x):
        if isinstance(x, dict):
            for key, value in x.items():
                if any(
                    q in key.lower() for q in ["reason", "cause", "limitation", "missing_evidence", "原因"]
                ):
                    if isinstance(value, (str, int, float)):
                        found.append(translate(value))
                    elif isinstance(value, list):
                        found.extend(translate(z) for z in value if isinstance(z, str))
                    elif isinstance(value, dict):
                        walk(value)
                elif key in ["date", "first_unverifiable_date", "first_missing_date"] and isinstance(
                    value, str
                ):
                    dates.append(value)
                elif isinstance(value, dict):
                    walk(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            walk(item)
        elif isinstance(x, list):
            for value in x:
                walk(value)
        elif isinstance(x, str):
            found.append(translate(x))

    walk(obj)
    result = "；".join(dict.fromkeys(found)) if found else json.dumps(obj, ensure_ascii=False)
    return ("首次证据中断 " + min(dates) + "：" if dates else "") + result


def attach_account_activity(folder, global_nav, metrics):
    """Classify observed account paths using the execution audit, not NAV=1 alone."""
    path = folder / "account_daily_audit.csv"
    if not path.exists():
        raise ValueError("缺少逐日账户审计，不能区分空仓等待与已投入策略")
    audit = pd.read_csv(path, parse_dates=["date"], float_precision="round_trip")
    if audit.duplicated(["date", "account"]).any():
        raise ValueError("账户审计日期与账户键重复")
    engine_path = folder / "continuous_engine_metadata.json"
    engine = json.loads(engine_path.read_text(encoding="utf8")) if engine_path.exists() else {}
    first_target = engine.get("first_valid_target_dates", {})
    for col in COLS:
        if col == "benchmark100002":
            for s in BOUNDS:
                m = metrics[s][col]
                m.update(
                    path_status="基准独立可算" if m["cagr"] is not None else "基准净值不完整",
                    activity_class="benchmark",
                    factor_strategy_validated=False,
                )
            continue
        a = audit[audit.account == col].set_index("date").sort_index()
        if not a.index.equals(global_nav.index):
            raise ValueError("账户审计缺少日期：" + col)
        known = np.isfinite(global_nav[col].to_numpy())
        evidence = a.nav.to_numpy(dtype=float)
        np.testing.assert_allclose(
            evidence, global_nav[col].to_numpy(), rtol=1e-12, atol=1e-14, equal_nan=True
        )
        activity = a[["holding_count", "buy_notional", "sell_notional"]].apply(
            pd.to_numeric, errors="raise"
        )
        if np.isinf(activity.to_numpy(dtype=float)).any() or (activity < 0).any().any():
            raise ValueError("持仓数量和买卖金额须为非负有限值或留空：" + col)
        activity_known = activity.notna().all(axis=1).to_numpy()
        held = activity.holding_count.to_numpy() > 0
        filled = (activity.buy_notional.to_numpy() > 0) | (activity.sell_notional.to_numpy() > 0)
        for s in BOUNDS:
            mask = (a.index >= BOUNDS[s][0]) & (a.index <= BOUNDS[s][1])
            ix = np.flatnonzero(mask)
            m = metrics[s][col]
            nknown = int((known & mask).sum())
            invested = int((known & held & mask).sum())
            trades = int((known & filled & mask).sum())
            cash_days = int((known & activity.holding_count.notna().to_numpy() & ~held & mask).sum())
            target_day = first_target.get(col)
            before_target = target_day is None or (len(ix) > 0 and target_day > str(a.index[ix[-1]].date()))
            if nknown == 0:
                kind = "uncomputable"
                label = "不可计算"
            elif invested == 0 and trades == 0 and (known & ~activity_known & mask).any():
                kind = "activity_unknown"
                label = "净值可见，持仓或成交记录不足以判定空仓"
            elif invested == 0 and trades == 0:
                if col == "risk_G5":
                    kind = "cash_waiting_invalid_target"
                    label = (
                        "未形成有效风险目标 / 空仓等待"
                        if before_target
                        else (
                            "已知前缀为空仓等待；有效目标形成后执行证据不足"
                            if m["cagr"] is None
                            else "仅可验证空仓 / 尚无投资收益路径"
                        )
                    )
                else:
                    kind = "cash_only"
                    label = "仅可验证空仓 / 尚无投资收益路径"
            else:
                kind = "invested_model"
                label = "模型投资路径可算" if m["cagr"] is not None else "模型投资路径仅部分可算"
            if nknown and m["cagr"] is None:
                label += "（部分日期已知）"
            m.update(
                path_status=label,
                activity_class=kind,
                known_nav_days=nknown,
                invested_days=invested,
                filled_trade_days=trades,
                cash_days=cash_days,
                first_valid_target_date=target_day,
                factor_strategy_validated=False,
                metric_scope=(
                    "空仓等待账户的算术结果，不构成因子投资绩效验证"
                    if kind.startswith("cash_")
                    else "可核验模型账户结果；不替代完整因子评级"
                ),
            )
    return engine


def status_note(metrics, s, cols):
    complete = sum(metrics[s][col]["cagr"] is not None for col in cols)
    cash = sum(metrics[s][col].get("activity_class", "").startswith("cash_") for col in cols)
    known = [metrics[s][col].get("known_nav_days", 0) for col in cols]
    return f"{LABELS[s]}：整段可算 {complete}/{len(cols)}；已知日 {min(known)}–{max(known)}" + (
        f"；{cash}账户为空仓状态" if cash else ""
    )


def svg_notice(root, lines, x=270, y=330, width=1120):
    height = 38 + 32 * len(lines)
    root.append(
        v.elem(
            "rect",
            {
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "rx": 8,
                "fill": "#f5f8fc",
                "stroke": "#c9d4e3",
            },
        )
    )
    for i, line in enumerate(lines):
        v.tx(root, x + width / 2, y + 32 + 32 * i, line, 19 if i == 0 else 17, fill="#435873")


def metric(nav, benchmark=None):
    """Includes a prior-to-first-return anchor; never drops missing observations."""
    a = np.asarray(nav, float)
    n = max(0, len(a) - 1)
    out = {
        "n_return_days": n,
        "cagr": None,
        "annualized_volatility": None,
        "sharpe_no_rf": None,
        "max_drawdown": None,
        "annual_net_excess": None,
        "information_ratio": None,
        "relative_max_drawdown": None,
        "reason": None,
    }
    if n < 1 or not np.isfinite(a).all() or np.any(a <= 0):
        out["reason"] = "净值缺失、非正或无收益日；不丢行、不重接"
        return out
    r = a[1:] / a[:-1] - 1
    sd = np.std(r, ddof=1) if n > 1 else np.nan
    out.update(
        cagr=float((a[-1] / a[0]) ** (252 / n) - 1),
        annualized_volatility=float(sd * np.sqrt(252)) if np.isfinite(sd) else None,
        sharpe_no_rf=float(r.mean() / sd * np.sqrt(252)) if sd > 0 else None,
        max_drawdown=float(np.max(1 - a / np.maximum.accumulate(a))),
    )
    if benchmark is not None:
        b = np.asarray(benchmark, float)
        if len(b) != len(a) or not np.isfinite(b).all() or np.any(b <= 0):
            out["benchmark_reason"] = "基准净值不完整"
            return out
        br = b[1:] / b[:-1] - 1
        ex = r - br
        es = np.std(ex, ddof=1) if n > 1 else np.nan
        rel = a / b
        out.update(
            annual_net_excess=float(out["cagr"] - ((b[-1] / b[0]) ** (252 / n) - 1)),
            information_ratio=float(ex.mean() / es * np.sqrt(252)) if es > 0 else None,
            relative_max_drawdown=float(np.max(1 - rel / np.maximum.accumulate(rel))),
        )
    return out


def segments(global_nav):
    chunks = {}
    meta = {}
    for s in BOUNDS:
        f = bounded(global_nav, s)
        if f.empty:
            chunks[s] = pd.DataFrame(columns=COLS, dtype=float)
            meta[s] = {"status": "未执行", "return_days": 0}
            continue
        pos = global_nav.index.get_loc(f.index[0])
        base = global_nav.iloc[pos - 1] if pos > 0 else pd.Series(1.0, index=COLS)
        valid = np.isfinite(base.to_numpy()) & (base.to_numpy() > 0)
        norm = f.div(base.where(valid))
        # The anchor is a separate observation on the first return day, before any return/cost.
        norm.index = norm.index + pd.Timedelta(hours=15)
        anchor = pd.DataFrame(
            [np.where(valid, 1.0, np.nan)],
            columns=COLS,
            index=[f.index[0] + pd.Timedelta(hours=9, minutes=25)],
        )
        chunks[s] = pd.concat([anchor, norm])
        meta[s] = {
            "status": "已执行",
            "actual_start": str(f.index[0].date()),
            "actual_end": str(f.index[-1].date()),
            "return_days": len(f),
            "anchor_global_nav": v.clean(base.to_dict()),
            "anchor_time": str(anchor.index[0]),
            "anchor_not_counted_as_return_day": True,
        }
    return chunks, meta


def update_xaxis(a, box, tlim, W=1080, H=648, unit=1e6):
    ax = a.xpath(
        './s:g[starts-with(@id,"matplotlib.axis_")][s:g[starts-with(@id,"xtick_")]]', namespaces=v.NS
    )
    if not ax:
        return
    ax = ax[0]
    oldticks = ax.xpath('./s:g[starts-with(@id,"xtick_")]', namespaces=v.NS)
    if not oldticks:
        return
    labeled = any(v.texts(e) for e in oldticks)
    proto = copy.deepcopy(next((e for e in oldticks if v.texts(e)), oldticks[0]))
    for e in oldticks:
        ax.remove(e)
    left, top, width, height = v.box_pixels(box, W, H)
    first = pd.Timestamp(tlim[0] * unit).year
    last = pd.Timestamp(tlim[1] * unit).year
    for year in range(first - first % 2, last + 1, 2):
        t = pd.Timestamp(f"{year}-01-01").value / unit
        if not tlim[0] <= t <= tlim[1]:
            continue
        xx = left + (t - tlim[0]) / (tlim[1] - tlim[0]) * width
        e = copy.deepcopy(proto)
        for g in e.iter():
            g.attrib.pop("id", None)
        for p in v.paths(e):
            nums = re.findall(r"-?\d+(?:\.\d+)?", p.get("d", ""))
            if len(nums) >= 4:
                p.set("d", f"M {xx} {nums[1]} L {xx} {nums[3]}")
        if labeled:
            for tx in v.texts(e):
                tx.set("x", str(xx))
                tx.attrib.pop("transform", None)
                tx.text = str(year)
        ax.append(e)


def placeholder(stem, title, note):
    r = v.svg_frame(1200, 600)
    v.tx(r, 600, 60, title, 26, bold=True)
    v.tx(r, 600, 290, note, 21)
    v.save_svg_png(None, stem, r)
    old.output_html(stem, title, note)


def chart02(stats):
    W, H = 1544, 1053
    r = v.svg_frame(W, H)
    left, right, top, bottom = 98, 1512, 123, 633
    colors = ["#1f77b4", "#ff7f0e", "#e377c2", "#d62728", "#2ca02c", "#9467bd", "#8c564b"]
    ss = list(BOUNDS)
    means = np.array([[stats[s]["ic"][str(h)]["rank"]["mean"] for s in ss] for h in HORIZONS], float)
    lo, hi = safe_bounds(np.r_[means.ravel(), 0], pad=0.1)
    hi = max(hi, 0.01)
    y = lambda z: bottom - (z - lo) / (hi - lo) * (bottom - top)
    v.tx(r, W / 2, 37, "分段平均IC", 25, bold=True)
    for i, h in enumerate(HORIZONS):
        xx = 365 + i * 116
        r.append(v.elem("rect", {"x": xx, "y": 77, "width": 28, "height": 13, "fill": colors[i]}))
        v.tx(r, xx + 39, 90, f"{h}日", 17, anchor="start")
    for z in v.MaxNLocator(5).tick_values(lo, hi):
        if lo <= z <= hi:
            v.ln(r, left, y(z), right, y(z))
            v.tx(r, left - 12, y(z) + 5, f"{z:.4f}", 16, anchor="end")
    v.ln(r, left, top, left, bottom, "#b7c1ce")
    v.ln(r, left, bottom, right, bottom, "#9aa0a6")
    oos_interval = stats["oos"]["actual_interval"]
    oos_end = oos_interval[-1][:7].replace("-", ".") if oos_interval else "未执行"
    names = ["2005–2009", "2010–2018", "2019–2024.08", "2024.09–" + oos_end]
    for k, s in enumerate(ss):
        center = left + (k + 0.5) * (right - left) / 4
        v.tx(r, center, bottom + 35, names[k], 17)
        if not np.isfinite(means[:, k]).any():
            v.tx(r, center, y(0) - 18, "无有效IC", 16, fill="#627083")
        for j, h in enumerate(HORIZONS):
            z = means[j, k]
            if np.isfinite(z):
                r.append(
                    v.elem(
                        "rect",
                        {
                            "x": center + (j - 3) * 39 - 17.5,
                            "y": min(y(z), y(0)),
                            "width": 35,
                            "height": abs(y(z) - y(0)),
                            "fill": colors[j],
                        },
                    )
                )
    v.tx(r, 790, 733, "Mean RankIC(t_HAC) / ICIR", 21, bold=True)
    xs = [98, 340, 633, 926, 1219, 1512]
    ytop = 762
    rh = 34
    for row in range(8):
        for col in range(5):
            r.append(
                v.elem(
                    "rect",
                    {
                        "x": xs[col],
                        "y": ytop + row * rh,
                        "width": xs[col + 1] - xs[col],
                        "height": rh,
                        "fill": "#f0f1f3" if row == 0 else "white",
                        "stroke": "#b9c5d5",
                    },
                )
            )
            if row == 0:
                label = "预测期限" if col == 0 else names[col - 1]
            elif col == 0:
                label = f"{HORIZONS[row-1]}日"
            else:
                a = stats[ss[col - 1]]["ic"][str(HORIZONS[row - 1])]["rank"]
                tlabel = "样本不足" if a["t"] is None else num(a["t"], 1)
                label = (
                    "无有效IC" if a["mean"] is None else f'{a["mean"]:.4f} ({tlabel}) / {num(a["icir"],2)}'
                )
            v.tx(r, (xs[col] + xs[col + 1]) / 2, ytop + row * rh + 23, label, 15, bold=row == 0)
    v.save_svg_png(None, "02_segmented_ic", r)
    old.output_html(
        "02_segmented_ic",
        "分段平均IC",
        "四段独立统计；请在上游按预测期限剔除跨段收益标签；ICIR不年化，t为HAC调整值。",
    )


def chart03(chunks, metrics, scheme):
    prefix = "eq" if scheme == "equal" else "mv"
    weight = "等权" if scheme == "equal" else "自由流通市值加权"
    records = []
    for k, s in enumerate(BOUNDS):
        stem = ("03_layered_backtest" if scheme == "equal" else "03_layered_backtest_mv") + (
            "" if k == 0 else "_" + s
        )
        vals = np.array([metrics[s][f"{prefix}_Q{j}"]["cagr"] for j in range(1, 6)], float)
        benchmark = metrics[s]["benchmark100002"]["cagr"]
        finite = vals[np.isfinite(vals)]
        rho = (
            float(spearmanr(range(1, 6), vals).statistic)
            if np.isfinite(vals).all() and np.ptp(vals) > 0
            else None
        )
        records.append(
            dict(
                sample=s,
                Q1=vals[0],
                Q2=vals[1],
                Q3=vals[2],
                Q4=vals[3],
                Q5=vals[4],
                基准=benchmark,
                单调性ρ=rho,
            )
        )
        W, H = 1696, 927
        r = v.svg_frame(W, H)
        left, right, top, bottom = 108, 1651, 136, 803
        allvals = np.r_[finite * 100, 0, ([] if benchmark is None else [benchmark * 100])]
        lo = float(allvals.min() - 5)
        hi = float(allvals.max() + 5)
        y = lambda z: bottom - (z - lo) / (hi - lo) * (bottom - top)
        v.tx(r, W / 2, 47, f"因子分组收益与单调性（{LABELS[s]}·{weight}）", 28, bold=True)
        v.ln(r, 124, 98, 169, 98, "#555555", 2, **{"stroke-dasharray": "7 5"})
        v.tx(r, 180, 105, "基准（输入列 benchmark100002）", 20, anchor="start")
        for z in v.MaxNLocator(6).tick_values(lo, hi):
            if lo <= z <= hi:
                v.ln(r, left, y(z), right, y(z))
                v.tx(r, left - 17, y(z) + 6, f"{z:g}", 19, anchor="end")
        v.ln(r, left, top, left, bottom, "#b7c1ce")
        v.ln(r, left, bottom, right, bottom, "#b7c1ce")
        v.ln(r, left, y(0), right, y(0), "#8994a3")
        centers = np.array([left + (i + 0.5) * (right - left) / 5 for i in range(5)])
        for j, z in enumerate(vals * 100):
            if np.isfinite(z):
                r.append(
                    v.elem(
                        "rect",
                        {
                            "x": centers[j] - 86,
                            "y": min(y(z), y(0)),
                            "width": 172,
                            "height": abs(y(z) - y(0)),
                            "fill": PALETTE[j],
                        },
                    )
                )
                v.tx(r, centers[j], y(z) - 14 if z >= 0 else y(z) + 30, f"{z:.2f}%", 20)
            else:
                v.tx(r, centers[j], y(0) - 18, "不可计算", 20)
            v.tx(r, centers[j], 835, f"Q{j+1}", 20)
        if np.isfinite(vals).all():
            fit = np.polyval(np.polyfit(range(1, 6), vals * 100, 1), range(1, 6))
            r.append(
                v.elem(
                    "path",
                    {
                        "d": "M " + " L ".join(f"{xx} {y(yy)}" for xx, yy in zip(centers, fit)),
                        "stroke": "#7e8794",
                        "stroke-width": 2.5,
                        "stroke-dasharray": "9 6",
                        "fill": "none",
                    },
                )
            )
        if benchmark is not None:
            v.tx(r, left + 10, y(benchmark * 100) - 9, f"{benchmark:.2%}", 17, anchor="start")
            v.ln(
                r,
                left,
                y(benchmark * 100),
                right,
                y(benchmark * 100),
                "#555555",
                2,
                **{"stroke-dasharray": "7 5"},
            )
        cols = [f"{prefix}_Q{j}" for j in range(1, 6)]
        if not len(finite):
            svg_notice(
                r,
                ["五组账户证据不足，整段CAGR与单调性不可计算", "已知区间保留；整段缺失部分不填零"],
                x=260,
                y=340,
                width=1160,
            )
        v.tx(r, 30, (top + bottom) / 2, "年化收益(%)", 22, transform=f"rotate(-90 30 {(top+bottom)/2})")
        v.tx(r, left, 892, "Spearman ρ = " + num(rho), 21, anchor="start")
        v.save_svg_png(None, stem, r)
        old.output_html(
            stem,
            LABELS[s] + "·" + weight + "·分组收益与单调性",
            "按输入的连续账户净值计算年化收益。样本边界使用前一日净值作锚点。段内净值不完整时留空。",
        )
    return records


def chart07(chunks, metrics, scheme):
    prefix = "eq" if scheme == "equal" else "mv"
    weight = "等权" if scheme == "equal" else "自由流通市值加权"
    stem = "07_segmented_nav" if scheme == "equal" else "07_segmented_nav_mv"
    f = pd.concat(chunks.values())
    cols = [f"{prefix}_Q{j}" for j in range(1, 6)]
    t = f.index.as_unit("ns").asi8 / 864e11
    seg = np.concatenate([np.full(len(chunks[s]), i) for i, s in enumerate(BOUNDS)])
    actual = f.loc[f.index.hour != 9, cols]
    known = actual.to_numpy()[np.isfinite(actual.to_numpy())]
    single_cash = bool(len(known) and actual.notna().sum().max() <= 1 and np.allclose(known, 1))
    missing = actual.index[actual.isna().any(axis=1)]
    since = str(missing[0].date()) if len(missing) else "首次执行日"
    notes = [status_note(metrics, s, cols) for s in BOUNDS]
    notice = (
        [
            "仅期初空仓净值可验证，" + since + "起不可计算",
            "未形成可认证策略净值路径；已知值保留，未知区间断开",
        ]
        if single_cash
        else ["本组模型净值证据不足", "没有可绘制的有效净值；不使用锚点替代收益"] if not len(known) else []
    )
    cfg = v.read_template_data((v.MASTER / "07_segmented_nav.html").read_text(encoding="utf8"), "data")
    finite = f[cols].to_numpy()
    finite = finite[np.isfinite(finite)]
    upper = max(1.1, float(finite.max()) * 1.03) if len(finite) else 1.1
    cfg.update(
        dates=[str(x.date()) + (" 期初锚点" if x.hour == 9 else "") for x in f.index],
        x=t.tolist(),
        nav=f[cols].to_numpy(),
        segments=seg.tolist(),
        xlim=[t[0], t[-1]],
        ylims=[[0, upper], [0, upper]],
        status_notes=notes,
        notice=notice,
    )
    replacements = {
        "分段绝对收益曲线": f"分段净值（{weight}）",
        "for(let v=0;v<=d.ylims[0][1];v++)": "for(let v=0;v<=d.ylims[0][1];v+=d.ylims[0][1]/5)",
        "String(v));}": "v.toFixed(2));}",
        "d.names.forEach((name,i)=>": "d.names.forEach((name,i)=>",
    }
    replacements["const overlay=el('g',"] = (
        "if(d.notice.length){el('rect',{x:230,y:245,width:1080,height:118,rx:8,fill:'#f5f8fc',stroke:'#c9d4e3'});d.notice.forEach((z,i)=>el('text',{x:770,y:287+i*34,'text-anchor':'middle','font-size':19,fill:'#435873'},z));}const overlay=el('g',"
    )
    v.dynamic_svg(None, stem, v.MASTER / "07_segmented_nav.html", cfg, replacements)


def chart05(turnover, output):
    frames = []
    segs = []
    for k, s in enumerate(BOUNDS):
        a = bounded(turnover, s)["eq_Q5"]
        if a.empty:
            continue
        if (a.dropna() < 0).any():
            raise ValueError("换手率不能为负")
        monthly = a.resample("ME").apply(lambda x: x.sum(min_count=1) if x.notna().all() else np.nan)
        if monthly.index[-1] > a.index[-1]:
            monthly.index = list(monthly.index[:-1]) + [a.index[-1]]
        # Missing months remain missing; rolling summaries require all months in their window.
        roll = monthly.rolling(12, min_periods=1).apply(
            lambda x: float(np.mean(x)) if np.isfinite(x).all() else np.nan, raw=True
        )
        frames.append(pd.DataFrame({"单边换手率": monthly, "12个月均值": roll}))
        segs.extend([k] * len(monthly))
    if not frames:
        placeholder("05_turnover_monthly", "月度单边换手率", "未提供可核验的模型成交记录")
        return
    m = pd.concat(frames)
    m.to_csv(v.OUT / "05_turnover_monthly_data.csv", encoding="utf-8-sig")
    cfg = {
        "frequency": "月度",
        "window": 12,
        "dates": [str(x.date()) for x in m.index],
        "values": m.iloc[:, 0].to_numpy() * 100,
        "rolling": m.iloc[:, 1].to_numpy() * 100,
        "segments": segs,
        "start": str(m.index[0].date()),
        "end": str(m.index[-1].date()),
        "source": "G5等权账户输入的单边换手，逐段展示月内合计和12个月均值",
    }
    cfg["status_note"] = f"完整可计算月份 {int(m.iloc[:,0].notna().sum())}/{len(m)}；缺日的月份不当作0"
    cfg["notice"] = (
        []
        if m.iloc[:, 0].notna().any()
        else ["尚无完整可核验的月度成交换手", "仅初始空仓日无成交，不能据此认定整月换手为0"]
    )
    replacements = {
        "双边换手率": "单边换手率",
        "次调仓滚动均值": "个月滚动均值",
        "次均值": "个月均值",
        "if(v===null){start=true;continue;}path+=": "if(v===null){start=true;continue;}if(i>0&&d.segments[i]!==d.segments[i-1])start=true;path+=",
        "const overlay=el('g',": "if(d.notice.length){el('rect',{x:230,y:245,width:1080,height:118,rx:8,fill:'#f5f8fc',stroke:'#c9d4e3'});d.notice.forEach((z,i)=>el('text',{x:770,y:287+i*34,'text-anchor':'middle','font-size':19,fill:'#435873'},z));}const overlay=el('g',",
    }
    v.dynamic_svg(None, "05_turnover_monthly", v.MASTER / "05_turnover_monthly.html", cfg, replacements)


def chart06(folder):
    path = folder / "correlation/correlation.json"
    if not path.exists():
        raise ValueError("请提供 correlation/correlation.json 同日四因子截面")
    raw = json.loads(path.read_text(encoding="utf8"))
    if (
        raw.get("kind")
        not in {"same_date_raw_factor_cross_section", "real_same_date_raw_factor_cross_section"}
        or len(raw.get("names", [])) != 4
    ):
        raise ValueError("请提供同一日期四个原始因子的截面输入")
    old.chart06({"correlation": raw})
    actual = json.loads((v.OUT / "06_correlation_matrix_data.json").read_text(encoding="utf8"))
    ii = np.tril_indices(4, -1)
    np.testing.assert_allclose(
        np.asarray(actual["correlation"], float)[ii],
        np.asarray(raw["correlation"], float)[ii],
        rtol=1e-12,
        atol=1e-14,
        equal_nan=True,
    )
    np.testing.assert_array_equal(np.asarray(actual["pair_counts"])[ii], np.asarray(raw["pair_counts"])[ii])
    root = etree.fromstring((v.OUT / "06_correlation_matrix.svg").read_bytes())
    for tx in v.texts(root):
        if tx.text in raw["names"]:
            tx.set("font-size", "14")
    for i, j in zip(*ii):
        v.tx(
            root,
            149 + (j + 0.5) * 955 / 4,
            125 + (i + 0.5) * 955 / 4 + 35,
            "n=" + str(raw["pair_counts"][i][j]),
            14,
            fill="#435873",
        )
    v.save_svg_png(None, "06_correlation_matrix", root)
    old.output_html(
        "06_correlation_matrix",
        "相关性矩阵",
        f'截面日期：{raw["date"]}；按输入的四列原值计算截面 Spearman 相关，每对因子独立过滤缺失。有效观测数：'
        + str(np.asarray(raw["pair_counts"])[ii].tolist())
        + "。",
    )
    return raw


def chart08(chunks, metrics):
    source = v.MASTER / "08_Q5三种赋权方式对照.html"
    master = source.read_text(encoding="utf8")
    cfg = v.read_template_data(master, "data")
    views = re.findall(r"<svg[\s\S]*?</svg>", master)
    f = pd.concat(chunks.values())
    columns = ["eq_Q5", "mv_Q5", "risk_G5"]
    nav = f[columns].to_numpy()
    bn = f["benchmark100002"].to_numpy()
    seg = np.concatenate([np.full(len(chunks[s]), i) for i, s in enumerate(BOUNDS)])
    t = f.index.as_unit("ns").asi8 / 1e6
    labels = [str(x.date()) + (" 期初锚点" if x.hour == 9 else "") for x in f.index]
    tlim = [t[0], t[-1]]
    actual_nav = nav[f.index.hour != 9]
    initial_only = []
    # A lone initial cash observation is retained in evidence, not shown as a return path.
    # A proven multi-day cash-waiting path is shown and explicitly labeled as cash.
    for j, col in enumerate(columns):
        finite = actual_nav[:, j][np.isfinite(actual_nav[:, j])]
        only = bool(len(finite) <= 1 and (not len(finite) or np.allclose(finite, 1)))
        initial_only.append(only)
        if only:
            nav[:, j] = np.nan
    summaries = {
        col: "；".join(LABELS[s] + "：" + metrics[s][col]["path_status"] for s in BOUNDS) for col in columns
    }
    cash_only = [
        all(
            metrics[s][col]["activity_class"].startswith("cash_")
            for s in BOUNDS
            if metrics[s][col].get("known_nav_days", 0)
        )
        for col in columns
    ]
    ret = np.full_like(nav, np.nan)
    br = np.full(len(nav), np.nan)
    dd = np.full_like(nav, np.nan)
    for k, s in enumerate(BOUNDS):
        ix = np.flatnonzero(seg == k)
        if not len(ix):
            continue
        ret[ix] = f.iloc[ix][columns].pct_change(fill_method=None).to_numpy()
        br[ix] = f.iloc[ix]["benchmark100002"].pct_change(fill_method=None).to_numpy()
        ret[ix[0]] = np.where(np.isfinite(nav[ix[0]]), 0, np.nan)
        br[ix[0]] = 0 if np.isfinite(bn[ix[0]]) else np.nan
        rel = nav[ix] / bn[ix, None]
        dd[ix] = rel / np.maximum.accumulate(rel, axis=0) - 1
    for j, only in enumerate(initial_only):
        if only:
            ret[:, j] = np.nan
    daily = ret - br[:, None]
    relative = nav / bn[:, None] - 1
    cfg.update(
        times=t.tolist(),
        dates=labels,
        nav=nav,
        benchmark_nav=bn,
        excess=relative,
        drawdown=dd,
        seg_nav=nav,
        seg_b=bn,
        seg_e=relative,
        seg_dd=dd,
        daily_e=daily,
        strategy_display_status=summaries,
        initial_cash_only_hidden=initial_only,
    )
    ranges = [safe_bounds(daily), safe_bounds(dd)]
    detail_ranges = [
        safe_bounds(np.r_[nav.ravel(), bn], positive=True),
        safe_bounds(np.r_[dd.ravel(), 0]),
        safe_bounds(np.r_[relative.ravel(), daily.ravel()], pad=0.12),
    ]
    generated = []
    for view, raw in enumerate(views):
        root = etree.fromstring(raw.encode())
        boxes = [a["box"] for a in cfg["plots"][view]]
        lims = ranges if view == 0 else detail_ranges
        for a, lm in zip(cfg["plots"][view], lims):
            a["ylim"] = lm
        for n in range(1, 3 if view == 0 else 4):
            a = v.axis(root, n)
            box = boxes[n - 1]
            lm = lims[n - 1]
            v.update_yaxis(a, box, lm, percent=(view == 0 or n != 1))
            update_xaxis(a, box, tlim)
            lines = [e for e in a if (e.get("id") or "").startswith("line2d_")]
            fills = [e for e in a if "FillBetweenPolyCollection_" in (e.get("id") or "")]
            if view == 0:
                zero = next(
                    (e for e in lines if any("#909aaa" in p.get("style", "") for p in v.paths(e))), None
                )
                prototypes = {
                    c: next(e for e in lines if any(c in p.get("style", "") for p in v.paths(e)))
                    for c in v.SC
                }
                for e in lines:
                    a.remove(e)
                if zero is not None:
                    v.draw(a, zero, [t[0], t[-1]], [0, 0], box, lm, tlim, None)
                for j, c in enumerate(v.SC):
                    v.draw(a, prototypes[c], t, (daily if n == 1 else dd)[:, j], box, lm, tlim, seg)
            else:
                j = view - 1
                colors = {1: ["#205faa", "#959da8"], 2: ["#406ea9"], 3: ["#d9c6eb", "#7c459e"]}[n]
                prototypes = {
                    c: next(e for e in lines if any(c in p.get("style", "") for p in v.paths(e)))
                    for c in colors
                }
                divider = next(
                    (e for e in lines if any("#bdc5d0" in p.get("style", "") for p in v.paths(e))), None
                )
                fillproto = copy.deepcopy(fills[0]) if fills else None
                for e in lines + fills:
                    a.remove(e)
                if fillproto is not None:
                    v.draw(
                        a, fillproto, t, dd[:, j] if n == 2 else relative[:, j], box, lm, tlim, seg, True
                    )
                values = {1: [nav[:, j], bn], 2: [dd[:, j]], 3: [daily[:, j], relative[:, j]]}[n]
                for c, y in zip(colors, values):
                    v.draw(a, prototypes[c], t, y, box, lm, tlim, seg)
                if divider is not None:
                    for k in (1, 2, 3):
                        ix = np.flatnonzero(seg == k)
                        if len(ix):
                            v.draw(a, divider, [t[ix[0]], t[ix[0]]], lm, box, lm, tlim, None)
        if view:
            tx = v.texts(v.axis(root, 4))
            assert len(tx) == 20
            if cash_only[view - 1] and not initial_only[view - 1]:
                tx[5].text = "空仓账户"
            for k, s in enumerate(BOUNDS):
                chunk = chunks[s]
                tx[k + 1].text = (
                    (
                        str(chunk.index[1].date())[:7].replace("-", ".")
                        + "–"
                        + str(chunk.index[-1].date())[:7].replace("-", ".")
                    )
                    if len(chunk) > 1
                    else LABELS[s] + "未执行"
                )
                for row, key in enumerate([columns[view - 1], "benchmark100002", columns[view - 1]]):
                    value = metrics[s][key]["annual_net_excess" if row == 2 else "cagr"]
                    tx[6 + row * 5 + k].text = num(value, 2, True)
        for tx in v.texts(root):
            if tx.text:
                tx.text = (
                    tx.text.replace("指数权重归一化", "自由流通市值加权")
                    .replace("超额回撤", "相对净值回撤")
                    .replace("超额收益（相对NAV）", "累计相对净值收益")
                    .replace("累积超额收益", "累计相对净值收益")
                    .replace("日超额", "日超额收益率")
                )
            if tx.text == "超额":
                tx.text = "年化净超额"
            if view and cash_only[view - 1] and not initial_only[view - 1] and tx.text == "策略NAV":
                tx.text = "空仓NAV"
        if view and initial_only[view - 1]:
            svg_notice(
                root,
                ["本赋权方式尚无可认证的投资净值路径", "基准独立展示；初始空仓点不替代策略收益"],
                x=240,
                y=120,
                width=640,
            )
        if view == 0 and all(initial_only):
            svg_notice(
                root,
                ["尚无可认证的已投资因子策略路径", "仅初始空仓点不能替代策略收益"],
                x=200,
                y=130,
                width=720,
            )
        generated.append(v.svg_text(root))
    out = v.replace_template_data(
        master, "data", json.dumps(v.clean(cfg), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    )
    iterator = iter(generated)
    out = re.sub(r"<svg[\s\S]*?</svg>", lambda _: next(iterator), out)
    for a, b in [
        ("指数权重归一化", "自由流通市值加权"),
        ("超额回撤", "相对净值回撤"),
        ("超额收益（相对NAV）", "累计相对净值收益"),
        ("累积超额收益", "累计相对净值收益"),
    ]:
        out = out.replace(a, b)
    # A missing observation is never converted to a plotted/tooltip zero.
    out = out.replace(
        "rows.forEach(t=>{const a=axes[t.axis]",
        "rows.forEach(t=>{if(t.y===null||!Number.isFinite(t.y))return;const a=axes[t.axis]",
    )
    out = out.replace(
        "(t.nav?t.y.toFixed(4):(t.y*100).toFixed(3)+'%')",
        "(t.y===null||!Number.isFinite(t.y)?'不可计算':t.nav?t.y.toFixed(4):(t.y*100).toFixed(3)+'%')",
    )
    import html

    states = (
        '<table style="margin:12px 22px;border-collapse:collapse;font-size:14px"><tr><th>赋权</th><th>实际可算状态</th></tr>'
        + "".join(
            '<tr><td style="padding:8px">'
            + label
            + "</td><td>"
            + html.escape(summaries[col])
            + "</td></tr>"
            for col, label in zip(columns, ["等权", "市值", "风险"])
        )
        + "</table>"
    )
    out = out.replace(
        "</html>",
        '<p style="padding:12px 22px">固定G5；全局账户连续，四段分别归一化展示。基准取自输入列 benchmark100002；段初锚点不计收益天数。未知净值留空。空仓等待的相对收益与回撤仅用于账户比较。</p>'
        + states
        + "</html>",
    )
    out = update_weight_comparison(out)
    generated = re.findall(r"<svg[\s\S]*?</svg>", out)
    stem = "08_q5_weight_comparison"
    (v.OUT / (stem + ".html")).write_text(out, encoding="utf8")
    for k, svg in enumerate(generated):
        p = v.OUT / (stem + ("" if k == 0 else "_" + str(k)) + ".svg")
        p.write_text(svg, encoding="utf8")
        v.raster(p, p.with_suffix(".png"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--node", type=Path, default=NODE)
    ap.add_argument("--node-packages", type=Path, default=PACKAGES)
    a = ap.parse_args()
    output = a.output.resolve()
    folder = a.input.resolve()
    output.mkdir(parents=True, exist_ok=True)
    v.OUT = output / "图表"
    v.OUT.mkdir(exist_ok=True)
    v.NODE = a.node
    v.PACKAGES = a.node_packages
    v.SAMPLES = list(BOUNDS)
    v.update_xaxis = update_xaxis
    old.SAMPLE_BOUNDS = BOUNDS
    global_nav = read_csv(folder / "global_nav.csv")
    if not set(COLS) <= set(global_nav):
        raise ValueError("global_nav缺少列：" + str(set(COLS) - set(global_nav)))
    global_nav = global_nav[COLS]
    if global_nav.empty:
        raise ValueError("全局净值为空")
    if (global_nav.where(global_nav.notna()) <= 0).any().any():
        raise ValueError("已知净值必须为正；非正账户需先处理破产边界")
    mask = np.zeros(len(global_nav), bool)
    for s in BOUNDS:
        mask |= (global_nav.index >= BOUNDS[s][0]) & (global_nav.index <= BOUNDS[s][1])
    if not mask.all():
        raise ValueError("全局净值包含样本边界以外的交易日")
    chunks, segment_meta = segments(global_nav)
    metrics = {}
    frames = {}
    stats = {}
    for s in BOUNDS:
        f = read_csv(folder / "ic" / f"{s}.csv")
        needed = [f"rank_{h}" for h in sorted(set(range(1, 61)) | set(HORIZONS))] + [
            f"pearson_{h}" for h in HORIZONS
        ]
        if not set(needed) <= set(f):
            raise ValueError(f"{s}缺少IC期限列")
        if not f.empty and (
            f.index[0] < pd.Timestamp(BOUNDS[s][0]) or f.index[-1] > pd.Timestamp(BOUNDS[s][1])
        ):
            raise ValueError("IC样本日期越界")
        frames[s] = f
        ic = {}
        for h in sorted(set(range(1, 61)) | set(HORIZONS)):
            ic[str(h)] = {"rank": hac(f[f"rank_{h}"], h)}
            valid = f[f"rank_{h}"].dropna().index
            ic[str(h)]["rank"]["valid_interval"] = (
                [str(valid[0].date()), str(valid[-1].date())] if len(valid) else None
            )
            if h in HORIZONS:
                ic[str(h)]["pearson"] = hac(f[f"pearson_{h}"], h)
        stats[s] = {
            "actual_interval": [str(f.index[0].date()), str(f.index[-1].date())] if len(f) else None,
            "ic": ic,
            "half_life": half_life({h: ic[str(h)]["rank"]["mean"] for h in range(1, 61)}),
            "half_life_use": "诊断；不选参",
        }
        c = chunks[s]
        metrics[s] = {
            col: metric(
                c[col].to_numpy() if len(c) else [],
                c["benchmark100002"].to_numpy() if len(c) and col != "benchmark100002" else None,
            )
            for col in COLS
        }
    turnover = read_csv(folder / "turnover_daily.csv")
    if "eq_Q5" not in turnover:
        raise ValueError("换手缺少eq_Q5列")
    if not turnover.index.equals(global_nav.index):
        raise ValueError("换手日期须与全局净值交易日逐日一致，不能以缺行当零")
    metadata = (
        json.loads((folder / "run_metadata.json").read_text(encoding="utf8"))
        if (folder / "run_metadata.json").exists()
        else {"运行元数据": "未提供"}
    )

    # Disallow credentials from accidentally becoming a report payload.
    def remove_secrets(z):
        if isinstance(z, dict):
            return {
                k: remove_secrets(x)
                for k, x in z.items()
                if not any(
                    q in k.lower() for q in ["password", "passwd", "secret", "token", "credential", "密码"]
                )
            }
        if isinstance(z, list):
            return [remove_secrets(x) for x in z]
        return z

    metadata = remove_secrets(metadata)
    for s, chunk in chunks.items():
        for col in COLS:
            known = np.isfinite(chunk[col].to_numpy()) & (chunk[col].to_numpy() > 0)
            bad = np.flatnonzero(~known)
            prefix = max(0, (int(bad[0]) if len(bad) else len(known)) - 1)
            metrics[s][col].update(
                verified_prefix_return_days=prefix,
                verified_prefix_end=str(chunk.index[prefix].date()) if prefix else None,
                known_return_observations=int(known[1:].sum()),
                first_missing_date=str(chunk.index[bad[0]].date()) if len(bad) else None,
            )
            if metrics[s][col]["reason"]:
                metrics[s][col]["account_evidence_reason"] = account_reason(metadata, s, col)
    attach_account_activity(folder, global_nav, metrics)
    v.STATS = stats
    if any(np.isfinite(f[[f"rank_{h}" for h in HORIZONS]].to_numpy()).any() for f in frames.values()):
        old.chart01(folder, frames)
    else:
        placeholder("01_ic_series", "IC时序", "四段均无有效IC，不可计算；未填零或插值")
    chart02(stats)
    layered = {w: chart03(chunks, metrics, w) for w in ["equal", "mv"]}
    # Reuse the master decay interaction and only replace its legacy sample label.
    old.chart04(folder)
    for k, s in enumerate(BOUNDS):
        stem = "04_factor_decay" + ("" if k == 0 else "_" + s)
        p = v.OUT / (stem + ".html")
        if not p.exists():
            placeholder(stem, LABELS[s] + "·因子衰减", "无有效IC，半衰期不可计算")
    chart05(turnover, output)
    chart07(chunks, metrics, "equal")
    chart07(chunks, metrics, "mv")
    correlation = chart06(folder)
    chart08(chunks, metrics)
    normalized = pd.concat(
        [
            f.assign(segment=s, is_anchor=[True] + [False] * (len(f) - 1))
            for s, f in chunks.items()
            if len(f)
        ]
    )
    normalized.to_csv(output / "分段展示净值.csv", index_label="observation_time", encoding="utf-8-sig")
    # Hash exact rendering inputs; source snapshot/panel manifests are retained upstream.
    input_files = (
        [
            folder / "global_nav.csv",
            folder / "turnover_daily.csv",
            folder / "account_daily_audit.csv",
            folder / "run_metadata.json",
            folder / "continuous_engine_metadata.json",
        ]
        + list((folder / "ic").glob("*.csv"))
        + list((folder / "correlation").glob("*"))
    )
    hashes = {str(p.relative_to(folder)): v.digest(p) for p in sorted(input_files) if p.is_file()}
    original_hashes = {
        str(p.relative_to(ROOT)): v.digest(p) for p in (ROOT / "视觉模板").glob("*") if p.is_file()
    }
    audit = {
        "input_sha256": hashes,
        "template_sha256": original_hashes,
        "global_rows": len(global_nav),
        "global_missing_by_column": global_nav.isna().sum().to_dict(),
        "segments": segment_meta,
        "no_fill_or_drop_nav": True,
        "continuous_account_input": True,
        "factor_parameters": metadata.get("factor_parameters"),
        "strategy_horizon": metadata.get("strategy_horizon"),
        "fixed_long_group": "G5",
        "benchmark": metadata.get("benchmark"),
        "anchor_excluded_from_return_count": True,
        "statistic_definitions": {
            "annualization": 252,
            "volatility": "sample std of daily return * sqrt(252)",
            "sharpe_no_rf": "mean daily return / sample std * sqrt(252)",
            "information_ratio": "mean(strategy return - benchmark return) / sample std * sqrt(252)",
            "annual_net_excess": "strategy CAGR - benchmark CAGR",
            "max_drawdown": "max(1 - segment NAV / running segment high), anchor included",
            "relative_max_drawdown": "same drawdown formula on strategy NAV / benchmark NAV",
        },
    }
    audit.update(
        historical_status=metadata.get("historical_status_policy"), no_posthoc_NAV_interpolation=True
    )
    v.dump(output / "输入核验.json", audit)
    v.dump(
        output / "图表指标.json",
        {
            "meta": metadata,
            "contract": audit,
            "samples": stats,
            "performance": metrics,
            "layered": layered,
            "correlation": {
                k: value for k, value in correlation.items() if k not in ["factor_values", "securities"]
            },
            "account_activity_source": "account_daily_audit.csv",
        },
    )
    print("GENERATED", output, "charts", len(list(v.OUT.glob("*.html"))), flush=True)


if __name__ == "__main__":
    main()
