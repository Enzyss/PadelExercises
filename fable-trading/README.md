# FABLE · trading desk a regimi (solo backtest e paper trading)

Un Hidden Markov Model a 4 stati stima in che regime è BTC (trend su, trend giù,
laterale, squeeze). Sotto l'80% di probabilità non si entra. Dimensione Half-Kelly,
stop loss sempre.

**Non invia ordini veri.** Non ci sono chiavi API e non c'è codice che parla con
l'endpoint degli ordini. Non è consulenza finanziaria.

## Installazione

```bash
cd fable-trading
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Le due strategie

| | `regimi` (l'idea originale) | `trend` (consigliata per iniziare) |
|---|---|---|
| Timeframe pensato | 5m / 15m | 1h / 4h |
| Cosa fa l'HMM | sceglie quale regola usare | fa solo da filtro: long solo in "trend su", short solo in "trend giù" |
| Entrate | ritracciamento, range, breakout | trend in corso (prezzo > EMA20 > EMA50, o il contrario) |
| Uscite | stop 1,5 ATR, target 2R, max 4h | trailing stop 3 ATR, fine del trend, HMM che vede il trend opposto |
| Peso dei costi | alto | basso |

## Uso

```bash
# Strategia "trend" su 4h: due anni di test + 2 mesi tenuti da parte
python -m fable.data --source binance --interval 4h --days 1500
python -m fable.backtest data/btc_4h_binance.csv --strategy trend --months 24
python -m fable.paper --strategy trend --interval 4h

# Strategia "regimi" su 5m: 6 mesi di test + 2 mesi tenuti da parte
python -m fable.data --source binance --interval 5m --days 260
python -m fable.backtest data/btc_5m_binance.csv --strategy regimi --months 6
python -m fable.paper --strategy regimi --interval 5m

# Solo il modello: probabilità dei regimi su ogni candela
python -m fable.data --interval 1h
python -m fable.regime data/btc_1h_hyperliquid.csv
```

Report in `output/backtest_<strategia>_<timeframe>.html`, dashboard in
`output/dashboard_<strategia>_<timeframe>.html` (si aggiorna ogni 5 minuti, si
ricarica da sola). Parametri in `fable/config.py`.

## Come leggere il backtest

Ogni backtest rigira la stessa simulazione in altri 4 modi sullo stesso periodo:

| Confronto | Domanda a cui risponde |
|---|---|
| **Entrate casuali** (20 simulazioni, stesse uscite, stessa frequenza) | C'è un vantaggio o è caso? |
| **Senza HMM** (regimi da regole semplici, o trend puro) | L'HMM serve a qualcosa? |
| **Senza soglia** (HMM ma soglia 0%) | La soglia all'80% serve? |
| **Buy & hold** | Conviene più che comprare e tenere? |

Il verdetto in cima al report dice quali controlli passano. **Il primo è quello che conta:**
se la strategia non fa meglio del 95% delle simulazioni casuali, il resto può essere fortuna.
Sui dati sintetici di prova, un random walk senza alcun vantaggio, la variante
"senza soglia" ha fatto +28% in 6 mesi: ecco perché un backtest bello da solo non basta.

**Holdout.** Gli ultimi 2 mesi restano esclusi dal backtest normale. Quando hai finito di
cambiare parametri, lancia una volta sola con `--final`. Se il risultato crolla, i parametri
erano adattati al passato (overfitting). Non rifarlo dopo aver ritoccato i parametri: il
test sarebbe bruciato.

## Cosa fa davvero, punto per punto

**Dati.** Hyperliquid tiene solo le ultime 5000 candele: ~17 giorni a 5m, ~7 mesi a 1h,
~2 anni a 4h. Per lo storico lungo del backtest si usa l'API pubblica di Binance
(BTCUSDT spot, senza chiavi): prezzi quasi identici al perpetual, ma niente funding.

**Modello.** Due feature: rendimento e log-volatilità su una finestra che dipende dal
timeframe (1h a 5m, 1 giorno a 1h, 2 giorni a 4h). `GaussianHMM` a 4 stati, covarianza
piena, 3 inizializzazioni. Nomi dagli stati medi: rendimento più alto = trend su, più basso
= trend giù, dei restanti il meno volatile = squeeze, l'altro = laterale.

**Niente sbirciate nel futuro.** Le probabilità si calcolano con il solo filtro in avanti
(ogni candela vede solo il passato), non con `predict_proba`, che usa anche le candele dopo.
Il backtest è walk-forward: il modello si addestra sul passato (14 giorni a 5m, 4 mesi a 1h,
1 anno a 4h), opera sul periodo successivo, poi si riaddestra. Ogni trade è fuori campione.

**Ordini e costi** (Hyperliquid, livello base):
- ritracciamenti e laterale entrano con **ordine limite** al prezzo di chiusura: commissione
  maker 0,015%, ma si esegue solo se il prezzo lo attraversa nella candela dopo;
- breakout, trend, stop e uscite a tempo vanno **a mercato**: taker 0,045% + 0,01% di slittamento;
- i take profit sono ordini limite (maker);
- si salta il trade se stop o target sono più vicini di 2 volte i costi.

**Dimensione.** Kelly `f = W − (1 − W) / b`, stimato sugli ultimi 50 trade dello stesso tipo
(per regime nella strategia `regimi`). La percentuale di vincita W viene presa prudente (meno
un errore standard), così con pochi trade il rischio resta basso. Si rischia metà di f
(Half-Kelly), **al massimo il 5% del conto**, con nozionale massimo 1x il conto (niente leva).
Fino a 20 trade si rischia lo 0,5%. Se Kelly è ≤ 0 il trade si apre "ombra" a dimensione zero:
non muove il saldo ma aggiorna la statistica.

## Regole di sicurezza

- Prima backtest con i confronti, poi settimane di paper trading. 14 ore di risultati non dimostrano niente.
- Se cambi i parametri finché il backtest è bello, stai facendo overfitting: per questo c'è l'holdout.
- Non dare mai chiavi con permesso di prelievo. Questo progetto non ne usa nessuna.
- Puoi perdere soldi. Decidi sempre tu.
