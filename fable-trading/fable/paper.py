"""Paper trading su dati pubblici Hyperliquid, con dashboard HTML aggiornata ogni 5 minuti.

NESSUN ordine vero: non ci sono chiavi, non c'e' codice che invia ordini.
Lo stato (saldo, posizione, registro) e' salvato in output/paper_<strategia>_<timeframe>.json,
quindi puoi fermarlo e riavviarlo. Strategie e timeframe diversi possono girare insieme.

Uso:
  python -m fable.paper                                # strategia "regimi" su 5m
  python -m fable.paper --strategy trend --interval 4h
  python -m fable.paper --once                         # un solo giro (utile per provarlo)
  python -m fable.paper --reset                        # riparte da zero col capitale iniziale
Poi apri output/dashboard_<strategia>_<timeframe>.html nel browser (si ricarica da sola ogni minuto).
"""
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import fetch_hyperliquid
from .html_kit import REGIME_COLORS, esc, page, tile
from .regime import fit_model, make_features
from .strategy import BAR_COLS, Engine, add_indicators, make_strategy

OUT_DIR = Path(__file__).resolve().parent.parent / "output"


def _pct(v) -> str:
    return "–" if v is None else f"{v:.0%}"


class PaperTrader:
    def __init__(self, out_dir: Path, capital: float, strategy: str = "regimi", interval: str = "5m",
                 reset: bool = False, fetch=fetch_hyperliquid):
        config.use_interval(interval)
        self.strategy_name, self.interval = strategy, interval
        self.state_path = out_dir / f"paper_{strategy}_{interval}.json"
        self.html_path = out_dir / f"dashboard_{strategy}_{interval}.html"
        self.fetch = fetch
        self.model, self.model_time = None, None
        strat = make_strategy(strategy)
        if self.state_path.exists() and not reset:
            st = json.loads(self.state_path.read_text())
            self.engine = Engine.from_dict(st["engine"], strategy=strat, log_every_bar=True)
            self.capital = st["capital"]
            self.last_bar = st["last_bar"]
            self.curve = st["curve"]
        else:
            self.engine = Engine(strategy=strat, equity=capital, log_every_bar=True)
            self.capital, self.last_bar, self.curve = capital, None, []

    def step(self):
        df = add_indicators(self.fetch(interval=self.interval))
        feats = make_features(df)
        now = datetime.now(timezone.utc)
        if self.model is None or (now - self.model_time).total_seconds() > config.PAPER_REFIT_HOURS * 3600:
            train = feats.iloc[-config.TRAIN_DAYS * config.BARS_PER_DAY:]
            self.model, self.model_time = fit_model(train), now
            self.engine._note(df["time"].iloc[-1], "MODELLO",
                              f"HMM riaddestrato su {len(train)} candele")
        probs = self.model.filter_probs(feats)

        times = df["time"].astype(str)
        if self.last_bar is None:
            new_idx = [len(df) - 1]           # al primo avvio non si rigioca lo storico
        else:
            new_idx = list(np.where(times > self.last_bar)[0])
        for i in new_idx:
            bar = df[BAR_COLS].iloc[i].to_dict()
            self.engine.on_bar(bar, dict(zip(config.REGIMES, probs.iloc[i].to_numpy())))
            self.curve.append([str(bar["time"]), round(self.engine.mark_to_market(bar["close"]), 2)])
        self.curve = self.curve[-3000:]
        self.engine.log = self.engine.log[-500:]
        if new_idx:
            self.last_bar = times.iloc[new_idx[-1]]
        self._save()
        self._render(df, probs)
        return len(new_idx)

    def _save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        st = {"capital": self.capital, "last_bar": self.last_bar, "curve": self.curve,
              "engine": self.engine.to_dict()}
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, default=str))
        tmp.replace(self.state_path)

    def _render(self, df, probs):
        eng = self.engine
        last = df.iloc[-1]
        cur = probs.iloc[-1]
        regime = cur.idxmax()
        conf = float(cur.max())
        equity = eng.mark_to_market(float(last["close"]))
        pnl_pct = (equity / self.capital - 1) * 100
        n_hist = 288   # candele mostrate nel grafico dei regimi
        span_h = n_hist * config.BAR_MINUTES / 60
        span = f"ultime {span_h:.0f} ore" if span_h <= 48 else f"ultimi {span_h / 24:.0f} giorni"
        hist = probs.iloc[-n_hist:]
        data = {
            "t": df["time"].iloc[-n_hist:].dt.strftime("%Y-%m-%dT%H:%M:%SZ").tolist(),
            "probs": {k: [None if not np.isfinite(v) else round(float(v), 4) for v in hist[k]] for k in config.REGIMES},
            "curve_t": [c[0] for c in self.curve], "curve_v": [c[1] for c in self.curve],
            "names": config.REGIME_LABELS, "threshold": eng.threshold,
        }

        bars = "".join(
            f"<div class='pbar'><div><span class='sw' style='background:{REGIME_COLORS[k]}'></span>{esc(config.REGIME_LABELS[k])}</div>"
            f"<div class='track'><div class='fill' style='width:{cur[k] * 100:.1f}%;background:{REGIME_COLORS[k]}'></div>"
            f"<div class='th' style='left:{eng.threshold * 100:.0f}%' title='soglia {eng.threshold:.0%}'></div></div>"
            f"<div class='val'>{cur[k]:.1%}</div></div>" for k in config.REGIMES)
        verdict = ("<span class='badge'>✓ sopra soglia: la strategia può operare</span>" if conf >= eng.threshold
                   else "<span class='badge'>⏸ sotto soglia: nessun trade</span>")

        p = eng.position
        if p:
            upnl = p["notional"] * p["side"] * (float(last["close"]) / p["entry"] - 1)
            pos_txt = f"{'LONG' if p['side'] > 0 else 'SHORT'} {p['notional']:,.0f} $"
            tgt = f"target {p['target']:,.1f}" if p["target"] is not None else "trailing stop"
            pos_note = f"entrata {p['entry']:,.1f} · stop {p['stop']:,.1f} · {tgt} · {upnl:+,.2f} $"
        elif eng.pending:
            kind = "ordine limite" if eng.pending["order"] == "limit" else "ordine a mercato"
            pos_txt, pos_note = "Ordine in attesa", f"{kind}: si esegue sulla prossima candela"
        else:
            pos_txt, pos_note = "Flat", "nessuna posizione"
        real = [t for t in eng.trades if not t["ombra"]]
        wins = sum(1 for t in real if t["pnl"] > 0)

        tiles = "".join([
            tile("Saldo (paper)", f"{equity:,.2f} $", f"{pnl_pct:+.2f}% dal capitale iniziale {self.capital:,.0f} $",
                 "pos" if pnl_pct >= 0 else "neg"),
            tile("Regime più probabile", config.REGIME_LABELS[regime], f"confidenza {conf:.1%}"),
            tile("Posizione", pos_txt, pos_note),
            tile("Trade chiusi", str(len(real)), f"vincite {wins / len(real):.0%}" if real else "ancora nessuno"),
            tile("BTC", f"{float(last['close']):,.1f}", f"candela chiusa {last['time']:%d/%m %H:%M} UTC"),
        ])
        log_rows = "".join(
            f"<tr><td>{esc(e['time'][5:16])}</td><td><span class='badge'>{esc(e['tipo'])}</span></td>"
            f"<td>{esc(config.REGIME_LABELS.get(e['regime'], '–'))}</td>"
            f"<td class='num'>{_pct(e['confidenza'])}</td>"
            f"<td>{esc(e['testo'])}</td></tr>" for e in sorted(eng.log[-80:], key=lambda e: e["time"], reverse=True))
        legend = "".join(f"<span><i style='background:{REGIME_COLORS[k]}'></i>{esc(config.REGIME_LABELS[k])}</span>"
                         for k in config.REGIMES) + f"<span><i class='dash'></i>soglia {eng.threshold:.0%}</span>"
        body = f"""
<h1>FABLE · Paper trading «{esc(self.strategy_name)}» · {esc(self.interval)}</h1>
<p class="sub">BTC {esc(self.interval)} da Hyperliquid (dati pubblici) · <b>nessun ordine reale</b> · aggiornato {datetime.now(timezone.utc):%d/%m/%Y %H:%M:%S} UTC ·
la pagina si ricarica ogni minuto, i dati ogni {config.POLL_MINUTES}.</p>
<div class="tiles">{tiles}</div>
<div class="grid2">
 <div class="card"><h2>Probabilità dei 4 regimi, ora</h2>{bars}<p style="margin:12px 0 0">{verdict}</p></div>
 <div class="card"><h2>Saldo nel tempo ($)</h2><div class="chart" id="eq"></div></div>
</div>
<div class="card"><h2>Probabilità dei regimi, {span}</h2><div class="legend">{legend}</div><div class="chart" id="pr"></div></div>
<div class="card"><h2>Registro delle decisioni</h2><div class="scroll"><table><thead><tr><th>Ora (UTC)</th><th>Tipo</th>
<th>Regime</th><th class="num">Conf.</th><th>Dettaglio</th></tr></thead><tbody>{log_rows}</tbody></table></div></div>
<p class="sub">Simulazione con soldi finti. Non è consulenza finanziaria.</p>"""
        script = """
const pct=v=>Math.round(v*100)+'%';
lineChart(document.getElementById('pr'),{x:DATA.t,yMin:0,yMax:1,threshold:DATA.threshold,labels:true,fmt:pct,
  aria:'Probabilità dei regimi nel tempo',
  series:[['trend_su','--s1'],['trend_giu','--s2'],['laterale','--s3'],['squeeze','--s4']].map(([k,c])=>({name:DATA.names[k],color:`var(${c})`,y:DATA.probs[k]}))});
lineChart(document.getElementById('eq'),{x:DATA.curve_t,height:200,series:[{name:'Saldo',color:'var(--s1)',y:DATA.curve_v}],
  fmt:v=>v.toLocaleString('en-US',{maximumFractionDigits:0}),aria:'Saldo nel tempo'});
"""
        self.html_path.parent.mkdir(parents=True, exist_ok=True)
        self.html_path.write_text(page("FABLE · Paper trading", body, data, script, refresh=60), encoding="utf-8")


def sleep_to_next_poll(offset_s: int = 15):
    now = time.time()
    period = config.POLL_MINUTES * 60
    time.sleep(period - (now % period) + offset_s)


def main():
    p = argparse.ArgumentParser(description="Paper trading, senza ordini veri")
    p.add_argument("--strategy", choices=["regimi", "trend"], default="regimi")
    p.add_argument("--interval", choices=list(config.PROFILES), default="5m")
    p.add_argument("--once", action="store_true")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--capital", type=float, default=config.START_CAPITAL)
    p.add_argument("--out", type=Path, default=OUT_DIR)
    a = p.parse_args()

    trader = PaperTrader(a.out, a.capital, a.strategy, a.interval, a.reset)
    print(f"Dashboard: {trader.html_path}")
    while True:
        try:
            n = trader.step()
            print(f"{datetime.now():%H:%M:%S} · {n} candele nuove · saldo {trader.engine.equity:,.2f} $")
        except Exception as e:  # rete giu', API lenta: si riprova al giro dopo
            print(f"{datetime.now():%H:%M:%S} · errore: {e}")
        if a.once:
            break
        sleep_to_next_poll()


if __name__ == "__main__":
    main()
