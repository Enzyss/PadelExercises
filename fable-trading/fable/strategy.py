"""Strategie, Half-Kelly e motore di simulazione.

Lo stesso Engine serve al backtest e al paper trading: le regole sono identiche.

Strategie:
  RegimeStrategy  "regimi": una regola diversa per ogni regime (l'idea originale)
  TrendStrategy   "trend":  segue il trend con trailing stop; l'HMM fa solo da filtro
                            (entra long solo in "trend su", short solo in "trend giu'")
  RandomStrategy  entrate a caso con le stesse uscite: serve SOLO come confronto

Flusso per ogni candela chiusa:
  1. ordine in attesa: a mercato entra all'apertura; limite entra solo se il prezzo lo attraversa
  2. posizione aperta: stop, target, trailing stop, uscita a tempo, uscita della strategia
  3. flat: regime piu' probabile sotto soglia -> salta; altrimenti chiede un segnale alla strategia
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config


def taker_cost() -> float:
    return config.TAKER_FEE + config.SLIPPAGE


def maker_cost() -> float:
    return config.MAKER_FEE


# ---------------------------------------------------------------- indicatori

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["ema_fast"] = d["close"].ewm(span=config.EMA_FAST, adjust=False).mean()
    d["ema_slow"] = d["close"].ewm(span=config.EMA_SLOW, adjust=False).mean()
    prev_close = d["close"].shift(1)
    tr = pd.concat([d["high"] - d["low"], (d["high"] - prev_close).abs(),
                    (d["low"] - prev_close).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / config.ATR_PERIOD, adjust=False).mean()
    d["prev_close"] = prev_close
    d["prev_ema_fast"] = d["ema_fast"].shift(1)
    d["prev_ema_slow"] = d["ema_slow"].shift(1)
    # range delle candele PRECEDENTI (la candela corrente non e' inclusa)
    d["range_high"] = d["high"].shift(1).rolling(config.RANGE_BARS).max()
    d["range_low"] = d["low"].shift(1).rolling(config.RANGE_BARS).min()
    # per il classificatore senza HMM
    look = config.VOL_LOOKBACK_DAYS * config.BARS_PER_DAY
    rel_vol = d["atr"] / d["close"]
    d["vol_pct"] = rel_vol.rolling(look, min_periods=look // 4).rank(pct=True)
    d["trend_strength"] = (d["ema_fast"] - d["ema_slow"]) / d["atr"]
    return d


BAR_COLS = ["time", "open", "high", "low", "close", "ema_fast", "ema_slow", "atr", "prev_close",
            "prev_ema_fast", "prev_ema_slow", "range_high", "range_low"]


def rule_regime_probs(ind: pd.DataFrame) -> pd.DataFrame:
    """Regime con regole semplici, senza HMM (confronto). Probabilita' 1 al regime scelto."""
    out = pd.DataFrame(0.0, index=ind.index, columns=list(config.REGIMES))
    sq = ind["vol_pct"] < config.RULES_SQUEEZE_PCT
    lat = ~sq & (ind["trend_strength"].abs() < config.RULES_TREND_ATR)
    up = ~sq & ~lat & (ind["trend_strength"] > 0)
    down = ~sq & ~lat & (ind["trend_strength"] <= 0)
    out.loc[sq, "squeeze"] = 1.0
    out.loc[lat, "laterale"] = 1.0
    out.loc[up, "trend_su"] = 1.0
    out.loc[down, "trend_giu"] = 1.0
    out.loc[ind["vol_pct"].isna() | ind["trend_strength"].isna()] = np.nan
    return out


def _finite(*xs) -> bool:
    return all(x is not None and np.isfinite(x) for x in xs)


# ---------------------------------------------------------------- strategie

class RegimeStrategy:
    """Una regola per regime. Ritracciamenti e laterale entrano con ordine limite (maker),
    i breakout a mercato. Take profit con ordine limite, stop a mercato."""
    name = "regimi"

    def __init__(self, active=None):
        self.active = tuple(active or config.ACTIVE_REGIMES)

    def entry(self, bar, regime):
        if regime not in self.active:
            return None
        c, h, l = bar["close"], bar["high"], bar["low"]
        ema, ema_slow, atr = bar["ema_fast"], bar["ema_slow"], bar["atr"]
        rh, rl = bar["range_high"], bar["range_low"]
        if not _finite(c, ema, ema_slow, atr, rh, rl) or atr <= 0:
            return None
        risk = config.STOP_ATR * atr
        base = {"kelly_key": regime, "max_hold": config.MAX_HOLD_BARS, "trail_atr": None}

        if regime == "trend_su" and l <= ema < c and ema > ema_slow:
            return {**base, "side": 1, "order": "limit", "price": c, "stop": c - risk,
                    "target": c + config.REWARD_RISK * risk, "reason": "ritracciamento sulla EMA20 in trend su"}
        if regime == "trend_giu" and h >= ema > c and ema < ema_slow:
            return {**base, "side": -1, "order": "limit", "price": c, "stop": c + risk,
                    "target": c - config.REWARD_RISK * risk, "reason": "rimbalzo sulla EMA20 in trend giù"}
        if regime == "laterale":
            width = rh - rl
            if width <= 2 * atr:
                return None
            pos = (c - rl) / width
            if not 0 <= pos <= 1:
                return None
            if pos <= config.RANGE_EDGE:
                return {**base, "side": 1, "order": "limit", "price": c, "stop": min(rl - 0.5 * atr, c - atr),
                        "target": rl + (1 - config.RANGE_EDGE) * width, "reason": f"vicino al minimo del range ({pos:.0%})"}
            if pos >= 1 - config.RANGE_EDGE:
                return {**base, "side": -1, "order": "limit", "price": c, "stop": max(rh + 0.5 * atr, c + atr),
                        "target": rl + config.RANGE_EDGE * width, "reason": f"vicino al massimo del range ({pos:.0%})"}
        if regime == "squeeze":
            if c > rh:
                return {**base, "side": 1, "order": "market", "price": c, "stop": c - risk,
                        "target": c + config.REWARD_RISK * risk, "reason": "rottura al rialzo del range"}
            if c < rl:
                return {**base, "side": -1, "order": "market", "price": c, "stop": c + risk,
                        "target": c - config.REWARD_RISK * risk, "reason": "rottura al ribasso del range"}
        return None

    def exit(self, pos, bar, regime, conf, threshold):
        return None


class TrendStrategy:
    """Trend following: entra quando il trend e' in corso (EMA20 sopra EMA50 e prezzo sopra EMA20,
    o il contrario), esce con trailing stop a 3 ATR o quando il trend finisce.
    Dopo un'uscita aspetta TREND_COOLDOWN_BARS candele prima di rientrare nella stessa direzione.
    Con use_regime=True l'HMM filtra: long solo in trend su, short solo in trend giu',
    e si esce se l'HMM vede con sicurezza il trend opposto."""
    name = "trend"

    def __init__(self, use_regime: bool = True):
        self.use_regime = use_regime

    def entry(self, bar, regime):
        c, atr, ef, es = bar["close"], bar["atr"], bar["ema_fast"], bar["ema_slow"]
        if not _finite(c, atr, ef, es) or atr <= 0:
            return None
        risk = config.TREND_STOP_ATR * atr
        base = {"kelly_key": "trend", "max_hold": None, "trail_atr": config.TREND_STOP_ATR,
                "order": "market", "price": c, "target": None, "cooldown": config.TREND_COOLDOWN_BARS}
        if ef > es and c > ef and (not self.use_regime or regime == "trend_su"):
            return {**base, "side": 1, "stop": c - risk, "reason": "trend su in corso (prezzo > EMA20 > EMA50)"}
        if ef < es and c < ef and (not self.use_regime or regime == "trend_giu"):
            return {**base, "side": -1, "stop": c + risk, "reason": "trend giù in corso (prezzo < EMA20 < EMA50)"}
        return None

    def exit(self, pos, bar, regime, conf, threshold):
        s = pos["side"]
        if (s > 0 and bar["ema_fast"] < bar["ema_slow"]) or (s < 0 and bar["ema_fast"] > bar["ema_slow"]):
            return "fine del trend (EMA20 incrocia EMA50)"
        if self.use_regime and conf is not None and conf >= threshold:
            if (s > 0 and regime == "trend_giu") or (s < 0 and regime == "trend_su"):
                return f"HMM vede il trend opposto ({conf:.0%})"
        return None


class RandomStrategy:
    """Entrate casuali con frequenza p e le stesse uscite della strategia vera. Solo confronto."""
    name = "casuale"

    def __init__(self, family: str, p: float, seed: int):
        self.family, self.p, self.rng = family, p, np.random.default_rng(seed)

    def entry(self, bar, regime):
        c, atr = bar["close"], bar["atr"]
        if not _finite(c, atr) or atr <= 0 or self.rng.random() >= self.p:
            return None
        side = 1 if self.rng.random() < 0.5 else -1
        if self.family == "trend":
            risk = config.TREND_STOP_ATR * atr
            return {"side": side, "order": "market", "price": c, "stop": c - side * risk, "target": None,
                    "kelly_key": "casuale", "max_hold": None, "trail_atr": config.TREND_STOP_ATR, "reason": "a caso",
                    "cooldown": config.TREND_COOLDOWN_BARS}
        risk = config.STOP_ATR * atr
        return {"side": side, "order": "market", "price": c, "stop": c - side * risk,
                "target": c + side * config.REWARD_RISK * risk, "kelly_key": "casuale",
                "max_hold": config.MAX_HOLD_BARS, "trail_atr": None, "reason": "a caso"}

    def exit(self, pos, bar, regime, conf, threshold):
        return None


def make_strategy(name: str, use_regime: bool = True):
    if name == "regimi":
        return RegimeStrategy()
    if name == "trend":
        return TrendStrategy(use_regime=use_regime)
    raise ValueError(f"Strategia sconosciuta: {name}")


# ---------------------------------------------------------------- Half-Kelly

def half_kelly_risk(r_multiples: list) -> tuple[float, str]:
    """Frazione del conto da rischiare (perdita se scatta lo stop).
    Kelly: f = W - (1 - W) / b, con W = % vincite e b = vincita media / perdita media (in R).
    W e' presa prudente (stima meno un errore standard), poi si usa meta' di f (Half-Kelly)."""
    recent = r_multiples[-config.KELLY_LOOKBACK:]
    if len(recent) < config.KELLY_MIN_TRADES:
        return config.BOOTSTRAP_RISK_PCT, f"rischio iniziale {config.BOOTSTRAP_RISK_PCT:.1%} (meno di {config.KELLY_MIN_TRADES} trade di questo tipo)"
    r = np.asarray(recent)
    wins, losses = r[r > 0], r[r <= 0]
    if len(wins) == 0:
        return 0.0, "Kelly ≤ 0 (nessuna vincita recente)"
    # W corretta verso il basso di un errore standard: con pochi trade la stima e' incerta
    W_raw = len(wins) / len(r)
    W = max(0.0, W_raw - np.sqrt(W_raw * (1 - W_raw) / len(r)))
    if len(losses) == 0 or losses.mean() == 0:
        f = W
    else:
        b = wins.mean() / -losses.mean()
        f = W - (1 - W) / b
    if f <= 0:
        return 0.0, f"Kelly ≤ 0 ({f:.2f})"
    risk = min(config.KELLY_FRACTION * f, config.MAX_RISK_PCT)
    return risk, f"Half-Kelly {config.KELLY_FRACTION * f:.2%} → rischio {risk:.2%}"


# ---------------------------------------------------------------- motore

def _bars_between(t0, t1) -> float:
    return (pd.Timestamp(t1) - pd.Timestamp(t0)) / pd.Timedelta(minutes=config.BAR_MINUTES)


def _new_stats() -> dict:
    return {"candele": 0, "candele_flat": 0, "candele_sotto_soglia": 0, "segnali_saltati_confidenza": 0,
            "segnali_saltati_kelly": 0, "segnali_scartati_gap": 0, "segnali_scartati_costi": 0,
            "limite_non_eseguito": 0}


@dataclass
class Engine:
    strategy: object = None
    equity: float = config.START_CAPITAL        # capitale realizzato
    threshold: float = config.CONFIDENCE_THRESHOLD
    position: dict | None = None
    pending: dict | None = None
    trades: list = field(default_factory=list)  # trade chiusi (anche quelli ombra a dimensione 0)
    log: list = field(default_factory=list)
    log_every_bar: bool = False
    keep_log: bool = True
    last_exit: dict | None = None
    stats: dict = field(default_factory=_new_stats)

    def __post_init__(self):
        if self.strategy is None:
            self.strategy = RegimeStrategy()

    # --- stato serializzabile (paper trading) ---
    def to_dict(self) -> dict:
        return {"equity": self.equity, "position": self.position, "pending": self.pending,
                "trades": self.trades, "log": self.log[-500:], "stats": self.stats, "last_exit": self.last_exit}

    @classmethod
    def from_dict(cls, d: dict, **kw) -> "Engine":
        e = cls(**kw)
        e.equity, e.position, e.pending = d["equity"], d["position"], d["pending"]
        e.trades, e.log = d["trades"], d["log"]
        e.stats = {**_new_stats(), **d["stats"]}
        e.last_exit = d.get("last_exit")
        return e

    def r_history(self, key: str) -> list:
        return [t["r"] for t in self.trades if t.get("kelly_key", t["regime"]) == key]

    def mark_to_market(self, price: float) -> float:
        p = self.position
        if not p or p["notional"] == 0:
            return self.equity
        return self.equity + p["notional"] * p["side"] * (price / p["entry"] - 1)

    def _note(self, time, kind, text, regime=None, conf=None):
        if not self.keep_log:
            return
        self.log.append({"time": str(time), "tipo": kind, "regime": regime,
                         "confidenza": None if conf is None or not np.isfinite(conf) else round(float(conf), 4),
                         "testo": text})

    # --- un passo per candela chiusa ---
    def on_bar(self, bar, probs: dict | None):
        self.stats["candele"] += 1
        regime, conf = None, None
        if probs is not None and all(np.isfinite(v) for v in probs.values()):
            regime = max(probs, key=probs.get)
            conf = probs[regime]

        acted = False
        if self.pending is not None:
            self._fill(bar)
            acted = True
        if self.position is not None:
            acted |= self._check_exit(bar, regime, conf)
        if self.position is None and self.pending is None:
            self.stats["candele_flat"] += 1
            acted |= self._decide(bar, regime, conf)
        elif self.log_every_bar and not acted and self.position is not None:
            self._note(bar["time"], "TENGO", f"posizione {'long' if self.position['side'] > 0 else 'short'} aperta · stop {self.position['stop']:,.1f}", regime, conf)

    def _decide(self, bar, regime, conf) -> bool:
        t = bar["time"]
        if regime is None:
            return False
        sig = self.strategy.entry(bar, regime)
        if conf < self.threshold:
            self.stats["candele_sotto_soglia"] += 1
            if sig is not None:
                self.stats["segnali_saltati_confidenza"] += 1
                self._note(t, "SALTATO", f"segnale {sig['reason']} ma confidenza {conf:.0%} < {self.threshold:.0%}", regime, conf)
                return True
            if self.log_every_bar:
                self._note(t, "ATTESA", f"confidenza {conf:.0%} < {self.threshold:.0%}: nessuna operazione", regime, conf)
            return False
        if sig is not None and sig.get("cooldown") and self.last_exit and self.last_exit["side"] == sig["side"] \
                and _bars_between(self.last_exit["time"], t) < sig["cooldown"]:
            sig = None   # pausa dopo un'uscita nella stessa direzione
        if sig is None:
            if self.log_every_bar:
                self._note(t, "ATTESA", "nessun setup", regime, conf)
            return False

        risk_pct, kelly_txt = half_kelly_risk(self.r_history(sig["kelly_key"]))
        if risk_pct == 0:
            self.stats["segnali_saltati_kelly"] += 1
        self.pending = {**sig, "regime": regime, "conf": float(conf), "risk_pct": risk_pct,
                        "kelly": kelly_txt, "signal_time": str(t)}
        side = "LONG" if sig["side"] > 0 else "SHORT"
        order = f"limite a {sig['price']:,.1f}" if sig["order"] == "limit" else "a mercato"
        shadow = " · ombra, dimensione 0: aggiorna solo la stima di Kelly" if risk_pct == 0 else ""
        self._note(t, "SEGNALE", f"{side} {order}: {sig['reason']}; {kelly_txt}{shadow}", regime, conf)
        return True

    def _fill(self, bar):
        sig, o, s = self.pending, bar["open"], self.pending["side"]
        self.pending = None
        if sig["order"] == "limit":
            L = sig["price"]
            touched = bar["low"] < L if s > 0 else bar["high"] > L     # il prezzo deve attraversare il limite
            if not touched:
                self.stats["limite_non_eseguito"] += 1
                self._note(bar["time"], "ANNULLATO", "ordine limite non eseguito", sig["regime"], sig["conf"])
                return
            entry = min(o, L) if s > 0 else max(o, L)
            entry_cost = maker_cost()
        else:
            entry, entry_cost = o, taker_cost()

        stop_dist = (entry - sig["stop"]) * s / entry
        tgt_dist = (sig["target"] - entry) * s / entry if sig["target"] is not None else np.inf
        worst_cost = entry_cost + taker_cost()
        if stop_dist <= 0 or tgt_dist <= 0:
            self.stats["segnali_scartati_gap"] += 1
            self._note(bar["time"], "ANNULLATO", "il prezzo ha già superato stop o target", sig["regime"], sig["conf"])
            return
        if stop_dist < config.MIN_STOP_COST_RATIO * worst_cost or tgt_dist < config.MIN_STOP_COST_RATIO * worst_cost:
            self.stats["segnali_scartati_costi"] += 1
            self._note(bar["time"], "ANNULLATO",
                       f"stop o target troppo vicini: i costi ({worst_cost:.2%}) mangerebbero il trade", sig["regime"], sig["conf"])
            return
        notional = 0.0
        if sig["risk_pct"] > 0:
            notional = self.equity * sig["risk_pct"] / (stop_dist + worst_cost)   # perdita allo stop = rischio scelto
            notional = min(notional, self.equity * config.MAX_LEVERAGE)
        self.position = {**sig, "entry": entry, "entry_cost": entry_cost, "entry_time": str(bar["time"]),
                         "stop_dist": stop_dist, "notional": notional}
        tgt = f" · target {sig['target']:,.1f}" if sig["target"] is not None else " · trailing stop"
        self._note(bar["time"], "ENTRATA",
                   f"{'LONG' if s > 0 else 'SHORT'} a {entry:,.1f} · stop {sig['stop']:,.1f}{tgt} · nozionale {notional:,.0f} $",
                   sig["regime"], sig["conf"])

    def _check_exit(self, bar, regime, conf) -> bool:
        p = self.position
        s, o, h, l, c = p["side"], bar["open"], bar["high"], bar["low"], bar["close"]
        exit_px, why, exit_cost = None, None, taker_cost()
        stop_hit = (l <= p["stop"]) if s > 0 else (h >= p["stop"])
        tgt_hit = p["target"] is not None and ((h >= p["target"]) if s > 0 else (l <= p["target"]))
        if stop_hit:   # se nella stessa candela toccano entrambi, si assume lo stop (prudente)
            gap = (o <= p["stop"]) if s > 0 else (o >= p["stop"])
            exit_px, why = (o if gap else p["stop"]), ("trailing stop" if p.get("trailed") else "stop loss")
        elif tgt_hit:
            exit_px, why, exit_cost = p["target"], "take profit", maker_cost()
        elif p["max_hold"] is not None and _bars_between(p["entry_time"], bar["time"]) >= p["max_hold"]:
            exit_px, why = c, "uscita a tempo"
        else:
            why = self.strategy.exit(p, bar, regime, conf, self.threshold)
            if why:
                exit_px = c
        if exit_px is None:
            if p["trail_atr"] and np.isfinite(bar["atr"]):
                new = c - s * p["trail_atr"] * bar["atr"]
                if (s > 0 and new > p["stop"]) or (s < 0 and new < p["stop"]):
                    p["stop"], p["trailed"] = new, True
            return False

        net = s * (exit_px / p["entry"] - 1) - p["entry_cost"] - exit_cost
        pnl = p["notional"] * net
        self.equity += pnl
        r = net / p["stop_dist"]
        self.trades.append({"entry_time": p["entry_time"], "exit_time": str(bar["time"]),
                            "side": "long" if s > 0 else "short", "regime": p["regime"], "kelly_key": p["kelly_key"],
                            "conf": p["conf"], "entry": p["entry"], "exit": exit_px, "motivo": why,
                            "notional": p["notional"], "costi": p["notional"] * (p["entry_cost"] + exit_cost),
                            "pnl": pnl, "r": r, "ombra": p["notional"] == 0, "equity": self.equity})
        self.position = None
        self.last_exit = {"time": str(bar["time"]), "side": s}
        self._note(bar["time"], "USCITA",
                   f"{why} a {exit_px:,.1f} · {r:+.2f}R · P&L {pnl:+,.2f} $ · saldo {self.equity:,.2f} $",
                   regime, conf)
        return True
