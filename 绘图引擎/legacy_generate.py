"""Render IC history, decay and cross-sectional correlations from caller inputs."""

import copy, json, re, html
import numpy as np
import pandas as pd
from lxml import etree
import visual as v
from ic_cursor_style import update_ic_cursor
from factor_stats import HORIZONS


def output_html(stem, title, description):
    svg = (v.OUT / f"{stem}.svg").read_text(encoding="utf8")
    (v.OUT / f"{stem}.html").write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'
        + html.escape(title)
        + '</title><style>body{margin:0;background:#f5f7fa;font-family:"Microsoft YaHei",Arial}main{max-width:1500px;margin:20px auto}svg{display:block;width:100%;height:auto;background:white}p{line-height:1.6;padding:0 20px}</style><main>'
        + svg
        + "<p>"
        + html.escape(description)
        + "</p></main></html>",
        encoding="utf8",
    )


def chart01(folder, frames):
    master = (v.MASTER / "01_ic_series.html").read_text(encoding="utf8")
    cfg = v.read_template_data(master, "ic-data")
    root = etree.fromstring(re.search(r"<svg[\s\S]*?</svg>", master).group().encode())
    figure = root.xpath('.//s:g[@id="figure_1"]', namespaces=v.NS)[0]
    oldaxes = [v.axis(root, i) for i in range(1, 7)]
    oldboxes = cfg["boxes"]
    oldH = cfg["height"]
    W = cfg["width"]
    pitch = (oldboxes[0][1] - oldboxes[1][1]) * oldH
    newH = oldH + pitch
    # Additional 10-day panel keeps existing row height, gaps and six original colors.
    root.set("viewBox", f"0 0 {W} {newH}")
    root.set("height", f"{newH}pt")
    for tx in v.texts(root):
        if tx.text:
            tx.text = tx.text.replace("1/5/20/60/120/250", "1/5/10/20/60/120/250")
    white = root.xpath('.//s:g[@id="patch_1"]/s:path', namespaces=v.NS)[0]
    white.set("d", f"M 0 {newH} L {W} {newH} L {W} 0 L 0 0 z")
    f = pd.concat(frames.values())
    roll = pd.concat([a.rolling(30, min_periods=30).mean() for a in frames.values()])
    t = f.index.as_unit("ns").asi8 / 864e11
    tlim = [t[0], t[-1]] if t[0] != t[-1] else [t[0] - 0.5, t[0] + 0.5]
    seg = np.concatenate([np.full(len(a), i) for i, a in enumerate(frames.values())])
    limit = max(abs(z) for z in cfg["ylim"])
    outside = f[[f"rank_{h}" for h in HORIZONS]].abs().max().max() > limit
    if outside:
        cfg["ylim"] = [-1.05, 1.05]
    prototypes = [copy.deepcopy(a) for a in oldaxes]
    for a in oldaxes:
        a.getparent().remove(a)
    boxes = []
    firsttop = (1 - oldboxes[0][1] - oldboxes[0][3]) * oldH
    for i, (h, k) in enumerate(zip(HORIZONS, [0, 1, 2, 2, 3, 4, 5])):
        a = copy.deepcopy(prototypes[k])
        oldbox = oldboxes[k]
        oldtop = (1 - oldbox[1] - oldbox[3]) * oldH
        newtop = firsttop + i * pitch
        wrapper = v.elem("g", {"transform": f"translate(0 {newtop-oldtop})"})
        wrapper.append(a)
        figure.append(wrapper)
        a.set("id", f"axes_{i+1}")
        lines = [e for e in a if (e.get("id") or "").startswith("line2d_")]
        for e in lines:
            a.remove(e)
        v.draw(a, lines[0], t, f[f"rank_{h}"], oldbox, cfg["ylim"], tlim, seg, W=W, H=oldH)
        v.draw(a, lines[1], t, roll[f"rank_{h}"], oldbox, cfg["ylim"], tlim, seg, W=W, H=oldH)
        v.draw(a, lines[2], [t[0], t[-1]], [0, 0], oldbox, cfg["ylim"], tlim, None, W=W, H=oldH)
        v.update_xaxis(a, oldbox, tlim, W, oldH, unit=864e11)
        if outside:
            v.update_yaxis(a, oldbox, cfg["ylim"], W=W, H=oldH)
        if h == 10:
            for e in a.iter():
                if e.text:
                    e.text = e.text.replace("20日", "10日")
                for key, val in list(e.attrib.items()):
                    e.set(key, val.replace("#d62728", "#e377c2").replace("#D62728", "#E377C2"))
        boxes.append(
            [oldbox[0], 1 - (newtop + oldbox[3] * oldH) / newH, oldbox[2], oldbox[3] * oldH / newH]
        )
    cfg.update(
        horizons=HORIZONS,
        boxes=boxes,
        height=newH,
        x=t.tolist(),
        xlim=tlim,
        dates=[str(d)[:10] for d in f.index],
        source="输入的逐日RankIC；各段单独计算30日滚动均值",
        values={str(h): f[f"rank_{h}"].to_numpy() for h in HORIZONS},
        rolling={str(h): roll[f"rank_{h}"].to_numpy() for h in HORIZONS},
    )
    out = v.replace_template_data(
        master,
        "ic-data",
        json.dumps(v.clean(cfg), ensure_ascii=False, allow_nan=False, separators=(",", ":")),
    )
    out = re.sub(r"<svg[\s\S]*?</svg>", lambda _: v.svg_text(root), out)
    out = out.replace("'#FF7F0E','#D62728'", "'#FF7F0E','#E377C2','#D62728'")
    out = out.replace("1/5/20/60/120/250", "1/5/10/20/60/120/250")
    out = update_ic_cursor(out)
    (v.OUT / "01_ic_series.html").write_text(out, encoding="utf8")
    (v.OUT / "01_ic_series.svg").write_text(v.svg_text(root), encoding="utf8")
    v.raster(v.OUT / "01_ic_series.svg", v.OUT / "01_ic_series.png")
    return cfg


def chart04(folder):
    for s in v.SAMPLES:
        stats = v.STATS[s]
        points = []
        for h in range(1, 61):
            a = stats["ic"][str(h)]["rank"]
            if a["mean"] is None:
                continue
            p = {
                "horizon": h,
                "ic_mean": a["mean"],
                "n": a["n"],
                "lags": a["lag"],
                "se": a["se"],
                "z": a["t"],
            }
            if a["se"] is not None:
                p.update(low=a["low"], high=a["high"])
            points.append(p)
        if not points:
            continue
        note = stats["half_life"]["reason"] or f"半衰期 {stats['half_life']['value']:.2f}个交易日"
        data = {
            "source": s + " · 输入的RankIC；统一HAC；从1日IC起算半衰期",
            "points": points,
            "direction": 1 if points[0]["ic_mean"] >= 0 else -1,
            "workflow_half_life": stats["half_life"]["value"],
            "half_life_note": ("样本外" if s == "oos" else "样本" + s[-1]) + " · " + note,
        }
        replace = {
            "const failure=P.find": "model.half=input.workflow_half_life;model.peak=P.find(p=>p.horizon===1)||P[0];\nconst failure=P.find",
            "if(Number.isFinite(a.low)&&Number.isFinite(b.low))": "if(b.horizon===a.horizon+1&&Number.isFinite(a.low)&&Number.isFinite(b.low))",
            "P.map((p,i)=>(i?'L':'M')+x(p.horizon)+' '+y(p.ic_mean))": "P.map((p,i)=>(i&&p.horizon===P[i-1].horizon+1?'L':'M')+x(p.horizon)+' '+y(p.ic_mean))",
            "for(let v=ylo;": "el('text',{x:1145,y:62,'text-anchor':'end','font-size':13},input.half_life_note);\nfor(let v=ylo;",
        }
        source = (v.MASTER / "04_factor_decay.html").read_text(encoding="utf8")
        interpolation = re.search(r"if\(!p\)\{const a=P.filter[\s\S]*?estimated=true;\}", source).group()
        replace[interpolation] = "if(!p){overlay.replaceChildren();svg.dataset.selected=String(h);return;}"
        stem = "04_factor_decay" if s == "sample1" else "04_factor_decay_" + s
        v.dynamic_svg(folder, stem, v.MASTER / "04_factor_decay.html", data, replace)
        p = v.OUT / (stem + ".html")
        text = p.read_text(encoding="utf8")
        note = stats["half_life"]["reason"] or f"半衰期 {stats['half_life']['value']:.2f}个交易日"
        text = (
            text.replace(
                "</body>",
                '<p style="padding:0 20px">'
                + s
                + "；"
                + note
                + "；95%置信区间使用统一HAC；置信区间触零不等同于半衰期。</p></body>",
            )
            if "</body>" in text
            else text.replace(
                '<script id="data"',
                "<p>" + s + "；" + note + '；置信区间触零不等同于半衰期。</p><script id="data"',
            )
        )
        p.write_text(text, encoding="utf8")


def chart06(meta):
    raw = meta.get("correlation")
    names = (raw or {}).get("names", ["本因子"] + [f"对照因子{i}" for i in range(1, 10)])
    n = len(names)
    corr = None
    counts = None
    if raw:
        if not raw.get("date") or not raw.get("sample") or raw["sample"] not in SAMPLE_BOUNDS:
            raise ValueError("相关矩阵须提供截面日期及样本")
        if not SAMPLE_BOUNDS[raw["sample"]][0] <= raw["date"] <= SAMPLE_BOUNDS[raw["sample"]][1]:
            raise ValueError("相关截面超出样本")
        data = np.asarray(raw["factor_values"], float)
        if data.ndim != 2 or data.shape[1] != n or n < 2 or len(set(names)) != n or np.isinf(data).any():
            raise ValueError("相关截面维度或因子名错误")
        corr = np.full((n, n), np.nan)
        counts = np.zeros((n, n), int)
        from scipy.stats import spearmanr

        for i in range(n):
            for j in range(i):
                ok = np.isfinite(data[:, i]) & np.isfinite(data[:, j])
                counts[i, j] = ok.sum()
                if ok.sum() >= 3 and np.ptp(data[ok, i]) > 0 and np.ptp(data[ok, j]) > 0:
                    corr[i, j] = spearmanr(data[ok, i], data[ok, j]).statistic
    palette = v.read(v.MASTER / "06色带.json")

    def prior_color(value):
        return palette[max(0, min(len(palette) - 1, round((1 - value) / 2 * (len(palette) - 1))))]

    # Continuous diverging ramp; preserve the original negative-blue anchors.
    stops = [
        (-1.0, prior_color(-1.0)),
        (-0.75, prior_color(-0.75)),
        (-0.5, prior_color(-0.5)),
        (-0.25, prior_color(-0.25)),
        (0.0, "#ffffff"),
        (0.25, "#fbd4ce"),
        (0.5, "#f49a89"),
        (0.75, "#d65358"),
        (1.0, "#9b0a30"),
    ]
    rgb = np.array([[int(c[k : k + 2], 16) for k in (1, 3, 5)] for _, c in stops], float)
    levels = np.array([x for x, _ in stops])

    def color(value):
        channels = [round(float(np.interp(value, levels, rgb[:, k]))) for k in range(3)]
        return "#" + "".join(f"{x:02x}" for x in channels)

    def text_color(value):
        c = color(value)
        luma = sum(w * int(c[k : k + 2], 16) for w, k in zip((0.2126, 0.7152, 0.0722), (1, 3, 5))) / 255
        return "white" if luma < 0.48 else "#101625"

    W, H = 1349, 1166
    r = v.svg_frame(W, H)
    l, top, right, bottom = 149, 125, 1104, 1079
    size = (right - l) / n
    v.tx(r, 655, 40, "相关性矩阵", 27, bold=True)
    for i, name in enumerate(names):
        v.tx(r, l + (i + 0.5) * size, 107, name, 17)
        v.tx(r, l - 15, top + (i + 0.5) * size + 6, name, 20, anchor="end")
        for j in range(n):
            value = None if corr is None or not np.isfinite(corr[i, j]) else corr[i, j]
            if i <= j:
                continue
            fill = "white" if value is None else color(value)
            r.append(
                v.elem(
                    "rect",
                    {
                        "class": "correlation-cell",
                        "data-row": i,
                        "data-col": j,
                        "x": l + j * size,
                        "y": top + i * size,
                        "width": size,
                        "height": size,
                        "fill": fill,
                        "stroke": "#c7d1de",
                    },
                )
            )
            v.tx(
                r,
                l + (j + 0.5) * size,
                top + (i + 0.5) * size + 6,
                "未提供" if corr is None else "不可计算" if value is None else f"{value:.2f}",
                18,
                fill=text_color(value) if value is not None else "#101625",
            )
    v.tx(r, 1210, 80, "spearman rho", 19)
    defs = v.elem("defs")
    gradient = v.elem(
        "linearGradient", {"id": "correlation-scale", "x1": "0%", "y1": "0%", "x2": "0%", "y2": "100%"}
    )
    for value, fill in reversed(stops):
        gradient.append(v.elem("stop", {"offset": f"{(1-value)*50:g}%", "stop-color": fill}))
    defs.append(gradient)
    r.append(defs)
    r.append(
        v.elem(
            "rect",
            {
                "class": "correlation-colorbar",
                "x": 1181,
                "y": 125,
                "width": 51,
                "height": 954,
                "fill": "url(#correlation-scale)",
            },
        )
    )
    for value in [-1, -0.7, -0.5, 0, 0.5, 0.7, 1]:
        yy = 125 + (1 - value) / 2 * 954
        v.ln(r, 1232, yy, 1245, yy, "#333333")
        v.tx(r, 1253, yy + 6, f"{value:.1f}", 20, anchor="start")
    v.save_svg_png(None, "06_correlation_matrix", r)
    output_html(
        "06_correlation_matrix",
        "相关性矩阵",
        "用于因子入库审核或多因子比较；单因子report不包含。"
        + (
            "本实例未提供对照因子截面，未计算相关系数。"
            if raw is None
            else "截面日期：" + raw["date"] + "；保留正负号，不拼接不同日期。"
        ),
    )
    if corr is not None:
        v.dump(
            v.OUT / "06_correlation_matrix_data.json",
            {"correlation": corr, "pair_counts": counts, "date": raw["date"], "names": names},
        )
