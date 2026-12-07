"""Scarica candele pubbliche (nessuna chiave) e le salva in CSV.

Hyperliquid: endpoint pubblico /info, tipo candleSnapshot.
  Limite: tiene solo le ultime 5000 candele (~17 giorni a 5 minuti).
Binance: endpoint pubblico data-api.binance.vision, storico lungo.
  Serve solo per il backtest di 6 mesi (BTCUSDT spot, prezzi quasi identici al perpetual).

Uso:
  python -m fable.data                              # Hyperliquid, tutto lo storico disponibile
  python -m fable.data --source binance --days 200  # storico lungo per il backtest
"""
import argparse
import time
from pathlib import Path

import pandas as pd
import requests

from . import config

HL_URL = "https://api.hyperliquid.xyz/info"
BINANCE_URL = "https://data-api.binance.vision/api/v3/klines"
COLUMNS = ["time", "open", "high", "low", "close", "volume"]
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _get_json(method: str, url: str, **kw):
    for attempt in range(4):
        try:
            r = requests.request(method, url, timeout=20, **kw)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def fetch_hyperliquid(coin: str = config.COIN, interval: str = config.INTERVAL,
                      days: float = 18) -> pd.DataFrame:
    bar_ms = config.BAR_MINUTES * 60_000
    end = _now_ms()
    start = end - int(days * 86_400_000)
    rows = {}
    cursor = start
    while cursor < end:
        batch = _get_json("POST", HL_URL, json={
            "type": "candleSnapshot",
            "req": {"coin": coin, "interval": interval, "startTime": cursor, "endTime": end},
        })
        if not batch:
            break
        for c in batch:
            rows[c["t"]] = (c["t"], float(c["o"]), float(c["h"]), float(c["l"]),
                            float(c["c"]), float(c["v"]), c["T"])
        last = max(c["t"] for c in batch)
        if last + bar_ms <= cursor:
            break
        cursor = last + bar_ms
        if len(batch) < 2:
            break
    return _finish(rows)


def fetch_binance(symbol: str = config.BINANCE_SYMBOL, interval: str = config.INTERVAL,
                  days: float = 200) -> pd.DataFrame:
    end = _now_ms()
    cursor = end - int(days * 86_400_000)
    rows = {}
    while cursor < end:
        batch = _get_json("GET", BINANCE_URL, params={
            "symbol": symbol, "interval": interval, "startTime": cursor, "limit": 1000,
        })
        if not batch:
            break
        for k in batch:
            rows[k[0]] = (k[0], float(k[1]), float(k[2]), float(k[3]),
                          float(k[4]), float(k[5]), k[6])
        cursor = batch[-1][0] + config.BAR_MINUTES * 60_000
        if len(batch) < 1000:
            break
        time.sleep(0.1)
    return _finish(rows)


def _finish(rows: dict) -> pd.DataFrame:
    """Ordina, toglie la candela ancora aperta, converte il tempo."""
    if not rows:
        raise RuntimeError("Nessuna candela ricevuta")
    now = _now_ms()
    closed = [r[:6] for r in rows.values() if r[6] < now]
    df = pd.DataFrame(closed, columns=COLUMNS).sort_values("time")
    df["time"] = pd.to_datetime(df["time"], unit="ms", utc=True)
    return df.reset_index(drop=True)


def save_csv(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return path


def load_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    return df


def main():
    p = argparse.ArgumentParser(description="Scarica candele BTC 5m pubbliche")
    p.add_argument("--source", choices=["hyperliquid", "binance"], default="hyperliquid")
    p.add_argument("--days", type=float, default=None)
    p.add_argument("--out", type=Path, default=None)
    a = p.parse_args()
    if a.source == "hyperliquid":
        df = fetch_hyperliquid(days=a.days or 18)
        out = a.out or DATA_DIR / "btc_5m_hyperliquid.csv"
    else:
        df = fetch_binance(days=a.days or 200)
        out = a.out or DATA_DIR / "btc_5m_binance.csv"
    save_csv(df, out)
    print(f"{len(df)} candele salvate in {out}")
    print(f"dal {df.time.iloc[0]} al {df.time.iloc[-1]}")


if __name__ == "__main__":
    main()
