# 单因子绩效评估 · Factor Performance Report

把一轮单因子研究的逐日 IC、五分组净值、换手和因子截面整理成一份离线 HTML 报告。可以先看信号与未来收益的相关性，再看收益是否随分组递增、样本外是否延续，以及同一个 G5 组合对赋权方式有多敏感。适合已经有回测结果、希望复查指标和分享图表的研究者。

![合成示例的样本外五组年化收益及单调性](docs/group-returns-demo.png)

上图来自仓库的可复现示例。五根柱对应从低分到高分的五组账户，虚线标出模拟基准，ρ 衡量组号与分组年化收益的秩相关。演示使用 40 只虚构证券，所有价格、交易和统计均从固定随机种子生成。

## 直接浏览报告

[下载示例报告 ZIP](https://github.com/leoncrab/factor-performance-report/releases/latest/download/factor-performance-report-demo.zip)，解压后在浏览器打开 `主报告.html`。查看成品无需安装 Python 或 Node.js。

## 第一次运行

在仓库根目录使用 Python 3.13、Node.js 24 和 npm。PNG 导出需要系统中文字体，Linux 可安装 `fonts-noto-cjk`。首次安装依赖需要联网，示例计算与报告浏览均可离线完成。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci
python examples/make_demo.py build/input
python report_api.py --input build/input --output build/report
python tests/check_demo.py build/input build/report
```

Windows PowerShell 使用 `py -3.13 -m venv .venv` 和 `.\.venv\Scripts\Activate.ps1`。在浏览器打开 `build/report/主报告.html` 即可切换样本、赋权方式和期限。输入生成器和报告入口都会新建目录，再次运行请选择新的目录名。也可从 GitHub Actions 中最近一次成功的 **Render and verify demo** 下载 `factor-performance-demo`，解压并打开主报告。

## 报告可以回答哪些问题

| 图表 | 阅读方法 |
| --- | --- |
| 01 IC 时序、02 分段平均 IC | 七个前瞻期限汇总当日股票截面的 RankIC，比较四段均值、HAC t 值与未年化 ICIR。 |
| 03 分组收益与单调性 | 在等权与自由流通市值加权之间切换，比较五组年化复合收益、基准与 Spearman ρ。 |
| 04 因子衰减 | 查看 1 至 60 日平均 RankIC 的衰减、置信区间和半衰期。 |
| 05 月度单边换手 | 查看 G5 等权账户的月度换手总和与滚动均值。 |
| 06 因子相关矩阵 | 在同一个交易日比较四个因子的截面，对每一对重新计算 Spearman 相关并显示有效股票数。 |
| 07 分段净值、08 G5 赋权对照 | 观察连续账户在各段的净值和回撤，比较 G5 等权、市值及风险加权的路径和指标。 |

报告同时生成八份可单独分享的 HTML、各视图的 SVG 和 PNG，以及 `图表指标.json`、`输入核验.json` 和 `分段展示净值.csv`。单文件 HTML 会嵌入用于绘图的序列和报告元数据，分享前可核对内容。

## 接入自己的回测

在仓库根目录调用 Python 函数，或沿用上面的命令行入口，传入自己的结果目录。

```python
from report_api import render_report

report = render_report("my_inputs", "build/my_report")
print(report)  # 主报告的绝对路径
```

数据适配工作从 `build/input/` 的 CSV 表头和 JSON 结构开始。完整字段、固定样本区间和统计公式见[数据接口与计算口径](docs/input-contract.md)。运行时从 PATH 查找 Node，在仓库的 `node_modules` 查找 sharp。使用自定义安装目录时可传 `node` 和 `node_modules`，或设置 `NODE_BINARY` 和 `REPORT_NODE_MODULES`。

## 仓库导览

- [演示数据生成器](examples/make_demo.py)给出因子、前瞻收益、模拟交易和四张输入表的构造过程。
- [公开 API](report_api.py)核对输入、调用引擎并组装离线报告。
- [绘图引擎](绘图引擎/)实现统计量、连续账户的分段处理，以及交互图和静态图片导出。
- [图表目录](模板/图表目录.json)列出报告的八张图、控件和对应视图。
- [结果验证](tests/check_demo.py)核对图表完整性，从原始净值独立复算四段 CAGR，并检查 IC 有效天数。

## 配套项目与许可

要比较同一因子的不同回看周期、平滑参数和样本外表现，可使用配套项目 [Factor Parameter Atlas](https://github.com/leoncrab/factor-parameter-atlas)。本项目采用 [MIT 许可证](LICENSE)。
