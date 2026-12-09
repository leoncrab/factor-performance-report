"""把已有回测结果生成为八图离线报告；只读输入，不运行交易回测。"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SAMPLES = ('sample1', 'sample2', 'sample3', 'oos')


def _clean_view(text, key):
    """保留图形、表格和操作控件，移除旧模板的说明区。"""
    text = re.sub(r'<p\b[^>]*>(?:(?!</p>).)*?</p>',
                  lambda m: m[0] if re.search(r'<(?:input|label)\b', m[0]) else '', text, flags=re.S)
    text = re.sub(r'<table style="margin:12px 22px;border-collapse:collapse;font-size:14px">.*?</table>', '', text, flags=re.S)
    if key == '01_ic_series.html':
        text = re.sub(r'<span id="source">.*?</span>|<div class="help">.*?</div>|<footer>.*?</footer>', '', text, flags=re.S)
    return text


def render_report(data_dir, output_dir, *, node=None, node_modules=None):
    """读取标准结果目录，在新的目标目录写入报告、单图和指标；返回主报告的绝对 Path。"""
    source, dest = Path(data_dir).resolve(), Path(output_dir).resolve()
    if dest.exists():
        raise FileExistsError(f'输出目录已存在，请指定新目录：{dest}')
    if source == dest or source in dest.parents:
        raise ValueError('请把输出目录放在输入目录之外')
    required = ['global_nav.csv', 'turnover_daily.csv', 'account_daily_audit.csv', 'run_metadata.json',
                'correlation/correlation.json', *[f'ic/{s}.csv' for s in SAMPLES]]
    missing = [name for name in required if not (source / name).is_file()]
    if missing:
        raise FileNotFoundError('缺少绘图输入：' + '、'.join(missing))
    meta = json.loads((source/'run_metadata.json').read_text(encoding='utf8'))
    if str(meta.get('main_group')) not in ('5', 'G5') or '100002' not in str(meta.get('benchmark', '')):
        raise ValueError('当前模板要求 run_metadata.json 声明 main_group=5 和基准 100002')
    binary = shutil.which(str(node or os.getenv('NODE_BINARY') or 'node'))
    packages = Path(node_modules or os.getenv('REPORT_NODE_MODULES') or HERE/'node_modules').resolve()
    if not binary or not (packages/'sharp/package.json').is_file():
        raise RuntimeError('需安装 Node.js 和 sharp；在仓库根目录执行 npm ci，或指定 node 和 node_modules')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.chart-build-') as staging:
        out = Path(staging)/'output'
        subprocess.run([sys.executable, str(HERE/'绘图引擎/generate_new.py'),
                        '--input', str(source), '--output', str(out), '--node', binary,
                        '--node-packages', str(packages)], check=True)
        metrics = json.loads((out/'图表指标.json').read_text(encoding='utf8'))
        charts = json.loads((HERE/'模板/图表目录.json').read_text(encoding='utf8'))
        shell = (HERE/'模板/报告外壳.html').read_text(encoding='utf8')
        names = ['样本1','样本2','样本3','样本外']
        sample_labels = {}
        for key, label in zip(SAMPLES, names):
            period = metrics['samples'][key]['actual_interval']
            sample_labels[key] = label + (' · ' + '—'.join(period) if period else '')
        library = {}
        for c in charts:
            for ctrl in c['controls']:
                if ctrl['key'] == 'sample':
                    for opt in ctrl['options']:
                        opt['label'] = sample_labels[opt['value']]
            for variant in c['variants']:
                key = variant['key']
                p = out/'图表'/key
                library[key] = _clean_view(p.read_text(encoding='utf8'), key)
                p.write_text(library[key], encoding='utf8')
        def publish(path, cards):
            keys = [v['key'] for c in cards for v in c['variants']]
            payload = {'meta':metrics['meta'], 'charts':cards, 'library':{k:library[k] for k in keys},
                       'source_chart_sha256':{k:hashlib.sha256(library[k].encode()).hexdigest() for k in keys}}
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',',':')).replace('<', r'\u003c')
            path.write_text(shell.replace('__REPORT_BUNDLE__', encoded), encoding='utf8')
        publish(out/'主报告.html', charts)
        singles = out/'单图HTML'
        singles.mkdir()
        for c in charts:
            publish(singles/c['file_name'], [c])
        if dest.exists():
            raise FileExistsError(dest)
        out.rename(dest)
    return dest/'主报告.html'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='已有回测结果目录')
    parser.add_argument('--output', required=True, help='要新建的输出目录')
    parser.add_argument('--node', help='Node.js 可执行文件')
    parser.add_argument('--node-modules', help='包含 sharp 的 node_modules 目录')
    args = parser.parse_args()
    print(render_report(args.input, args.output, node=args.node, node_modules=args.node_modules))
