import sqlite3
import sys
import os
sys.path.insert(0, '/root/solana-scanner')

print("=" * 50)
print("PREFLIGHT CHECK - PINEY SNIPER SYSTEM")
print("=" * 50)

errors = []
warnings = []
passed = []

# ==========================================
# 1. MODULE IMPORTS
# ==========================================
print("\n--- MODULE IMPORTS ---")
modules = [
    "scanner", "sniper", "filters", "exit_executor",
    "paper_trader", "prime_paper_trader", "wallet_monitor",
    "reentry_detector", "helius_swap", "config",
    "telegram_poster", "performance",
    "wash_trade_detector", "developer_graph",
    "market_regime", "trading_session_tracker", "wallet_behavior_analyzer",
]
for mod in modules:
    try:
        __import__(mod)
        passed.append(f"IMPORT {mod}")
        print(f"  ✅ {mod}")
    except Exception as e:
        errors.append(f"IMPORT FAILED: {mod} - {e}")
        print(f"  ❌ {mod} - {e}")

# ==========================================
# 2. CONFIG VALUES
# ==========================================
print("\n--- CONFIG VALUES ---")
try:
    import config
    checks = [
        ("SNIPER_ENABLED",      config.SNIPER_ENABLED,      True,   True),
        ("SNIPER_MIN_SCORE",    config.SNIPER_MIN_SCORE,    55,     55),
        ("SNIPER_MAX_MC",       config.SNIPER_MAX_MC,       400000, 400000),
        ("SNIPER_MIN_MC",       config.SNIPER_MIN_MC,       20000,  20000),
        ("MOMENTUM_MIN_SCORE",  config.MOMENTUM_MIN_SCORE,  35,     35),
        ("GRADUATION_MIN_SCORE",config.GRADUATION_MIN_SCORE,35,     35),
    ]
    # Check new graduation zone config
    grad_checks = [
        ("SNIPER_GRAD_LOTTERY_MAX_MC",  getattr(config, "SNIPER_GRAD_LOTTERY_MAX_MC",  None), 60000),
        ("SNIPER_GRAD_QUALITY_MIN_MC",  getattr(config, "SNIPER_GRAD_QUALITY_MIN_MC",  None), 200000),
        ("SNIPER_GRAD_QUALITY_MIN_SCORE",getattr(config,"SNIPER_GRAD_QUALITY_MIN_SCORE",None), 20),
    ]
    for name, val, expected in grad_checks:
        if val == expected:
            passed.append(f"CONFIG {name}")
            print(f"  ✅ {name} = {val}")
        else:
            warnings.append(f"CONFIG {name} = {val} (expected {expected})")
            print(f"  ⚠️  {name} = {val} (expected {expected})")
    # Check blocked hours includes 6 and 7
    blocked = getattr(config, "BLOCKED_HOURS", [])
    if 6 in blocked and 7 in blocked:
        passed.append("CONFIG BLOCKED_HOURS 6+7")
        print(f"  ✅ BLOCKED_HOURS includes 06+07 UTC: {blocked}")
    else:
        warnings.append(f"BLOCKED_HOURS missing 06 or 07: {blocked}")
        print(f"  ⚠️  BLOCKED_HOURS should include 6 and 7: {blocked}")
    for name, val, expected, target in checks:
        if val == target:
            passed.append(f"CONFIG {name}")
            print(f"  ✅ {name} = {val}")
        else:
            warnings.append(f"CONFIG {name} = {val} (expected {target})")
            print(f"  ⚠️  {name} = {val} (expected {target})")
    # Check BLOCK_SCORE_RANGE - 80+ is confirmed rug zone
    if hasattr(config, 'BLOCK_SCORE_RANGE') and config.BLOCK_SCORE_RANGE == (80, 100):
        passed.append("CONFIG BLOCK_SCORE_RANGE")
        print(f"  ✅ BLOCK_SCORE_RANGE = (80, 100) - rug zone blocked")
    else:
        errors.append("CONFIG BLOCK_SCORE_RANGE missing or wrong")
        print(f"  ❌ BLOCK_SCORE_RANGE should be (80, 100)")
except Exception as e:
    errors.append(f"CONFIG check failed: {e}")
    print(f"  ❌ Config error: {e}")

# ==========================================
# 3. EXIT EXECUTOR SETTINGS
# ==========================================
print("\n--- EXIT EXECUTOR SETTINGS ---")
try:
    import exit_executor as ee
    settings = [
        ("HARD_STOP_PCT",           ee.HARD_STOP_PCT,            -0.30),
        ("ATR_MULTIPLIER",          ee.ATR_MULTIPLIER,            2.5),
        ("RUG_VELOCITY_DROP",       ee.RUG_VELOCITY_DROP,        -0.20),
        ("RUG_VELOCITY_WINDOW_MINS",ee.RUG_VELOCITY_WINDOW_MINS,  10),
    ]
    for name, val, expected in settings:
        if val == expected:
            passed.append(f"EXIT {name}")
            print(f"  ✅ {name} = {val}")
        else:
            warnings.append(f"EXIT {name} = {val} (expected {expected})")
            print(f"  ⚠️  {name} = {val} (expected {expected})")
    import inspect
    source = inspect.getsource(ee)
    if "atr_stop = max(atr_stop, min_stop)" in source:
        passed.append("EXIT trailing stop fix")
        print(f"  ✅ Trailing stop fix: max(atr_stop, min_stop)")
    else:
        errors.append("EXIT trailing stop bug still present")
        print(f"  ❌ Trailing stop fix MISSING")
    if "hold_minutes < 15" in source:
        passed.append("EXIT min hold 15min")
        print(f"  ✅ Min hold time: 15 minutes")
    else:
        warnings.append("EXIT min hold time not found")
        print(f"  ⚠️  Min hold time not found")
    if "slippage_attempts" in source or "2500" in source:
        passed.append("EXIT slippage 25%")
        print(f"  ✅ Exit slippage: 25% with retry")
    else:
        warnings.append("EXIT slippage may be wrong")
        print(f"  ⚠️  Exit slippage check manually")
    source_run = inspect.getsource(ee.run_exit_executor)
    if "sleep(15)" in source_run:
        passed.append("EXIT sleep 15s")
        print(f"  ✅ Exit loop: 15s interval")
    else:
        warnings.append("EXIT sleep interval not 15s")
        print(f"  ⚠️  Exit loop interval check manually")
except Exception as e:
    errors.append(f"Exit executor check failed: {e}")
    print(f"  ❌ Exit executor error: {e}")

# ==========================================
# 4. SNIPER SETTINGS
# ==========================================
print("\n--- SNIPER SETTINGS ---")
try:
    import sniper as sn
    sniper_checks = [
        ("SNIPER_MAX_MC", sn.SNIPER_MAX_MC, 400000),
        ("SNIPER_MIN_MC", sn.SNIPER_MIN_MC, 20000),
    ]
    for name, val, expected in sniper_checks:
        if val == expected:
            passed.append(f"SNIPER {name}")
            print(f"  ✅ {name} = {val}")
        else:
            warnings.append(f"SNIPER {name} = {val} (expected {expected})")
            print(f"  ⚠️  {name} = {val} (expected {expected})")
    import inspect
    source = inspect.getsource(sn.can_trade)
    if "pending_trade" not in source or "removed" in source:
        passed.append("SNIPER multi-position enabled")
        print(f"  ✅ Multi-position: enabled")
    else:
        errors.append("SNIPER pending_trade block still present")
        print(f"  ❌ Single-position block still active")
    source_full = inspect.getsource(sn)
    if '"default": 0.005' in source_full:
        passed.append("SNIPER priority fees raised")
        print(f"  ✅ Priority fees raised")
    else:
        warnings.append("SNIPER priority fees may be low")
        print(f"  ⚠️  Priority fees check manually")
except Exception as e:
    errors.append(f"Sniper check failed: {e}")
    print(f"  ❌ Sniper error: {e}")

# ==========================================
# 5. L1 PREDICTOR
# ==========================================
print("\n--- L1 PREDICTOR ---")
try:
    import os, pickle
    model_path = '/root/solana-scanner/ml_l1_model.pkl'
    if os.path.exists(model_path):
        with open(model_path, 'rb') as f:
            m = pickle.load(f)
        passed.append("L1 model loaded")
        print(f"  ✅ L1 model loaded | samples:{m.get('train_count',0)} | precision:{m.get('precision',0):.3f}")
        conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
        r = conn.execute("SELECT COUNT(*) FROM l1_predictions").fetchone()
        print(f"  ℹ️  L1 predictions logged: {r[0]}")
        conn.close()
    else:
        warnings.append("L1 model not trained yet")
        print(f"  ⚠️  L1 model not found - will train on startup")
except Exception as e:
    errors.append(f"L1 check failed: {e}")
    print(f"  ❌ L1 error: {e}")
    print(f"  ❌ ML error: {e}")

# ==========================================
# 6. TELEGRAM POSTER
# ==========================================
print("\n--- TELEGRAM CHANNEL ---")
try:
    import telegram_poster as tp
    if tp.POSTER_ENABLED:
        passed.append("Telegram poster enabled")
        print(f"  ✅ Bot token: configured")
        print(f"  ✅ Channel: {tp.CHANNEL}")
    else:
        warnings.append("Telegram poster disabled")
        print(f"  ⚠️  Bot token not set")
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    r = conn.execute("SELECT COUNT(*) FROM channel_posts WHERE success = 1").fetchone()
    print(f"  ℹ️  Posts sent: {r[0]}")
    conn.close()
except Exception as e:
    warnings.append(f"Telegram check: {e}")
    print(f"  ⚠️  Telegram error: {e}")

# ==========================================
# 7. DATABASE HEALTH
# ==========================================
print("\n--- DATABASE HEALTH ---")
try:
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    r = conn.execute("PRAGMA journal_mode").fetchone()
    if r[0] == "wal":
        passed.append("DB WAL mode")
        print(f"  ✅ WAL mode enabled")
    else:
        warnings.append("DB not in WAL mode")
        print(f"  ⚠️  WAL mode not enabled")
    r = conn.execute("""
        SELECT COUNT(*) FROM sniper_trades
        WHERE status = 'open' AND tx_hash = ''
        AND datetime(opened_at) < datetime('now', '-10 minutes')
    """).fetchone()
    if r[0] == 0:
        passed.append("DB no ghost trades")
        print(f"  ✅ No ghost trades")
    else:
        warnings.append(f"DB {r[0]} ghost trades")
        print(f"  ⚠️  {r[0]} ghost trades (no TX hash)")
    r = conn.execute("""
        SELECT symbol, opened_at FROM sniper_trades
        WHERE status = 'open' AND tokens_received > 0
    """).fetchall()
    print(f"  ℹ️  Open sniper positions: {len(r)}")
    for t in r:
        print(f"      {t[0]} | opened {t[1]}")
    r = conn.execute("SELECT COUNT(*) FROM performance WHERE checked_1hr = 1").fetchone()
    print(f"  ℹ️  Performance samples: {r[0]}")
    r = conn.execute("""
        SELECT COUNT(*),
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END),
               ROUND(SUM(profit_usd), 2)
        FROM sniper_trades
        WHERE status = 'closed' AND tokens_received > 0
    """).fetchone()
    total, wins, pnl = r
    wr = (wins/total*100) if total else 0
    print(f"  ℹ️  Sniper: {total} trades | {wr:.1f}% WR | ${pnl} PnL")
    # New tables added this session
    new_tables = [
        ("prime_trades",        "Prime paper trader"),
        ("wash_trades",         "Wash trade detector"),
        ("deployer_reputation", "Developer graph outcomes"),
    ]
    for table, desc in new_tables:
        try:
            r = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            passed.append(f"DB {table}")
            print(f"  ✅ {desc} table: {r[0]} records")
        except:
            warnings.append(f"DB {table} table missing")
            print(f"  ⚠️  {desc} table not yet created")
    conn.close()
    passed.append("DB accessible")
    print(f"  ✅ Database accessible")
except Exception as e:
    errors.append(f"DB check failed: {e}")
    print(f"  ❌ Database error: {e}")

# ==========================================
# 8. CONNECTIVITY
# ==========================================
print("\n--- CONNECTIVITY ---")
try:
    import requests
    from dotenv import load_dotenv
    load_dotenv()
    HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
    r = requests.post(
        f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}",
        json={"jsonrpc": "2.0", "id": 1, "method": "getSlot", "params": []},
        timeout=5
    )
    if r.status_code == 200:
        passed.append("Helius RPC")
        print(f"  ✅ Helius RPC")
    else:
        errors.append(f"Helius RPC error {r.status_code}")
        print(f"  ❌ Helius RPC error {r.status_code}")
    from helius_swap import get_jupiter_quote
    SOL_MINT = "So11111111111111111111111111111111111111112"
    USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    quote = get_jupiter_quote(SOL_MINT, USDC_MINT, 100000000, 1000)
    if quote and quote.get("outAmount"):
        passed.append("Jupiter API")
        print(f"  ✅ Jupiter API")
    else:
        errors.append("Jupiter quote failed")
        print(f"  ❌ Jupiter quote failed")
    WALLET = os.getenv("SNIPER_WALLET_ADDRESS", "")
    r = requests.post(
        f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}",
        json={"jsonrpc":"2.0","id":1,"method":"getBalance","params":[WALLET]},
        timeout=5
    )
    sol = r.json().get('result',{}).get('value',0) / 1e9
    sol_price = 88
    print(f"  ℹ️  Wallet: {sol:.4f} SOL (${sol*sol_price:.2f})")
    if sol < 0.05:
        errors.append(f"Wallet critically low: {sol:.4f} SOL")
        print(f"  ❌ Wallet critically low!")
    elif sol < 0.15:
        warnings.append(f"Wallet low: {sol:.4f} SOL")
        print(f"  ⚠️  Wallet getting low")
    else:
        passed.append("Wallet balance")
        print(f"  ✅ Wallet balance OK")
except Exception as e:
    errors.append(f"Connectivity check failed: {e}")
    print(f"  ❌ Connectivity error: {e}")

# ==========================================
# 9. COPY TRADE WALLETS
# ==========================================
print("\n--- COPY TRADE ---")
try:
    import wallet_monitor as wm
    import inspect
    source = inspect.getsource(wm)
    if "AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51" in source:
        passed.append("18-win wallet configured")
        print(f"  ✅ 18-win wallet configured")
    else:
        warnings.append("18-win wallet not found")
        print(f"  ⚠️  18-win wallet not found")
    if "mirror_sell" in source:
        passed.append("Mirror sell hooked")
        print(f"  ✅ Mirror sell hooked")
    else:
        warnings.append("Mirror sell missing")
        print(f"  ⚠️  Mirror sell missing")
except Exception as e:
    warnings.append(f"Copy trade check: {e}")
    print(f"  ⚠️  Copy trade error: {e}")


# ==========================================
# 10. WASH TRADE DETECTOR
# ==========================================
print("\n--- WASH TRADE DETECTOR ---")
try:
    import wash_trade_detector as wtd
    import inspect
    source = inspect.getsource(wtd)
    if "check_token_wash_trades" in source:
        passed.append("Wash detector function")
        print(f"  ✅ check_token_wash_trades() present")
    else:
        errors.append("Wash detector missing check_token_wash_trades")
        print(f"  ❌ check_token_wash_trades() missing")
    if "score_adjustment = -999" in source:
        passed.append("Wash hard block")
        print(f"  ✅ Hard block -999 on 50%+ wash buyers")
    else:
        warnings.append("Wash hard block may be missing")
        print(f"  ⚠️  Hard block not found - check manually")
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    try:
        r = conn.execute("SELECT COUNT(*) FROM wash_trades").fetchone()
        print(f"  ℹ️  Wash detections so far: {r[0]}")
    except:
        print(f"  ℹ️  Wash trades table not yet created (no detections yet)")
    conn.close()
except Exception as e:
    warnings.append(f"Wash detector check: {e}")
    print(f"  ⚠️  Wash detector error: {e}")

# ==========================================
# 11. DEVELOPER GRAPH
# ==========================================
print("\n--- DEVELOPER GRAPH ---")
try:
    import developer_graph as dg
    import inspect
    source = inspect.getsource(dg)
    if "update_deployer_outcome" in source:
        passed.append("Developer graph outcome wiring")
        print(f"  ✅ update_deployer_outcome() present")
    else:
        errors.append("Developer graph missing update_deployer_outcome")
        print(f"  ❌ update_deployer_outcome() missing")
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    try:
        r = conn.execute("SELECT COUNT(*) FROM deployer_reputation").fetchone()
        print(f"  ℹ️  Deployers tracked: {r[0]}")
    except:
        print(f"  ℹ️  deployer_reputation table not found")
    conn.close()
except Exception as e:
    warnings.append(f"Developer graph check: {e}")
    print(f"  ⚠️  Developer graph error: {e}")

# ==========================================
# 12. SHADOW MODULES
# ==========================================
print("\n--- SHADOW INTELLIGENCE MODULES ---")
try:
    from market_regime import get_current_regime
    regime = get_current_regime()
    passed.append("Market regime module")
    print(f"  ✅ market_regime.py loaded | Current: {regime.get('regime','?')} / {regime.get('session','?')}")
except Exception as e:
    warnings.append(f"market_regime: {e}")
    print(f"  ⚠️  market_regime.py error: {e}")

try:
    from trading_session_tracker import get_current_session_signal, get_trading_session
    sig = get_current_session_signal()
    passed.append("Session tracker module")
    print(f"  ✅ trading_session_tracker.py loaded | Session: {sig.get('session','?')} Signal: {sig.get('signal','?')}")
except Exception as e:
    warnings.append(f"trading_session_tracker: {e}")
    print(f"  ⚠️  trading_session_tracker.py error: {e}")

try:
    from wallet_behavior_analyzer import get_analyzer_report
    passed.append("Wallet behavior analyzer module")
    print(f"  ✅ wallet_behavior_analyzer.py loaded")
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    r = conn.execute("SELECT COUNT(*) FROM wallet_behavior_log").fetchone()
    print(f"  ℹ️  Behavior logs: {r[0]} entries")
    conn.close()
except Exception as e:
    warnings.append(f"wallet_behavior_analyzer: {e}")
    print(f"  ⚠️  wallet_behavior_analyzer.py error: {e}")

# Check new DB tables
try:
    conn = sqlite3.connect('/root/solana-scanner/scanner.db', timeout=30)
    new_tables = [
        ("market_regime_log",       "Market regime log"),
        ("session_performance_log", "Session performance log"),
        ("wallet_behavior_log",     "Wallet behavior log"),
    ]
    for table, desc in new_tables:
        try:
            r = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            passed.append(f"DB {table}")
            print(f"  ✅ {desc}: {r[0]} records")
        except:
            warnings.append(f"DB {table} missing")
            print(f"  ⚠️  {desc} table missing")
    conn.close()
except Exception as e:
    print(f"  ⚠️  Shadow table check error: {e}")

# ==========================================
# SUMMARY
# ==========================================
print("\n" + "=" * 50)
print("PREFLIGHT SUMMARY")
print("=" * 50)
print(f"✅ Passed:   {len(passed)}")
print(f"⚠️  Warnings: {len(warnings)}")
print(f"❌ Errors:   {len(errors)}")

if warnings:
    print("\nWARNINGS:")
    for w in warnings:
        print(f"  ⚠️  {w}")

if errors:
    print("\nERRORS:")
    for e in errors:
        print(f"  ❌ {e}")
    print("\n🚫 FIX ERRORS BEFORE STARTING")
else:
    print("\n🚀 ALL CLEAR - safe to start scanner")
