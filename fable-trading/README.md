# FABLE · trading desk a regimi (solo backtest e paper trading)

Un Hidden Markov Model a 4 stati stima in che regime è BTC (trend su, trend giù,
laterale, squeeze). Se il regime più probabile è sotto l'80% il trade si salta;
altrimenti si usa la strategia del regime, con dimensione Half-Kelly e stop loss sempre.

**Non invia ordini veri.** Non ci sono chiavi API e non c'è codice che parla con
l'endpoint degli ordini. Non è consulenza finanziaria.

## Installazione

```bash
cd fable-trading
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## I 5 passi

```bash
# 1) Candele BTC 5m da Hyperliquid (API pubblica, niente chiavi) -> data/btc_5m_hyperliquid.csv
python -m fable.data

# 2) HMM a 4 stati: nome di ogni stato e probabilità per ogni candela
python -m fable.regime data/btc_5m_hyperliquid.csv

# 3) Le regole stanno in fable/strategy.py (parametri in fable/config.py)

# 4) Backtest sugli ultimi 6 mesi, commissioni comprese
python -m fable.data --source binance --days 200
python -m fable.backtest data/btc_5m_binance.csv --months 6
#    -> output/backtest_report.html, output/trades.csv, output/equity.csv

# 5) Paper trading ogni 5 minuti con dashboard
python -m fable.paper
#    -> apri output/dashboard.html nel browser (si ricarica da sola)
```

## Cosa fa davvero, punto per punto

**Dati.** Hyperliquid tiene solo le **ultime 5000 candele** (circa 17 giorni a 5 minuti),
quindi 6 mesi di storico da lì non si possono avere. Per il backtest si usa l'API pubblica
di Binance (BTCUSDT spot, senza chiavi): i prezzi sono quasi identici al perpetual di
Hyperliquid, ma non uguali (funding escluso). Il paper trading usa Hyperliquid.

**Modello.** Due feature per candela: rendimento dell'ultima ora e log-volatilità
dell'ultima ora. `GaussianHMM` a 4 stati, covarianza piena, 3 inizializzazioni.
I nomi si danno dalle medie: rendimento più alto = trend su, più basso = trend giù,
dei due restanti quello meno volatile = squeeze, l'altro = laterale.

**Niente sbirciate nel futuro.** `predict_proba` di hmmlearn usa anche le candele
successive (forward-backward). Qui le probabilità si calcolano con il solo filtro in
avanti: ogni candela vede solo il suo passato, come succederebbe dal vivo.

**Fuori campione.** Il backtest è walk-forward: il modello si addestra sui 14 giorni
precedenti, opera per 7 giorni che non ha mai visto, poi si riaddestra. Tutti i trade
del report sono fuori campione.

**Regole** (su candela chiusa, entrata all'apertura della successiva):

| Regime | Entrata | Stop | Target |
|---|---|---|---|
| Trend su | la candela tocca la EMA20 e chiude sopra, EMA20 > EMA50 | −1,5 ATR | +2R |
| Trend giù | la candela tocca la EMA20 e chiude sotto, EMA20 < EMA50 | +1,5 ATR | −2R |
| Laterale | prezzo nel 15% basso (long) o alto (short) del range di 4 ore | oltre il bordo del range (almeno 1 ATR) | lato opposto del range |
| Squeeze | solo chiusura fuori dal range di 4 ore | 1,5 ATR | 2R |

Uscita forzata dopo 4 ore. Se nella stessa candela si toccano stop e target si
assume lo stop (ipotesi prudente). Si salta il trade se stop o target sono più vicini
di 2 volte i costi.

**Dimensione.** Kelly `f = W − (1 − W) / b` calcolato sugli ultimi 50 trade **dello
stesso regime** (W = % vincite, b = vincita media / perdita media in R). Si rischia
metà di `f` (Half-Kelly), **al massimo il 5% del conto**, con nozionale massimo
1x il conto (niente leva). Finché un regime non ha 20 trade si rischia lo 0,5%.
Se Kelly è ≤ 0 il trade si apre "ombra" a dimensione zero: non muove il saldo ma
aggiorna la statistica, così il regime può tornare operativo se migliora.

**Costi.** 0,045% di commissione taker + 0,01% di slittamento, per lato.

Tutti i numeri sono in `fable/config.py`.

## Regole di sicurezza

- Prima backtest, poi settimane di paper trading. 14 ore di risultati non dimostrano niente.
- Se cambi i parametri finché il backtest è bello, stai facendo overfitting: tieni da
  parte un periodo che non hai mai usato e provalo una volta sola alla fine.
- Non dare mai chiavi con permesso di prelievo. Questo progetto non ne usa nessuna.
- Puoi perdere soldi. Decidi sempre tu.
