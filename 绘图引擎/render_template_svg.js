// Execute self-contained SVG drawing functions as graphics code only.
// No browser, network, page navigation, event dispatch, or screenshot API.
const fs=require('fs'),vm=require('vm');
const [input,output]=process.argv.slice(2),page=fs.readFileSync(input,'utf8');
const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
class Node {
 constructor(tag){this.tag=tag;this.attrs={};this.children=[];this.style={setProperty(){}};this.dataset={};this._text='';}
 setAttribute(k,v){this.attrs[k]=String(v);}
 getAttribute(k){return this.attrs[k];}
 append(...items){this.children.push(...items);}
 appendChild(n){this.children.push(n);return n;}
 replaceChildren(...n){this.children=n;this._text='';}
 addEventListener(){}
 set textContent(v){this._text=String(v);this.children=[];}
 get textContent(){return this._text;}
 get xml(){return `<${this.tag}${Object.entries(this.attrs).map(([k,v])=>` ${k}="${escape(v)}"`).join('')}>${escape(this._text)}${this.children.map(n=>n.xml).join('')}</${this.tag}>`;}
}
const nodes={};for(const m of page.matchAll(/<(svg|button|script)[^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/\1>/g)){
 const n=new Node(m[1]);n.setAttribute('id',m[2]);n.textContent=m[3];for(const a of m[0].slice(0,m[0].indexOf('>')).matchAll(/([\w:-]+)="([^"]*)"/g))n.setAttribute(a[1],a[2]);nodes[m[2]]=n;
}
const doc={getElementById:id=>{if(!nodes[id])nodes[id]=new Node('div');return nodes[id];},createElementNS:(ns,tag)=>new Node(tag),createElement:tag=>new Node(tag)};
const scripts=[...page.matchAll(/<script(?![^>]*type="application\/json")[^>]*>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
const context=vm.createContext({document:doc,console,Date,Math,Number,String,JSON,Set,Array});
for(const script of scripts)vm.runInContext(script,context,{timeout:15000});
const svg=Object.values(nodes).find(n=>n.tag==='svg');if(!svg)throw Error('No SVG drawing');
svg.setAttribute('xmlns','http://www.w3.org/2000/svg');svg.setAttribute('font-family','Noto Sans CJK SC, PingFang SC, Microsoft YaHei, Arial');svg.setAttribute('fill',page.includes('#29394b')?'#29394b':'#263648');fs.writeFileSync(output,svg.xml);
