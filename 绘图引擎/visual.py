"""Shared SVG primitives, chart templates and PNG export."""

import copy, hashlib, json, re, subprocess
from pathlib import Path
import numpy as np
from lxml import etree
from matplotlib.ticker import MaxNLocator

ROOT = Path(__file__).resolve().parent
MASTER = ROOT / "视觉模板"
NODE = None
PACKAGES = None
OUT = None
STATS = None
S = "http://www.w3.org/2000/svg"
NS = {"s": S}
SC = ["#2468b4", "#d38b26", "#8c4db1"]
SAMPLES = ["sample1", "sample2", "sample3"]


def digest(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda: f.read(2**20), b""):
            h.update(chunk)
    return h.hexdigest()


def clean(v):
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [clean(x) for x in v]
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    if isinstance(v, np.integer):
        return int(v)
    return v


def dump(p, v):
    Path(p).write_text(json.dumps(clean(v), ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")


def read(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def svg_text(r):
    return etree.tostring(r, encoding="unicode")


def axis(r, n):
    return r.xpath(f'//s:g[@id="axes_{n}"]', namespaces=NS)[0]


def texts(r):
    return r.xpath(".//s:text", namespaces=NS)


def paths(r):
    return r.xpath(".//s:path", namespaces=NS)


def elem(tag, attrs=None, text=None):
    e = etree.Element("{" + S + "}" + tag, attrib={k: str(v) for k, v in (attrs or {}).items()})
    e.text = text
    return e


def raster(svg_path, png_path):
    # Native SVG graphics rendering, no browser navigation or page execution.
    js = "const fs=require('fs'),sharp=require(process.argv[1]);let s=fs.readFileSync(process.argv[2],'utf8');s=s.replaceAll(\"'Hiragino Sans GB', 'Arial'\",\"'Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', 'Arial'\");const box=s.match(/viewBox=\"0 0 ([0-9.]+) ([0-9.]+)\"/);sharp(Buffer.from(s),{density:144}).resize(Math.round(+box[1]),Math.round(+box[2])).flatten({background:'white'}).png().toFile(process.argv[3]).catch(e=>{console.error(e.message);process.exit(1)});"
    subprocess.run([str(NODE), "-e", js, str(PACKAGES / "sharp"), str(svg_path), str(png_path)], check=True)


def box_pixels(box, W=1080, H=648):
    l, b, w, h = box
    return l * W, (1 - b - h) * H, w * W, h * H


def bounds(values, positive=False, pad=0.05):
    a = np.asarray(values, float)
    a = a[np.isfinite(a)]
    if not len(a):
        raise ValueError("No finite chart observations")
    lo, hi = float(a.min()), float(a.max())
    if positive:
        return [0, max(hi, 1) * 1.08]
    span = hi - lo if hi > lo else max(abs(hi), 0.01)
    return [lo - span * pad, hi + span * pad]


def coordinates(t, y, box, ylim, tlim, W=1080, H=648):
    l, top, w, h = box_pixels(box, W, H)
    return (
        l + (np.asarray(t) - tlim[0]) / (tlim[1] - tlim[0]) * w,
        top + h - (np.asarray(y) - ylim[0]) / (ylim[1] - ylim[0]) * h,
    )


def line_path(t, y, box, ylim, tlim, segment=None, fill=False, W=1080, H=648):
    x, z = coordinates(t, y, box, ylim, tlim, W, H)
    valid = np.isfinite(x) & np.isfinite(z)
    pieces = []
    start = 0
    while start < len(x):
        if not valid[start]:
            start += 1
            continue
        end = start + 1
        while end < len(x) and valid[end] and (segment is None or segment[end] == segment[end - 1]):
            end += 1
        xx = x[start:end]
        yy = z[start:end]
        pieces.append("M " + " L ".join(f"{a:.6f} {b:.6f}" for a, b in zip(xx, yy)))
        if fill:
            zero = coordinates([t[start]], [0], box, ylim, tlim, W, H)[1][0]
            pieces[-1] += f" L {xx[-1]:.6f} {zero:.6f} L {xx[0]:.6f} {zero:.6f} z"
        start = end
    return " ".join(pieces)


def draw(a, prototype, t, y, box, ylim, tlim, segments, fill=False, W=1080, H=648):
    e = copy.deepcopy(prototype)
    e.attrib.pop("id", None)
    d = line_path(t, y, box, ylim, tlim, segments, fill, W, H)
    if fill:
        # Matplotlib's original polygon uses a translated <use>; regenerate
        # direct geometry in SVG coordinates, preserving its style and clip.
        use = e.xpath(".//s:use", namespaces=NS)[0]
        clip = next(g.get("clip-path") for g in e.iter() if g.get("clip-path"))
        style = use.get("style")
        e.clear()
        e.append(elem("path", {"d": d, "style": style, "clip-path": clip}))
    else:
        for p in paths(e):
            p.set("d", d)
    a.append(e)


def update_yaxis(a, box, ylim, percent=False, W=1080, H=648):
    ay = a.xpath(
        './s:g[starts-with(@id,"matplotlib.axis_")][s:g[starts-with(@id,"ytick_")]]', namespaces=NS
    )
    if not ay:
        return
    ay = ay[0]
    old = ay.xpath('./s:g[starts-with(@id,"ytick_")]', namespaces=NS)
    proto = copy.deepcopy(old[0])
    for e in old:
        ay.remove(e)
    l, top, w, h = box_pixels(box, W, H)
    ticks = MaxNLocator(nbins=5).tick_values(*ylim)
    for v in ticks:
        if v < ylim[0] - 1e-12 or v > ylim[1] + 1e-12:
            continue
        e = copy.deepcopy(proto)
        e.attrib.pop("id", None)
        for g in e.iter():
            g.attrib.pop("id", None)
        yy = top + h - (v - ylim[0]) / (ylim[1] - ylim[0]) * h
        for p in paths(e):
            p.set("d", f"M {l} {yy} L {l+w} {yy}")
        for tx in texts(e):
            tx.set("y", str(yy + 4.4))
            tx.attrib.pop("transform", None)
            tx.text = f"{v:.1%}" if percent else f"{v:.1f}"
        ay.insert(len(ay) - 1, e)


def read_template_data(t, ident):
    return json.loads(re.search(r'<script id="' + ident + r'"[^>]*>([\s\S]*?)</script>', t).group(1))


def replace_template_data(t, ident, payload):
    return re.sub(
        r'(<script id="' + ident + r'"[^>]*>)[\s\S]*?(</script>)',
        lambda m: m.group(1) + payload.replace("<", r"\u003c") + m.group(2),
        t,
    )


def dynamic_svg(folder, stem, source, payload, replacements=None):
    master = source.read_text(encoding="utf8")
    out = replace_template_data(
        master,
        "data",
        json.dumps(clean(payload), ensure_ascii=False, allow_nan=False, separators=(",", ":")),
    )
    for old, new in (replacements or {}).items():
        out = out.replace(old, new)
    dest = OUT
    p = dest / (stem + ".html")
    p.write_text(out, encoding="utf8")
    subprocess.run(
        [str(NODE), str(ROOT / "render_template_svg.js"), str(p), str(p.with_suffix(".svg"))], check=True
    )
    raster(p.with_suffix(".svg"), p.with_suffix(".png"))
    return {
        "chart": stem,
        "reference_sha256": digest(source),
        "original_css_unchanged": True,
        "drawing_script_reused": True,
        "data_label_or_approved_semantics_replacements": replacements or {},
    }


def svg_frame(W, H):
    r = etree.Element(
        "{" + S + "}svg",
        nsmap={None: S},
        attrib={
            "viewBox": f"0 0 {W} {H}",
            "width": str(W),
            "height": str(H),
            "font-family": "Noto Sans CJK SC, Microsoft YaHei,Arial",
            "fill": "#000000",
        },
    )
    r.append(elem("rect", {"width": W, "height": H, "fill": "white"}))
    return r


def tx(r, x, y, text, size=16, anchor="middle", bold=False, fill="#000000", **attrs):
    attrs.update(x=x, y=y, fill=fill)
    attrs["font-size"] = size
    attrs["text-anchor"] = anchor
    if bold:
        attrs["font-weight"] = "700"
    r.append(elem("text", attrs, text))


def ln(r, x1, y1, x2, y2, color="#e3e5e8", width=1, **attrs):
    attrs.update(x1=x1, y1=y1, x2=x2, y2=y2, stroke=color)
    attrs["stroke-width"] = width
    r.append(elem("line", attrs))


def save_svg_png(folder, stem, r):
    p = OUT / f"{stem}.svg"
    p.write_text(svg_text(r), encoding="utf8")
    raster(p, p.with_suffix(".png"))
