# ============================================
# DASHBOARD v4 - NEURAL TRADING TERMINAL
# Mobile-first | Matrix aesthetic | Live data
# ============================================

from flask import Flask, jsonify, request
import sqlite3
import os

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

def db_query(sql, params=()):
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(sql, params)
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"DB error: {e}")
        return []

def db_one(sql, params=()):
    rows = db_query(sql, params)
    return rows[0] if rows else {}

@app.route("/api/trades/open")
def api_trades_open():
    rows = db_query('''
        SELECT id, symbol, token_address, token_type, score,
               smart_money_tier, position_size_usd, entry_price,
               entry_mc, tokens_received, tx_hash, opened_at
        FROM sniper_trades
        WHERE status = "open"
        AND tx_hash != ""
        AND tokens_received > 0
        ORDER BY opened_at DESC
    ''')
    return jsonify(rows)

@app.route("/api/trades/closed")
def api_trades_closed():
    rows = db_query('''
        SELECT id, symbol, token_type, score, smart_money_tier,
               position_size_usd, entry_price, exit_price,
               roi_pct, profit_usd, exit_reason, opened_at, closed_at
        FROM sniper_trades
        WHERE status = "closed"
        AND tokens_received > 0
        ORDER BY closed_at DESC
        LIMIT 50
    ''')
    return jsonify(rows)

@app.route("/api/trades/stats")
def api_trades_stats():
    row = db_one('''
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN roi_pct <= 0 THEN 1 ELSE 0 END) as losses,
            ROUND(AVG(roi_pct), 2) as avg_roi,
            ROUND(SUM(profit_usd), 2) as total_pnl,
            MAX(roi_pct) as best_roi,
            MIN(roi_pct) as worst_roi
        FROM sniper_trades
        WHERE status = "closed"
        AND tokens_received > 0
    ''')
    return jsonify(row)

@app.route("/api/trades/daily")
def api_trades_daily():
    rows = db_query('''
        SELECT
            DATE(closed_at) as date,
            COUNT(*) as trades,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            ROUND(SUM(profit_usd), 2) as pnl
        FROM sniper_trades
        WHERE status = "closed"
        AND tokens_received > 0
        AND closed_at IS NOT NULL
        GROUP BY DATE(closed_at)
        ORDER BY date DESC
        LIMIT 14
    ''')
    return jsonify(rows)

@app.route("/api/paper/open")
def api_paper_open():
    rows = db_query('''
        SELECT id, symbol, token_address, token_type, score,
               smart_money_tier, position_size_usd, entry_price,
               entry_mc, roi_pct, total_pnl_usd, trailing_stop_price,
               peak_price, opened_at, pct_remaining,
               level1_hit, level2_hit, level3_hit, level4_hit
        FROM paper_trades
        WHERE status = "open"
        ORDER BY opened_at DESC
    ''')
    return jsonify(rows)

@app.route("/api/paper/closed")
def api_paper_closed():
    rows = db_query('''
        SELECT id, symbol, token_type, score, position_size_usd,
               entry_price, exit_price, roi_pct, total_pnl_usd,
               exit_reason, opened_at, closed_at,
               pct_remaining, level1_hit, level2_hit, level3_hit, level4_hit
        FROM paper_trades
        WHERE status = "closed"
        ORDER BY closed_at DESC
        LIMIT 50
    ''')
    return jsonify(rows)

@app.route("/api/paper/stats")
def api_paper_stats():
    row = db_one('''
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN roi_pct <= 0 THEN 1 ELSE 0 END) as losses,
            ROUND(AVG(roi_pct), 2) as avg_roi,
            ROUND(SUM(total_pnl_usd), 2) as total_pnl,
            MAX(roi_pct) as best_roi,
            MIN(roi_pct) as worst_roi
        FROM paper_trades
        WHERE status = "closed"
    ''')
    # L1 era stats (last 48hrs when L1 was active)
    l1_era = db_one('''
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            ROUND(AVG(roi_pct), 2) as avg_roi,
            ROUND(SUM(total_pnl_usd), 2) as total_pnl
        FROM paper_trades
        WHERE status = "closed"
        AND opened_at >= datetime("now", "-48 hours")
    ''')
    # Early exit stats
    early = db_one('''
        SELECT COUNT(*) as total,
               ROUND(AVG(roi_pct), 1) as avg_roi
        FROM paper_trades
        WHERE status = "closed"
        AND exit_reason LIKE "%early%"
        AND opened_at >= datetime("now", "-48 hours")
    ''')
    # By token type (48hrs)
    by_type = db_query('''
        SELECT token_type,
               COUNT(*) as n,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               ROUND(AVG(roi_pct), 1) as avg_roi
        FROM paper_trades
        WHERE status = "closed"
        AND opened_at >= datetime("now", "-48 hours")
        GROUP BY token_type
    ''')
    row["l1_era"] = l1_era
    row["early_exits"] = early
    row["by_type"] = by_type
    return jsonify(row)
@app.route("/api/prime/open")
def api_prime_open():
    rows = db_query('''
        SELECT id, symbol, token_address, token_type, score,
               smart_money_tier, entry_price, entry_mc,
               roi_pct, total_pnl_usd, trailing_stop_price,
               peak_price, opened_at, locked_pct, locked_pnl_usd,
               level1_hit, level2_hit, level3_hit, level4_hit, level5_hit
        FROM prime_trades
        WHERE status = "open"
        ORDER BY roi_pct DESC
    ''')
    return jsonify(rows)

@app.route("/api/prime/closed")
def api_prime_closed():
    rows = db_query('''
        SELECT id, symbol, token_type, score, smart_money_tier,
               entry_price, exit_price, roi_pct, total_pnl_usd,
               locked_pct, locked_pnl_usd, exit_reason, opened_at, closed_at,
               level1_hit, level2_hit, level3_hit, level4_hit, level5_hit
        FROM prime_trades
        WHERE status = "closed"
        ORDER BY closed_at DESC
        LIMIT 50
    ''')
    return jsonify(rows)

@app.route("/api/prime/stats")
def api_prime_stats():
    row = db_one('''
        SELECT COUNT(*) as total,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               SUM(CASE WHEN roi_pct <= 0 THEN 1 ELSE 0 END) as losses,
               ROUND(AVG(roi_pct), 2) as avg_roi,
               ROUND(SUM(total_pnl_usd), 2) as total_pnl,
               MAX(roi_pct) as best_roi
        FROM prime_trades WHERE status = "closed"
    ''')
    open_row = db_one('''
        SELECT COUNT(*) as open_count,
               ROUND(SUM(total_pnl_usd),2) as open_pnl
        FROM prime_trades WHERE status = "open"
    ''')
    row.update(open_row)
    return jsonify(row)

@app.route("/api/wash/stats")
def api_wash_stats():
    try:
        total = db_one("SELECT COUNT(*) as c FROM wash_trades")
        detected = db_one("SELECT COUNT(*) as c FROM wash_trades WHERE is_wash=1")
        recent = db_query("""
            SELECT token_address, wash_count, wash_pct, is_wash, checked_at
            FROM wash_trades ORDER BY checked_at DESC LIMIT 10
        """)
        return jsonify({"total_checked": total.get("c",0), "wash_detected": detected.get("c",0), "recent": recent})
    except:
        return jsonify({"total_checked": 0, "wash_detected": 0, "recent": []})

@app.route("/api/trades/close", methods=["POST"])
def api_close_trade():
    try:
        data = request.json
        trade_id = data.get("trade_id")
        sell_pct = float(data.get("sell_pct", 1.0))
        token_address = data.get("token_address")
        symbol = data.get("symbol", "???")
        tokens_received = float(data.get("tokens_received", 0))

        if not trade_id or not token_address:
            return jsonify({"error": "Missing trade_id or token_address"}), 400

        tokens_to_sell = int(tokens_received * sell_pct)

        try:
            import sys
            sys.path.insert(0, os.path.dirname(__file__))
            from exit_executor import execute_sell
            import asyncio

            async def do_sell():
                return await execute_sell(
                    token_address=token_address,
                    symbol=symbol,
                    tokens_to_sell=tokens_to_sell,
                    reason=f"manual_close_{int(sell_pct*100)}pct",
                    send_alert_func=lambda x: None
                )

            loop = asyncio.new_event_loop()
            success, sol_received = loop.run_until_complete(do_sell())
            loop.close()

            if success and sell_pct >= 0.99:
                conn = sqlite3.connect(DB_PATH, timeout=30)
                conn.execute('''
                    UPDATE sniper_trades
                    SET status = "closed",
                        exit_reason = "manual_close",
                        closed_at = datetime("now")
                    WHERE id = ?
                ''', (trade_id,))
                conn.commit()
                conn.close()

            return jsonify({
                "success": success,
                "sol_received": sol_received,
                "sell_pct": sell_pct,
                "message": f"Sold {int(sell_pct*100)}% of {symbol}"
            })

        except Exception as e:
            if sell_pct >= 0.99:
                conn = sqlite3.connect(DB_PATH, timeout=30)
                conn.execute('''
                    UPDATE sniper_trades
                    SET status = "closed",
                        exit_reason = "manual_close_db_only",
                        closed_at = datetime("now")
                    WHERE id = ?
                ''', (trade_id,))
                conn.commit()
                conn.close()
            return jsonify({
                "success": False,
                "error": str(e),
                "message": "DB updated but TX failed - sell manually on DEX"
            })

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/scanner/stats")
def api_scanner_stats():
    alerts_today = db_one('''
        SELECT COUNT(*) as count FROM alerts_history
        WHERE alerted_at > datetime("now", "-24 hours")
    ''')
    alerts_total = db_one("SELECT COUNT(*) as count FROM alerts_history")
    return jsonify({
        "alerts_today": alerts_today.get("count", 0),
        "alerts_total": alerts_total.get("count", 0),
    })
@app.route("/")
def dashboard():
    return '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0">
<title>PINEY SNIPER // NEURAL TERMINAL</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@300;400;600;700&family=Orbitron:wght@400;700;900&display=swap" rel="stylesheet">
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.0/chart.umd.min.js"></script>
<style>
:root {
  --green: #00ff41;
  --green-dim: #00cc33;
  --green-dark: #001a00;
  --green-glow: rgba(0,255,65,0.15);
  --amber: #ffb800;
  --red: #ff3b3b;
  --blue: #00d4ff;
  --bg: #000000;
  --card: rgba(0,12,0,0.92);
  --card-hover: rgba(0,22,0,0.95);
  --border: rgba(0,255,65,0.18);
  --border-bright: rgba(0,255,65,0.55);
  --text: #b8ffb8;
  --text-dim: #4d8c4d;
  --text-bright: #e8ffe8;
  --sidebar-w: 220px;
}
* { margin:0; padding:0; box-sizing:border-box; }
html,body { height:100%; }
body {
  background:#000;
  color:var(--text);
  font-family:"JetBrains Mono",monospace;
  overflow-x:hidden;
}

/* ── MATRIX CANVAS ── */
#matrix-canvas {
  position:fixed; top:0; left:0;
  width:100%; height:100%;
  z-index:0; opacity:0.12;
  pointer-events:none;
}

/* ── LAYOUT ── */
.layout { display:flex; height:100vh; position:relative; z-index:1; }

/* ── SIDEBAR ── */
.sidebar {
  width:var(--sidebar-w);
  min-width:var(--sidebar-w);
  background:rgba(0,8,0,0.97);
  border-right:1px solid var(--border-bright);
  display:flex; flex-direction:column;
  overflow:hidden;
  transition:transform 0.3s ease;
}
.sidebar-logo {
  padding:20px 16px 16px;
  border-bottom:1px solid var(--border);
}
.logo-title {
  font-family:"Orbitron",monospace;
  font-size:13px; font-weight:900;
  color:var(--green);
  letter-spacing:3px;
  text-shadow:0 0 20px var(--green), 0 0 40px rgba(0,255,65,0.3);
  line-height:1.3;
}
.logo-sub {
  font-size:9px; color:var(--text-dim);
  letter-spacing:2px; margin-top:4px;
}
.sidebar-status {
  padding:10px 16px;
  border-bottom:1px solid var(--border);
  font-size:10px;
}
.status-row { display:flex; justify-content:space-between; margin-bottom:5px; }
.status-label { color:var(--text-dim); }
.status-val { color:var(--green); }
.status-val.amber { color:var(--amber); }
.status-val.red { color:var(--red); }

.nav { flex:1; padding:8px 0; overflow-y:auto; }
.nav-section { padding:8px 16px 4px; font-size:9px; color:var(--text-dim); letter-spacing:2px; }
.nav-item {
  display:flex; align-items:center; gap:10px;
  padding:9px 16px;
  font-size:11px; color:var(--text-dim);
  cursor:pointer; letter-spacing:1px;
  border-left:2px solid transparent;
  transition:all 0.15s;
  user-select:none;
}
.nav-item:hover { color:var(--text); background:var(--green-glow); }
.nav-item.active {
  color:var(--green);
  border-left-color:var(--green);
  background:rgba(0,255,65,0.06);
  text-shadow:0 0 8px rgba(0,255,65,0.5);
}
.nav-icon { font-size:13px; width:16px; text-align:center; }
.nav-badge {
  margin-left:auto; font-size:9px;
  background:rgba(0,255,65,0.15);
  border:1px solid var(--border);
  color:var(--green-dim);
  padding:1px 5px; border-radius:2px;
}
.nav-badge.live { background:rgba(255,184,0,0.15); border-color:rgba(255,184,0,0.3); color:var(--amber); animation:pulse 2s infinite; }

.sidebar-footer {
  padding:12px 16px;
  border-top:1px solid var(--border);
  font-size:9px; color:var(--text-dim);
}
.uptime-bar {
  height:2px; background:var(--border);
  border-radius:1px; margin-top:6px; overflow:hidden;
}
.uptime-fill { height:100%; background:var(--green); width:0%; transition:width 1s; }

/* ── MAIN CONTENT ── */
.main {
  flex:1; overflow-y:auto;
  display:flex; flex-direction:column;
}

/* ── TOP BAR ── */
.topbar {
  display:flex; align-items:center; justify-content:space-between;
  padding:10px 20px;
  background:rgba(0,8,0,0.95);
  border-bottom:1px solid var(--border);
  position:sticky; top:0; z-index:10;
  backdrop-filter:blur(10px);
  flex-shrink:0;
}
.topbar-left { display:flex; align-items:center; gap:12px; }
.hamburger {
  display:none; background:none; border:none;
  color:var(--green); font-size:18px; cursor:pointer;
}
.page-title {
  font-family:"Orbitron",monospace;
  font-size:12px; color:var(--green);
  letter-spacing:3px;
}
.topbar-right { display:flex; align-items:center; gap:16px; }
.live-dot {
  width:7px; height:7px; border-radius:50%;
  background:var(--green);
  box-shadow:0 0 6px var(--green);
  animation:pulse 2s infinite;
}
.topbar-stat { font-size:10px; color:var(--text-dim); }
.topbar-stat span { color:var(--green); }

/* ── TICKER ── */
.ticker-wrap {
  background:rgba(0,255,65,0.04);
  border-bottom:1px solid var(--border);
  overflow:hidden; height:28px;
  display:flex; align-items:center;
  flex-shrink:0;
}
.ticker-track {
  display:flex; gap:40px;
  white-space:nowrap;
  animation:ticker 40s linear infinite;
  font-size:10px; padding:0 20px;
}
.ticker-item { color:var(--text-dim); }
.ticker-item span { color:var(--green); margin-left:4px; }
.ticker-item .red { color:var(--red); }
.ticker-item .amber { color:var(--amber); }

/* ── CONTENT AREA ── */
.content { flex:1; padding:16px 20px; }
.panel { display:none; }
.panel.active { display:block; }

/* ── STAT CARDS ── */
.stat-row { display:grid; gap:10px; margin-bottom:14px; }
.stat-row-4 { grid-template-columns:repeat(4,1fr); }
.stat-row-3 { grid-template-columns:repeat(3,1fr); }
.stat-row-2 { grid-template-columns:repeat(2,1fr); }
.stat-card {
  background:var(--card);
  border:1px solid var(--border);
  border-radius:3px; padding:12px 14px;
  transition:border-color 0.2s, box-shadow 0.2s;
}
.stat-card:hover { border-color:var(--border-bright); box-shadow:0 0 12px rgba(0,255,65,0.06); }
.stat-label { font-size:9px; color:var(--text-dim); letter-spacing:2px; margin-bottom:6px; }
.stat-val { font-size:22px; font-weight:700; color:var(--green); line-height:1; }
.stat-val.amber { color:var(--amber); }
.stat-val.red { color:var(--red); }
.stat-val.blue { color:var(--blue); }
.stat-sub { font-size:10px; color:var(--text-dim); margin-top:4px; }
.stat-sub .pos { color:var(--green); }
.stat-sub .neg { color:var(--red); }

/* ── SECTION HEADER ── */
.section-hdr {
  font-size:10px; color:var(--text-dim);
  letter-spacing:3px; padding:10px 0 8px;
  border-bottom:1px solid var(--border);
  margin-bottom:10px;
  display:flex; justify-content:space-between; align-items:center;
}
.section-hdr-right { font-size:9px; color:var(--text-dim); }

/* ── TRADE LIST ── */
.trade-list { display:flex; flex-direction:column; gap:6px; margin-bottom:16px; }
.trade-card {
  background:var(--card);
  border:1px solid var(--border);
  border-radius:3px; padding:10px 14px;
  display:flex; align-items:center; gap:10px;
  transition:all 0.15s;
}
.trade-card:hover { border-color:var(--border-bright); background:var(--card-hover); }
.trade-card.win { border-left:2px solid var(--green); }
.trade-card.loss { border-left:2px solid var(--red); }
.trade-card.open-pos { border-left:2px solid var(--amber); }
.trade-sym { font-size:13px; font-weight:700; color:var(--text-bright); min-width:80px; }
.trade-meta { font-size:10px; color:var(--text-dim); flex:1; }
.trade-meta span { color:var(--text); }
.trade-roi {
  font-size:14px; font-weight:700;
  min-width:70px; text-align:right;
}
.trade-roi.pos { color:var(--green); text-shadow:0 0 8px rgba(0,255,65,0.4); }
.trade-roi.neg { color:var(--red); }
.trade-roi.neutral { color:var(--amber); }

/* ── BADGES ── */
.badge {
  font-size:8px; padding:2px 6px;
  border-radius:2px; letter-spacing:1px;
  font-weight:600; white-space:nowrap;
}
.badge-elite { background:rgba(0,212,255,0.15); border:1px solid rgba(0,212,255,0.3); color:var(--blue); }
.badge-high  { background:rgba(0,255,65,0.12); border:1px solid var(--border); color:var(--green-dim); }
.badge-grad  { background:rgba(255,184,0,0.12); border:1px solid rgba(255,184,0,0.3); color:var(--amber); }
.badge-momentum { background:rgba(0,255,65,0.08); border:1px solid var(--border); color:var(--text-dim); }
.badge-buy   { background:rgba(0,255,65,0.2); border:1px solid var(--green); color:var(--green); }
.badge-avoid { background:rgba(255,59,59,0.15); border:1px solid rgba(255,59,59,0.3); color:var(--red); }
.badge-neutral { background:rgba(255,184,0,0.1); border:1px solid rgba(255,184,0,0.2); color:var(--amber); }

/* ── LEVEL DOTS ── */
.levels { display:flex; gap:3px; margin-top:4px; }
.lvl {
  width:16px; height:4px; border-radius:1px;
  background:var(--border); font-size:0;
  transition:background 0.3s;
}
.lvl.hit { background:var(--green); box-shadow:0 0 4px var(--green); }
.lvl.hit.l3 { background:var(--amber); box-shadow:0 0 4px var(--amber); }
.lvl.hit.l4, .lvl.hit.l5 { background:var(--blue); box-shadow:0 0 4px var(--blue); }

/* ── PROGRESS BAR ── */
.prog-bar { height:3px; background:var(--border); border-radius:1px; overflow:hidden; margin-top:4px; }
.prog-fill { height:100%; background:var(--green); border-radius:1px; transition:width 0.5s; }
.prog-fill.amber { background:var(--amber); }
.prog-fill.red { background:var(--red); }

/* ── CHARTS ── */
.chart-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:12px; }
.chart-card {
  background:var(--card); border:1px solid var(--border);
  border-radius:3px; padding:14px;
}
.chart-title { font-size:9px; color:var(--text-dim); letter-spacing:2px; margin-bottom:12px; }
.chart-wrap { height:180px; position:relative; }

/* ── INTEL GRID ── */
.intel-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.intel-card {
  background:var(--card); border:1px solid var(--border);
  border-radius:3px; padding:14px;
}
.intel-card-title {
  font-size:9px; color:var(--green); letter-spacing:2px;
  margin-bottom:10px; padding-bottom:8px;
  border-bottom:1px solid var(--border);
}
.intel-row {
  display:flex; justify-content:space-between;
  padding:5px 0; border-bottom:1px solid rgba(0,255,65,0.05);
  font-size:10px;
}
.intel-row:last-child { border-bottom:none; }
.intel-key { color:var(--text-dim); }
.intel-val { color:var(--text); }
.intel-val.green { color:var(--green); }
.intel-val.red { color:var(--red); }
.intel-val.amber { color:var(--amber); }
.intel-val.blue { color:var(--blue); }

/* ── ML SIGNAL BARS ── */
.signal-bar { margin-bottom:8px; }
.signal-label { display:flex; justify-content:space-between; font-size:10px; margin-bottom:3px; }
.signal-track { height:4px; background:var(--border); border-radius:1px; overflow:hidden; }
.signal-fill { height:100%; border-radius:1px; transition:width 0.8s; }
.signal-fill.buy { background:var(--green); }
.signal-fill.avoid { background:var(--red); }
.signal-fill.neutral { background:var(--amber); }

/* ── ACTIVITY FEED ── */
.feed-item {
  display:flex; gap:10px; padding:6px 0;
  border-bottom:1px solid rgba(0,255,65,0.05);
  font-size:10px; align-items:flex-start;
}
.feed-time { color:var(--text-dim); min-width:45px; }
.feed-dot { width:6px; height:6px; border-radius:50%; margin-top:2px; flex-shrink:0; }
.feed-dot.green { background:var(--green); box-shadow:0 0 4px var(--green); }
.feed-dot.red { background:var(--red); }
.feed-dot.amber { background:var(--amber); }
.feed-dot.blue { background:var(--blue); }
.feed-text { color:var(--text); flex:1; }
.feed-text strong { color:var(--text-bright); }

/* ── TOAST ── */
.toast {
  position:fixed; bottom:20px; right:20px;
  background:var(--card); border:1px solid var(--border-bright);
  color:var(--green); font-size:11px; padding:10px 16px;
  border-radius:3px; opacity:0; transition:opacity 0.3s; z-index:999;
  max-width:300px; backdrop-filter:blur(10px);
}
.toast.show { opacity:1; }
.toast.error { border-color:var(--red); color:var(--red); }

/* ── EMPTY STATE ── */
.empty { text-align:center; padding:40px 20px; color:var(--text-dim); font-size:11px; }
.empty-icon { font-size:24px; margin-bottom:8px; opacity:0.4; }

/* ── OVERVIEW ACTIVITY ── */
.activity-panel {
  background:var(--card); border:1px solid var(--border);
  border-radius:3px; padding:14px;
  margin-bottom:12px; max-height:280px; overflow-y:auto;
}

/* ── SCROLLBAR ── */
::-webkit-scrollbar { width:4px; }
::-webkit-scrollbar-track { background:transparent; }
::-webkit-scrollbar-thumb { background:var(--border-bright); border-radius:2px; }

/* ── ANIMATIONS ── */
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
@keyframes ticker { from{transform:translateX(0)} to{transform:translateX(-50%)} }
@keyframes fadeIn { from{opacity:0;transform:translateY(8px)} to{opacity:1;transform:translateY(0)} }
@keyframes scanline {
  0% { top: -10%; }
  100% { top: 110%; }
}

.panel.active { animation:fadeIn 0.2s ease; }

/* Scanline effect */
.scanline {
  position:fixed; left:0; right:0; height:2px;
  background:linear-gradient(transparent, rgba(0,255,65,0.05), transparent);
  pointer-events:none; z-index:2;
  animation:scanline 8s linear infinite;
}

/* ── MOBILE ── */
@media(max-width:768px){
  .sidebar { position:fixed; left:0; top:0; bottom:0; z-index:100; transform:translateX(-100%); }
  .sidebar.open { transform:translateX(0); }
  .hamburger { display:block; }
  .stat-row-4 { grid-template-columns:repeat(2,1fr); }
  .stat-row-3 { grid-template-columns:repeat(2,1fr); }
  .chart-grid { grid-template-columns:1fr; }
  .intel-grid { grid-template-columns:1fr; }
  .overlay { position:fixed; inset:0; background:rgba(0,0,0,0.7); z-index:99; display:none; }
  .overlay.show { display:block; }
}
@media(max-width:480px){
  .stat-row-4,.stat-row-3,.stat-row-2 { grid-template-columns:1fr 1fr; }
  .topbar-right .topbar-stat:not(:last-child) { display:none; }
}
</style>
</head>
<body>

<canvas id="matrix-canvas"></canvas>
<div class="scanline"></div>
<div class="overlay" id="overlay" onclick="closeSidebar()"></div>

<div class="layout">

  <!-- SIDEBAR -->
  <aside class="sidebar" id="sidebar">
    <div class="sidebar-logo">
      <div class="logo-title">PINEY<br>SNIPER</div>
      <div class="logo-sub">// NEURAL TRADING TERMINAL</div>
    </div>
    <div class="sidebar-status">
      <div class="status-row"><span class="status-label">SCANNER</span><span class="status-val" id="sb-scanner">ACTIVE</span></div>
      <div class="status-row"><span class="status-label">ML MODEL</span><span class="status-val" id="sb-ml">LOADED</span></div>
      <div class="status-row"><span class="status-label">SNIPER</span><span class="status-val amber" id="sb-sniper">PAUSED</span></div>
      <div class="status-row"><span class="status-label">UPDATED</span><span class="status-val" id="sb-updated">--</span></div>
    </div>
    <nav class="nav">
      <div class="nav-section">TRADING</div>
      <div class="nav-item active" onclick="nav('overview',this)">
        <span class="nav-icon">◈</span> OVERVIEW
        <span class="nav-badge live" id="nb-live">LIVE</span>
      </div>
      <div class="nav-item" onclick="nav('open',this)">
        <span class="nav-icon">◉</span> OPEN
        <span class="nav-badge" id="nb-open">0</span>
      </div>
      <div class="nav-item" onclick="nav('closed',this)">
        <span class="nav-icon">◎</span> CLOSED
      </div>
      <div class="nav-section">PAPER TRADING</div>
      <div class="nav-item" onclick="nav('paper',this)">
        <span class="nav-icon">▣</span> PAPER
        <span class="nav-badge" id="nb-paper">0</span>
      </div>
      <div class="nav-item" onclick="nav('prime',this)" style="opacity:0.3;pointer-events:none" title="Disabled — needs more elite wallet data">
        <span class="nav-icon">★</span> PRIME
        <span class="nav-badge" id="nb-prime">0</span>
      </div>
      <div class="nav-section">ANALYTICS</div>
      <div class="nav-item" onclick="nav('ml',this)">
        <span class="nav-icon">⬡</span> ML PERFORMANCE
      </div>
      <div class="nav-item" onclick="nav('intel',this)">
        <span class="nav-icon">◬</span> INTEL
      </div>
      <div class="nav-item" onclick="nav('charts',this)">
        <span class="nav-icon">▲</span> CHARTS
      </div>
    </nav>
    <div class="sidebar-footer">
      <div>PINEY SNIPER v5.0</div>
      <div style="margin-top:2px;color:var(--green);font-size:8px" id="sb-alerts">-- alerts today</div>
      <div class="uptime-bar"><div class="uptime-fill" id="uptime-fill"></div></div>
    </div>
  </aside>

  <!-- MAIN -->
  <div class="main">

    <!-- TOP BAR -->
    <div class="topbar">
      <div class="topbar-left">
        <button class="hamburger" onclick="toggleSidebar()">☰</button>
        <div class="page-title" id="page-title">// OVERVIEW</div>
      </div>
      <div class="topbar-right">
        <div class="live-dot"></div>
        <div class="topbar-stat">PAPER WR <span id="tb-paper-wr">--%</span></div>
        <!-- prime disabled -->
        <div class="topbar-stat">ML <span id="tb-ml">--</span></div>
      </div>
    </div>

    <!-- TICKER -->
    <div class="ticker-wrap">
      <div class="ticker-track" id="ticker">
        <span class="ticker-item">SCANNER <span>ACTIVE</span></span>
        <span class="ticker-item">LOADING DATA...</span>
      </div>
    </div>

    <!-- CONTENT -->
    <div class="content">

      <!-- OVERVIEW -->
      <div class="panel active" id="panel-overview">
        <div class="stat-row stat-row-4" id="ov-stats"></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px">
          <div>
            <div class="section-hdr">// SNIPER PERFORMANCE</div>
            <div class="stat-row stat-row-2" id="ov-sniper"></div>
          </div>
          <div>
            <div class="section-hdr">// PAPER PERFORMANCE</div>
            <div class="stat-row stat-row-2" id="ov-paper"></div>
          </div>
        </div>
        <div class="section-hdr">// RECENT ACTIVITY <span class="section-hdr-right">auto-refresh 15s</span></div>
        <div class="activity-panel" id="ov-activity">
          <div class="empty"><div class="empty-icon">◈</div>Loading activity...</div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div>
            <div class="section-hdr">// PRIME OPEN</div>
            <div id="ov-prime-open"></div>
          </div>
          <div>
            <div class="section-hdr">// ML SIGNALS TODAY</div>
            <div id="ov-ml-signals"></div>
          </div>
        </div>
      </div>

      <!-- OPEN SNIPER -->
      <div class="panel" id="panel-open">
        <div class="section-hdr">// OPEN SNIPER POSITIONS</div>
        <div class="trade-list" id="open-list"></div>
      </div>

      <!-- CLOSED SNIPER -->
      <div class="panel" id="panel-closed">
        <div class="stat-row stat-row-4" id="closed-stats"></div>
        <div class="section-hdr">// CLOSED TRADES <span class="section-hdr-right">last 50</span></div>
        <div class="trade-list" id="closed-list"></div>
      </div>

      <!-- PAPER -->
      <div class="panel" id="panel-paper">
        <div class="stat-row stat-row-4" id="paper-stats"></div>
        <div id="paper-extra"></div>
        <div class="section-hdr">// PAPER OPEN <span class="section-hdr-right" id="paper-open-count"></span></div>
        <div class="trade-list" id="paper-open-list"></div>
        <div class="section-hdr">// PAPER CLOSED <span class="section-hdr-right">last 50</span></div>
        <div class="trade-list" id="paper-closed-list"></div>
      </div>

      <!-- PRIME -->
      <div class="panel" id="panel-prime">
        <div class="stat-row stat-row-4" id="prime-stats"></div>
        <div class="section-hdr">// PRIME OPEN — SMART MONEY TRACKER</div>
        <div class="trade-list" id="prime-open-list"></div>
        <div class="section-hdr">// PRIME CLOSED <span class="section-hdr-right">last 50</span></div>
        <div class="trade-list" id="prime-closed-list"></div>
      </div>

      <!-- ML PERFORMANCE -->
      <div class="panel" id="panel-ml">
        <div class="stat-row stat-row-3" id="ml-overview-stats"></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div>
            <div class="section-hdr">// SIGNAL DISTRIBUTION</div>
            <div id="ml-signals"></div>
          </div>
          <div>
            <div class="section-hdr">// FILTER BY MARKET CAP</div>
            <div id="ml-mc-tiers"></div>
          </div>
        </div>
        <div class="section-hdr" style="margin-top:8px">// RECENT PREDICTIONS</div>
        <div class="trade-list" id="ml-recent-list"></div>
      </div>

      <!-- INTEL -->
      <div class="panel" id="panel-intel">
        <div class="intel-grid" id="intel-grid">
          <div class="intel-card">
            <div class="intel-card-title">◎ MARKET REGIME</div>
            <div id="intel-regime"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">⏱ SESSION TRACKER</div>
            <div id="intel-session"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">⚡ L1 PREDICTOR</div>
            <div id="intel-l1"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">◬ DEVELOPER REPUTATION</div>
            <div id="intel-dev"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">⬡ WASH TRADE DETECTOR</div>
            <div id="intel-wash"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">★ SMART MONEY WALLETS</div>
            <div id="intel-wallets"></div>
          </div>
          <div class="intel-card">
            <div class="intel-card-title">◈ FLAGGED DEPLOYERS</div>
            <div id="intel-ruggers"></div>
          </div>
        </div>
      </div>

      <!-- CHARTS -->
      <div class="panel" id="panel-charts">
        <div class="chart-grid">
          <div class="chart-card">
            <div class="chart-title">// WIN/LOSS RATIO — PAPER TRADES</div>
            <div class="chart-wrap"><canvas id="chart-winloss"></canvas></div>
          </div>
          <div class="chart-card">
            <div class="chart-title">// DAILY TRADE VOLUME</div>
            <div class="chart-wrap"><canvas id="chart-volume"></canvas></div>
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-title">// DAILY PNL — SNIPER</div>
          <div class="chart-wrap" style="height:220px"><canvas id="chart-pnl"></canvas></div>
        </div>
      </div>

    </div><!-- /content -->
  </div><!-- /main -->
</div><!-- /layout -->

<div class="toast" id="toast"></div>

<script>
// ── MATRIX ──
const canvas=document.getElementById('matrix-canvas');
const ctx=canvas.getContext('2d');
const chars='01アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホ◈◉▣★◬⬡▲';
let drops=[];
function initMatrix(){
  canvas.width=window.innerWidth;
  canvas.height=window.innerHeight;
  const cols=Math.floor(canvas.width/16);
  drops=Array(cols).fill(1).map(()=>Math.random()*canvas.height/14);
}
function drawMatrix(){
  ctx.fillStyle='rgba(0,0,0,0.04)';
  ctx.fillRect(0,0,canvas.width,canvas.height);
  drops.forEach((y,i)=>{
    const bright=Math.random()>0.97;
    ctx.fillStyle=bright?'#88ff88':'#00ff41';
    ctx.font=(bright?'bold ':'')+'13px JetBrains Mono';
    ctx.fillText(chars[Math.floor(Math.random()*chars.length)],i*16,y*14);
    if(y*14>canvas.height&&Math.random()>0.975)drops[i]=0;
    drops[i]++;
  });
}
initMatrix();
window.addEventListener('resize',initMatrix);
setInterval(drawMatrix,55);

// ── HELPERS ──
function fmt(n,d=2){return n!=null&&n!==''?Number(n).toFixed(d):'--';}
function fmtPct(n){if(n==null)return'--';const v=Number(n);return(v>=0?'+':'')+v.toFixed(1)+'%';}
function timeSince(ts){
  if(!ts)return'--';
  const diff=(Date.now()-new Date(ts.includes('Z')?ts:ts+'Z').getTime())/1000;
  if(diff<60)return Math.floor(diff)+'s';
  if(diff<3600)return Math.floor(diff/60)+'m';
  if(diff<86400)return Math.floor(diff/3600)+'h';
  return Math.floor(diff/86400)+'d';
}
function showToast(msg,isError=false){
  const t=document.getElementById('toast');
  t.textContent=msg; t.className='toast show'+(isError?' error':'');
  setTimeout(()=>t.className='toast',3500);
}
function tierBadge(tier){
  if(!tier)return'';
  const cls=tier==='ELITE'?'badge-elite':'badge-high';
  return`<span class="badge ${cls}">${tier}</span>`;
}
function typeBadge(type){
  if(!type)return'';
  const cls=type==='graduation'?'badge-grad':'badge-momentum';
  return`<span class="badge ${cls}">${type.toUpperCase()}</span>`;
}
function signalBadge(sig){
  if(!sig)return'';
  if(sig.includes('BUY'))return`<span class="badge badge-buy">${sig}</span>`;
  if(sig.includes('AVOID'))return`<span class="badge badge-avoid">${sig}</span>`;
  return`<span class="badge badge-neutral">${sig}</span>`;
}
function levelDots(t,max=5){
  let h='<div class="levels">';
  for(let i=1;i<=max;i++){
    const hit=t['level'+i+'_hit'];
    const cls=hit?(i>=4?'hit l4':i===3?'hit l3':'hit'):'';
    h+=`<div class="lvl ${cls}" title="L${i}"></div>`;
  }
  return h+'</div>';
}
function statCard(label,val,sub='',cls=''){
  return`<div class="stat-card">
    <div class="stat-label">${label}</div>
    <div class="stat-val ${cls}">${val}</div>
    ${sub?`<div class="stat-sub">${sub}</div>`:''}
  </div>`;
}
function roiClass(v){return v>0?'pos':v<0?'neg':'neutral';}

// ── NAVIGATION ──
let currentPanel='overview';
const pageTitles={
  overview:'// OVERVIEW',open:'// OPEN POSITIONS',closed:'// CLOSED TRADES',
  paper:'// PAPER TRADES',prime:'// PRIME TRADES',
  ml:'// ML PERFORMANCE',intel:'// INTEL',charts:'// CHARTS'
};
function nav(name,el){
  document.querySelectorAll('.nav-item').forEach(n=>n.classList.remove('active'));
  if(el)el.classList.add('active');
  document.querySelectorAll('.panel').forEach(p=>p.classList.remove('active'));
  document.getElementById('panel-'+name).classList.add('active');
  document.getElementById('page-title').textContent=pageTitles[name]||'//';
  currentPanel=name;
  closeSidebar();
  loadPanel(name);
}
function toggleSidebar(){
  document.getElementById('sidebar').classList.toggle('open');
  document.getElementById('overlay').classList.toggle('show');
}
function closeSidebar(){
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('overlay').classList.remove('show');
}

// ── DATA LOADERS ──
function loadPanel(name){
  if(name==='overview')loadOverview();
  else if(name==='open')loadOpen();
  else if(name==='closed')loadClosed();
  else if(name==='paper')loadPaper();
  else if(name==='prime')loadPrime();
  else if(name==='ml')loadML();
  else if(name==='intel')loadIntel();
  else if(name==='charts')loadCharts();
}

async function api(url){
  try{const r=await fetch(url);return await r.json();}
  catch(e){return null;}
}

// ── OVERVIEW ──
async function loadOverview(){
  const [sStats,pStats,prStats,mlData,pOpen,prOpen,pClosed,scanner] = await Promise.all([
    api('/api/trades/stats'), api('/api/paper/stats'), Promise.resolve({}),
    api('/api/ml/stats'), api('/api/paper/open'), Promise.resolve([]), api('/api/paper/closed'),
    api('/api/scanner/stats')
  ]);

  // Top stat cards
  const sWr=sStats&&sStats.total?(sStats.wins/sStats.total*100).toFixed(1):0;
  const pWr=pStats&&pStats.total?(pStats.wins/pStats.total*100).toFixed(1):0;
  const prWr=prStats&&prStats.total?(prStats.wins/prStats.total*100).toFixed(1):0;
  document.getElementById('ov-stats').innerHTML=
    statCard('SNIPER PNL',`$${fmt(sStats?.total_pnl||0)}`,`${sStats?.total||0} trades | ${sWr}% WR`,Number(sStats?.total_pnl)>=0?'':'red')+
    statCard('PAPER WR',`${pWr}%`,`${pStats?.total||0} closed trades`)+
    // prime disabled
    statCard('ML TRAINING',mlData?.training_samples||0,`${mlData?.total_predictions||0} predictions made`);

  // Update topbar
  document.getElementById('tb-paper-wr').textContent=pWr+'%';
    // prime disabled
  if(mlData?.signals){
    const buy=mlData.signals.find(s=>s.signal?.includes('BUY'));
    document.getElementById('tb-ml').textContent=buy?`${buy.count} BUY`:'NO BUY';
  }

  // Sniper mini stats
  document.getElementById('ov-sniper').innerHTML=
    statCard('BEST TRADE',fmtPct(sStats?.best_roi),'','') +
    statCard('AVG ROI',fmtPct(sStats?.avg_roi),'','');

  // Paper mini stats
  document.getElementById('ov-paper').innerHTML=
    statCard('BEST TRADE',fmtPct(pStats?.best_roi),'','') +
    statCard('AVG ROI',fmtPct(pStats?.avg_roi),'','');

  // Activity feed from recent closed paper trades
  // pClosed already fetched above as part of overview load
  let feedHtml='';
  if(pClosed&&pClosed.length){
    pClosed.slice(0,12).forEach(t=>{
      const roi=Number(t.roi_pct||0);
      const dc=roi>0?'green':roi<-20?'red':'amber';
      feedHtml+=`<div class="feed-item">
        <span class="feed-time">${timeSince(t.closed_at)}</span>
        <div class="feed-dot ${dc}"></div>
        <span class="feed-text"><strong>${t.symbol}</strong> ${typeBadge(t.token_type)} closed ${fmtPct(roi)} via ${t.exit_reason||'--'}</span>
      </div>`;
    });
  } else feedHtml='<div class="empty"><div class="empty-icon">◈</div>No recent activity</div>';
  document.getElementById('ov-activity').innerHTML=feedHtml;

  // Prime open positions
  let prHtml='';
  if(prOpen&&prOpen.length){
    prOpen.forEach(t=>{
      const roi=Number(t.roi_pct||0);
      prHtml+=`<div class="trade-card open-pos">
        <div style="flex:1">
          <div class="trade-sym">${t.symbol} ${tierBadge(t.smart_money_tier)}</div>
          <div class="trade-meta">score <span>${t.score}</span>${levelDots(t,5)}</div>
        </div>
        <div class="trade-roi ${roiClass(roi)}">${fmtPct(roi)}</div>
      </div>`;
    });
  } else prHtml='<div class="empty" style="padding:16px"><div class="empty-icon">★</div>No open prime positions</div>';
  document.getElementById('ov-prime-open').innerHTML=prHtml;

  // ML signal breakdown
  let mlHtml='';
  if(mlData?.signals){
    const total=mlData.signals.reduce((a,b)=>a+b.count,0);
    mlData.signals.forEach(s=>{
      const pct=total?(s.count/total*100).toFixed(0):0;
      const wr=s.resolved?(s.wins/s.resolved*100).toFixed(0):0;
      const fc=s.signal?.includes('BUY')?'buy':s.signal?.includes('AVOID')?'avoid':'neutral';
      mlHtml+=`<div class="signal-bar">
        <div class="signal-label">
          <span style="color:var(--text)">${s.signal}</span>
          <span style="color:var(--text-dim)">${s.count} (${pct}%) · WR ${wr}%</span>
        </div>
        <div class="signal-track"><div class="signal-fill ${fc}" style="width:${pct}%"></div></div>
      </div>`;
    });
  }
  document.getElementById('ov-ml-signals').innerHTML=mlHtml||'<div class="empty" style="padding:16px">Loading...</div>';

  // Update sidebar badges
  document.getElementById('nb-open').textContent=sStats?.open_count||0;
  document.getElementById('nb-paper').textContent=pOpen?.length||0;
  document.getElementById('nb-prime').textContent=prOpen?.length||0;
  document.getElementById('sb-alerts').textContent=`${scanner?.alerts_today||0} alerts today`;
  document.getElementById('sb-updated').textContent=new Date().toLocaleTimeString('en',{hour:'2-digit',minute:'2-digit'});

  // Ticker
  buildTicker(sStats,pStats,prStats,mlData,prOpen);
}

function buildTicker(s,p,pr,ml,prOpen){
  const items=[];
  if(s)items.push(`SNIPER PNL <span class="${Number(s.total_pnl)>=0?'':'red'}">$${fmt(s.total_pnl)}</span>`);
  if(p)items.push(`PAPER WR <span>${(p.wins/p.total*100||0).toFixed(1)}%</span>`);
    // prime disabled
  if(ml)items.push(`ML PREDICTIONS <span>${ml.total_predictions}</span>`);
  if(prOpen){
    prOpen.forEach(t=>{
      const roi=Number(t.roi_pct||0);
      items.push(`${t.symbol} <span class="${roi>=0?'':'red'}">${fmtPct(roi)}</span>`);
    });
  }
  // Duplicate for seamless scroll
  const all=[...items,...items];
  document.getElementById('ticker').innerHTML=all.map(i=>`<span class="ticker-item">${i}</span>`).join('');
}

// ── OPEN POSITIONS ──
async function loadOpen(){
  const rows=await api('/api/trades/open');
  const el=document.getElementById('open-list');
  if(!rows||!rows.length){
    el.innerHTML='<div class="empty"><div class="empty-icon">◉</div>No open sniper positions</div>';
    return;
  }
  el.innerHTML=rows.map(t=>`
    <div class="trade-card open-pos">
      <div style="flex:1">
        <div class="trade-sym">${t.symbol} ${tierBadge(t.smart_money_tier)} ${typeBadge(t.token_type)}</div>
        <div class="trade-meta">score <span>${t.score}</span> · MC <span>$${Number(t.entry_mc||0).toLocaleString()}</span> · opened <span>${timeSince(t.opened_at)}</span></div>
        <div class="trade-meta" style="margin-top:3px">
          <a href="https://dexscreener.com/solana/${t.token_address}" target="_blank" style="color:var(--green);text-decoration:none;font-size:9px">DEX ↗</a>
        </div>
      </div>
      <div style="text-align:right">
        <div class="trade-roi neutral">OPEN</div>
        <div style="font-size:9px;color:var(--text-dim);margin-top:3px">$${fmt(t.position_size_usd)} pos</div>
      </div>
    </div>`).join('');
}

// ── CLOSED ──
async function loadClosed(){
  const [stats,rows]=await Promise.all([api('/api/trades/stats'),api('/api/trades/closed')]);
  const wr=stats&&stats.total?(stats.wins/stats.total*100).toFixed(1):0;
  document.getElementById('closed-stats').innerHTML=
    statCard('TOTAL TRADES',stats?.total||0,'sniper only')+
    statCard('WIN RATE',wr+'%',`${stats?.wins||0}W / ${stats?.losses||0}L`)+
    statCard('TOTAL PNL',`$${fmt(stats?.total_pnl||0)}`,'',(stats?.total_pnl||0)>=0?'':'red')+
    statCard('BEST TRADE',fmtPct(stats?.best_roi),'');
  const el=document.getElementById('closed-list');
  if(!rows||!rows.length){el.innerHTML='<div class="empty"><div class="empty-icon">◎</div>No closed trades</div>';return;}
  el.innerHTML=rows.map(t=>{
    const roi=Number(t.roi_pct||0);
    return`<div class="trade-card ${roi>0?'win':'loss'}">
      <div style="flex:1">
        <div class="trade-sym">${t.symbol} ${typeBadge(t.token_type)}</div>
        <div class="trade-meta">score <span>${t.score}</span> · ${t.exit_reason||'--'} · <span>${timeSince(t.closed_at)}</span></div>
      </div>
      <div style="text-align:right">
        <div class="trade-roi ${roiClass(roi)}">${fmtPct(roi)}</div>
        <div style="font-size:9px;color:var(--text-dim)">$${fmt(t.profit_usd)}</div>
      </div>
    </div>`;
  }).join('');
}

// ── PAPER ──
async function loadPaper(){
  const [stats,open,closed]=await Promise.all([api('/api/paper/stats'),api('/api/paper/open'),api('/api/paper/closed')]);
  const wr=stats&&stats.total?(stats.wins/stats.total*100).toFixed(1):0;
  const l1=stats?.l1_era;
  const l1wr=l1&&l1.total?(l1.wins/l1.total*100).toFixed(1):0;
  document.getElementById('paper-stats').innerHTML=
    statCard('ALL TIME',stats?.total||0,`WR ${wr}%`)+
    statCard('L1 ERA 48H',l1?.total||0,`WR ${l1wr}% · avg ${l1?.avg_roi||0}%`,Number(l1wr)>=40?'green':'amber')+
    statCard('L1 ERA PNL',`$${fmt(l1?.total_pnl||0)}`,'last 48hrs',Number(l1?.total_pnl||0)>=0?'':'red')+
    statCard('BEST',fmtPct(stats?.best_roi),'');
  // Early exit summary
  const ee=stats?.early_exits;
  const byType=stats?.by_type||[];
  let extraHtml='';
  if(ee&&ee.total){
    extraHtml+=`<div style="font-size:9px;color:var(--text-dim);margin:12px 0 4px;letter-spacing:1px">EARLY EXITS (48H)</div>
    <div class="intel-row"><span class="intel-key">COUNT</span><span class="intel-val amber">${ee.total} exits</span></div>
    <div class="intel-row"><span class="intel-key">AVG ROI</span><span class="intel-val ${ee.avg_roi>-20?'amber':'red'}">${ee.avg_roi}%</span></div>`;
  }
  if(byType.length){
    extraHtml+=`<div style="font-size:9px;color:var(--text-dim);margin:12px 0 4px;letter-spacing:1px">BY TYPE (48H)</div>`;
    byType.forEach(t=>{
      const twr=t.n?(t.wins/t.n*100).toFixed(0):0;
      const cls=twr>=50?'green':twr>=35?'amber':'red';
      extraHtml+=`<div class="intel-row"><span class="intel-key">${t.token_type||'?'}</span><span class="intel-val ${cls}">${twr}%WR · ${t.avg_roi>0?'+':''}${t.avg_roi}% · n:${t.n}</span></div>`;
    });
  }
  document.getElementById('paper-extra').innerHTML=extraHtml?`<div style="padding:0 16px 12px">${extraHtml}</div>`:'';
  document.getElementById('paper-open-count').textContent=open?.length+' positions';
  const renderTrade=(t,isOpen)=>{
    const roi=Number(t.roi_pct||0);
    return`<div class="trade-card ${isOpen?'open-pos':roi>0?'win':'loss'}">
      <div style="flex:1">
        <div class="trade-sym">${t.symbol} ${typeBadge(t.token_type)}</div>
        <div class="trade-meta">score <span>${t.score}</span> · <span>${timeSince(isOpen?t.opened_at:t.closed_at)}</span></div>
        ${levelDots(t,4)}
      </div>
      <div style="text-align:right">
        <div class="trade-roi ${isOpen&&roi===0?'neutral':roiClass(roi)}">${fmtPct(roi)}</div>
        <div style="font-size:9px;color:var(--text-dim)">$${fmt(t.total_pnl_usd)}</div>
      </div>
    </div>`;
  };
  document.getElementById('paper-open-list').innerHTML=open&&open.length?open.map(t=>renderTrade(t,true)).join(''):'<div class="empty" style="padding:16px"><div class="empty-icon">▣</div>No open paper positions</div>';
  document.getElementById('paper-closed-list').innerHTML=closed&&closed.length?closed.map(t=>renderTrade(t,false)).join(''):'<div class="empty"><div class="empty-icon">▣</div>No closed paper trades</div>';
}

// ── PRIME ──
async function loadPrime(){
  const [stats,open,closed]=await Promise.all([Promise.resolve({}),api('/api/prime/open'),api('/api/prime/closed')]);
  const wr=stats&&stats.total?(stats.wins/stats.total*100).toFixed(1):0;
  document.getElementById('prime-stats').innerHTML=
    statCard('CLOSED',stats?.total||0,`WR ${wr}%`,'blue')+
    statCard('WIN RATE',wr+'%',`${stats?.wins||0}W / ${stats?.losses||0}L`)+
    statCard('OPEN',stats?.open_count||0,`$${fmt(stats?.open_pnl||0)} unrealized`,'amber')+
    statCard('BEST',fmtPct(stats?.best_roi),'');
  const renderPrime=(t,isOpen)=>{
    const roi=Number(t.roi_pct||0);
    const locked=Number(t.locked_pct||0);
    return`<div class="trade-card ${isOpen?'open-pos':roi>0?'win':'loss'}">
      <div style="flex:1">
        <div class="trade-sym">${t.symbol} ${tierBadge(t.smart_money_tier)} ${typeBadge(t.token_type)}</div>
        <div class="trade-meta">score <span>${t.score}</span> · ${isOpen?'open':'closed'} <span>${timeSince(isOpen?t.opened_at:t.closed_at)}</span></div>
        ${levelDots(t,5)}
        ${locked>0?`<div class="trade-meta" style="margin-top:3px">locked <span class="pos">${locked.toFixed(0)}%</span> ($${fmt(t.locked_pnl_usd)})</div>`:''}
      </div>
      <div style="text-align:right">
        <div class="trade-roi ${roiClass(roi)}">${fmtPct(roi)}</div>
        <div style="font-size:9px;color:var(--text-dim)">${t.exit_reason||''}</div>
      </div>
    </div>`;
  };
  document.getElementById('prime-open-list').innerHTML=open&&open.length?open.map(t=>renderPrime(t,true)).join(''):'<div class="empty" style="padding:16px"><div class="empty-icon">★</div>No open prime positions</div>';
  document.getElementById('prime-closed-list').innerHTML=closed&&closed.length?closed.map(t=>renderPrime(t,false)).join(''):'<div class="empty"><div class="empty-icon">★</div>No closed prime trades</div>';
}

// ── ML PERFORMANCE ──
async function loadML(){
  const [mlData,filterData]=await Promise.all([api('/api/ml/stats'),api('/api/filter/stats')]);
  const resolved=mlData?.resolved||0;
  const overallWr=mlData?.overall_wr||0;
  const wrCls=overallWr>=50?'green':overallWr>=35?'amber':'red';
  document.getElementById('ml-overview-stats').innerHTML=
    statCard('L1 PREDICTIONS',mlData?.total_predictions||0,'total seen')+
    statCard('TRAINING SAMPLES',mlData?.training_samples||0,`${mlData?.paper_samples||0} paper + ${mlData?.shadow_samples||0} shadow`)+
    statCard('BUY SIGNAL WR',overallWr+'%',resolved+' resolved',wrCls)+
    statCard('THRESHOLDS','40/50%','BUY / STRONG BUY','amber');
  // Signal distribution
  let sigHtml='';
  if(mlData?.signals){
    const total=mlData.signals.reduce((a,b)=>a+b.count,0);
    mlData.signals.forEach(s=>{
      const pct=total?(s.count/total*100).toFixed(0):0;
      const wr=s.resolved?(s.wins/s.resolved*100).toFixed(0):0;
      const wrCls2=wr>=50?'green':wr>=30?'amber':'red';
      const fc=s.signal?.includes('BUY')?'buy':s.signal?.includes('AVOID')?'avoid':'neutral';
      sigHtml+=`<div class="signal-bar">
        <div class="signal-label">
          <span>${signalBadge(s.signal)}</span>
          <span style="color:var(--text-dim)">${s.count} seen · <span class="${wrCls2}">${wr}%WR</span> (${s.resolved||0} resolved) · avg ${s.avg_prob||0}%</span>
        </div>
        <div class="signal-track"><div class="signal-fill ${fc}" style="width:${pct}%"></div></div>
      </div>`;
    });
  }
  document.getElementById('ml-signals').innerHTML=sigHtml;
  // MC tiers
  let tierHtml='';
  if(filterData?.mc_tiers){
    filterData.mc_tiers.forEach(t=>{
      const wr=t.trades?(t.wins/t.trades*100).toFixed(0):0;
      const roiCls=Number(t.avg_roi)>0?'green':Number(t.avg_roi)<-10?'red':'amber';
      tierHtml+=`<div class="intel-row">
        <span class="intel-key">${t.tier}</span>
        <span class="intel-val ${roiCls}">${t.trades}T · ${wr}%WR · ${fmtPct(t.avg_roi)}</span>
      </div>`;
    });
  }
  document.getElementById('ml-mc-tiers').innerHTML=`<div style="background:var(--card);border:1px solid var(--border);border-radius:3px;padding:12px">${tierHtml}</div>`;
  // Recent predictions
  const el=document.getElementById('ml-recent-list');
  if(mlData?.recent&&mlData.recent.length){
    el.innerHTML=mlData.recent.map(p=>{
      const roi=p.roi_pct!=null?fmtPct(p.roi_pct):'pending';
      const oc=p.roi_pct>0?'pos':p.roi_pct<0?'neg':'neutral';
      const isBuy=p.signal?.includes('BUY');
      return`<div class="trade-card ${isBuy?'':'loss'}">
        <div style="flex:1">
          <div class="trade-sym">${p.symbol||'?'} ${signalBadge(p.signal)}</div>
          <div class="trade-meta">L1 <span>${p.win_pct||0}%</span> · ${p.token_type||'?'} · <span>${timeSince(p.predicted_at)}</span></div>
        </div>
        <div class="trade-roi ${p.roi_pct!=null?oc:'neutral'}">${roi}</div>
      </div>`;
    }).join('');
  } else {
    el.innerHTML='<div class="empty"><div class="empty-icon">⬡</div>No predictions yet</div>';
  }
}
// ── INTEL ──
async function loadIntel(){
  const [devData,washData,walletData,regimeData,sessionData,l1Data]=await Promise.all([
    api('/api/developer/stats'), api('/api/wash/stats'), api('/api/wallets/stats'),
    api('/api/regime/stats'), api('/api/session/stats'), api('/api/l1/stats')
  ]);

  // MARKET REGIME
  const r=regimeData?.current;
  const regCols={BULL:'green',BEAR:'red',SIDEWAYS:'amber',VOLATILE:'amber'};
  let regHtml=r?`
    <div class="intel-row"><span class="intel-key">REGIME</span><span class="intel-val ${regCols[r.regime]||''}" style="font-size:14px;font-weight:700">${r.regime||'--'}</span></div>
    <div class="intel-row"><span class="intel-key">SIGNAL</span><span class="intel-val ${regCols[r.regime]||''}">${r.signal||'--'}</span></div>
    <div class="intel-row"><span class="intel-key">SOL 1H</span><span class="intel-val ${r.sol_change_1h>=0?'green':'red'}">${r.sol_change_1h>=0?'+':''}${(r.sol_change_1h||0).toFixed(2)}%</span></div>
    <div class="intel-row"><span class="intel-key">BTC 1H</span><span class="intel-val ${r.btc_change_1h>=0?'green':'red'}">${r.btc_change_1h>=0?'+':''}${(r.btc_change_1h||0).toFixed(2)}%</span></div>
    <div class="intel-row"><span class="intel-key">UPDATED</span><span class="intel-val">${timeSince(r.recorded_at)} ago</span></div>
  `:'<div class="intel-row"><span class="intel-key">No data yet</span><span class="intel-val">--</span></div>';
  if(regimeData?.history_24h?.length){
    regHtml+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">24H DISTRIBUTION</div>';
    regimeData.history_24h.forEach(h=>{
      regHtml+=`<div class="intel-row"><span class="intel-key">${h.regime}</span><span class="intel-val ${regCols[h.regime]||''}">${h.count} readings</span></div>`;
    });
  }
  document.getElementById('intel-regime').innerHTML=regHtml;

  // SESSION TRACKER
  const s=sessionData?.current;
  const sigCols={HOT:'green',COLD:'red',NORMAL:'amber',THIN:''};
  let sesHtml=s?`
    <div class="intel-row"><span class="intel-key">SESSION</span><span class="intel-val green" style="font-size:14px;font-weight:700">${s.session_name||'--'}</span></div>
    <div class="intel-row"><span class="intel-key">SIGNAL</span><span class="intel-val ${sigCols[s.signal]||''}" style="font-weight:700">${s.signal||'--'}</span></div>
    <div class="intel-row"><span class="intel-key">TODAY WR</span><span class="intel-val ${(s.win_rate||0)>=(s.baseline_wr||0)?'green':'red'}">${(s.win_rate||0).toFixed(1)}%</span></div>
    <div class="intel-row"><span class="intel-key">BASELINE</span><span class="intel-val amber">${(s.baseline_wr||0).toFixed(1)}%</span></div>
    <div class="intel-row"><span class="intel-key">TRADES TODAY</span><span class="intel-val">${s.trades_today||0}</span></div>
  `:'<div class="intel-row"><span class="intel-key">No data yet</span><span class="intel-val">--</span></div>';
  if(sessionData?.sessions_7d?.length){
    sesHtml+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">7D SESSION WR</div>';
    sessionData.sessions_7d.forEach(ss=>{
      const diff=ss.avg_wr-ss.baseline;
      sesHtml+=`<div class="intel-row"><span class="intel-key">${ss.session_name}</span><span class="intel-val ${diff>=0?'green':'red'}">${ss.avg_wr}% <span style="font-size:9px;opacity:0.6">base:${ss.baseline}%</span></span></div>`;
    });
  }
  document.getElementById('intel-session').innerHTML=sesHtml;

  // L1 PREDICTOR
  let l1Html='';
  if(l1Data?.trained){
    l1Html=`
      <div class="intel-row"><span class="intel-key">STATUS</span><span class="intel-val green" style="font-weight:700">&#9679; ACTIVE</span></div>
      <div class="intel-row"><span class="intel-key">SAMPLES</span><span class="intel-val green">${l1Data.train_count||0}</span></div>
      <div class="intel-row"><span class="intel-key">PRECISION</span><span class="intel-val ${(l1Data.precision||0)>=70?'green':'amber'}">${l1Data.precision||0}%</span></div>
      <div class="intel-row"><span class="intel-key">BLOCKED 24H</span><span class="intel-val red">${l1Data.blocked_24h||0}</span></div>
      <div class="intel-row"><span class="intel-key">THRESHOLDS</span><span class="intel-val amber">BUY≥40% · SB≥50%</span></div>
    `;
    if(l1Data.signals_24h?.length){
      l1Html+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">24H SIGNALS</div>';
      l1Data.signals_24h.forEach(sig=>{
        const cls=sig.signal.includes('BUY')?'green':sig.signal.includes('AVOID')?'red':'amber';
        l1Html+=`<div class="intel-row"><span class="intel-key">${sig.signal}</span><span class="intel-val ${cls}">${sig.n}</span></div>`;
      });
    }
    if(l1Data.by_type?.length){
      l1Html+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">ACCURACY BY TYPE</div>';
      l1Data.by_type.forEach(t=>{
        const wr=t.n?(t.wins/t.n*100).toFixed(0):0;
        const cls=wr>=50?'green':wr>=35?'amber':'red';
        l1Html+=`<div class="intel-row"><span class="intel-key">${t.token_type||'?'}</span><span class="intel-val ${cls}">${wr}%WR · ${t.avg_roi>0?'+':''}${t.avg_roi}% avg · n:${t.n}</span></div>`;
      });
    }
    if(l1Data.prob_bands?.length){
      l1Html+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">ACCURACY BY CONFIDENCE</div>';
      l1Data.prob_bands.forEach(b=>{
        const cls=b.wr>=50?'green':b.wr>=35?'amber':'red';
        l1Html+=`<div class="intel-row"><span class="intel-key">${b.label}</span><span class="intel-val ${cls}">${b.wr}%WR · ${b.avg_roi>0?'+':''}${b.avg_roi}% · n:${b.n}</span></div>`;
      });
    }
    if(l1Data.top_features?.length){
      l1Html+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">TOP FEATURES</div>';
      l1Data.top_features.forEach(f=>{
        l1Html+=`<div class="intel-row"><span class="intel-key">${f.name}</span><span class="intel-val amber">${f.importance}%</span></div>`;
      });
    }
  } else {
    l1Html='<div class="intel-row"><span class="intel-key">STATUS</span><span class="intel-val amber">LOADING...</span></div>';
  }
  document.getElementById('intel-l1').innerHTML=l1Html;

  // Developer stats
  let devHtml=`
    <div class="intel-row"><span class="intel-key">DEPLOYERS TRACKED</span><span class="intel-val green">${devData?.total_deployers||0}</span></div>
    <div class="intel-row"><span class="intel-key">TRUSTED</span><span class="intel-val green">${devData?.trusted||0}</span></div>
    <div class="intel-row"><span class="intel-key">HIGH RISK</span><span class="intel-val amber">${devData?.high_risk||0}</span></div>
    <div class="intel-row"><span class="intel-key">SERIAL RUGGERS</span><span class="intel-val red">${devData?.serial_ruggers||0}</span></div>
  `;
  if(devData?.top_trusted&&devData.top_trusted.length){
    devHtml+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">TOP TRUSTED</div>';
    devData.top_trusted.forEach(d=>{
      devHtml+=`<div class="intel-row"><span class="intel-key">${d.deployer_wallet?.slice(0,12)}...</span><span class="intel-val green">${d.win_pct}%WR · ${d.win_count}W</span></div>`;
    });
  }
  document.getElementById('intel-dev').innerHTML=devHtml;

  // Wash trades
  const washHtml=`
    <div class="intel-row"><span class="intel-key">TOKENS CHECKED</span><span class="intel-val green">${washData?.total_checked||0}</span></div>
    <div class="intel-row"><span class="intel-key">WASH DETECTED</span><span class="intel-val ${washData?.wash_detected>0?'red':'green'}">${washData?.wash_detected||0}</span></div>
    <div class="intel-row"><span class="intel-key">CLEAN RATE</span><span class="intel-val green">${washData?.total_checked?((1-washData.wash_detected/washData.total_checked)*100).toFixed(0):100}%</span></div>
    ${washData?.recent?.length?'<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">RECENT CHECKS</div>'+
      washData.recent.slice(0,4).map(w=>`<div class="intel-row">
        <span class="intel-key">${w.token_address?.slice(0,10)}...</span>
        <span class="intel-val ${w.is_wash?'red':'green'}">${w.wash_pct?.toFixed(0)}% wash</span>
      </div>`).join(''):''}
  `;
  document.getElementById('intel-wash').innerHTML=washHtml;

  // Smart money wallets - tier breakdown
  let walletHtml=`<div class="intel-row"><span class="intel-key">TOTAL WALLETS SEEN</span><span class="intel-val">${walletData?.total_wallets||0}</span></div>`;
  const tierColors={ELITE:'blue',HIGH:'green',MODERATE:'amber',UNKNOWN:''};
  if(walletData?.tiers?.length){
    walletHtml+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">PAPER TRADES BY TIER</div>';
    walletData.tiers.forEach(t=>{
      const wr=t.total?(t.wins/t.total*100).toFixed(0):0;
      const cls=tierColors[t.tier]||'';
      walletHtml+=`<div class="intel-row">
        <span class="intel-key">${t.tier}</span>
        <span class="intel-val ${cls}">${t.total}T · ${wr}%WR · ${t.avg_roi>0?'+':''}${t.avg_roi}%</span>
      </div>`;
    });
  }
  if(walletData?.prime_tiers?.length){
    walletHtml+='<div style="font-size:9px;color:var(--text-dim);margin:8px 0 4px;letter-spacing:1px">PRIME TRADES BY TIER</div>';
    walletData.prime_tiers.forEach(t=>{
      const wr=t.total?(t.wins/t.total*100).toFixed(0):0;
      const cls=tierColors[t.tier]||'';
      walletHtml+=`<div class="intel-row">
        <span class="intel-key">${t.tier}</span>
        <span class="intel-val ${cls}">${t.total}T · ${wr}%WR</span>
      </div>`;
    });
  }
  document.getElementById('intel-wallets').innerHTML=walletHtml;

  // Flagged deployers
  let rugHtml='';
  if(devData?.top_ruggers?.length){
    devData.top_ruggers.forEach(d=>{
      rugHtml+=`<div class="intel-row">
        <span class="intel-key">${d.deployer_wallet?.slice(0,12)}...</span>
        <span class="intel-val red">${d.rug_count} rugs · ${d.rug_pct}%</span>
      </div>`;
    });
  } else {
    rugHtml='<div class="intel-row"><span class="intel-key">No flagged deployers yet</span><span class="intel-val green">✓</span></div>';
  }
  document.getElementById('intel-ruggers').innerHTML=rugHtml;
}

// ── CHARTS ──
let chartsLoaded=false;
let chartWL,chartVol,chartPnl;
async function loadCharts(){
  if(chartsLoaded)return;
  chartsLoaded=true;
  const [pStats,daily]=await Promise.all([api('/api/paper/stats'),api('/api/trades/daily')]);
  const gc={color:'rgba(0,255,65,0.7)',gridColor:'rgba(0,255,65,0.06)',font:{family:'JetBrains Mono',size:9}};

  if(pStats){
    chartWL=new Chart(document.getElementById('chart-winloss'),{
      type:'doughnut',
      data:{
        labels:['WINS','LOSSES'],
        datasets:[{data:[pStats.wins||0,pStats.losses||0],backgroundColor:['rgba(0,255,65,0.7)','rgba(255,59,59,0.6)'],borderColor:['#00ff41','#ff3b3b'],borderWidth:1}]
      },
      options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{labels:{color:'#b8ffb8',font:gc.font}}}}
    });
  }

  if(daily&&daily.length){
    const rev=[...daily].reverse();
    chartVol=new Chart(document.getElementById('chart-volume'),{
      type:'bar',
      data:{
        labels:rev.map(d=>d.date?.slice(5)),
        datasets:[{label:'Trades',data:rev.map(d=>d.trades),backgroundColor:'rgba(0,255,65,0.3)',borderColor:'#00ff41',borderWidth:1}]
      },
      options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{ticks:{color:gc.color,font:gc.font},grid:{color:gc.gridColor}},y:{ticks:{color:gc.color,font:gc.font},grid:{color:gc.gridColor}}}}
    });
    chartPnl=new Chart(document.getElementById('chart-pnl'),{
      type:'bar',
      data:{
        labels:rev.map(d=>d.date?.slice(5)),
        datasets:[{label:'PNL ($)',data:rev.map(d=>d.pnl||0),backgroundColor:rev.map(d=>(d.pnl||0)>=0?'rgba(0,255,65,0.4)':'rgba(255,59,59,0.4)'),borderColor:rev.map(d=>(d.pnl||0)>=0?'#00ff41':'#ff3b3b'),borderWidth:1}]
      },
      options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{ticks:{color:gc.color,font:gc.font},grid:{color:gc.gridColor}},y:{ticks:{color:gc.color,font:gc.font},grid:{color:gc.gridColor}}}}
    });
  }
}

// ── AUTO REFRESH ──
function loadAll(){ loadPanel(currentPanel); }
loadAll();
setInterval(loadAll,15000);
</script>
</body>
</html>'''


# ============================================
# NEW ENDPOINTS - Developer Graph, ML, Filters
# ============================================

@app.route("/api/developer/stats")
def api_developer_stats():
    total = db_one("SELECT COUNT(*) as c FROM token_deployers")
    ruggers = db_one("SELECT COUNT(*) as c FROM deployer_reputation WHERE risk_level='SERIAL_RUGGER'")
    trusted = db_one("SELECT COUNT(*) as c FROM deployer_reputation WHERE risk_level='TRUSTED'")
    high_risk = db_one("SELECT COUNT(*) as c FROM deployer_reputation WHERE risk_level='HIGH_RISK'")
    top_ruggers = db_query("""
        SELECT deployer_wallet, total_tokens, rug_count, 
               ROUND(rug_rate*100,0) as rug_pct, risk_level
        FROM deployer_reputation
        WHERE risk_level IN ('SERIAL_RUGGER','HIGH_RISK')
        ORDER BY rug_count DESC LIMIT 5
    """)
    top_trusted = db_query("""
        SELECT deployer_wallet, total_tokens, win_count,
               ROUND(win_rate*100,0) as win_pct, ROUND(avg_roi,1) as avg_roi
        FROM deployer_reputation
        WHERE risk_level='TRUSTED'
        ORDER BY win_rate DESC LIMIT 5
    """)
    return jsonify({
        "total_deployers": total.get("c", 0),
        "serial_ruggers": ruggers.get("c", 0),
        "trusted": trusted.get("c", 0),
        "high_risk": high_risk.get("c", 0),
        "top_ruggers": top_ruggers,
        "top_trusted": top_trusted
    })

@app.route("/api/ml/stats")
def api_ml_stats():
    # L1 predictor stats
    total = db_one("SELECT COUNT(*) as c FROM l1_predictions")
    signals = db_query("""
        SELECT l1.signal,
               COUNT(*) as count,
               SUM(CASE WHEN pt.roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               SUM(CASE WHEN pt.roi_pct IS NOT NULL THEN 1 ELSE 0 END) as resolved,
               ROUND(AVG(l1.l1_prob)*100,1) as avg_prob
        FROM l1_predictions l1
        LEFT JOIN paper_trades pt ON l1.token_address = pt.token_address
        AND pt.status = "closed"
        GROUP BY l1.signal ORDER BY count DESC
    """)
    recent = db_query("""
        SELECT l1.symbol, l1.signal,
               ROUND(l1.l1_prob*100,0) as win_pct,
               pt.roi_pct, pt.status,
               pt.token_type,
               l1.predicted_at
        FROM l1_predictions l1
        LEFT JOIN paper_trades pt ON l1.token_address = pt.token_address
        ORDER BY l1.predicted_at DESC LIMIT 15
    """)
    # Overall L1 accuracy on closed BUY signals
    accuracy = db_one("""
        SELECT COUNT(*) as total,
               SUM(CASE WHEN pt.roi_pct > 0 THEN 1 ELSE 0 END) as wins
        FROM l1_predictions l1
        JOIN paper_trades pt ON l1.token_address = pt.token_address
        WHERE l1.signal IN ("BUY","STRONG_BUY")
        AND pt.status = "closed"
    """)
    overall_wr = round(accuracy["wins"]/accuracy["total"]*100, 1) if accuracy and accuracy["total"] else 0
    # Training sample counts
    paper_samples = db_one("SELECT COUNT(*) as c FROM paper_trades WHERE status='closed'")
    shadow_samples = db_one("SELECT COUNT(*) as c FROM shadow_outcomes WHERE status='completed' AND entry_mc > 0")
    paper_count = paper_samples.get("c", 0) if paper_samples else 0
    shadow_count = shadow_samples.get("c", 0) if shadow_samples else 0

    return jsonify({
        "total_predictions": total.get("c", 0),
        "signals": signals,
        "recent": recent,
        "overall_wr": overall_wr,
        "resolved": accuracy["total"] if accuracy else 0,
        "training_samples": paper_count + shadow_count,
        "paper_samples": paper_count,
        "shadow_samples": shadow_count
    })

@app.route("/api/filter/stats")
def api_filter_stats():
    # Paper trades by MC tier
    mc_tiers = db_query("""
        SELECT 
            CASE
                WHEN entry_mc < 20000 THEN 'under $20k'
                WHEN entry_mc < 60000 THEN '$20k-60k'
                WHEN entry_mc < 160000 THEN '$60k-160k'
                WHEN entry_mc < 1000000 THEN 'dump zone'
                ELSE 'established $1M+'
            END as tier,
            COUNT(*) as trades,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            ROUND(AVG(roi_pct),1) as avg_roi
        FROM paper_trades WHERE status='closed' AND entry_mc > 0
        GROUP BY tier ORDER BY MIN(entry_mc)
    """)
    # By hour
    hours = db_query("""
        SELECT strftime('%H', opened_at) as hour,
               COUNT(*) as trades,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               ROUND(AVG(roi_pct),1) as avg_roi
        FROM paper_trades WHERE status='closed'
        GROUP BY hour ORDER BY avg_roi DESC
    """)
    # By exit reason
    exits = db_query("""
        SELECT exit_reason, COUNT(*) as trades,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               ROUND(AVG(roi_pct),1) as avg_roi
        FROM paper_trades WHERE status='closed'
        GROUP BY exit_reason ORDER BY trades DESC
    """)
    return jsonify({
        "mc_tiers": mc_tiers,
        "hours": hours,
        "exits": exits
    })

@app.route("/api/wallets/stats")
def api_wallet_stats():
    # Tier counts from paper + prime trades
    tiers = db_query("""
        SELECT smart_money_tier as tier, COUNT(DISTINCT token_address) as tokens,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
               COUNT(*) as total,
               ROUND(AVG(roi_pct),1) as avg_roi
        FROM paper_trades
        WHERE smart_money_tier != '' AND smart_money_tier IS NOT NULL
        GROUP BY smart_money_tier ORDER BY total DESC
    """)
    prime_tiers = db_query("""
        SELECT smart_money_tier as tier, COUNT(*) as total,
               SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins
        FROM prime_trades
        WHERE smart_money_tier != '' AND smart_money_tier IS NOT NULL
        GROUP BY smart_money_tier
    """)
    total_wallets = db_one("SELECT COUNT(*) as c FROM wallets")
    top_wallets = db_query("""
        SELECT address, times_seen, wins, losses,
               ROUND(CAST(wins AS FLOAT)/(wins+losses+0.001)*100,0) as win_pct,
               is_smart_money
        FROM wallets WHERE times_seen > 5
        ORDER BY times_seen DESC LIMIT 10
    """)
    return jsonify({
        "total_wallets": total_wallets.get("c", 0),
        "tiers": tiers,
        "prime_tiers": prime_tiers,
        "top_wallets": top_wallets
    })


@app.route("/api/regime/stats")
def api_regime_stats():
    current = db_one("""
        SELECT regime, session, sol_24h_change as sol_change_1h,
               btc_24h_change as btc_change_1h, logged_at as recorded_at,
               notes
        FROM market_regime_log ORDER BY logged_at DESC LIMIT 1
    """)
    history = db_query("""
        SELECT regime, COUNT(*) as count
        FROM market_regime_log
        WHERE logged_at >= datetime('now','-24 hours')
        GROUP BY regime ORDER BY count DESC
    """)
    return jsonify({"current": current, "history_24h": history})

@app.route("/api/session/stats")
def api_session_stats():
    current = db_one("""
        SELECT session as session_name, wr_today as win_rate,
               baseline_wr, signal, trades_today, logged_at as recorded_at
        FROM session_performance_log ORDER BY logged_at DESC LIMIT 1
    """)
    sessions = db_query("""
        SELECT session as session_name,
               ROUND(AVG(wr_today),1) as avg_wr,
               ROUND(AVG(baseline_wr),1) as baseline,
               COUNT(*) as samples
        FROM session_performance_log
        WHERE logged_at >= datetime('now','-7 days')
        GROUP BY session ORDER BY avg_wr DESC
    """)
    return jsonify({"current": current, "sessions_7d": sessions})

@app.route("/api/l1/stats")
def api_l1_stats():
    try:
        import pickle, os
        model_path = os.path.join(os.path.dirname(__file__), "ml_l1_model.pkl")
        if not os.path.exists(model_path):
            return jsonify({"trained": False})
        with open(model_path, "rb") as f:
            data = pickle.load(f)
        top_features = sorted(
            data.get("feature_importance", {}).items(),
            key=lambda x: -x[1]
        )[:5]
        recent = db_query("""
            SELECT signal, COUNT(*) as n FROM l1_predictions
            WHERE predicted_at >= datetime("now","-24 hours")
            GROUP BY signal ORDER BY n DESC
        """)
        blocked = db_one("""
            SELECT COUNT(*) as c FROM l1_predictions
            WHERE predicted_at >= datetime("now","-24 hours")
            AND signal IN ("STRONG_AVOID","AVOID","NEUTRAL")
        """)
        # L1 accuracy by token type
        by_type = db_query("""
            SELECT pt.token_type,
                   COUNT(*) as n,
                   SUM(CASE WHEN pt.roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                   ROUND(AVG(pt.roi_pct),1) as avg_roi
            FROM l1_predictions l1
            JOIN paper_trades pt ON l1.token_address = pt.token_address
            WHERE l1.signal IN ("BUY","STRONG_BUY")
            AND pt.status="closed"
            GROUP BY pt.token_type
        """)
        # L1 accuracy by prob band
        bands = []
        for lo, hi, label in [(0.40,0.50,"40-50%"),(0.50,0.65,"50-65%"),(0.65,1.0,"65%+")]:
            r = db_one("""
                SELECT COUNT(*) as n,
                       SUM(CASE WHEN pt.roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                       ROUND(AVG(pt.roi_pct),1) as avg_roi
                FROM l1_predictions l1
                JOIN paper_trades pt ON l1.token_address = pt.token_address
                WHERE l1.l1_prob >= ? AND l1.l1_prob < ?
                AND pt.status="closed"
            """, (lo, hi))
            if r and r.get("n"):
                wr = round(r["wins"]/r["n"]*100,0) if r["n"] else 0
                bands.append({"label": label, "n": r["n"], "wr": wr, "avg_roi": r["avg_roi"]})
        return jsonify({
            "trained": data.get("trained", False),
            "train_count": data.get("train_count", 0),
            "precision": round(data.get("precision", 0)*100, 1),
            "recall": round(data.get("recall", 0)*100, 1),
            "accuracy": round(data.get("accuracy", 0)*100, 1),
            "last_trained": data.get("last_trained", ""),
            "top_features": [{"name": n, "importance": round(v*100,1)} for n,v in top_features],
            "signals_24h": recent,
            "blocked_24h": blocked.get("c", 0) if blocked else 0,
            "by_type": by_type,
            "prob_bands": bands
        })
    except Exception as e:
        return jsonify({"trained": False, "error": str(e)})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
