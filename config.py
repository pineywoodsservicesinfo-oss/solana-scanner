# ============================================
# SOLANA SCANNER - CONFIG v9
# Phase 3 Live - Updated Smart Money Wallets
# Added 18-win wallet + new ELITE/HIGH wallets
# from wallet_finder_auto analysis
# ============================================

# ============================================
# MARKET CAP RANGES
# ============================================
LOW_CAP_MIN_MC = 10000
LOW_CAP_MAX_MC = 100000

MOMENTUM_MIN_MC = 25000          # Lowered from 50k - more alerts
MOMENTUM_MAX_MC = 2000000

GRADUATION_MIN_MC = 70000   # lowered: catch more runners, exit system protects
GRADUATION_MAX_MC = 300000  # data: 250k-300k = 50% WR sweet spot
GRADUATION_MAX_SCORE = 79
GRADUATION_MIN_SCORE = 20  # graduation has its own momentum signal, lower bar
GRADUATION_SCORE_SWEET_MIN = 35  # preferred range (52.6% WR bucket)
GRADUATION_SCORE_SWEET_MAX = 49
GRADUATION_HARD_STOP_PCT = -0.40  # wider - grad tokens shake out early
GRADUATION_ATR_MULTIPLIER = 3.5   # looser trail - volatile early
GRADUATION_PREFERRED_HOURS = [17, 18, 19, 20, 21, 22, 23]
# Data-driven blocked hours by type
# Graduation death zone: 07-08 (0-11% WR), 11-14 (0-29% WR)
GRADUATION_BLOCKED_HOURS = [7, 8, 11, 12, 13, 14]
# Momentum death zone: 18, 20, 21, 22, 23 (under 25% WR)
MOMENTUM_BLOCKED_HOURS   = [18, 20, 21, 22, 23]

RAY_MIN_MARKET_CAP = 25000
RAY_MAX_MARKET_CAP = 3000000

# ============================================
# VOLUME REQUIREMENTS BY TYPE
# ============================================
LOW_CAP_MIN_VOLUME_1HR = 2000
MOMENTUM_MIN_VOLUME_1HR = 8000   # backtest: conservative v2 floor
GRADUATION_MIN_VOLUME_1HR = 15000
RAY_MIN_VOLUME_1HR = 8000

# ============================================
# LIQUIDITY REQUIREMENTS BY TYPE
# ============================================
LOW_CAP_MIN_LIQUIDITY = 8000
MOMENTUM_MIN_LIQUIDITY = 12000   # backtest confirmed sweet spot
GRADUATION_MIN_LIQUIDITY = 8000   # lowered to match sniper floor

# ============================================
# SCORE THRESHOLDS BY TYPE
# ============================================
MIN_SCORE_ALERT = 40

MOMENTUM_MIN_SCORE = 35
MOMENTUM_MAX_SCORE = 85

GRADUATION_MIN_SCORE = 35
GRADUATION_MAX_SCORE = 79

LOW_CAP_MIN_SCORE = 35

# ============================================
# PRICE ACTION
# ============================================
PUMP_MAX_PRICE_CHANGE_1HR = 250
PUMP_MAX_DEV_HOLD_PCT = 20
PUMP_MAX_TOP10_HOLD_PCT = 50
RAY_MIN_BUY_SELL_RATIO = 0.40

# ============================================
# SMART MONEY WALLETS - v9 UPDATED
# Source: wallet_finder_auto analysis
# ============================================
SMART_MONEY_WALLETS = [

    # ==========================================
    # ELITE TIER - Discovered by wallet finder
    # ==========================================

    # 18 wins | 31% WR | avg +166.6% ROI ← STAR WALLET
    "AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51",

    # 6 wins | 50% WR | avg +88.2% ROI
    "54Pz1e35z9uoFdnxtzjp7xZQoFiofqhdayQWBMN7dsuy",

    # 6 wins | 100% WR | avg +26.3% ROI
    "CG5quEA9JhxsAZFmPtGwUApoqy25B74rmCE8sYNcTT2X",

    # 6 wins | 18% WR | avg +38.6% ROI
    "gasTzr94Pmp4Gf8vknQnqxeYxdgwFjbgdJa4msYRpnB",

    # 5 wins | 100% WR | avg +78.6% ROI
    "Ge8xkdPrPU2tP22nKWBHocCZ6ezfHTLGHZzLsPmEtozH",

    # 5 wins | 100% WR | avg +71.3% ROI
    "7t9kYGrqtrSbGoQ6sfhfUS2UX4wYgekKek1AKPmEnS4p",

    # 5 wins | 62% WR | avg +70.9% ROI
    "7GQYn4aahYPeMLeh1AhSUjDT4EJHdbXo3dMGxHZEyUWx",

    # 5 wins | 60% WR | avg +72.5% ROI
    "5eeL1LaKApBv6wJuHkZpsTLiWJAKgGjQadj4qTsfAahC",

    # 5 wins | 31% WR | avg +21.3% ROI
    "Hxw4dDXVzQ9Z4nik8bTxAomWJgrvHpheKAC7nstN48Rv",

    # Original ELITE - 4+ confirmed wins
    "AtYYBXpRpv67t1Zz6Wp6dDpdUbTyWT7TTMF6MvB9jTbp",
    "6KPYDyuRnpuKcm1TerUmwLd2BcaihvhF4Ccrr8beruu2",

    # ==========================================
    # HIGH TIER - 3-4 wins, strong ROI
    # ==========================================

    # 4 wins | 100% WR | avg +36.7% ROI
    "246kwCUM5A2ncmyiZ8nXmgghr3Fyjn9ttTGUvCobH6xb",

    # 4 wins | 67% WR | avg +70.9% ROI
    "5YRQDAdjaxMDMVkhKP9JCA4E22WGvACHZTqqJK2GAqAg",

    # 4 wins | 100% WR | avg +26.3% ROI
    "3K193nWmrDu8gDcitAbuJ6eCaGzWKNyRspkfyCSpQWkV",

    # 3 wins | 100% WR | avg +83.8% ROI
    "B7TxzLrq6Ljs6zFK1UGdDoXsGHcQUGjv6XPhAd9pJbpJ",

    # 3 wins | 100% WR | avg +75.2% ROI
    "4wncaMtsKxfnGK4PC6EMfZGQ6YQtLMt61dAsMRaXrte9",

    # 3 wins | 100% WR | avg +54.0% ROI
    "ErYYJbcbe92aWF1n7uhqfNKniS9vJRk5EFYMJhjXn2QG",

    # 3 wins | 75% WR | avg +83.8% ROI
    "ApCWTrFAbPaiyTawZgH4K1NxZQTPiYEYCjbVEu4gV9WZ",

    # 3 wins | 75% WR | avg +87.6% ROI
    "AXmnRBrNtYYyyo82cLBBhnWJ7o1iqNLZbuEVpDB3V666",

    # 3 wins | 60% WR | avg +90.6% ROI
    "6QisQNhyDtjFmgvkZ6SuQk68qHdzaZBRKemkssDAdGRu",

    # 3 wins | 50% WR | avg +96.4% ROI
    "HT7Dv7dJRsfH43rjVWNnW6339ZjEYidx1SugEDm7NyiR",

    # 3 wins | 50% WR | avg +83.8% ROI
    "7o91KKExHzFTs8nbPT6g6wiwDMJTKXHvfXLtVeWbyB5t",

    # 3 wins | 43% WR | avg +82.0% ROI
    "HctfRKUsNBaS9voGzvLWJoRYzLgNATx8PnYh588zKxMF",

    # 3 wins | 43% WR | avg +45.4% ROI
    "33nMBXAHjwCaQrJuFtTjLaC9yD7L1aWgykCcRWW625Jk",

    # 3 wins | 38% WR | avg +127.3% ROI
    "26UfygjmdtnJ9cq6mAf289QN4rfdrJPj7qkN1XxQCq6h",
    "HnAwcmzRDWv88cyYeZpJz2zmbVqn9Yqrqg6RVpdLLJGu",

    # 3 wins | 33% WR | avg +75.8% ROI
    "12VFrc1dFynPzs4HBRdRoMKNm1jca2S2uhaNKCkdffwy",

    # 3 wins | 50% WR | avg +70.9% ROI
    "EhUDNXVauES4zG9iZYNcR3jetLctvKvKnSqc1en96ng7",

    # 3 wins | 60% WR | avg +45.4% ROI
    "49JT6t7A24DXmfEJ5RPnbHiE2NRdjzudSFt2Njchmkhx",

    # 3 wins | 38% WR | avg +83.8% ROI
    "7UFYdQre66c2Pet3HgDeh6KoPqpWv8tByZRYyYdnkWgJ",

    # Original HIGH wallets
    "Bgokg3jutarxEMWQVospwUucSQfpG6Jw27jRbMxcvU2q",
    "CatyeC3LgBxub7HcpW2n7cZZZ66CUKdcZ8DzHucHrSiP",
    "8FrR7guxGdGhGQaBGNuaW88e2Y4aVg8iscE8U4676inM",

    # ==========================================
    # MODERATE TIER - High ROI standouts
    # ==========================================

    # 2 wins | 67% WR | avg +240.6% ROI ← highest avg ROI
    "Guy19bLQ6WfnQ8UDAMpbakc3kMn1wcag5qi423EFtQn1",

    # 2 wins | 100% WR | avg +186.2% ROI
    "7uSxi9wcbFz7oTufJxLLb1PRbkKC5GBbr9Afiw799Uc2",

    # 2 wins | 100% WR | avg +157.3% ROI
    "AkMozGUP4Ev2dKrUb6ZzS1C3UX76ojcP6P9kJPaVm1Yu",

    # 3 wins | 16% WR | avg +189.5% ROI
    "Auxtv1nbshTg62o9YakR1DR3nntE5VXKqZBLsM938PxY",

    # 2 wins | 9% WR | avg +342.9% ROI ← highest single avg
    "2fhVKnCvfu8peiAxju4o1R6GgGTwavsD1mAr3bevM76S",

    # Original MODERATE wallets
    "DsCJ5siuJTPQtQa3A9N69azGZaWtUPzi9VPp2G9Jfpx9",
    "FireuLYd4yjJBhXQyBs3Mq6ZpNEjyHPNPG2eqhTP9RHV",
    "avg1twbiWyaGiaw8o7gF9uYho5CvBRSwt6xJZuEZuME",
    "4r33xEKAD2cNMrC9NyJy8nb4XmruUKebZ6LZZm65PVUZ",
    "8L2y55D11k63CAftvW7uMM2mBhtMxLoLnivG9uY2bt8j",
    "gasTzr94Pmp4Gf8vknQnqxeYxdgwFjbgdJa4msYRpnB",
    "FdeQrR8Xwm9ieSnvehHGPXkcVKuA9LwtLqQ6Yp7mDvFc",
]

# ============================================
# TOKEN AGE LIMITS
# ============================================
PUMP_MAX_AGE_HOURS = 18
GRADUATION_MAX_AGE_HOURS = 24
MOMENTUM_MAX_AGE_HOURS = 72

# ============================================
# SCAN SETTINGS
# ============================================
SCAN_INTERVAL_SECONDS = 15
SOL_PRICE_USD = 80

# ============================================
# SNIPER SETTINGS - Phase 3 LIVE
# ============================================
SNIPER_ENABLED = False   # LIVE - launched 2026-03-15

# ============================================
# OPTIMIZED FILTERS (from data analysis)
# ============================================
# Time filters - avoid dead hours
BLOCKED_HOURS = [6, 7, 12, 18, 23]  # data-driven: WR<20% or Avg<-17% — freed 15,20,22 added 12,23
PREFERRED_HOURS = [0, 2, 4, 8, 9, 10, 13, 14, 19]  # best hours

# MC filters - sweet spot is $30k-$100k
# Conservative v2 - backtest: 26.1% WR | avg +24.9% ROI
SNIPER_MIN_MC = 70000         # lowered: catch runners, exit system protects
SNIPER_POSITION_SIZE = 5.0    # $5 per trade
SNIPER_MAX_OPEN_TRADES = 3    # max 3 concurrent positions
SNIPER_MAX_MC = 300000        # data: 250k-300k = 50% WR, over 300k = -11.4% avg ROI

# Graduation tokens - TWO valid zones, skip middle entirely
# Data proven (304 graduation trades):
#   under $60k  = 20%+ WR, huge outliers (+415%, +261%, +131%)
#   $60k-$200k  = 9-10% WR avg -35% to -47% --- DEAD ZONE SKIP
#   over $200k  = 42.9% WR avg +8.4% --- best consistent zone
SNIPER_GRAD_LOTTERY_MAX_MC   = 60000   # lottery zone: fresh, score irrelevant
SNIPER_GRAD_LOTTERY_MIN_SCORE = 15      # anything can moon at this MC
SNIPER_GRAD_QUALITY_MIN_MC   = 200000  # quality zone: established graduation
SNIPER_GRAD_QUALITY_MIN_SCORE = 35     # small score edge confirmed at 35+
SNIPER_ESTABLISHED_MC = 1000000  # tier 2: over $1M
# Gap $100k-$1M = skip

# Liquidity filters
SNIPER_MIN_LIQUIDITY = 12000  # backtest confirmed - 15k too restrictive
SNIPER_MAX_LIQUIDITY = 50000  # over $50k = too crowded

# Score filter - mid scores win (41-79 proven zone)
SNIPER_MIN_SCORE = 35         # data: 40-50 sweet spot, 35 gives buffer
SNIPER_MAX_SCORE = 65         # data: above 65 = manipulated scores, avoid
BLOCK_SCORE_RANGE = (80, 100) # hard block - 80+ = rug signal (backtest confirmed)
VOL_LIQ_MAX_RATIO = 2.5       # over 2.5x = exhausted

# ============================================
# TIME-BASED FILTERS
# ============================================
RUG_HOUR_START = 17
RUG_HOUR_END = 21
RUG_HOUR_SCORE_PENALTY = 15

PEAK_HOUR_BONUS = 5
PEAK_HOUR_START = 0
PEAK_HOUR_END = 6
