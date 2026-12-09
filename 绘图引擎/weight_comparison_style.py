"""Keep comparison legends readable and daily-excess colors consistent."""

import re

DAILY_COLOR = "#8c4db1"
OLD_DAILY_STYLE = (
    "fill: none; stroke: #d9c6eb; stroke-opacity: 0.55; stroke-width: 0.5; stroke-linecap: square"
)
DAILY_STYLE = (
    f"fill: none; stroke: {DAILY_COLOR}; stroke-opacity: 0.9; stroke-width: 0.85; stroke-linecap: square"
)
DAILY_LEGEND_STYLE = DAILY_STYLE.replace("stroke-width: 0.85", "stroke-width: 1.4")


def protected_paths(svg):
    # Only the header row rectangles may change size; all other geometry stays.
    without_headers = re.sub(r'<g id="patch_1[2-6]"[^>]*>.*?</g>', "", svg, flags=re.S)
    return re.findall(r'<path[^>]*\bd="([^"]*)"', without_headers)


def update_diagonal_header(svg):
    if 'data-diagonal-header="true"' in svg:
        return svg
    # Raise the header row into the existing gap above the table, leaving all
    # numeric rows and curve panels at their original coordinates.
    for ident in ["patch_12", "patch_13", "patch_14", "patch_15", "patch_16"]:
        svg, count = re.subn(
            r'(<g id="' + ident + r'"[^>]*>)(.*?)(</g>)',
            lambda m: m[1] + m[2].replace("524.16", "505.96") + m[3],
            svg,
            flags=re.S,
        )
        if count != 1:
            raise ValueError(f"Expected one header cell: {ident}")
    corner = """<g id="text_37" data-diagonal-header="true" aria-label="CAGR，样本区间">
     <line class="header-diagonal" x1="83.28" y1="505.96" x2="172.8" y2="543.96" stroke="#b8c4d3" stroke-width="0.8"/>
     <text data-header-label="sample" style="font-size: 10px; font-family: 'Hiragino Sans GB', 'Arial'; text-anchor: end" x="168" y="518.2">样本区间</text>
     <text data-header-label="metric" style="font-size: 10px; font-family: 'Hiragino Sans GB', 'Arial'; text-anchor: start" x="88.5" y="538.5">CAGR</text>
    </g>"""
    svg, count = re.subn(r'<g id="text_37"[^>]*>.*?</g>', lambda _: corner, svg, flags=re.S)
    if count != 1:
        raise ValueError("Expected one corner header")
    for ident in ["text_38", "text_39", "text_40", "text_41"]:
        svg, count = re.subn(
            r'<g id="' + ident + r'">', '<g id="' + ident + '" transform="translate(0 -9.1)">', svg
        )
        if count != 1:
            raise ValueError(f"Expected one sample-period label: {ident}")
    return svg


def update_detail_svg(svg):
    """Update legend and table presentation while preserving curve coordinates."""
    paths = protected_paths(svg)
    if svg.count(OLD_DAILY_STYLE) + svg.count(DAILY_STYLE) + svg.count(DAILY_LEGEND_STYLE) != 2:
        raise ValueError("Expected one daily-excess curve and one legend line")
    svg = svg.replace(OLD_DAILY_STYLE, DAILY_STYLE)
    items = [
        ("line2d_39", "text_10", 95.4, 95.4),
        ("line2d_40", "text_11", 185.810938, 215.4),
        ("line2d_41", "text_12", 276.221875, 335.4),
        ("patch_5", "text_13", 354.221875, 485.4),
    ]
    for item, (marker, text, old_x, new_x) in enumerate(items):
        for part, ident in [("marker", marker), ("label", text)]:
            replacement = f'<g id="{ident}" transform="translate({new_x-old_x:.6f} 0)" data-legend-item="{item}" data-legend-part="{part}">'
            svg, count = re.subn(r'<g id="' + ident + r'"(?:\s+[^>]*)?>', lambda _: replacement, svg)
            if count != 1:
                raise ValueError(f"Expected one legend element: {ident}")
    for ident in ["line2d_40", "line2d_41"]:
        svg, count = re.subn(
            r'(<g id="' + ident + r'"[^>]*>)(.*?)(</g>)',
            lambda m: m[1] + re.sub(r"stroke-width: [0-9.]+", "stroke-width: 1.4", m[2]) + m[3],
            svg,
            flags=re.S,
        )
        if count != 1:
            raise ValueError(f"Expected one legend line: {ident}")
    svg = update_diagonal_header(svg)
    assert protected_paths(svg) == paths
    return svg


def update_weight_comparison(document):
    data_pattern = r'<script id="data"[^>]*>(.*?)</script>'
    data_before = re.search(data_pattern, document, re.S).group(1)
    views = re.findall(r"<svg[\s\S]*?</svg>", document)
    if len(views) != 4:
        raise ValueError("Expected overview and three comparison details")
    updated = iter([views[0], *[update_detail_svg(svg) for svg in views[1:]]])
    document = re.sub(r"<svg[\s\S]*?</svg>", lambda _: next(updated), document)
    document = document.replace("axis:2,c:'#9c79b8'", "axis:2,c:'" + DAILY_COLOR + "'")
    assert re.search(data_pattern, document, re.S).group(1) == data_before
    return document
