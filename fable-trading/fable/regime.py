"""Hidden Markov Model a 4 stati su rendimento e volatilita'.

Punto importante: le probabilita' si calcolano con il solo passaggio in avanti
(filtro), cioe' usando per ogni candela solo le candele precedenti.
predict_proba di hmmlearn usa anche il futuro (forward-backward) e nel
backtest darebbe risultati falsamente buoni.

Uso:
  python -m fable.regime data/btc_5m_hyperliquid.csv
"""
import argparse
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from scipy.stats import multivariate_normal

from . import config
from .data import infer_interval, load_csv

FEATURES = ["rendimento", "log_volatilita"]   # sulla finestra FEATURE_WINDOW del timeframe


def make_features(df: pd.DataFrame, window: int | None = None) -> pd.DataFrame:
    window = window or config.FEATURE_WINDOW
    r = np.log(df["close"]).diff()
    f = pd.DataFrame(index=df.index)
    f["rendimento"] = r.rolling(window).sum()
    f["log_volatilita"] = np.log(r.rolling(window).std() + 1e-12)
    return f


@dataclass
class RegimeModel:
    hmm: GaussianHMM
    mu: np.ndarray          # media delle feature di addestramento (standardizzazione)
    sd: np.ndarray
    names: list             # names[k] = regime dello stato k
    summary: pd.DataFrame   # medie per stato, in unita' leggibili

    def _scale(self, X):
        return (X - self.mu) / self.sd

    def filter_probs(self, feats: pd.DataFrame) -> pd.DataFrame:
        """Probabilita' filtrate P(stato_t | dati fino a t) per ogni candela."""
        out = pd.DataFrame(np.nan, index=feats.index, columns=list(config.REGIMES))
        valid = feats.notna().all(axis=1).to_numpy()
        X = self._scale(feats.to_numpy()[valid])
        if len(X) == 0:
            return out
        K = self.hmm.n_components
        logB = np.column_stack([
            multivariate_normal(self.hmm.means_[k], self.hmm.covars_[k], allow_singular=True).logpdf(X)
            for k in range(K)
        ])
        # filtro in avanti normalizzato a ogni passo (stabile e veloce)
        B = np.exp(logB - logB.max(axis=1, keepdims=True))
        A = self.hmm.transmat_
        P = np.empty_like(B)
        a = self.hmm.startprob_ * B[0]
        P[0] = a / a.sum()
        for t in range(1, len(X)):
            a = (P[t - 1] @ A) * B[t]
            s = a.sum()
            P[t] = a / s if s > 0 else P[t - 1] @ A
        cols = [self.names[k] for k in range(K)]
        out.loc[valid, :] = pd.DataFrame(P, columns=cols)[list(config.REGIMES)].to_numpy()
        return out


def fit_model(feats: pd.DataFrame, seeds=None) -> RegimeModel:
    seeds = seeds or config.HMM_SEEDS
    X = feats.dropna().to_numpy()
    if len(X) < 500:
        raise ValueError(f"Troppi pochi dati per addestrare l'HMM ({len(X)} righe)")
    mu, sd = X.mean(axis=0), X.std(axis=0) + 1e-12
    Z = (X - mu) / sd
    best, best_score = None, -np.inf
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for seed in seeds:
            m = GaussianHMM(n_components=config.N_STATES, covariance_type="full",
                            n_iter=200, tol=1e-4, random_state=seed)
            try:
                m.fit(Z)
                s = m.score(Z)
            except (ValueError, np.linalg.LinAlgError):
                continue
            if s > best_score:
                best, best_score = m, s
    if best is None:
        raise RuntimeError("Addestramento HMM fallito")

    means = best.means_ * sd + mu                     # torna in unita' originali
    states = best.predict(Z)
    summary = pd.DataFrame({
        "rendimento_finestra_medio_%": means[:, 0] * 100,
        "volatilita_candela_media_%": np.exp(means[:, 1]) * 100,
        "quota_candele_%": np.bincount(states, minlength=config.N_STATES) / len(states) * 100,
    })
    names = label_states(means)
    summary.insert(0, "regime", names)
    return RegimeModel(best, mu, sd, names, summary)


def label_states(means: np.ndarray) -> list:
    """Rendimento medio piu' alto = trend su, piu' basso = trend giu'.
    Dei due restanti: volatilita' piu' bassa = squeeze (compressione), l'altro = laterale."""
    ret, vol = means[:, 0], means[:, 1]
    up, down = int(np.argmax(ret)), int(np.argmin(ret))
    rest = [k for k in range(len(ret)) if k not in (up, down)]
    sq = min(rest, key=lambda k: vol[k])
    lat = [k for k in rest if k != sq][0]
    names = [None] * len(ret)
    names[up], names[down], names[sq], names[lat] = "trend_su", "trend_giu", "squeeze", "laterale"
    return names


def add_regime_columns(probs: pd.DataFrame) -> pd.DataFrame:
    out = probs.copy()
    valid = probs.notna().all(axis=1)
    out["regime"] = None
    out.loc[valid, "regime"] = probs[valid].idxmax(axis=1)
    out["confidenza"] = probs.max(axis=1)
    return out


def main():
    p = argparse.ArgumentParser(description="HMM a 4 stati: probabilita' per ogni candela")
    p.add_argument("csv", type=Path)
    p.add_argument("--out", type=Path, default=None)
    a = p.parse_args()

    df = load_csv(a.csv)
    config.use_interval(infer_interval(df))
    feats = make_features(df)
    model = fit_model(feats)
    probs = add_regime_columns(model.filter_probs(feats))
    res = pd.concat([df[["time", "close"]], probs], axis=1)

    pd.set_option("display.width", 140)
    print("\nStati trovati dal modello (medie):")
    print(model.summary.round(4).to_string(index=False))
    print("\nUltime 15 candele, probabilita' filtrate (solo passato):")
    show = res.tail(15).copy()
    for c in config.REGIMES:
        show[c] = (show[c] * 100).round(1)
    show["confidenza"] = (show["confidenza"] * 100).round(1)
    print(show.to_string(index=False))

    out = a.out or a.csv.with_name(a.csv.stem + "_regimi.csv")
    res.to_csv(out, index=False)
    print(f"\nProbabilita' di tutte le {len(res)} candele salvate in {out}")
    print("Nota: addestramento e probabilita' sugli stessi dati: e' una vista descrittiva, "
          "non un test. Il test vero e' il backtest walk-forward.")


if __name__ == "__main__":
    main()
