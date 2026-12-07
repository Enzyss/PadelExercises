"""Parametri del progetto. Cambiali qui, non sparsi nel codice.

I parametri che dipendono dal timeframe stanno in PROFILES: use_interval("1h")
li applica. Backtest e paper trading lo chiamano da soli.
"""

# --- dati ---
COIN = "BTC"                 # simbolo Hyperliquid
BINANCE_SYMBOL = "BTCUSDT"   # simbolo Binance (solo per lo storico lungo del backtest)

# --- profili per timeframe (in candele) ---
PROFILES = {
    #        minuti  finestra feature  range  tenuta max  addestramento  riaddestramento
    "5m":  dict(bar_minutes=5,   feature_window=12, range_bars=48, max_hold_bars=48, train_days=14,  refit_days=7),
    "15m": dict(bar_minutes=15,  feature_window=8,  range_bars=32, max_hold_bars=32, train_days=30,  refit_days=7),
    "1h":  dict(bar_minutes=60,  feature_window=24, range_bars=48, max_hold_bars=72, train_days=120, refit_days=30),
    "4h":  dict(bar_minutes=240, feature_window=12, range_bars=30, max_hold_bars=60, train_days=365, refit_days=60),
}

# valori attivi (impostati da use_interval)
INTERVAL = "5m"
BAR_MINUTES = 5
BARS_PER_DAY = 288
FEATURE_WINDOW = 12          # rendimento e volatilita' calcolati su questa finestra
RANGE_BARS = 48              # range per laterale e squeeze
MAX_HOLD_BARS = 48           # uscita forzata (strategia "regimi")
TRAIN_DAYS = 14              # finestra di addestramento dell'HMM
REFIT_DAYS = 7               # nel backtest il modello si riaddestra ogni tot giorni, solo sul passato


def use_interval(interval: str):
    if interval not in PROFILES:
        raise ValueError(f"Timeframe non supportato: {interval}. Usa uno tra {list(PROFILES)}")
    p = PROFILES[interval]
    g = globals()
    g["INTERVAL"] = interval
    g["BAR_MINUTES"] = p["bar_minutes"]
    g["BARS_PER_DAY"] = 24 * 60 // p["bar_minutes"]
    g["FEATURE_WINDOW"] = p["feature_window"]
    g["RANGE_BARS"] = p["range_bars"]
    g["MAX_HOLD_BARS"] = p["max_hold_bars"]
    g["TRAIN_DAYS"] = p["train_days"]
    g["REFIT_DAYS"] = p["refit_days"]


# --- modello HMM ---
N_STATES = 4
HMM_SEEDS = (0, 1, 2)        # piu' inizializzazioni, si tiene la migliore
REGIMES = ("trend_su", "trend_giu", "laterale", "squeeze")
REGIME_LABELS = {"trend_su": "Trend su", "trend_giu": "Trend giù", "laterale": "Laterale", "squeeze": "Squeeze"}

# --- regole comuni ---
CONFIDENCE_THRESHOLD = 0.80  # sotto questa probabilita' non si entra
EMA_FAST = 20
EMA_SLOW = 50
ATR_PERIOD = 14

# --- strategia "regimi" (una regola per regime) ---
STOP_ATR = 1.5               # stop loss a 1.5 ATR
REWARD_RISK = 2.0            # take profit a 2R per trend e breakout
RANGE_EDGE = 0.15            # laterale: compra nel 15% basso del range, vendi nel 15% alto
ACTIVE_REGIMES = ("trend_su", "trend_giu", "laterale", "squeeze")   # togline uno per spegnerlo

# --- strategia "trend" (segue il trend, l'HMM fa solo da filtro) ---
TREND_STOP_ATR = 3.0         # stop iniziale e trailing stop a 3 ATR, nessun take profit
TREND_COOLDOWN_BARS = 6      # dopo un'uscita, 6 candele di pausa prima di rientrare nello stesso verso

# --- classificatore di regime SENZA HMM (serve come confronto) ---
VOL_LOOKBACK_DAYS = 30       # percentile della volatilita' su questa finestra
RULES_SQUEEZE_PCT = 0.20     # volatilita' sotto il 20° percentile = squeeze
RULES_TREND_ATR = 0.5        # |EMA20 - EMA50| sotto 0.5 ATR = laterale

# --- dimensione della posizione ---
KELLY_FRACTION = 0.5         # Half-Kelly
MAX_RISK_PCT = 0.05          # massimo 5% del conto a rischio per trade
MAX_LEVERAGE = 1.0           # nozionale massimo = 1x il conto (niente leva)
KELLY_LOOKBACK = 50          # Kelly stimato sugli ultimi 50 trade chiusi dello stesso tipo
KELLY_MIN_TRADES = 20        # finche' non ci sono 20 trade si usa il rischio iniziale
BOOTSTRAP_RISK_PCT = 0.005   # rischio iniziale: 0.5% del conto

# --- costi Hyperliquid (livello base) ---
TAKER_FEE = 0.00045          # 0.045%: ordini a mercato, stop loss
MAKER_FEE = 0.00015          # 0.015%: ordini limite (entrate su ritracciamento, take profit)
SLIPPAGE = 0.0001            # 0.01% di slittamento, solo sugli ordini a mercato
MIN_STOP_COST_RATIO = 2.0    # stop e target devono distare almeno 2x i costi, altrimenti si salta

# --- backtest ---
HOLDOUT_MONTHS = 2           # mesi finali tenuti da parte: si guardano una volta sola con --final
RANDOM_RUNS = 20             # quante simulazioni a entrate casuali per il confronto

# --- paper trading ---
START_CAPITAL = 10_000.0
PAPER_REFIT_HOURS = 24
POLL_MINUTES = 5             # ogni quanto si aggiorna, qualunque sia il timeframe
