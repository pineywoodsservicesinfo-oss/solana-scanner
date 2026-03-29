#============================================
#SOLANA SCANNER - RUG CLUSTER DETECTOR v2
#Relaxed to Prevent False Positives
#Post-mortem: Cluster triggered too often
#============================================
from datetime import datetime, timedelta

# Track recent losses in memory
recent_losses = []

#============================================
#SETTINGS - RELAXED FROM v1
#============================================
# Window extended from 30 to 60 minutes
# Prevents cluster triggering on normal variance
CLUSTER_WINDOW_MINUTES = 60     # Was 30

# Threshold raised from 3 to 5 losses
# Need more evidence before penalizing all trades
CLUSTER_THRESHOLD = 5           # Was 3

# Penalty reduced from 10 to 8 per loss
# Less aggressive scaling
CLUSTER_SCORE_PENALTY = 8       # Was 10

# Loss threshold tightened from -40% to -50%
# Only count catastrophic losses, not normal stop-outs
CLUSTER_LOSS_THRESHOLD = -50    # Was -40

#============================================
#RECORD LOSS
#Only record catastrophic losses (-50%+)
#============================================
def record_loss(symbol: str, roi: float):
    """Only record catastrophic losses (-50%+)"""
    global recent_losses
    
    if roi <= CLUSTER_LOSS_THRESHOLD:
        recent_losses.append({
            "symbol": symbol,
            "roi": roi,
            "time": datetime.now()
        })
        print(
            "CLUSTER LOSS RECORDED: " + symbol +
            " " + str(round(roi, 1)) + "% " +
            " | Total recent: " + str(len(get_recent_losses()))
        )

#============================================
#GET RECENT LOSSES
#Clean up old losses outside window
#============================================
def get_recent_losses() -> list:
    """Clean up old losses outside window"""
    global recent_losses
    
    cutoff = datetime.now() - timedelta(
        minutes=CLUSTER_WINDOW_MINUTES
    )
    recent_losses = [
        l for l in recent_losses
        if l["time"] > cutoff
    ]
    return recent_losses

#============================================
#IS CLUSTER ACTIVE
#============================================
def is_cluster_active() -> tuple:
    """Returns (is_active, count, symbols)"""
    losses = get_recent_losses()
    count = len(losses)
    
    if count >= CLUSTER_THRESHOLD:
        symbols = [l["symbol"] for l in losses]
        return True, count, symbols
    
    return False, count, []

#============================================
#GET THRESHOLD ADJUSTMENT
#More gradual scaling than v1
#============================================
def get_cluster_threshold_adjustment() -> int:
    """
    v2: More gradual scaling
    Was: 3 losses = +10, 4+ = +20/30
    Now: 5 losses = +8, 7+ = +16, 10+ = +24
    """
    is_active, count, symbols = is_cluster_active()
    
    if not is_active:
        return 0
    
    # More gradual than v1
    if count >= 10:
        return CLUSTER_SCORE_PENALTY * 3   # +24
    elif count >= 7:
        return CLUSTER_SCORE_PENALTY * 2   # +16
    else:
        return CLUSTER_SCORE_PENALTY       # +8

#============================================
#FORMAT CLUSTER STATUS
#============================================
def format_cluster_status() -> str:
    is_active, count, symbols = is_cluster_active()
    
    if not is_active:
        return "Cluster status: CLEAR (" + str(count) + " losses in window)"
    
    return (
        "CLUSTER ACTIVE: " + str(count) +
        " losses in " + str(CLUSTER_WINDOW_MINUTES) + " mins\n" +
        "Tokens: " + ", ".join(symbols) + "\n" +
        "Threshold raised by +" +
        str(get_cluster_threshold_adjustment())
    )

#============================================
#RESET CLUSTER (Manual Command)
#============================================
def reset_cluster():
    """Allow manual reset via Telegram command"""
    global recent_losses
    recent_losses = []
    print("Cluster reset manually")
    return "Cluster cleared"

#============================================
#STANDALONE TEST
#============================================
if __name__ == "__main__":
    print("Testing Rug Cluster v2...")
    print("")
    print("Settings:")
    print("  Window: " + str(CLUSTER_WINDOW_MINUTES) + " minutes")
    print("  Threshold: " + str(CLUSTER_THRESHOLD) + " losses")
    print("  Penalty: +" + str(CLUSTER_SCORE_PENALTY) + " per loss")
    print("  Loss threshold: " + str(CLUSTER_LOSS_THRESHOLD) + "%")
    print("")
    print("Current status: " + format_cluster_status())