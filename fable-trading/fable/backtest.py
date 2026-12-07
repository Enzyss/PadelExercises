"""Backtest walk-forward con confronti, commissioni comprese.

Il modello HMM non vede mai il periodo su cui fa trading: si addestra sui
TRAIN_DAYS giorni precedenti, opera per REFIT_DAYS giorni, poi si riaddestra.

Per capire se c'e' un vantaggio vero, la stessa simulazione gira anche:
  - senza soglia (HMM ma soglia 0%)       -> la soglia all'80% serve?
  - senza HMM (regimi da regole semplici) -> l'HMM serve?
  - con entrate casuali (N volte)         -> batte il caso?
  - buy & hold                            -> batte il "non fare niente"?

Gli ultimi HOLDOUT_MONTHS mesi restano da parte: si guardano una volta sola con --final.

Uso:
  python -m fable.data --source binance --interval 5m --days 260
  python -m fable.backtest data/btc_5m_binance.csv --strategy regimi
  python -m fable.data --source binance --interval 4h --days 1500
  python -m fable.backtest data/btc_4h_binance.csv --strategy trend --months 24
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import infer_interval, load_csv
from .html_kit import REGIME_COLORS, esc, page, tile
from .regime import fit_model, make_features
from .strategy import BAR_COLS, Engine, RandomStrategy, add_indicators, make_strategy, rule_regime_probs

OUT_DIR = Path(__file__).resolve().parent.parent / "output"
MONTH = pd.Timedelta(days=30.44)


def walk_forward_probs(feats: pd.DataFrame, start_i: int, train_bars: int, refit_bars: int,
                       verbose: bool = True) -> pd.DataFrame:
    n = len(feats)
    probs = pd.DataFrame(np.nan, index=feats.index, columns=list(config.REGIMES))
    segs = list(range(start_i, n, refit_bars))
    for k, seg in enumerate(segs):
        lo, hi = seg - train_bars, min(seg + refit_bars, n)
        model = fit_model(feats.iloc[lo:seg])
        p = model.filter_probs(feats.iloc[lo:hi])        # il filtro parte dal training: niente futuro
        probs.iloc[seg:hi] = p.iloc[seg - lo:].to_numpy()
        if verbose:
            print(f"\r  HMM: modello {k + 1}/{len(segs)} addestrato", end="", flush=True)
    if verbose:
        print()
    return probs


def simulate(bars: list, P: np.ndarray, strategy, threshold: float, capital: float, keep_log: bool = True) -> dict:
    eng = Engine(strategy=strategy, equity=capital, threshold=threshold, keep_log=keep_log)
    curve = np.empty(len(bars))
    for j, bar in enumerate(bars):
        eng.on_bar(bar, dict(zip(config.REGIMES, P[j])))
        curve[j] = eng.mark_to_market(bar["close"])
    return {"engine": eng, "curve": curve}


def prepare(df: pd.DataFrame, months: float, holdout_months: float, final: bool, verbose: bool = True) -> dict:
    """Taglia i dati (holdout), calcola indicatori e probabilita' walk-forward."""
    config.use_interval(infer_interval(df))
    end = df["time"].iloc[-1]
    dev_end = end - holdout_months * MONTH
    if final:
        test_from = dev_end
    else:
        df = df[df["time"] <= dev_end].reset_index(drop=True)
        test_from = dev_end - months * MONTH

    ind = add_indicators(df)
    feats = make_features(df)
    train_bars = config.TRAIN_DAYS * config.BARS_PER_DAY
    refit_bars = config.REFIT_DAYS * config.BARS_PER_DAY
    warmup = max(config.FEATURE_WINDOW, config.RANGE_BARS, config.EMA_SLOW) + 1
    start_i = int((df["time"] < test_from).sum())
    if start_i < train_bars + warmup:
        start_i = train_bars + warmup
        if verbose:
            print(f"Attenzione: dati insufficienti per {months} mesi + {config.TRAIN_DAYS} giorni di addestramento; "
                  f"il test parte da {df['time'].iloc[min(start_i, len(df) - 1)]:%Y-%m-%d}")
    if start_i >= len(df) - 10:
        raise ValueError("Dati troppo corti per il backtest: scarica piu' giorni")

    probs = walk_forward_probs(feats, start_i, train_bars, refit_bars, verbose)
    test = ind.iloc[start_i:].reset_index(drop=True)
    return {"bars": test[BAR_COLS].to_dict("records"), "time": test["time"], "close": test["close"],
            "P_hmm": probs.iloc[start_i:].to_numpy(),
            "P_rules": rule_regime_probs(ind).iloc[start_i:].to_numpy(),
            "final": final, "holdout_months": holdout_months}


def run_backtest(df: pd.DataFrame, strategy: str = "regimi", months: float = 6,
                 holdout_months: float = config.HOLDOUT_MONTHS, final: bool = False,
                 capital: float = config.START_CAPITAL, threshold: float = config.CONFIDENCE_THRESHOLD,
                 random_runs: int = config.RANDOM_RUNS, compare: bool = True, verbose: bool = True) -> dict:
    d = prepare(df, months, holdout_months, final, verbose)
    bars = d["bars"]
    runs = {"main": simulate(bars, d["P_hmm"], make_strategy(strategy), threshold, capital)}
    if compare:
        if verbose:
            print("  confronti: senza soglia, senza HMM, entrate casuali…")
        runs["no_gate"] = simulate(bars, d["P_hmm"], make_strategy(strategy), 0.0, capital, keep_log=False)
        no_hmm = make_strategy(strategy, use_regime=False)
        P_no = d["P_rules"] if strategy == "regimi" else np.ones_like(d["P_rules"]) / len(config.REGIMES)
        runs["no_hmm"] = simulate(bars, P_no, no_hmm, 0.0, capital, keep_log=False)
        st = runs["main"]["engine"].stats
        attempts = len(runs["main"]["engine"].trades)
        p = attempts / max(1, st["candele_flat"])
        uniform = np.full_like(d["P_hmm"], 1 / len(config.REGIMES))
        runs["random"] = [simulate(bars, uniform, RandomStrategy(strategy, p, seed), 0.0, capital, keep_log=False)
                          for seed in range(random_runs)]
    return {**d, "runs": runs, "capital": capital, "threshold": threshold, "strategy": strategy}


# ---------------------------------------------------------------- statistiche

def run_stats(run: dict, capital: float) -> dict:
    eng, curve = run["engine"], run["curve"]
    real = [t for t in eng.trades if not t["ombra"]]
    pnl = np.array([t["pnl"] for t in real])
    peak = np.maximum.accumulate(curve)
    dd = curve / peak - 1
    daily = curve[::config.BARS_PER_DAY]
    rets = np.diff(daily) / daily[:-1] if len(daily) > 2 else np.array([])
    sharpe = rets.mean() / rets.std() * np.sqrt(365) if len(rets) > 10 and rets.std() > 0 else float("nan")
    gross_loss = -pnl[pnl <= 0].sum()
    return {
        "trade": len(real),
        "win_rate_pct": (pnl > 0).mean() * 100 if len(pnl) else 0.0,
        "rendimento_pct": (curve[-1] / capital - 1) * 100,
        "saldo_finale": curve[-1],
        "drawdown_max_pct": dd.min() * 100,
        "sharpe": sharpe,
        "profit_factor": pnl[pnl > 0].sum() / gross_loss if gross_loss > 0 else float("nan"),
        "r_medio": float(np.mean([t["r"] for t in real])) if real else 0.0,
        "costi_pagati": sum(t["costi"] for t in real),
        "drawdown": dd,
    }


def compute_stats(res: dict) -> dict:
    cap = res["capital"]
    main = res["runs"]["main"]
    eng = main["engine"]
    s = run_stats(main, cap)
    s.update({
        "periodo": f"{res['time'].iloc[0]:%Y-%m-%d} → {res['time'].iloc[-1]:%Y-%m-%d}",
        "candele": len(main["curve"]),
        "segnali_saltati_confidenza": eng.stats["segnali_saltati_confidenza"],
        "segnali_saltati_kelly": eng.stats["segnali_saltati_kelly"],
        "segnali_annullati_gap": eng.stats["segnali_scartati_gap"],
        "segnali_annullati_costi": eng.stats["segnali_scartati_costi"],
        "limite_non_eseguito": eng.stats["limite_non_eseguito"],
        "candele_sotto_soglia_pct": eng.stats["candele_sotto_soglia"] / max(1, eng.stats["candele_flat"]) * 100,
        "buy_hold_pct": (res["close"].iloc[-1] / res["close"].iloc[0] - 1) * 100,
    })
    real = [t for t in eng.trades if not t["ombra"]]
    keys = config.REGIMES if res["strategy"] == "regimi" else ("trend_su", "trend_giu")
    s["per_regime"] = []
    for reg in keys:
        r = [t for t in real if t["regime"] == reg]
        s["per_regime"].append({"key": reg, "regime": config.REGIME_LABELS[reg], "trade": len(r),
                                "win_rate_pct": np.mean([t["pnl"] > 0 for t in r]) * 100 if r else 0.0,
                                "pnl": sum(t["pnl"] for t in r), "r_medio": float(np.mean([t["r"] for t in r])) if r else 0.0})

    runs = res["runs"]
    if "no_gate" in runs:
        s["no_gate"] = run_stats(runs["no_gate"], cap)
        s["no_hmm"] = run_stats(runs["no_hmm"], cap)
        rnd = [run_stats(r, cap) for r in runs["random"]]
        rr = np.array([x["rendimento_pct"] for x in rnd])
        s["random"] = {"n": len(rr), "mediana_pct": float(np.median(rr)), "p5_pct": float(np.percentile(rr, 5)),
                       "p95_pct": float(np.percentile(rr, 95)),
                       "trade_medi": float(np.mean([x["trade"] for x in rnd])),
                       "dd_mediano_pct": float(np.median([x["drawdown_max_pct"] for x in rnd])),
                       "sharpe_mediano": float(np.nanmedian([x["sharpe"] for x in rnd])) if rnd else float("nan"),
                       "percentile_strategia": float((rr < s["rendimento_pct"]).mean() * 100)}
        s["verdetto"] = verdict(s)
    return s


def verdict(s: dict) -> list:
    out = []
    pct = s["random"]["percentile_strategia"]
    if pct >= 95:
        out.append(("✓", f"Batte il caso: fa meglio del {pct:.0f}% delle simulazioni a entrate casuali."))
    else:
        out.append(("✗", f"Non si distingue dal caso: fa meglio solo del {pct:.0f}% delle simulazioni casuali "
                          f"(servirebbe almeno il 95%)."))
    better = lambda a, b: a["rendimento_pct"] > b["rendimento_pct"] and (np.isnan(b["sharpe"]) or a["sharpe"] >= b["sharpe"])
    out.append(("✓", "L'HMM aiuta: meglio della stessa strategia senza HMM.") if better(s, s["no_hmm"])
               else ("✗", "L'HMM non aiuta: la stessa strategia senza HMM fa uguale o meglio."))
    out.append(("✓", "La soglia all'80% aiuta: meglio che senza soglia.") if better(s, s["no_gate"])
               else ("✗", "La soglia all'80% non aiuta: senza soglia fa uguale o meglio."))
    out.append(("✓", "Batte il buy & hold.") if s["rendimento_pct"] > s["buy_hold_pct"]
               else ("✗", "Non batte il buy & hold."))
    if pct < 95:
        out.append(("!", "Finché non batte il caso, gli altri confronti possono essere solo fortuna."))
    if s["trade"] < 100:
        out.append(("!", f"Solo {s['trade']} trade: troppo pochi per conclusioni solide."))
    return out


def _fmt(x, spec, suffix=""):
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:{spec}}{suffix}"


def comparison_rows(s: dict) -> list:
    rows = [("Strategia (HMM + soglia)", s), ("Senza soglia", s["no_gate"]), ("Senza HMM", s["no_hmm"])]
    out = [(n, _fmt(x["rendimento_pct"], "+.2f", "%"), _fmt(x["drawdown_max_pct"], ".2f", "%"),
            _fmt(x["sharpe"], ".2f"), str(x["trade"]), _fmt(x["win_rate_pct"], ".1f", "%")) for n, x in rows]
    r = s["random"]
    out.append((f"Entrate casuali (mediana di {r['n']})", _fmt(r["mediana_pct"], "+.2f", "%") +
                f"  [{r['p5_pct']:+.1f}…{r['p95_pct']:+.1f}]", _fmt(r["dd_mediano_pct"], ".2f", "%"),
                _fmt(r["sharpe_mediano"], ".2f"), f"{r['trade_medi']:.0f}", "–"))
    out.append(("BTC buy & hold", _fmt(s["buy_hold_pct"], "+.2f", "%"), "–", "–", "–", "–"))
    return out


def print_stats(s: dict, res: dict):
    tag = "HOLDOUT (finale)" if res["final"] else "sviluppo"
    print(f"\n=== Backtest {res['strategy']} · {config.INTERVAL} · {s['periodo']} · periodo di {tag} ===")
    if not res["final"] and res["holdout_months"] > 0:
        print(f"(gli ultimi {res['holdout_months']:g} mesi sono esclusi: provali UNA volta alla fine con --final)")
    print(f"Trade eseguiti ............ {s['trade']}")
    print(f"Segnali saltati (< soglia)  {s['segnali_saltati_confidenza']}")
    print(f"Segnali saltati (Kelly ≤ 0) {s['segnali_saltati_kelly']}")
    print(f"Ordini limite non eseguiti  {s['limite_non_eseguito']}")
    print(f"Annullati (gap / costi) ... {s['segnali_annullati_gap']} / {s['segnali_annullati_costi']}")
    print(f"Candele flat sotto soglia . {s['candele_sotto_soglia_pct']:.1f}%")
    print(f"Percentuale di vincita .... {s['win_rate_pct']:.1f}%")
    print(f"R medio per trade ......... {s['r_medio']:+.3f}")
    print(f"Profit factor ............. {_fmt(s['profit_factor'], '.2f')}")
    print(f"Rendimento ................ {s['rendimento_pct']:+.2f}%  (saldo {s['saldo_finale']:,.2f} $)")
    print(f"Drawdown massimo .......... {s['drawdown_max_pct']:.2f}%")
    print(f"Sharpe annualizzato ....... {_fmt(s['sharpe'], '.2f')}")
    print(f"Costi pagati .............. {s['costi_pagati']:,.2f} $")
    print("\nPer regime:")
    for r in s["per_regime"]:
        print(f"  {r['regime']:<10} trade {r['trade']:>4}  vincite {r['win_rate_pct']:5.1f}%  "
              f"P&L {r['pnl']:+10,.2f} $  R medio {r['r_medio']:+.3f}")
    if "verdetto" in s:
        print("\nConfronti:")
        print(f"  {'':<34}{'rendimento':>24}{'drawdown':>11}{'Sharpe':>8}{'trade':>7}{'vincite':>9}")
        for row in comparison_rows(s):
            print(f"  {row[0]:<34}{row[1]:>24}{row[2]:>11}{row[3]:>8}{row[4]:>7}{row[5]:>9}")
        print("\nVerdetto:")
        for sym, txt in s["verdetto"]:
            print(f"  {sym} {txt}")


# ---------------------------------------------------------------- report HTML

def write_report(res: dict, s: dict, path: Path) -> Path:
    runs, cap = res["runs"], res["capital"]
    n = len(runs["main"]["curve"])
    step = max(1, n // 1500)
    t = res["time"].iloc[::step].dt.strftime("%Y-%m-%dT%H:%M:%SZ").tolist()
    bh = (res["close"] / res["close"].iloc[0] * cap).to_numpy()
    series = {"main": runs["main"]["curve"], "bh": bh}
    if "no_hmm" in runs:
        series["no_gate"], series["no_hmm"] = runs["no_gate"]["curve"], runs["no_hmm"]["curve"]
    data = {"t": t, **{k: np.round(v[::step], 2).tolist() for k, v in series.items()},
            "dd": np.round(s["drawdown"][::step] * 100, 3).tolist()}

    ret_cls = "pos" if s["rendimento_pct"] >= 0 else "neg"
    tiles = "".join([
        tile("Rendimento", f"{s['rendimento_pct']:+.2f}%", f"saldo {s['saldo_finale']:,.0f} $", ret_cls),
        tile("Drawdown massimo", f"{s['drawdown_max_pct']:.2f}%", "equity marcata a mercato"),
        tile("Sharpe", _fmt(s["sharpe"], ".2f"), "annualizzato, su base giornaliera"),
        tile("Trade", f"{s['trade']}", f"vincite {s['win_rate_pct']:.1f}% · R medio {s['r_medio']:+.3f}"),
        tile("Saltati sotto soglia", f"{s['segnali_saltati_confidenza']}", f"confidenza < {res['threshold']:.0%}"),
        tile("Saltati Kelly ≤ 0", f"{s['segnali_saltati_kelly']}", "trade ombra a dimensione 0"),
        tile("Costi pagati", f"{s['costi_pagati']:,.0f} $", "commissioni + slittamento"),
        tile("BTC buy & hold", f"{s['buy_hold_pct']:+.2f}%", "stesso periodo"),
    ])
    verdict_html = ""
    if "verdetto" in s:
        vrows = "".join(f"<tr><td style='width:28px'>{esc(sym)}</td><td>{esc(txt)}</td></tr>" for sym, txt in s["verdetto"])
        crows = "".join("<tr>" + f"<td>{esc(r[0])}</td>" + "".join(f"<td class='num'>{esc(x)}</td>" for x in r[1:]) + "</tr>"
                        for r in comparison_rows(s))
        verdict_html = f"""
<div class="card"><h2>Verdetto</h2><table><tbody>{vrows}</tbody></table></div>
<div class="card"><h2>Confronti sullo stesso periodo</h2><table><thead><tr><th></th><th class="num">Rendimento</th>
<th class="num">Drawdown max</th><th class="num">Sharpe</th><th class="num">Trade</th><th class="num">Vincite</th></tr></thead>
<tbody>{crows}</tbody></table><p class="muted" style="margin:10px 0 0">Entrate casuali: stesse uscite e stessa frequenza,
direzione e momento a caso; tra parentesi il 5°–95° percentile.</p></div>"""
    rows = "".join(
        f"<tr><td><span class='sw' style='background:{REGIME_COLORS[r['key']]}'></span>{esc(r['regime'])}</td>"
        f"<td class='num'>{r['trade']}</td><td class='num'>{r['win_rate_pct']:.1f}%</td>"
        f"<td class='num {'pos' if r['pnl'] >= 0 else 'neg'}'>{r['pnl']:+,.2f} $</td><td class='num'>{r['r_medio']:+.3f}</td></tr>"
        for r in s["per_regime"])
    real = [x for x in runs["main"]["engine"].trades if not x["ombra"]][-200:][::-1]
    trows = "".join(
        f"<tr><td>{esc(x['entry_time'][:16])}</td><td>{esc(x['side'])}</td>"
        f"<td>{esc(config.REGIME_LABELS[x['regime']])}</td><td class='num'>{x['conf']:.0%}</td>"
        f"<td>{esc(x['motivo'])}</td><td class='num'>{x['r']:+.2f}</td>"
        f"<td class='num {'pos' if x['pnl'] >= 0 else 'neg'}'>{x['pnl']:+,.2f}</td></tr>" for x in real)
    tag = "HOLDOUT (finale)" if res["final"] else "sviluppo"
    legend = ("<span><i style='background:var(--s1)'></i>Strategia</span>"
              "<span><i style='background:var(--s2)'></i>Senza soglia</span>"
              "<span><i style='background:var(--s3)'></i>Senza HMM</span>"
              "<span><i style='background:var(--s4)'></i>BTC buy &amp; hold</span>") if "no_hmm" in series else \
             ("<span><i style='background:var(--s1)'></i>Strategia</span>"
              "<span><i style='background:var(--s4)'></i>BTC buy &amp; hold</span>")
    body = f"""
<h1>FABLE · Backtest «{esc(res['strategy'])}» · {esc(config.INTERVAL)}</h1>
<p class="sub">{esc(s['periodo'])} · periodo di {tag} · soglia {res['threshold']:.0%} · Half-Kelly (max {config.MAX_RISK_PCT:.0%} a rischio, leva max {config.MAX_LEVERAGE:g}x) ·
taker {config.TAKER_FEE:.3%} + slittamento {config.SLIPPAGE:.2%}, maker {config.MAKER_FEE:.3%}. Ogni trade è fuori campione.</p>
<div class="tiles">{tiles}</div>{verdict_html}
<div class="card"><h2>Curva del capitale ($)</h2><div class="legend">{legend}</div><div class="chart" id="eq"></div></div>
<div class="card"><h2>Drawdown della strategia (%)</h2><div class="chart" id="dd"></div></div>
<div class="card"><h2>Risultati per regime</h2><table><thead><tr><th>Regime all'entrata</th><th class="num">Trade</th>
<th class="num">Vincite</th><th class="num">P&amp;L</th><th class="num">R medio</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="card"><h2>Ultimi trade</h2><div class="scroll"><table><thead><tr><th>Entrata</th><th>Lato</th><th>Regime</th>
<th class="num">Conf.</th><th>Uscita</th><th class="num">R</th><th class="num">P&amp;L $</th></tr></thead><tbody>{trows}</tbody></table></div></div>
<p class="sub">Risultati simulati: non garantiscono nulla sul futuro. Non è consulenza finanziaria.</p>"""
    script = """
const money=v=>v.toLocaleString('en-US',{maximumFractionDigits:0});
const S=[{name:'Strategia',color:'var(--s1)',y:DATA.main}];
if(DATA.no_gate){S.push({name:'Senza soglia',color:'var(--s2)',y:DATA.no_gate});S.push({name:'Senza HMM',color:'var(--s3)',y:DATA.no_hmm});}
S.push({name:'Buy & hold',color:'var(--s4)',y:DATA.bh});
lineChart(document.getElementById('eq'),{x:DATA.t,series:S,labels:true,fmt:money,height:280,aria:'Curva del capitale a confronto'});
lineChart(document.getElementById('dd'),{x:DATA.t,series:[{name:'Drawdown',color:'var(--critical)',y:DATA.dd}],
  yMax:0,area:true,areaBase:0,height:160,fmt:v=>v.toFixed(2)+'%',aria:'Drawdown'});
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page("FABLE · Backtest", body, data, script), encoding="utf-8")
    return path


def main():
    p = argparse.ArgumentParser(description="Backtest walk-forward con confronti")
    p.add_argument("csv", type=Path)
    p.add_argument("--strategy", choices=["regimi", "trend"], default="regimi")
    p.add_argument("--months", type=float, default=6, help="mesi di test (prima dell'holdout)")
    p.add_argument("--holdout", type=float, default=config.HOLDOUT_MONTHS, help="mesi finali tenuti da parte")
    p.add_argument("--final", action="store_true", help="prova sui mesi di holdout (da fare UNA volta)")
    p.add_argument("--capital", type=float, default=config.START_CAPITAL)
    p.add_argument("--threshold", type=float, default=config.CONFIDENCE_THRESHOLD)
    p.add_argument("--random-runs", type=int, default=config.RANDOM_RUNS)
    p.add_argument("--no-compare", action="store_true", help="salta i confronti (piu' veloce)")
    p.add_argument("--out", type=Path, default=OUT_DIR)
    a = p.parse_args()

    res = run_backtest(load_csv(a.csv), a.strategy, a.months, a.holdout, a.final, a.capital,
                       a.threshold, a.random_runs, compare=not a.no_compare)
    s = compute_stats(res)
    print_stats(s, res)
    a.out.mkdir(parents=True, exist_ok=True)
    name = f"{a.strategy}_{config.INTERVAL}" + ("_final" if a.final else "")
    pd.DataFrame(res["runs"]["main"]["engine"].trades).to_csv(a.out / f"trades_{name}.csv", index=False)
    pd.DataFrame({"time": res["time"], "equity": res["runs"]["main"]["curve"]}).to_csv(a.out / f"equity_{name}.csv", index=False)
    rep = write_report(res, s, a.out / f"backtest_{name}.html")
    print(f"\nReport: {rep}")


if __name__ == "__main__":
    main()
