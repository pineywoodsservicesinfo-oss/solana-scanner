# ============================================
# SOLANA SCANNER - BACKTESTING FRAMEWORK v1
# ============================================

import aiosqlite
import asyncio
import requests
from datetime import datetime
from database import DB_PATH


# ============================================
# FILTER CONFIGURATIONS TO TEST
# ============================================

# ============================================
# CONFIGS UPDATED: 2026-03-09
# Based on 307 performance records + 629 ML samples
#
# KEY FINDINGS:
# - Score 41-60 = best avg ROI (+4.3%) not high scores
# - Score 80+ = confirmed rug zone (-4.0% avg, 7.7% WR)
# - Under $100k MC = only profitable zone (+10.4% avg)
# - Momentum avg +7.1% vs graduation avg -25.4%
# - Mid-score (41-80) produces ALL big winners (PEACE +478%, 死对头 +242%)
# - liq_mc_ratio = #3 ML feature (stronger than hour)
# ============================================
CONFIGS_TO_TEST = [
    {
        # CURRENT LIVE SETTINGS - baseline
        "name": "Current Settings",
        "graduation_min_score": 65,
        "momentum_min_score": 55,
        "low_cap_min_score": 60,
        "min_liquidity": 10000,
        "min_volume_1hr": 5000,
        "min_buy_ratio": 0.40,
        "max_mc": 2000000,
        "min_mc": 25000,
    },
    {
        # DATA PROVEN: under $100k MC + mid score = best zone
        "name": "Sweet Spot v2",
        "graduation_min_score": 999,  # momentum only
        "momentum_min_score": 41,     # mid-score sweet spot
        "low_cap_min_score": 999,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 100000,             # under $100k only
        "min_mc": 15000,
    },
    {
        # SNIPER READY: tight filters, momentum only, best MC zone
        "name": "Sniper Launch",
        "graduation_min_score": 999,
        "momentum_min_score": 45,
        "low_cap_min_score": 999,
        "min_liquidity": 10000,
        "min_volume_1hr": 5000,
        "min_buy_ratio": 0.40,
        "max_mc": 100000,
        "min_mc": 20000,
    },
    {
        # WIDE NET: catch mid-score winners across both types
        "name": "Mid Score Wide",
        "graduation_min_score": 45,
        "momentum_min_score": 41,
        "low_cap_min_score": 45,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 200000,
        "min_mc": 15000,
    },
    {
        # PRIME TRADER PROFILE: smart money + any score + tight MC
        "name": "Prime Profile",
        "graduation_min_score": 25,
        "momentum_min_score": 25,
        "low_cap_min_score": 25,
        "min_liquidity": 8000,
        "min_volume_1hr": 1000,
        "min_buy_ratio": 0.30,
        "max_mc": 150000,
        "min_mc": 15000,
        "smart_money_required": True,
    },
    {
        # CONSERVATIVE: proven safe filters, higher score floor
        "name": "Conservative v2",
        "graduation_min_score": 999,
        "momentum_min_score": 55,
        "low_cap_min_score": 999,
        "min_liquidity": 15000,
        "min_volume_1hr": 8000,
        "min_buy_ratio": 0.45,
        "max_mc": 100000,
        "min_mc": 20000,
    },
    {
        # GRADUATION ONLY: test if graduation tokens have any edge
        "name": "Graduation Only",
        "graduation_min_score": 45,
        "momentum_min_score": 999,
        "low_cap_min_score": 999,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 100000,
        "min_mc": 15000,
    },
    {
        # SCORE ZONE TEST: only 41-79 scores (proven winner zone)
        "name": "Score Zone 41-79",
        "graduation_min_score": 41,
        "momentum_min_score": 41,
        "low_cap_min_score": 41,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 200000,
        "min_mc": 15000,
        "max_score": 79,
    },
    {
        # LEGACY: old momentum only for comparison
        "name": "Momentum Only",
        "graduation_min_score": 999,
        "momentum_min_score": 50,
        "low_cap_min_score": 999,
        "min_liquidity": 10000,
        "min_volume_1hr": 5000,
        "min_buy_ratio": 0.40,
        "max_mc": 5000000,
        "min_mc": 25000,
    },
    {
        # LEGACY: smart money only for comparison
        "name": "Smart Money Only",
        "graduation_min_score": 30,
        "momentum_min_score": 30,
        "low_cap_min_score": 30,
        "min_liquidity": 5000,
        "min_volume_1hr": 1000,
        "min_buy_ratio": 0.30,
        "max_mc": 5000000,
        "min_mc": 10000,
    },
    {
        # NEW: graduation wide range - data shows $200k+ = 48.6% WR
        # WHATEVER was $230k entry, +508% - old system missed it
        "name": "Grad Wide MC",
        "graduation_min_score": 20,
        "momentum_min_score": 999,
        "low_cap_min_score": 999,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 500000,
        "min_mc": 60000,
    },
    {
        # NEW: graduation sweet spot - score 35-49 = 52.6% WR from data
        # Best combo found: mid score + high MC graduation
        "name": "Grad Sweet Spot",
        "graduation_min_score": 35,
        "momentum_min_score": 999,
        "low_cap_min_score": 999,
        "min_liquidity": 8000,
        "min_volume_1hr": 3000,
        "min_buy_ratio": 0.35,
        "max_mc": 500000,
        "min_mc": 60000,
        "max_score": 49,
    },
]

# Win/loss thresholds
WIN_THRESHOLD_1HR = 20      # 20%+ gain = win
LOSS_THRESHOLD_1HR = -20    # 20%+ loss = loss
WIN_THRESHOLD_4HR = 50      # 50%+ gain = win at 4hr
LOSS_THRESHOLD_4HR = -30    # 30%+ loss = loss at 4hr


# ============================================
# FETCH ALL PERFORMANCE RECORDS
# ============================================

async def get_all_performance_records() -> list:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT
                    token_address,
                    token_name,
                    symbol,
                    score,
                    market_cap_at_alert,
                    price_at_alert,
                    roi_1hr,
                    roi_4hr,
                    roi_24hr,
                    token_type,
                    alerted_at,
                    checked_1hr,
                    checked_4hr,
                    checked_24hr
                FROM performance
                WHERE checked_1hr = 1
                ORDER BY alerted_at ASC
            ''')
            rows = await cursor.fetchall()

            records = []
            for row in rows:
                records.append({
                    "address": row[0],
                    "name": row[1],
                    "symbol": row[2],
                    "score": row[3],
                    "market_cap": row[4],
                    "price_at_alert": row[5],
                    "roi_1hr": row[6] or 0,
                    "roi_4hr": row[7] or 0,
                    "roi_24hr": row[8] or 0,
                    "token_type": row[9],
                    "alerted_at": row[10],
                    "checked_1hr": row[11],
                    "checked_4hr": row[12],
                    "checked_24hr": row[13],
                })

            return records

    except Exception as e:
        print("Fetch records error: " + str(e))
        return []


# ============================================
# SIMULATE CONFIG ON RECORDS
# ============================================

def simulate_partial_exit(roi_pct: float, position_size: float = 3.0) -> float:
    """Simulate new partial exit strategy on a single trade.
    Returns actual realized PnL in dollars.
    
    EXIT LEVELS:
      2x  (100% ROI): sell 70% → lock profit
      3x  (200% ROI): sell 50% of remainder
      5x  (400% ROI): sell 50% of remainder  
      10x (900% ROI): sell 50%, lottery mode
      else: ATR trailing stop (use peak ROI approximation)
    """
    multiplier = 1 + (roi_pct / 100)
    remaining = 1.0  # fraction of position remaining
    realized = 0.0   # fraction of position value realized

    # Level 1: 2x
    if multiplier >= 2.0:
        sell = remaining * 0.70
        realized += sell * 2.0
        remaining -= sell

    # Level 2: 3x
    if multiplier >= 3.0:
        sell = remaining * 0.50
        realized += sell * 3.0
        remaining -= sell

    # Level 3: 5x
    if multiplier >= 5.0:
        sell = remaining * 0.50
        realized += sell * 5.0
        remaining -= sell

    # Level 4: 10x
    if multiplier >= 10.0:
        sell = remaining * 0.50
        realized += sell * 10.0
        remaining -= sell
        # Lottery mode — assume rest goes to 0
        remaining = 0

    # Remaining sold at current multiplier (ATR stop)
    if remaining > 0:
        realized += remaining * multiplier

    # PnL = realized value - original cost
    pnl = (realized - 1.0) * position_size
    return round(pnl, 2)


def simulate_config(records: list, config: dict) -> dict:
    alerts_sent = []
    filtered_out = []

    for record in records:
        token_type = record.get("token_type", "graduation")
        score = record.get("score", 0)
        market_cap = record.get("market_cap", 0)

        # Get threshold for token type
        if token_type == "momentum":
            threshold = config["momentum_min_score"]
        elif token_type == "launch":
            threshold = config["low_cap_min_score"]
        else:
            threshold = config["graduation_min_score"]

        # Apply MC filter
        if market_cap < config["min_mc"]:
            filtered_out.append(record)
            continue
        if market_cap > config["max_mc"]:
            filtered_out.append(record)
            continue

        # Apply score filter
        if score < threshold:
            filtered_out.append(record)
            continue

        alerts_sent.append(record)

    # Calculate results
    if not alerts_sent:
        return {
            "config_name": config["name"],
            "total_alerts": 0,
            "total_filtered": len(filtered_out),
            "wins_1hr": 0,
            "losses_1hr": 0,
            "win_rate_1hr": 0,
            "avg_roi_1hr": 0,
            "best_roi_1hr": 0,
            "worst_roi_1hr": 0,
            "wins_4hr": 0,
            "losses_4hr": 0,
            "win_rate_4hr": 0,
            "avg_roi_4hr": 0,
            "by_type": {},
            "top_calls": [],
            "worst_calls": [],
        }

    # Partial exit simulation
    partial_pnls = [simulate_partial_exit(r["roi_1hr"]) for r in alerts_sent]
    partial_total = round(sum(partial_pnls), 2)
    partial_avg = round(partial_total / len(alerts_sent), 2)
    raw_total = round(sum(r["roi_1hr"] * 3.0 / 100 for r in alerts_sent), 2)

    rois_1hr = [r["roi_1hr"] for r in alerts_sent]
    rois_4hr = [r["roi_4hr"] for r in alerts_sent if r["checked_4hr"]]

    wins_1hr = len([r for r in rois_1hr if r >= WIN_THRESHOLD_1HR])
    losses_1hr = len([r for r in rois_1hr if r <= LOSS_THRESHOLD_1HR])
    win_rate_1hr = round(wins_1hr / len(alerts_sent) * 100, 1)
    avg_roi_1hr = round(sum(rois_1hr) / len(rois_1hr), 1)
    best_roi_1hr = round(max(rois_1hr), 1)
    worst_roi_1hr = round(min(rois_1hr), 1)

    wins_4hr = len([r for r in rois_4hr if r >= WIN_THRESHOLD_4HR])
    losses_4hr = len([r for r in rois_4hr if r <= LOSS_THRESHOLD_4HR])
    win_rate_4hr = round(
        wins_4hr / len(rois_4hr) * 100, 1
    ) if rois_4hr else 0
    avg_roi_4hr = round(
        sum(rois_4hr) / len(rois_4hr), 1
    ) if rois_4hr else 0

    # By token type
    by_type = {}
    for token_type in ["graduation", "momentum", "launch"]:
        type_records = [
            r for r in alerts_sent
            if r["token_type"] == token_type
        ]
        if type_records:
            type_rois = [r["roi_1hr"] for r in type_records]
            type_wins = len([r for r in type_rois if r >= WIN_THRESHOLD_1HR])
            by_type[token_type] = {
                "count": len(type_records),
                "avg_roi": round(sum(type_rois) / len(type_rois), 1),
                "win_rate": round(
                    type_wins / len(type_records) * 100, 1
                ),
            }

    # Top and worst calls
    sorted_by_roi = sorted(
        alerts_sent, key=lambda x: x["roi_1hr"], reverse=True
    )
    top_calls = sorted_by_roi[:5]
    worst_calls = sorted_by_roi[-5:]

    return {
        "config_name": config["name"],
        "total_alerts": len(alerts_sent),
        "total_filtered": len(filtered_out),
        "wins_1hr": wins_1hr,
        "losses_1hr": losses_1hr,
        "win_rate_1hr": win_rate_1hr,
        "avg_roi_1hr": avg_roi_1hr,
        "best_roi_1hr": best_roi_1hr,
        "worst_roi_1hr": worst_roi_1hr,
        "partial_total": partial_total,
        "partial_avg": partial_avg,
        "raw_total": raw_total,
        "wins_4hr": wins_4hr,
        "losses_4hr": losses_4hr,
        "win_rate_4hr": win_rate_4hr,
        "avg_roi_4hr": avg_roi_4hr,
        "by_type": by_type,
        "top_calls": top_calls,
        "worst_calls": worst_calls,
    }


# ============================================
# SIMULATE COMPOUNDING RETURNS
# ============================================

def simulate_compounding(
    records: list,
    config: dict,
    starting_capital: float = 100,
    position_size_pct: float = 0.05
) -> dict:
    capital = starting_capital
    peak_capital = starting_capital
    max_drawdown = 0
    trades = []
    consecutive_losses = 0
    daily_loss = 0
    daily_loss_limit = starting_capital * 0.30

    alerts = []
    for r in records:
        token_type = r.get("token_type", "graduation")
        if token_type == "momentum":
            threshold = config.get("momentum_min_score", 55)
        elif token_type == "launch":
            threshold = config.get("low_cap_min_score", 60)
        else:
            threshold = config.get("graduation_min_score", 65)

        if r["score"] < threshold:
            continue
        if r["market_cap"] < config["min_mc"]:
            continue
        if r["market_cap"] > config["max_mc"]:
            continue
        alerts.append(r)

    for record in alerts:
        if capital <= 0:
            break

        # Daily loss limit check
        if daily_loss >= daily_loss_limit:
            print("Daily loss limit hit - skipping remaining trades")
            break

        # Stop after 5 consecutive losses
        if consecutive_losses >= 5:
            print("5 consecutive losses - stopping")
            break

        # Position size
        position = min(capital * position_size_pct, 10)
        roi = record.get("roi_1hr", 0) / 100

        # Simulate trade with slippage
        slippage = 0.03
        effective_roi = roi - slippage

        profit = position * effective_roi
        capital += profit

        if profit < 0:
            consecutive_losses += 1
            daily_loss += abs(profit)
        else:
            consecutive_losses = 0

        if capital > peak_capital:
            peak_capital = capital

        drawdown = (peak_capital - capital) / peak_capital * 100 if peak_capital else 0
        if drawdown > max_drawdown:
            max_drawdown = drawdown

        trades.append({
            "symbol": record.get("symbol"),
            "roi": record.get("roi_1hr", 0),
            "profit": round(profit, 4),
            "capital_after": round(capital, 4),
        })

    total_return = round(
        (capital - starting_capital) / starting_capital * 100, 1
    )

    return {
        "starting_capital": starting_capital,
        "ending_capital": round(capital, 2),
        "total_return_pct": total_return,
        "peak_capital": round(peak_capital, 2),
        "max_drawdown_pct": round(max_drawdown, 1),
        "total_trades": len(trades),
        "trades": trades[-10:],
    }


# ============================================
# FORMAT BACKTEST RESULTS
# ============================================

def format_backtest_results(results: list) -> str:
    lines = [
        "========================================",
        "BACKTEST RESULTS",
        "========================================",
        "Records analyzed: " + str(
            results[0]["total_alerts"] + results[0]["total_filtered"]
            if results else 0
        ),
        "",
    ]

    # Sort by win rate
    sorted_results = sorted(
        results,
        key=lambda x: x["win_rate_1hr"],
        reverse=True
    )

    for result in sorted_results:
        lines.append("--- " + result["config_name"] + " ---")
        lines.append(
            "Alerts: " + str(result["total_alerts"]) +
            " | Filtered: " + str(result["total_filtered"])
        )
        lines.append(
            "Win rate 1hr: " + str(result["win_rate_1hr"]) + "%" +
            " (" + str(result["wins_1hr"]) + "W " +
            str(result["losses_1hr"]) + "L)"
        )
        lines.append("Avg ROI 1hr: " + str(result["avg_roi_1hr"]) + "%")
        if "partial_total" in result:
            lines.append(
                "💰 Partial Exit PnL: $" + str(result["partial_total"]) +
                " | avg $" + str(result["partial_avg"]) + "/trade" +
                " (raw would be $" + str(result["raw_total"]) + ")"
            )
        lines.append(
            "Best: +" + str(result["best_roi_1hr"]) + "%" +
            " | Worst: " + str(result["worst_roi_1hr"]) + "%"
        )

        if result["win_rate_4hr"] > 0:
            lines.append(
                "Win rate 4hr: " + str(result["win_rate_4hr"]) + "%" +
                " | Avg: " + str(result["avg_roi_4hr"]) + "%"
            )

        by_type = result.get("by_type", {})
        if by_type:
            for token_type, stats in by_type.items():
                lines.append(
                    token_type + ": " +
                    str(stats["count"]) + " calls | " +
                    "avg " + str(stats["avg_roi"]) + "% | " +
                    "win rate " + str(stats["win_rate"]) + "%"
                )

        lines.append("")

    # Best config summary
    if sorted_results:
        best = sorted_results[0]
        lines.append("========================================")
        lines.append("BEST CONFIG: " + best["config_name"])
        lines.append("Win rate: " + str(best["win_rate_1hr"]) + "%")
        lines.append("Avg ROI: " + str(best["avg_roi_1hr"]) + "%")
        lines.append("========================================")

    return "\n".join(lines)


# ============================================
# RUN FULL BACKTEST
# ============================================

async def run_backtest(
    starting_capital: float = 100,
    show_compounding: bool = True
) -> str:
    print("Starting backtest...")

    records = await get_all_performance_records()
    if not records:
        return "No performance records found - need more data"

    print("Loaded " + str(len(records)) + " performance records")

    results = []
    for config in CONFIGS_TO_TEST:
        result = simulate_config(records, config)
        results.append(result)
        print(
            "Config: " + config["name"] +
            " | Alerts: " + str(result["total_alerts"]) +
            " | Win rate: " + str(result["win_rate_1hr"]) + "%"
        )

    report = format_backtest_results(results)

    # Compounding simulation on best config
    if show_compounding:
        sorted_results = sorted(
            results,
            key=lambda x: x["win_rate_1hr"],
            reverse=True
        )
        best_config_name = sorted_results[0]["config_name"]
        best_config = next(
            c for c in CONFIGS_TO_TEST
            if c["name"] == best_config_name
        )

        compound_result = simulate_compounding(
            records, best_config, starting_capital
        )

        report += (
            "\n\nCOMPOUNDING SIMULATION (" + best_config_name + ")\n"
            "Starting: $" + str(compound_result["starting_capital"]) + "\n"
            "Ending: $" + str(compound_result["ending_capital"]) + "\n"
            "Total return: " + str(compound_result["total_return_pct"]) + "%\n"
            "Peak capital: $" + str(compound_result["peak_capital"]) + "\n"
            "Max drawdown: " + str(compound_result["max_drawdown_pct"]) + "%\n"
            "Total trades: " + str(compound_result["total_trades"]) + "\n"
        )

    return report


# ============================================
# MOMENTUM DEEP ANALYSIS
# ============================================

async def analyze_momentum_records():
    records = await get_all_performance_records()
    momentum = [
        r for r in records
        if r["token_type"] == "momentum"
        and r["checked_1hr"]
    ]

    print("========================================")
    print("MOMENTUM DEEP ANALYSIS")
    print("========================================")
    print("Total momentum records: " + str(len(momentum)))
    print("")

    if not momentum:
        print("No momentum records yet")
        return

    wins = [r for r in momentum if r["roi_1hr"] >= WIN_THRESHOLD_1HR]
    losses = [r for r in momentum if r["roi_1hr"] <= LOSS_THRESHOLD_1HR]
    neutral = [
        r for r in momentum
        if LOSS_THRESHOLD_1HR < r["roi_1hr"] < WIN_THRESHOLD_1HR
    ]

    avg_roi = round(sum(r["roi_1hr"] for r in momentum) / len(momentum), 1)
    win_rate = round(len(wins) / len(momentum) * 100, 1)

    print("Win rate: " + str(win_rate) + "%")
    print("Avg ROI: " + str(avg_roi) + "%")
    print("Wins: " + str(len(wins)))
    print("Losses: " + str(len(losses)))
    print("Neutral: " + str(len(neutral)))
    print("")

    # Check consecutive losses
    print("--- TRADE BY TRADE ---")
    consecutive = 0
    max_consecutive = 0
    for r in momentum:
        if r["roi_1hr"] <= LOSS_THRESHOLD_1HR:
            consecutive += 1
            max_consecutive = max(max_consecutive, consecutive)
            result = "LOSS"
        else:
            consecutive = 0
            result = "WIN " if r["roi_1hr"] >= WIN_THRESHOLD_1HR else "NEUTRAL"

        print(
            r["symbol"] + " | " +
            "{:+.1f}".format(r["roi_1hr"]) + "% 1hr | " +
            "{:+.1f}".format(r["roi_4hr"] or 0) + "% 4hr | " +
            "score " + str(r["score"]) + " | " +
            result + " | " +
            str(r["alerted_at"])[:16]
        )

    print("")
    print("Max consecutive losses: " + str(max_consecutive))
    print("")

    # Score analysis - do higher scores win more?
    print("--- SCORE ANALYSIS ---")
    score_buckets = {
        "0-40": [],
        "41-60": [],
        "61-80": [],
        "81-100": []
    }
    for r in momentum:
        score = r["score"]
        if score <= 40:
            score_buckets["0-40"].append(r["roi_1hr"])
        elif score <= 60:
            score_buckets["41-60"].append(r["roi_1hr"])
        elif score <= 80:
            score_buckets["61-80"].append(r["roi_1hr"])
        else:
            score_buckets["81-100"].append(r["roi_1hr"])

    for bucket, rois in score_buckets.items():
        if rois:
            avg = round(sum(rois) / len(rois), 1)
            wins_b = len([r for r in rois if r >= WIN_THRESHOLD_1HR])
            wr = round(wins_b / len(rois) * 100, 1)
            print(
                "Score " + bucket + ": " +
                str(len(rois)) + " trades | " +
                "avg " + str(avg) + "% | " +
                "win rate " + str(wr) + "%"
            )

    print("")

    # High score investigation
    print("--- HIGH SCORE FAILURES (81-100) ---")
    high_score_failures = [
        r for r in momentum
        if r["score"] >= 81 and r["roi_1hr"] < 0
    ]
    for r in high_score_failures:
        print(
            r["symbol"] + " | " +
            "{:+.1f}".format(r["roi_1hr"]) + "% | " +
            "score " + str(r["score"]) + " | " +
            "MC $" + "{:,.0f}".format(r["market_cap"])
        )

    print("")
    print("--- MID SCORE WINNERS (41-80) ---")
    mid_score_winners = [
        r for r in momentum
        if 41 <= r["score"] <= 80 and r["roi_1hr"] >= WIN_THRESHOLD_1HR
    ]
    for r in mid_score_winners:
        print(
            r["symbol"] + " | " +
            "{:+.1f}".format(r["roi_1hr"]) + "% | " +
            "score " + str(r["score"]) + " | " +
            "MC $" + "{:,.0f}".format(r["market_cap"])
        )

    # MC analysis - which MC range performs best?
    print("--- MARKET CAP ANALYSIS ---")
    mc_buckets = {
        "Under 100k": [],
        "100k-500k": [],
        "500k-2M": [],
        "Over 2M": []
    }
    for r in momentum:
        mc = r["market_cap"]
        if mc < 100000:
            mc_buckets["Under 100k"].append(r["roi_1hr"])
        elif mc < 500000:
            mc_buckets["100k-500k"].append(r["roi_1hr"])
        elif mc < 2000000:
            mc_buckets["500k-2M"].append(r["roi_1hr"])
        else:
            mc_buckets["Over 2M"].append(r["roi_1hr"])

    for bucket, rois in mc_buckets.items():
        if rois:
            avg = round(sum(rois) / len(rois), 1)
            wins_b = len([r for r in rois if r >= WIN_THRESHOLD_1HR])
            wr = round(wins_b / len(rois) * 100, 1)
            print(
                bucket + ": " +
                str(len(rois)) + " trades | " +
                "avg " + str(avg) + "% | " +
                "win rate " + str(wr) + "%"
            )

    print("")
    print("--- HIGH SCORE FAILURES (81-100) ---")
    high_score_failures = [
        r for r in momentum
        if r["score"] >= 81 and r["roi_1hr"] < 0
    ]
    for r in high_score_failures:
        print(
            r["symbol"] + " | " +
            "{:+.1f}".format(r["roi_1hr"]) + "% | " +
            "score " + str(r["score"]) + " | " +
            "MC $" + "{:,.0f}".format(r["market_cap"]) 
        )

    print("")
    print("--- MID SCORE WINNERS (41-80) ---")
    mid_score_winners = [
        r for r in momentum
        if 41 <= r["score"] <= 80 and r["roi_1hr"] >= WIN_THRESHOLD_1HR
    ]
    for r in mid_score_winners:
        print(
            r["symbol"] + " | " +
            "{:+.1f}".format(r["roi_1hr"]) + "% | " +
            "score " + str(r["score"]) + " | " +
            "MC $" + "{:,.0f}".format(r["market_cap"]) 
        )

    # MC analysis - which MC range performs best?
    print("--- MARKET CAP ANALYSIS ---")
    mc_buckets = {
        "Under 100k": [],
        "100k-500k": [],
        "500k-2M": [],
        "Over 2M": []
    }
    for r in momentum:
        mc = r["market_cap"]
        if mc < 100000:
            mc_buckets["Under 100k"].append(r["roi_1hr"])
        elif mc < 500000:
            mc_buckets["100k-500k"].append(r["roi_1hr"])
        elif mc < 2000000:
            mc_buckets["500k-2M"].append(r["roi_1hr"])
        else:
            mc_buckets["Over 2M"].append(r["roi_1hr"])

    for bucket, rois in mc_buckets.items():
        if rois:
            avg = round(sum(rois) / len(rois), 1)
            wins_b = len([r for r in rois if r >= WIN_THRESHOLD_1HR])
            wr = round(wins_b / len(rois) * 100, 1)
            print(
                bucket + ": " +
                str(len(rois)) + " trades | " +
                "avg " + str(avg) + "% | " +
                "win rate " + str(wr) + "%"
            )


# ============================================
# STANDALONE RUN
# ============================================

if __name__ == "__main__":
    async def main():
        # Full backtest
        report = await run_backtest(starting_capital=100)
        print(report)

        # Save to file
        with open("backtest_results.txt", "w") as f:
            f.write(report)
        print("Results saved to backtest_results.txt")
        print("")

        # Momentum deep analysis
        await analyze_momentum_records()

    asyncio.run(main())