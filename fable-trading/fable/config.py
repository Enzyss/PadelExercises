"""Parametri del progetto. Cambiali qui, non sparsi nel codice."""

# --- dati ---
COIN = "BTC"                 # simbolo Hyperliquid
BINANCE_SYMBOL = "BTCUSDT"   # simbolo Binance (solo per lo storico lungo del backtest)
INTERVAL = "5m"
BAR_MINUTES = 5
BARS_PER_DAY = 24 * 60 // BAR_MINUTES   # 288

# --- modello HMM ---
N_STATES = 4
FEATURE_WINDOW = 12          # 12 candele = 1 ora: rendimento e volatilita' su questa finestra
TRAIN_DAYS = 14              # finestra di addestramento (Hyperliquid da' al massimo 5000 candele ~ 17 giorni)
REFIT_DAYS = 7               # nel backtest il modello si riaddestra ogni settimana, solo sul passato
HMM_SEEDS = (0, 1, 2)        # piu' inizializzazioni, si tiene la migliore

REGIMES = ("trend_su", "trend_giu", "laterale", "squeeze")
REGIME_LABELS = {
    "trend_su": "Trend su",
    "trend_giu": "Trend giù",
    "laterale": "Laterale",
    "squeeze": "Squeeze",
}

# --- regole di trading ---
CONFIDENCE_THRESHOLD = 0.80  # sotto questa probabilita' il trade si salta
EMA_FAST = 20
EMA_SLOW = 50
ATR_PERIOD = 14
RANGE_BARS = 48              # 4 ore: range per laterale e squeeze
STOP_ATR = 1.5               # stop loss a 1.5 ATR
REWARD_RISK = 2.0            # take profit a 2R per trend e breakout
RANGE_EDGE = 0.15            # laterale: compra nel 15% basso del range, vendi nel 15% alto
MAX_HOLD_BARS = 48           # uscita forzata dopo 4 ore

# --- dimensione della posizione ---
KELLY_FRACTION = 0.5         # Half-Kelly
MAX_RISK_PCT = 0.05          # massimo 5% del conto a rischio per trade
MAX_LEVERAGE = 1.0           # nozionale massimo = 1x il conto (niente leva)
KELLY_LOOKBACK = 50          # Kelly stimato sugli ultimi 50 trade chiusi DELLO STESSO REGIME
KELLY_MIN_TRADES = 20        # finche' un regime non ha 20 trade si usa il rischio iniziale
BOOTSTRAP_RISK_PCT = 0.005   # rischio iniziale: 0.5% del conto

# --- costi (taker Hyperliquid livello base + slittamento) ---
FEE_RATE = 0.00045           # 0.045% per lato
SLIPPAGE = 0.0001            # 0.01% per lato
MIN_STOP_COST_RATIO = 2.0    # stop e target devono distare almeno 2x i costi totali, altrimenti si salta

# --- paper trading ---
START_CAPITAL = 10_000.0
PAPER_REFIT_HOURS = 24
