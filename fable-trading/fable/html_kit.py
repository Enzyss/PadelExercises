"""Pezzi HTML condivisi tra report di backtest e dashboard: stile e grafici SVG con tooltip."""
import html
import json

# Slot categorici 1-4 in ordine fisso, uno per regime (identita', non giudizio).
CSS = """
.viz-root{color-scheme:light;--surface-0:#f6f6f4;--surface-1:#ffffff;--border:#e4e4e0;--grid:#ececea;
--text-primary:#191919;--text-secondary:#666666;--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;
--good:#0aac23;--critical:#dc3c3d;--threshold:#191919;}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-0:#111111;--surface-1:#191919;--border:#2e2e2e;--grid:#262626;--text-primary:#efefef;--text-secondary:#9c9c9c;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--threshold:#efefef;}}
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
.viz-root{background:var(--surface-0);color:var(--text-primary);min-height:100vh;padding:24px}
.wrap{max-width:1120px;margin:0 auto}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:15px;margin:0 0 12px}
.sub{color:var(--text-secondary);margin:0 0 20px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:16px 18px;margin-bottom:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:16px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:12px 14px}
.tile .k{color:var(--text-secondary);font-size:12px}
.tile .v{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums;margin-top:2px}
.tile .n{color:var(--text-secondary);font-size:12px;margin-top:2px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media (max-width:820px){.grid2{grid-template-columns:1fr}}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--text-secondary);font-weight:500;font-size:12px}
td.num,th.num{text-align:right}
td:first-child{white-space:nowrap}
.scroll{max-height:420px;overflow:auto}
.legend{display:flex;gap:16px;flex-wrap:wrap;color:var(--text-secondary);font-size:12px;margin-bottom:6px}
.legend i{display:inline-block;width:14px;height:2px;vertical-align:middle;margin-right:6px}
.legend i.dash{background:none;border-top:2px dashed var(--threshold)}
.chart{position:relative}
.chart svg{display:block;width:100%;height:auto;overflow:visible}
.chart .ax{fill:var(--text-secondary);font-size:11px}
.chart .gl{stroke:var(--grid);stroke-width:1}
.tip{position:absolute;pointer-events:none;background:var(--surface-1);border:1px solid var(--border);border-radius:6px;
padding:6px 8px;font-size:12px;white-space:nowrap;box-shadow:0 2px 8px rgba(0,0,0,.12);display:none;z-index:2}
.tip b{font-weight:600}
.sw{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:6px}
.pbar{display:grid;grid-template-columns:90px 1fr 52px;align-items:center;gap:10px;margin:8px 0}
.pbar .track{position:relative;height:14px;background:var(--grid);border-radius:4px}
.pbar .fill{position:absolute;left:0;top:0;bottom:0;border-radius:4px}
.pbar .th{position:absolute;top:-4px;bottom:-4px;border-left:2px dashed var(--threshold)}
.pbar .val{text-align:right;font-variant-numeric:tabular-nums}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;border:1px solid var(--border);font-size:12px}
.pos{color:var(--good)} .neg{color:var(--critical)}
.muted{color:var(--text-secondary)}
"""

# Grafico a linee: piu' serie su un solo asse y, linea soglia opzionale, mirino + tooltip.
JS = r"""
function lineChart(el, cfg){
  const W=el.clientWidth||900, H=cfg.height||240, m={l:56,r:cfg.labels?78:14,t:10,b:26};
  const xs=cfg.x.map(v=>new Date(v).getTime()), n=xs.length;
  if(n<2){el.innerHTML='<p class="muted">Dati non ancora sufficienti.</p>';return;}
  let lo=cfg.yMin, hi=cfg.yMax;
  if(lo===undefined||hi===undefined){const all=cfg.series.flatMap(s=>s.y).filter(v=>v!=null);
    const a=Math.min(...all),b=Math.max(...all),pad=(b-a)*0.06||1; if(lo===undefined)lo=a-pad; if(hi===undefined)hi=b+pad;}
  const X=t=>m.l+(t-xs[0])/(xs[n-1]-xs[0])*(W-m.l-m.r), Y=v=>m.t+(1-(v-lo)/(hi-lo))*(H-m.t-m.b);
  const fmt=cfg.fmt||(v=>v.toFixed(2)); let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${cfg.aria||''}">`;
  for(let k=0;k<=4;k++){const v=lo+(hi-lo)*k/4,y=Y(v);s+=`<line class="gl" x1="${m.l}" x2="${W-m.r}" y1="${y}" y2="${y}"/><text class="ax" x="${m.l-8}" y="${y+4}" text-anchor="end">${fmt(v)}</text>`;}
  const fd=d=>d.toLocaleString('it-IT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
  for(let k=0;k<=4;k++){const t=xs[0]+(xs[n-1]-xs[0])*k/4;s+=`<text class="ax" x="${X(t)}" y="${H-6}" text-anchor="${k==0?'start':k==4?'end':'middle'}">${fd(new Date(t))}</text>`;}
  if(cfg.threshold!==undefined){const y=Y(cfg.threshold);s+=`<line x1="${m.l}" x2="${W-m.r}" y1="${y}" y2="${y}" stroke="var(--threshold)" stroke-width="1.5" stroke-dasharray="5 4"/>`;}
  if(cfg.area){const sr=cfg.series[0];let d=`M${X(xs[0])},${Y(cfg.areaBase??0)}`;sr.y.forEach((v,i)=>{if(v!=null)d+=`L${X(xs[i])},${Y(v)}`});d+=`L${X(xs[n-1])},${Y(cfg.areaBase??0)}Z`;s+=`<path d="${d}" fill="${sr.color}" fill-opacity=".18"/>`;}
  cfg.series.forEach(sr=>{let d='',pen=false;sr.y.forEach((v,i)=>{if(v==null){pen=false;return;}d+=(pen?'L':'M')+X(xs[i]).toFixed(1)+','+Y(v).toFixed(1);pen=true;});
    s+=`<path d="${d}" fill="none" stroke="${sr.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;});
  if(cfg.labels){ // etichette a fine linea, distanziate per non sovrapporsi
    const L=cfg.series.filter(sr=>sr.y[n-1]!=null).map(sr=>({t:sr.name,y:Y(sr.y[n-1])})).sort((a,b)=>a.y-b.y);
    for(let k=1;k<L.length;k++)L[k].y=Math.max(L[k].y,L[k-1].y+13);
    const over=L.length?L[L.length-1].y-(H-m.b):0; if(over>0)L.forEach(l=>l.y-=over);
    L.forEach(l=>{s+=`<text class="ax" x="${W-m.r+6}" y="${l.y+4}" style="fill:var(--text-primary)">${l.t}</text>`;});}
  s+=`<line class="xh" y1="${m.t}" y2="${H-m.b}" stroke="var(--text-secondary)" stroke-width="1" style="display:none"/>`;
  s+=`<g class="dots"></g><rect x="${m.l}" y="0" width="${W-m.l-m.r}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  el.innerHTML=s; const svg=el.querySelector('svg'), tip=el.querySelector('.tip'), xh=el.querySelector('.xh'), dots=el.querySelector('.dots');
  svg.addEventListener('mousemove',e=>{const r=svg.getBoundingClientRect(),px=(e.clientX-r.left)*W/r.width;
    let i=Math.round((px-m.l)/(W-m.l-m.r)*(n-1)); i=Math.max(0,Math.min(n-1,i)); const x=X(xs[i]);
    xh.setAttribute('x1',x);xh.setAttribute('x2',x);xh.style.display='';
    dots.innerHTML=cfg.series.map(sr=>sr.y[i]==null?'':`<circle cx="${x}" cy="${Y(sr.y[i])}" r="4" fill="${sr.color}" stroke="var(--surface-1)" stroke-width="2"/>`).join('');
    tip.innerHTML=`<div class="muted">${fd(new Date(xs[i]))}</div>`+cfg.series.map(sr=>`<div><span class="sw" style="background:${sr.color}"></span>${sr.name} <b>${sr.y[i]==null?'–':fmt(sr.y[i])}</b></div>`).join('');
    tip.style.display='block'; const left=x*r.width/W; tip.style.left=Math.min(left+12,r.width-tip.offsetWidth-4)+'px'; tip.style.top='8px';});
  svg.addEventListener('mouseleave',()=>{tip.style.display='none';xh.style.display='none';dots.innerHTML='';});
}
"""

REGIME_COLORS = {"trend_su": "var(--s1)", "trend_giu": "var(--s2)", "laterale": "var(--s3)", "squeeze": "var(--s4)"}


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def page(title: str, body: str, data: dict, script: str, refresh: int | None = None) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    payload = json.dumps(data, default=str).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{meta}<title>{esc(title)}</title><style>{CSS}</style></head>
<body><div class="viz-root"><div class="wrap">{body}</div></div>
<script>const DATA={payload};{JS}{script}</script></body></html>"""


def tile(label: str, value: str, note: str = "", cls: str = "") -> str:
    return f'<div class="tile"><div class="k">{esc(label)}</div><div class="v {cls}">{esc(value)}</div><div class="n">{esc(note)}</div></div>'
