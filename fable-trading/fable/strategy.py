"""Regole di trading, Half-Kelly e motore di simulazione.

Lo stesso Engine serve al backtest e al paper trading: le regole sono identiche.

Flusso per ogni candela chiusa:
  1. se c'e' un ordine in attesa, entra all'apertura di questa candela
  2. se c'e' una posizione, controlla stop loss, take profit e uscita a tempo
  3. se si e' flat: regime piu' probabile < 80%  -> salta
                    altrimenti strategia del regime -> eventuale ordine per la candela dopo
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config


# ---------------------------------------------------------------- indicatori

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["ema_fast"] = d["close"].ewm(span=config.EMA_FAST, adjust=False).mean()
    d["ema_slow"] = d["close"].ewm(span=config.EMA_SLOW, adjust=False).mean()
    prev_close = d["close"].shift(1)
    tr = pd.concat([d["high"] - d["low"],
                    (d["high"] - prev_close).abs(),
                    (d["low"] - prev_close).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / config.ATR_PERIOD, adjust=False).mean()
    # range delle candele PRECEDENTI (la candela corrente non e' inclusa)
    d["range_high"] = d["high"].shift(1).rolling(config.RANGE_BARS).max()
    d["range_low"] = d["low"].shift(1).rolling(config.RANGE_BARS).min()
    return d


# ---------------------------------------------------------------- segnali

def strategy_signal(regime: str, bar) -> dict | None:
    """Ritorna {'side': +1/-1, 'stop': prezzo, 'target': prezzo, 'reason': testo} oppure None.
    `bar` contiene close, high, low, ema_fast, ema_slow, atr, range_high, range_low."""
    c, h, l = bar["close"], bar["high"], bar["low"]
    ema, ema_slow, atr = bar["ema_fast"], bar["ema_slow"], bar["atr"]
    rh, rl = bar["range_high"], bar["range_low"]
    if not np.isfinite([c, ema, ema_slow, atr, rh, rl]).all() or atr <= 0:
        return None
    risk = config.STOP_ATR * atr

    if regime == "trend_su":
        # long sul ritracciamento: la candela tocca la EMA veloce e chiude sopra, trend confermato
        if l <= ema < c and ema > ema_slow:
            return {"side": 1, "stop": c - risk, "target": c + config.REWARD_RISK * risk,
                    "reason": "ritracciamento sulla EMA20 in trend su"}

    elif regime == "trend_giu":
        # short sul rimbalzo: la candela tocca la EMA veloce e chiude sotto
        if h >= ema > c and ema < ema_slow:
            return {"side": -1, "stop": c + risk, "target": c - config.REWARD_RISK * risk,
                    "reason": "rimbalzo sulla EMA20 in trend giù"}

    elif regime == "laterale":
        width = rh - rl
        if width <= 2 * atr:
            return None  # range troppo stretto, i costi mangerebbero tutto
        pos = (c - rl) / width
        if not 0 <= pos <= 1:
            return None  # fuori dal range: non e' piu' un laterale, si aspetta
        if pos <= config.RANGE_EDGE:
            return {"side": 1, "stop": min(rl - 0.5 * atr, c - atr), "target": rl + (1 - config.RANGE_EDGE) * width,
                    "reason": f"vicino al minimo del range ({pos:.0%})"}
        if pos >= 1 - config.RANGE_EDGE:
            return {"side": -1, "stop": max(rh + 0.5 * atr, c + atr), "target": rl + config.RANGE_EDGE * width,
                    "reason": f"vicino al massimo del range ({pos:.0%})"}

    elif regime == "squeeze":
        # si entra solo sulla rottura del range in chiusura
        if c > rh:
            return {"side": 1, "stop": c - risk, "target": c + config.REWARD_RISK * risk,
                    "reason": "rottura al rialzo del range"}
        if c < rl:
            return {"side": -1, "stop": c + risk, "target": c - config.REWARD_RISK * risk,
                    "reason": "rottura al ribasso del range"}
    return None


# ---------------------------------------------------------------- Half-Kelly

def half_kelly_risk(r_multiples: list) -> tuple[float, str]:
    """Frazione del conto da rischiare (perdita se scatta lo stop).
    Kelly: f = W - (1 - W) / b, con W = % vincite e b = vincita media / perdita media (in R)."""
    recent = r_multiples[-config.KELLY_LOOKBACK:]
    if len(recent) < config.KELLY_MIN_TRADES:
        return config.BOOTSTRAP_RISK_PCT, f"rischio iniziale {config.BOOTSTRAP_RISK_PCT:.1%} (meno di {config.KELLY_MIN_TRADES} trade in questo regime)"
    r = np.asarray(recent)
    wins, losses = r[r > 0], r[r <= 0]
    if len(wins) == 0:
        return 0.0, "Kelly ≤ 0 (nessuna vincita recente)"
    if len(losses) == 0 or losses.mean() == 0:
        f = 1.0
    else:
        W = len(wins) / len(r)
        b = wins.mean() / -losses.mean()
        f = W - (1 - W) / b
    if f <= 0:
        return 0.0, f"Kelly ≤ 0 ({f:.2f})"
    risk = min(config.KELLY_FRACTION * f, config.MAX_RISK_PCT)
    return risk, f"Half-Kelly {config.KELLY_FRACTION * f:.2%} → rischio {risk:.2%}"


# ---------------------------------------------------------------- motore

def _bars_between(t0, t1) -> float:
    return (pd.Timestamp(t1) - pd.Timestamp(t0)) / pd.Timedelta(minutes=config.BAR_MINUTES)


@dataclass
class Engine:
    equity: float = config.START_CAPITAL        # capitale realizzato
    threshold: float = config.CONFIDENCE_THRESHOLD
    position: dict | None = None
    pending: dict | None = None
    trades: list = field(default_factory=list)  # trade chiusi (anche quelli ombra a dimensione 0)
    log: list = field(default_factory=list)
    log_every_bar: bool = False
    stats: dict = field(default_factory=lambda: {
        "candele": 0, "candele_sotto_soglia": 0, "segnali_saltati_confidenza": 0,
        "segnali_saltati_kelly": 0, "segnali_scartati_gap": 0, "segnali_scartati_costi": 0})

    # --- stato serializzabile (paper trading) ---
    def to_dict(self) -> dict:
        return {"equity": self.equity, "position": self.position, "pending": self.pending,
                "trades": self.trades, "log": self.log[-500:], "stats": self.stats}

    @classmethod
    def from_dict(cls, d: dict, **kw) -> "Engine":
        e = cls(**kw)
        e.equity, e.position, e.pending = d["equity"], d["position"], d["pending"]
        e.trades, e.log, e.stats = d["trades"], d["log"], d["stats"]
        return e

    def r_history(self, regime: str) -> list:
        """R dei trade chiusi di quel regime: ogni strategia ha il suo Kelly."""
        return [t["r"] for t in self.trades if t["regime"] == regime]

    def mark_to_market(self, price: float) -> float:
        p = self.position
        if not p or p["notional"] == 0:
            return self.equity
        return self.equity + p["notional"] * p["side"] * (price / p["entry"] - 1)

    def _note(self, time, kind, text, regime=None, conf=None):
        self.log.append({"time": str(time), "tipo": kind, "regime": regime,
                         "confidenza": None if conf is None else round(float(conf), 4), "testo": text})

    # --- un passo per candela chiusa ---
    def on_bar(self, bar, probs: dict | None):
        t = bar["time"]
        self.stats["candele"] += 1
        acted = False

        if self.pending is not None:
            self._fill(bar)
            acted = True

        if self.position is not None:
            if self._check_exit(bar):
                acted = True

        if self.position is None and self.pending is None:
            acted |= self._decide(bar, probs)

        if self.log_every_bar and not acted and probs is not None:
            reg = max(probs, key=probs.get)
            if self.position is not None:
                self._note(t, "TENGO", f"posizione {'long' if self.position['side'] > 0 else 'short'} aperta", reg, probs[reg])

    def _decide(self, bar, probs) -> bool:
        t = bar["time"]
        if probs is None or any(not np.isfinite(v) for v in probs.values()):
            return False
        regime = max(probs, key=probs.get)
        conf = probs[regime]
        sig = strategy_signal(regime, bar)

        if conf < self.threshold:
            self.stats["candele_sotto_soglia"] += 1
            if sig is not None:
                self.stats["segnali_saltati_confidenza"] += 1
                self._note(t, "SALTATO", f"segnale {sig['reason']} ma confidenza {conf:.0%} < {self.threshold:.0%}", regime, conf)
                return True
            if self.log_every_bar:
                self._note(t, "ATTESA", f"confidenza {conf:.0%} < {self.threshold:.0%}: nessuna operazione", regime, conf)
            return False

        if sig is None:
            if self.log_every_bar:
                self._note(t, "ATTESA", "regime chiaro, nessun setup", regime, conf)
            return False

        risk_pct, kelly_txt = half_kelly_risk(self.r_history(regime))
        if risk_pct == 0:
            self.stats["segnali_saltati_kelly"] += 1
        self.pending = {**sig, "regime": regime, "conf": float(conf), "risk_pct": risk_pct,
                        "kelly": kelly_txt, "signal_time": str(t)}
        side = "LONG" if sig["side"] > 0 else "SHORT"
        shadow = " (ombra, dimensione 0: serve solo ad aggiornare la stima di Kelly)" if risk_pct == 0 else ""
        self._note(t, "SEGNALE", f"{side}: {sig['reason']}; {kelly_txt}{shadow}", regime, conf)
        return True

    def _fill(self, bar):
        o, sig = bar["open"], self.pending
        self.pending = None
        stop_dist = (o - sig["stop"]) * sig["side"] / o        # distanza dallo stop in %
        tgt_dist = (sig["target"] - o) * sig["side"] / o
        cost = 2 * (config.FEE_RATE + config.SLIPPAGE)
        if stop_dist <= 0 or tgt_dist <= 0:
            self.stats["segnali_scartati_gap"] += 1
            self._note(bar["time"], "ANNULLATO", "il prezzo di apertura ha già superato stop o target", sig["regime"], sig["conf"])
            return
        if stop_dist < config.MIN_STOP_COST_RATIO * cost or tgt_dist < config.MIN_STOP_COST_RATIO * cost:
            self.stats["segnali_scartati_costi"] += 1
            self._note(bar["time"], "ANNULLATO",
                       f"stop o target troppo vicini ({stop_dist:.2%} / {tgt_dist:.2%}): le commissioni ({cost:.2%}) mangerebbero il trade",
                       sig["regime"], sig["conf"])
            return
        notional = 0.0
        if sig["risk_pct"] > 0:
            # rischio in $ = notional * (distanza stop + costi)
            notional = self.equity * sig["risk_pct"] / (stop_dist + cost)
            notional = min(notional, self.equity * config.MAX_LEVERAGE)
        self.position = {**sig, "entry": o, "entry_time": str(bar["time"]),
                         "stop_dist": stop_dist, "notional": notional}
        side = "LONG" if sig["side"] > 0 else "SHORT"
        self._note(bar["time"], "ENTRATA",
                   f"{side} a {o:,.1f} · stop {sig['stop']:,.1f} · target {sig['target']:,.1f} · nozionale {notional:,.0f} $",
                   sig["regime"], sig["conf"])

    def _check_exit(self, bar) -> bool:
        p = self.position
        s, o, h, l, c = p["side"], bar["open"], bar["high"], bar["low"], bar["close"]
        exit_px, why = None, None
        stop_hit = (l <= p["stop"]) if s > 0 else (h >= p["stop"])
        tgt_hit = (h >= p["target"]) if s > 0 else (l <= p["target"])
        if stop_hit:   # se nella stessa candela toccano entrambi, si assume lo stop (prudente)
            gap = (o <= p["stop"]) if s > 0 else (o >= p["stop"])
            exit_px, why = (o if gap else p["stop"]), "stop loss"
        elif tgt_hit:
            exit_px, why = p["target"], "take profit"
        elif _bars_between(p["entry_time"], bar["time"]) >= config.MAX_HOLD_BARS:
            exit_px, why = c, "uscita a tempo"
        if exit_px is None:
            return False

        cost = 2 * (config.FEE_RATE + config.SLIPPAGE)
        net = s * (exit_px / p["entry"] - 1) - cost
        pnl = p["notional"] * net
        self.equity += pnl
        r = net / p["stop_dist"]
        self.trades.append({"entry_time": p["entry_time"], "exit_time": str(bar["time"]),
                            "side": "long" if s > 0 else "short", "regime": p["regime"],
                            "conf": p["conf"], "entry": p["entry"], "exit": exit_px, "motivo": why,
                            "notional": p["notional"], "pnl": pnl, "r": r,
                            "ombra": p["notional"] == 0, "equity": self.equity})
        self.position = None
        self._note(bar["time"], "USCITA",
                   f"{why} a {exit_px:,.1f} · {r:+.2f}R · P&L {pnl:+,.2f} $ · saldo {self.equity:,.2f} $",
                   p["regime"], p["conf"])
        return True
