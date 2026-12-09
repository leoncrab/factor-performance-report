"""Add per-panel IC cursor values without changing observations or SVG curves."""

import re

LABELS = """
const valueLabels=data.horizons.map((h,i)=>{
  const group=element('g',{'class':'ic-value-label','data-horizon':h,visibility:'hidden'},overlay);
  const background=element('rect',{x:0,y:-11,width:68,height:22,rx:3,fill:'white','fill-opacity':0.96,stroke:colors[i],'stroke-opacity':0.25,'stroke-width':0.7},group);
  const text=element('text',{x:6,y:0,fill:colors[i],'font-size':12,'font-weight':600,'font-family':'Consolas, Menlo, monospace','dominant-baseline':'central','text-anchor':'start'},group);
  return {group,background,text};
});
"""

SELECT = """function select(index){
  selected=Math.max(0,Math.min(data.x.length-1,Math.round(index)));
  const fraction=(data.x[selected]-data.xlim[0])/(data.xlim[1]-data.xlim[0]);
  const x=(firstBox[0]+fraction*firstBox[2])*data.width;
  line.setAttribute('x1',x);line.setAttribute('x2',x);
  slider.value=selected;slider.setAttribute('aria-valuetext',data.dates[selected]);
  date.textContent=data.dates[selected];
  data.horizons.forEach((h,i)=>{
    const v=data.values[h][selected],b=data.boxes[i],label=valueLabels[i];
    const valid=Number.isFinite(v);
    cards[i].value.textContent=valid?f(v):'—';
    dots[i].setAttribute('visibility',valid?'visible':'hidden');
    label.group.setAttribute('visibility',valid?'visible':'hidden');
    if(!valid){label.text.textContent='';label.group.removeAttribute('data-value');return;}
    const y=(1-b[1]-b[3]*(v-data.ylim[0])/(data.ylim[1]-data.ylim[0]))*data.height;
    dots[i].setAttribute('cx',x);dots[i].setAttribute('cy',y);
    label.text.textContent=f(v);
    label.group.setAttribute('data-value',v);
    label.group.setAttribute('aria-label',h+'日 IC：'+f(v));
    const width=label.text.getComputedTextLength()+12;
    const left=b[0]*data.width,right=(b[0]+b[2])*data.width;
    const top=(1-b[1]-b[3])*data.height,bottom=(1-b[1])*data.height;
    const labelX=Math.max(left+3,Math.min(right-width-3,x+8+width>right-3?x-width-8:x+8));
    const labelY=Math.max(top+12,Math.min(bottom-12,y));
    label.background.setAttribute('width',width);
    label.group.setAttribute('transform','translate('+labelX+' '+labelY+')');
  });
}
"""


def update_ic_cursor(document):
    """Idempotent presentation update for the current six/seven-panel template."""
    data_pattern = r'<script id="ic-data" type="application/json">(.*?)</script>'
    data_before = re.search(data_pattern, document, re.S).group(1)
    svg_before = re.search(r"<svg[\s\S]*?</svg>", document).group()
    document = document.replace("<header><strong>IC时序</strong>", "<header>")
    if "const valueLabels=data.horizons.map" not in document:
        document, count = re.subn(r"(const dots=[^\n]+;\n)", lambda m: m[1] + LABELS, document)
        if count != 1:
            raise ValueError("Expected one IC cursor dot declaration")
    document, count = re.subn(
        r"function select\(index\)\{.*?\}\s*\n(?=function nearest\()",
        lambda _: SELECT,
        document,
        flags=re.S,
    )
    if count != 1:
        raise ValueError("Expected one IC cursor selection function")
    assert re.search(data_pattern, document, re.S).group(1) == data_before
    assert re.search(r"<svg[\s\S]*?</svg>", document).group() == svg_before
    return document
