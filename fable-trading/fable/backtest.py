"""Backtest walk-forward sugli ultimi N mesi, commissioni comprese.

Il modello HMM non vede mai il periodo su cui fa trading: si addestra sui
TRAIN_DAYS giorni precedenti, opera per REFIT_DAYS giorni, poi si riaddestra.
Ogni trade del backtest e' quindi fuori campione.

Uso:
  python -m fable.data --source binance --days 200
  python -m fable.backtest data/btc_5m_binance.csv --months 6
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import load_csv
from .html_kit import REGIME_COLORS, esc, page, tile
from .regime import fit_model, make_features
from .strategy import Engine, add_indicators

OUT_DIR = Path(__file__).resolve().parent.parent / "output"


def walk_forward_probs(feats: pd.DataFrame, start_i: int, train_bars: int, refit_bars: int,
                       verbose: bool = True) -> pd.DataFrame:
    n = len(feats)
    probs = pd.DataFrame(np.nan, index=feats.index, columns=list(config.REGIMES))
    for k, seg in enumerate(range(start_i, n, refit_bars)):
        lo, hi = seg - train_bars, min(seg + refit_bars, n)
        model = fit_model(feats.iloc[lo:seg])
        p = model.filter_probs(feats.iloc[lo:hi])        # il filtro parte dal training: niente futuro
        probs.iloc[seg:hi] = p.iloc[seg - lo:].to_numpy()
        if verbose:
            print(f"  modello {k + 1}: addestrato su candele {lo}-{seg - 1}, opera su {seg}-{hi - 1}")
    return probs


def run_backtest(df: pd.DataFrame, months: float = 6, capital: float = config.START_CAPITAL,
                 threshold: float = config.CONFIDENCE_THRESHOLD, verbose: bool = True) -> dict:
    df = add_indicators(df)
    feats = make_features(df)
    train_bars = config.TRAIN_DAYS * config.BARS_PER_DAY
    refit_bars = config.REFIT_DAYS * config.BARS_PER_DAY
    warmup = max(config.FEATURE_WINDOW, config.RANGE_BARS, config.EMA_SLOW) + 1

    test_from = df["time"].iloc[-1] - pd.Timedelta(days=months * 30.44)
    start_i = int((df["time"] < test_from).sum())
    min_start = train_bars + warmup
    if start_i < min_start:
        start_i = min_start
        if verbose:
            print(f"Attenzione: dati insufficienti per {months} mesi + {config.TRAIN_DAYS} giorni di training; "
                  f"il test parte da {df['time'].iloc[start_i]}")
    if start_i >= len(df) - 10:
        raise ValueError("Dati troppo corti per il backtest")

    if verbose:
        print("Walk-forward dell'HMM:")
    probs = walk_forward_probs(feats, start_i, train_bars, refit_bars, verbose)

    eng = Engine(equity=capital, threshold=threshold)
    cols = ["time", "open", "high", "low", "close", "ema_fast", "ema_slow", "atr", "range_high", "range_low"]
    bars = df[cols].iloc[start_i:].to_dict("records")
    P = probs.iloc[start_i:].to_numpy()
    curve = np.empty(len(bars))
    for j, bar in enumerate(bars):
        eng.on_bar(bar, dict(zip(config.REGIMES, P[j])))
        curve[j] = eng.mark_to_market(bar["close"])

    test = df.iloc[start_i:].reset_index(drop=True)
    return {"engine": eng, "curve": curve, "time": test["time"], "close": test["close"],
            "probs": probs.iloc[start_i:].reset_index(drop=True), "capital": capital,
            "threshold": threshold}


def compute_stats(res: dict) -> dict:
    eng, curve, capital = res["engine"], res["curve"], res["capital"]
    tr = pd.DataFrame(eng.trades)
    real = tr[~tr["ombra"]] if len(tr) else tr
    peak = np.maximum.accumulate(curve)
    dd = curve / peak - 1
    fee_rate = 2 * (config.FEE_RATE + config.SLIPPAGE)
    wins = real[real["pnl"] > 0] if len(real) else real
    losses = real[real["pnl"] <= 0] if len(real) else real
    gross_loss = -losses["pnl"].sum() if len(losses) else 0.0
    s = {
        "periodo": f"{res['time'].iloc[0]:%Y-%m-%d} → {res['time'].iloc[-1]:%Y-%m-%d}",
        "candele": len(curve),
        "trade": len(real),
        "segnali_saltati_confidenza": eng.stats["segnali_saltati_confidenza"],
        "segnali_saltati_kelly": eng.stats["segnali_saltati_kelly"],
        "segnali_annullati_gap": eng.stats["segnali_scartati_gap"],
        "segnali_annullati_costi": eng.stats.get("segnali_scartati_costi", 0),
        "candele_sotto_soglia_pct": eng.stats["candele_sotto_soglia"] / max(1, len(curve)) * 100,
        "win_rate_pct": len(wins) / len(real) * 100 if len(real) else 0.0,
        "rendimento_pct": (curve[-1] / capital - 1) * 100,
        "saldo_finale": curve[-1],
        "drawdown_max_pct": dd.min() * 100,
        "profit_factor": (wins["pnl"].sum() / gross_loss) if gross_loss > 0 else float("nan"),
        "r_medio": real["r"].mean() if len(real) else 0.0,
        "costi_pagati": (real["notional"] * fee_rate).sum() if len(real) else 0.0,
        "buy_hold_pct": (res["close"].iloc[-1] / res["close"].iloc[0] - 1) * 100,
    }
    per_regime = []
    for reg in config.REGIMES:
        r = real[real["regime"] == reg] if len(real) else real
        per_regime.append({"regime": config.REGIME_LABELS[reg], "trade": len(r),
                           "win_rate_pct": (r["pnl"] > 0).mean() * 100 if len(r) else 0.0,
                           "pnl": r["pnl"].sum() if len(r) else 0.0,
                           "r_medio": r["r"].mean() if len(r) else 0.0})
    s["per_regime"] = per_regime
    s["drawdown"] = dd
    return s


def print_stats(s: dict):
    print(f"\n=== Backtest {s['periodo']} ({s['candele']} candele da 5m) ===")
    print(f"Trade eseguiti ............ {s['trade']}")
    print(f"Segnali saltati (< soglia)  {s['segnali_saltati_confidenza']}")
    print(f"Segnali saltati (Kelly ≤ 0) {s['segnali_saltati_kelly']}")
    print(f"Segnali annullati (gap) ... {s['segnali_annullati_gap']}")
    print(f"Segnali annullati (costi) . {s['segnali_annullati_costi']}  (stop/target troppo vicini)")
    print(f"Candele con confidenza < soglia: {s['candele_sotto_soglia_pct']:.1f}%")
    print(f"Percentuale di vincita .... {s['win_rate_pct']:.1f}%")
    print(f"R medio per trade ......... {s['r_medio']:+.3f}")
    print(f"Profit factor ............. {s['profit_factor']:.2f}")
    print(f"Rendimento ................ {s['rendimento_pct']:+.2f}%  (saldo {s['saldo_finale']:,.2f} $)")
    print(f"Drawdown massimo .......... {s['drawdown_max_pct']:.2f}%")
    print(f"Costi pagati (fee+slippage) {s['costi_pagati']:,.2f} $")
    print(f"BTC buy & hold, stesso periodo: {s['buy_hold_pct']:+.2f}%")
    print("\nPer regime:")
    for r in s["per_regime"]:
        print(f"  {r['regime']:<10} trade {r['trade']:>4}  vincite {r['win_rate_pct']:5.1f}%  "
              f"P&L {r['pnl']:+10,.2f} $  R medio {r['r_medio']:+.3f}")


def write_report(res: dict, s: dict, path: Path) -> Path:
    step = max(1, len(res["curve"]) // 1500)   # alleggerisce il grafico
    t = res["time"].iloc[::step].dt.strftime("%Y-%m-%dT%H:%M:%SZ").tolist()
    data = {"t": t, "equity": np.round(res["curve"][::step], 2).tolist(),
            "dd": np.round(s["drawdown"][::step] * 100, 3).tolist()}
    pf = "–" if np.isnan(s["profit_factor"]) else f"{s['profit_factor']:.2f}"
    ret_cls = "pos" if s["rendimento_pct"] >= 0 else "neg"
    tiles = "".join([
        tile("Rendimento", f"{s['rendimento_pct']:+.2f}%", f"saldo {s['saldo_finale']:,.0f} $", ret_cls),
        tile("Drawdown massimo", f"{s['drawdown_max_pct']:.2f}%", "su equity marcata a mercato"),
        tile("Trade", f"{s['trade']}", f"vincite {s['win_rate_pct']:.1f}%"),
        tile("Saltati sotto soglia", f"{s['segnali_saltati_confidenza']}",
             f"confidenza < {res['threshold']:.0%}"),
        tile("Saltati Kelly ≤ 0", f"{s['segnali_saltati_kelly']}", "trade ombra a dimensione 0"),
        tile("Profit factor", pf, f"R medio {s['r_medio']:+.3f}"),
        tile("Costi pagati", f"{s['costi_pagati']:,.0f} $", "commissioni + slittamento"),
        tile("BTC buy & hold", f"{s['buy_hold_pct']:+.2f}%", "stesso periodo, per confronto"),
    ])
    rows = "".join(
        f"<tr><td><span class='sw' style='background:{REGIME_COLORS[k]}'></span>{esc(r['regime'])}</td>"
        f"<td class='num'>{r['trade']}</td><td class='num'>{r['win_rate_pct']:.1f}%</td>"
        f"<td class='num {'pos' if r['pnl'] >= 0 else 'neg'}'>{r['pnl']:+,.2f} $</td><td class='num'>{r['r_medio']:+.3f}</td></tr>"
        for k, r in zip(config.REGIMES, s["per_regime"]))
    real = [x for x in res["engine"].trades if not x["ombra"]][-200:][::-1]
    trows = "".join(
        f"<tr><td>{esc(x['entry_time'][:16])}</td><td>{esc(x['side'])}</td>"
        f"<td>{esc(config.REGIME_LABELS[x['regime']])}</td><td class='num'>{x['conf']:.0%}</td>"
        f"<td>{esc(x['motivo'])}</td><td class='num'>{x['r']:+.2f}</td>"
        f"<td class='num {'pos' if x['pnl'] >= 0 else 'neg'}'>{x['pnl']:+,.2f}</td></tr>" for x in real)
    body = f"""
<h1>FABLE · Backtest walk-forward</h1>
<p class="sub">{esc(s['periodo'])} · BTC 5m · soglia {res['threshold']:.0%} · Half-Kelly (max {config.MAX_RISK_PCT:.0%} a rischio, leva max {config.MAX_LEVERAGE:g}x) ·
commissioni {config.FEE_RATE:.3%} + slittamento {config.SLIPPAGE:.2%} per lato. Ogni trade è fuori campione.</p>
<div class="tiles">{tiles}</div>
<div class="card"><h2>Curva del capitale ($)</h2><div class="chart" id="eq"></div></div>
<div class="card"><h2>Drawdown (%)</h2><div class="chart" id="dd"></div></div>
<div class="card"><h2>Risultati per regime</h2><table><thead><tr><th>Regime</th><th class="num">Trade</th>
<th class="num">Vincite</th><th class="num">P&amp;L</th><th class="num">R medio</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="card"><h2>Ultimi trade</h2><div class="scroll"><table><thead><tr><th>Entrata</th><th>Lato</th><th>Regime</th>
<th class="num">Conf.</th><th>Uscita</th><th class="num">R</th><th class="num">P&amp;L $</th></tr></thead><tbody>{trows}</tbody></table></div></div>
<p class="sub">Risultati passati e simulati: non garantiscono nulla sul futuro. Non è consulenza finanziaria.</p>"""
    script = """
lineChart(document.getElementById('eq'),{x:DATA.t,series:[{name:'Saldo',color:'var(--s1)',y:DATA.equity}],
  fmt:v=>v.toLocaleString('en-US',{maximumFractionDigits:0}),aria:'Curva del capitale'});
lineChart(document.getElementById('dd'),{x:DATA.t,series:[{name:'Drawdown',color:'var(--critical)',y:DATA.dd}],
  yMax:0,area:true,areaBase:0,height:160,fmt:v=>v.toFixed(2)+'%',aria:'Drawdown'});
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page("FABLE · Backtest", body, data, script), encoding="utf-8")
    return path


def main():
    p = argparse.ArgumentParser(description="Backtest walk-forward della strategia a regimi")
    p.add_argument("csv", type=Path)
    p.add_argument("--months", type=float, default=6)
    p.add_argument("--capital", type=float, default=config.START_CAPITAL)
    p.add_argument("--threshold", type=float, default=config.CONFIDENCE_THRESHOLD)
    p.add_argument("--out", type=Path, default=OUT_DIR)
    a = p.parse_args()

    res = run_backtest(load_csv(a.csv), a.months, a.capital, a.threshold)
    s = compute_stats(res)
    print_stats(s)
    a.out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(res["engine"].trades).to_csv(a.out / "trades.csv", index=False)
    pd.DataFrame({"time": res["time"], "equity": res["curve"]}).to_csv(a.out / "equity.csv", index=False)
    rep = write_report(res, s, a.out / "backtest_report.html")
    print(f"\nReport: {rep}\nTrade: {a.out / 'trades.csv'}  ·  Curva: {a.out / 'equity.csv'}")


if __name__ == "__main__":
    main()
