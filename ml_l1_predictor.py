# ============================================
# PINEY SNIPER - L1 PREDICTOR
# Single focused question: Will this token hit 2x?
# Binary classification: L1_HIT vs NO_L1
# Replaces broken win/loss/moon model
# ============================================

import os
import sqlite3
try:
    from db_writer import enqueue_write, enqueue_write_sync
except ImportError:
    pass
import asyncio
import pickle
import numpy as np
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")
MODEL_PATH = os.path.join(os.path.dirname(__file__), "ml_l1_model.pkl")

# Minimum samples before model is trusted
MIN_SAMPLES = 200
MIN_L1_HITS = 30

# Signal thresholds
L1_BUY_THRESHOLD      = 0.25  # 25%+ = BUY — adjusted for gradient loss model
L1_STRONG_BUY         = 0.38  # 38%+ = STRONG_BUY — adjusted for gradient loss model
L1_AVOID_THRESHOLD    = 0.20  # under 20% = AVOID
L1_STRONG_AVOID       = 0.10  # under 10% = STRONG_AVOID

FEATURE_NAMES = [
    "score_norm",           # score / 100
    "log_mc",               # log10(entry_mc)
    "log_liq",              # log10(entry_liquidity)
    "liq_mc_ratio",         # liquidity / mc
    "atr_pct",              # atr_at_entry / entry_price
    "is_momentum",          # token_type == momentum
    "is_graduation",        # token_type == graduation
    "is_lottery",           # mc < 60k graduation
    "is_quality",           # mc > 200k graduation
    "is_dead_zone",         # 60k-200k graduation
    "hour_utc",             # hour of day normalized
    "is_asia",              # trading session
    "is_london",
    "is_ny",
    "is_overnight",
    "is_bull",              # market regime
    "is_bear",
    "is_sideways",
    "score_mc_ratio",       # score / log10(mc)
    "has_smart_money",      # smart_money_tier not empty
]


class L1Predictor:
    def __init__(self):
        self.model = None
        self.trained = False
        self.train_count = 0
        self.accuracy = 0.0
        self.precision = 0.0
        self.recall = 0.0
        self.last_trained = None
        self.feature_importance = {}

    def extract_features(self, row: dict) -> np.ndarray:
        """Extract features — only well-populated fields used."""
        score     = float(row.get("score", 0) or 0)
        mc        = float(row.get("entry_mc", 0) or row.get("market_cap", 0) or 1)
        liq       = float(row.get("entry_liquidity", 0) or row.get("liquidity", 0) or 1)
        atr       = float(row.get("atr_at_entry", 0) or 0)
        price     = float(row.get("entry_price", 0) or row.get("price_usd", 0) or 1)
        ttype     = str(row.get("token_type", "") or "")
        session   = str(row.get("trading_session", "") or "")
        regime    = str(row.get("market_regime", "") or "")
        sm_tier   = str(row.get("smart_money_tier", "") or "")
        opened_at = str(row.get("opened_at", "") or "")

        try:
            hour = datetime.fromisoformat(opened_at).hour / 23.0
        except:
            hour = datetime.now().hour / 23.0

        mc    = max(mc, 1)
        liq   = max(liq, 1)
        price = max(price, 1e-12)

        is_grad = 1 if ttype == "graduation" else 0
        is_mom  = 1 if ttype == "momentum"   else 0

        # Data-driven MC buckets (backtest proven)
        is_sweet_spot = 1 if 200000 <= mc <= 300000 else 0  # 50% WR
        is_mid_mc     = 1 if 120000 <= mc < 200000  else 0  # 33% WR
        is_high_mc    = 1 if mc > 300000            else 0  # -11% avg ROI
        is_low_mc     = 1 if mc < 120000            else 0  # lottery zone

        # ATR as pct of price — primary predictor
        atr_pct = atr / price if price > 0 else 0

        # Liq/MC ratio — quality signal
        liq_mc = liq / mc

        # Only use regime when available — default to neutral
        is_bull     = 1 if regime == "BULL"     else 0
        is_sideways = 1 if regime == "SIDEWAYS" else 0
        is_bear     = 1 if regime == "BEAR"     else 0

        # Session — well populated (94%)
        is_asia     = 1 if session == "ASIA"      else 0
        is_london   = 1 if session == "LONDON"    else 0
        is_ny       = 1 if session == "NY"        else 0
        is_overnight= 1 if session == "OVERNIGHT" else 0

        return np.array([
            # Core price/liquidity features (100% populated)
            atr_pct,
            np.log10(mc),
            np.log10(liq),
            liq_mc,
            # MC buckets (100% populated)
            is_sweet_spot,
            is_mid_mc,
            is_high_mc,
            is_low_mc,
            # Token type (100% populated)
            is_grad,
            is_mom,
            # Score features (100% populated)
            score / 100.0,
            score / np.log10(mc) if mc > 1 else 0,
            # Time features (94-100% populated)
            hour,
            is_asia,
            is_london,
            is_ny,
            is_overnight,
            # Regime (21% populated — use cautiously)
            is_bull,
            is_sideways,
            is_bear,
            # Smart money (populated when detected)
            1 if sm_tier and sm_tier not in ("", "NONE") else 0,
        ], dtype=np.float32)

    def train(self):
        """Train binary classifier: will this token hit L1 (2x)?"""
        try:
            from sklearn.ensemble import GradientBoostingClassifier
            from sklearn.model_selection import train_test_split
            from sklearn.metrics import precision_score, recall_score, f1_score
            from sklearn.preprocessing import StandardScaler
        except ImportError:
            print("L1 PREDICTOR: installing sklearn...")
            os.system("pip install scikit-learn --break-system-packages -q")
            from sklearn.ensemble import GradientBoostingClassifier
            from sklearn.model_selection import train_test_split
            from sklearn.metrics import precision_score, recall_score, f1_score
            from sklearn.preprocessing import StandardScaler

        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT score, entry_mc, entry_liquidity, atr_at_entry,
                   entry_price, token_type, trading_session, market_regime,
                   smart_money_tier, opened_at, level1_hit, roi_pct
            FROM paper_trades
            WHERE status='closed'
            AND entry_mc > 0 AND entry_price > 0
        """).fetchall()

        # Add clean shadow outcomes (tokens we avoided — bias correction)
        shadow_rows = conn.execute("""
            SELECT score, entry_mc, entry_liquidity, 0,
                   price_at_track, token_type, trading_session, market_regime,
                   '' , tracked_at, hit_100pct, peak_roi
            FROM shadow_outcomes
            WHERE status='completed'
            AND entry_mc > 0 AND price_at_track > 0
        """).fetchall()
        conn.close()
        print(f"L1 PREDICTOR: +{len(shadow_rows)} shadow samples added")
        rows = list(rows) + list(shadow_rows)

        if len(rows) < MIN_SAMPLES:
            print(f"L1 PREDICTOR: only {len(rows)} samples, need {MIN_SAMPLES}")
            return False

        cols = ["score","entry_mc","entry_liquidity","atr_at_entry",
                "entry_price","token_type","trading_session","market_regime",
                "smart_money_tier","opened_at","level1_hit","roi_pct"]

        X, y = [], []
        for r in rows:
            row = dict(zip(cols, r))
            try:
                feat = self.extract_features(row)
                if not np.any(np.isnan(feat)) and not np.any(np.isinf(feat)):
                    X.append(feat)
                    # Hit = touched 2x (level1_hit) OR final ROI >= 50%
                    level1 = int(r[-2] or 0)
                    roi = float(r[-1] or 0)
                    hit = 1 if (level1 == 1 or roi >= 50) else 0
                    y.append(hit)
            except:
                continue

        X = np.array(X)
        y = np.array(y)

        l1_count = sum(y)
        if l1_count < MIN_L1_HITS:
            print(f"L1 PREDICTOR: only {l1_count} L1 hits, need {MIN_L1_HITS}")
            return False

        print(f"L1 PREDICTOR: Training on {len(X)} samples | {l1_count} L1 hits ({l1_count/len(X)*100:.1f}%)")

        # Scale features
        self.scaler = StandardScaler()
        X_scaled = self.scaler.fit_transform(X)

        X_train, X_test, y_train, y_test = train_test_split(
            X_scaled, y, test_size=0.2, random_state=42, stratify=y
        )

        # GradientBoosting with heavy weight on L1 hits
        l1_rate = l1_count / len(y)
        weight_ratio = (1 - l1_rate) / l1_rate  # ~5-6x weight on positives

        self.model = GradientBoostingClassifier(
            n_estimators=200,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.8,
            random_state=42,
        )

        # ROI-weighted sample weights — reward moonshots more
        conn_w = sqlite3.connect(DB_PATH, timeout=30)
        roi_map = {}
        try:
            roi_rows = conn_w.execute("""
                SELECT token_address, roi_pct FROM paper_trades
                WHERE status='closed' AND entry_mc > 0
            """).fetchall()
            for addr, roi in roi_rows:
                roi_map[addr] = float(roi or 0)
        except:
            pass
        conn_w.close()

        # Rebuild with ROI weights — paper trades
        conn_w2 = sqlite3.connect(DB_PATH, timeout=30)
        all_rows = conn_w2.execute("""
            SELECT token_address, level1_hit FROM paper_trades
            WHERE status='closed' AND entry_mc > 0
        """).fetchall()
        addr_to_weight = {}
        for addr, l1hit in all_rows:
            roi = roi_map.get(addr, 0)
            # Cap ROI at 1000% (10x) to prevent outlier poisoning
            roi = min(roi, 1000.0)
            if l1hit:
                if roi >= 500:   w = weight_ratio * 5.0   # exceptional 5x+
                elif roi >= 100: w = weight_ratio * 4.0   # 2x+ moonshot
                elif roi >= 50:  w = weight_ratio * 2.5   # great win
                elif roi >= 20:  w = weight_ratio * 1.5   # good win
                else:            w = weight_ratio * 1.0   # small win
            else:
                # Gradient loss weighting — bigger loss = stronger negative signal
                if roi <= -80:   w = 1.2    # confirmed rug — extra weight
                elif roi <= -50: w = 1.0    # heavy loss
                elif roi <= -30: w = 0.7    # hard stop hit
                elif roi <= -20: w = 0.4    # moderate loss
                else:            w = 0.15   # minor dip — reduce noise
            addr_to_weight[addr] = w

        # Also add shadow outcome weights
        shadow_rows = conn_w2.execute("""
            SELECT token_address, hit_100pct, peak_roi FROM shadow_outcomes
            WHERE status='completed' AND entry_mc > 0
        """).fetchall()
        conn_w2.close()
        # Shadow gradient weighting
        for addr, hit, peak_roi in shadow_rows:
            peak_roi = float(peak_roi or 0)
            # Cap at 1000% to prevent outlier poisoning
            peak_roi = min(peak_roi, 1000.0)
            if hit:
                if peak_roi >= 500: w = weight_ratio * 5.0  # exceptional
                else:               w = weight_ratio * 4.0  # shadow 2x hit
            elif peak_roi >= 50:
                w = weight_ratio * 2.0
            elif peak_roi <= -80:
                w = 1.2   # confirmed rug — extra weight
            elif peak_roi <= -50:
                w = 1.0   # heavy loss
            elif peak_roi <= -30:
                w = 0.7   # hard stop range
            elif peak_roi <= -20:
                w = 0.4
            else:
                w = 0.15  # noise reduction
            addr_to_weight[addr] = w


        # Apply weights to training set
        # We need address order — rebuild from rows
        conn_w3 = sqlite3.connect(DB_PATH, timeout=30)
        addr_rows = conn_w3.execute("""
            SELECT token_address FROM paper_trades
            WHERE status='closed' AND entry_mc > 0 AND entry_price > 0
        """).fetchall()
        conn_w3.close()
        all_addrs = [r[0] for r in addr_rows]

        # Match weights to X_train indices
        # X_train is a subset of X_scaled — use indices from split
        from sklearn.model_selection import train_test_split as _tts
        indices = list(range(len(X)))
        train_idx, _ = _tts(indices, test_size=0.2, random_state=42, 
                            stratify=y)
        
        sample_weights = np.array([
            addr_to_weight.get(all_addrs[i] if i < len(all_addrs) else '', 
                              weight_ratio if y_train[j] == 1 else 1.0)
            for j, i in enumerate(train_idx)
        ])

        print(f"L1 PREDICTOR: ROI weights — moonshot:{sum(1 for w in sample_weights if w>=weight_ratio*4)} great:{sum(1 for w in sample_weights if weight_ratio*2<=w<weight_ratio*4)} good:{sum(1 for w in sample_weights if weight_ratio<=w<weight_ratio*2)}")
        self.model.fit(X_train, y_train, sample_weight=sample_weights)

        # Evaluate
        y_pred = self.model.predict(X_test)
        y_prob = self.model.predict_proba(X_test)[:, 1]

        self.accuracy  = float(np.mean(y_pred == y_test))
        self.precision = float(precision_score(y_test, y_pred, zero_division=0))
        self.recall    = float(recall_score(y_test, y_pred, zero_division=0))
        f1             = float(f1_score(y_test, y_pred, zero_division=0))

        # Feature importance
        importances = self.model.feature_importances_
        self.feature_importance = dict(zip(FEATURE_NAMES, importances))
        top = sorted(self.feature_importance.items(), key=lambda x: -x[1])[:5]

        self.trained      = True
        self.train_count  = len(X)
        self.last_trained = datetime.now().isoformat()

        print(f"L1 PREDICTOR: accuracy:{self.accuracy:.3f} | precision:{self.precision:.3f} | recall:{self.recall:.3f} | F1:{f1:.3f}")
        print(f"L1 PREDICTOR: Top features: {', '.join(f'{n}:{v:.3f}' for n,v in top)}")

        # Test some thresholds
        for threshold in [0.10, 0.15, 0.20, 0.25, 0.30]:
            preds = (y_prob >= threshold).astype(int)
            tp = sum((preds == 1) & (y_test == 1))
            fp = sum((preds == 1) & (y_test == 0))
            fn = sum((preds == 0) & (y_test == 1))
            prec = tp/(tp+fp) if (tp+fp) > 0 else 0
            rec  = tp/(tp+fn) if (tp+fn) > 0 else 0
            print(f"  threshold {threshold:.2f}: {sum(preds)} signals | precision:{prec:.2f} recall:{rec:.2f}")

        self.save()
        return True

    def predict(self, token_data: dict) -> dict:
        """Predict L1 hit probability for a token."""
        if not self.trained or self.model is None:
            return {"signal": "NEUTRAL", "l1_prob": 0.15, "confidence": 0.0, "trained": False}

        try:
            feat = self.extract_features(token_data)
            feat_scaled = self.scaler.transform(feat.reshape(1, -1))
            l1_prob = float(self.model.predict_proba(feat_scaled)[0][1])

            if l1_prob >= L1_STRONG_BUY:
                signal = "STRONG_BUY"
            elif l1_prob >= L1_BUY_THRESHOLD:
                signal = "BUY"
            elif l1_prob <= L1_STRONG_AVOID:
                signal = "STRONG_AVOID"
            elif l1_prob <= L1_AVOID_THRESHOLD:
                signal = "AVOID"
            else:
                signal = "NEUTRAL"

            return {
                "signal":    signal,
                "l1_prob":   round(l1_prob, 3),
                "confidence": round(l1_prob - 0.157, 3),  # vs base rate
                "trained":   True,
            }
        except Exception as e:
            return {"signal": "NEUTRAL", "l1_prob": 0.15, "confidence": 0.0, "error": str(e)}

    def save(self):
        try:
            with open(MODEL_PATH, "wb") as f:
                pickle.dump({"model": self.model, "scaler": self.scaler,
                             "trained": self.trained, "train_count": self.train_count,
                             "accuracy": self.accuracy, "precision": self.precision,
                             "recall": self.recall, "last_trained": self.last_trained,
                             "feature_importance": self.feature_importance}, f)
            print(f"L1 PREDICTOR: model saved → {MODEL_PATH}")
        except Exception as e:
            print(f"L1 PREDICTOR: save error {e}")

    def load(self):
        try:
            if not os.path.exists(MODEL_PATH):
                return False
            with open(MODEL_PATH, "rb") as f:
                data = pickle.load(f)
            self.model             = data["model"]
            self.scaler            = data["scaler"]
            self.trained           = data["trained"]
            self.train_count       = data["train_count"]
            self.accuracy          = data["accuracy"]
            self.precision         = data["precision"]
            self.recall            = data["recall"]
            self.last_trained      = data["last_trained"]
            self.feature_importance = data.get("feature_importance", {})
            print(f"L1 PREDICTOR: loaded | {self.train_count} samples | precision:{self.precision:.3f}")
            return True
        except Exception as e:
            print(f"L1 PREDICTOR: load error {e}")
            return False


# Global instance
l1_predictor = L1Predictor()


def setup_l1_tables():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS l1_predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_address TEXT,
            symbol TEXT,
            predicted_at TEXT DEFAULT (datetime('now')),
            l1_prob REAL,
            signal TEXT,
            confidence REAL,
            actual_l1_hit INTEGER,
            resolved_at TEXT
        )
    """)
    conn.close()
    print("L1 PREDICTOR: Tables ready")


def predict_l1(token_data: dict) -> dict:
    """Safe prediction call — never raises."""
    try:
        result = l1_predictor.predict(token_data)
        # Log prediction
        try:
            conn = sqlite3.connect(DB_PATH, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("""
                INSERT INTO l1_predictions 
                (token_address, symbol, l1_prob, signal, confidence)
                VALUES (?, ?, ?, ?, ?)
            """, (
                token_data.get("token_address", ""),
                token_data.get("symbol", ""),
                result["l1_prob"],
                result["signal"],
                result["confidence"],
            ))
            conn.commit()
            conn.close()
        except Exception as _le:
            print(f"L1 prediction log error: {_le}")
        return result
    except Exception as e:
        return {"signal": "NEUTRAL", "l1_prob": 0.15, "confidence": 0.0}


async def run_l1_trainer():
    """Retrains every 2 hours."""
    setup_l1_tables()
    if not l1_predictor.load():
        print("L1 PREDICTOR: No saved model — training now...")
        l1_predictor.train()
    else:
        print("L1 PREDICTOR: Model loaded from disk")

    # Use combined paper + shadow as baseline
    def _get_total_samples():
        try:
            _c = sqlite3.connect(DB_PATH, timeout=30)
            p = _c.execute("SELECT COUNT(*) FROM paper_trades WHERE status='closed'").fetchone()[0]
            s = _c.execute("SELECT COUNT(*) FROM shadow_outcomes WHERE status='completed' AND entry_mc > 0").fetchone()[0]
            _c.close()
            return p + s
        except:
            return 0

    last_count = max(l1_predictor.train_count, _get_total_samples())
    while True:
        try:
            await asyncio.sleep(3600)  # check every hour
            current_count = _get_total_samples()
            new_samples = current_count - last_count
            if new_samples >= 50:
                print(f"L1 PREDICTOR: {new_samples} new samples — retraining...")
                l1_predictor.train()
                last_count = current_count
            else:
                print(f"L1 PREDICTOR: {new_samples} new samples, waiting for 50+")
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"L1 PREDICTOR: retrain error {e}")
            await asyncio.sleep(300)


if __name__ == "__main__":
    print("Training L1 Predictor...\n")
    setup_l1_tables()
    success = l1_predictor.train()
    if success:
        print("\n=== TEST PREDICTIONS ===")
        tests = [
            {"score": 65, "entry_mc": 45000,  "entry_liquidity": 15000, "token_type": "graduation",
             "trading_session": "ASIA", "market_regime": "SIDEWAYS", "smart_money_tier": "",
             "atr_at_entry": 0.000002, "entry_price": 0.00005, "opened_at": "2026-03-11T03:00:00"},
            {"score": 10, "entry_mc": 50000,  "entry_liquidity": 8000,  "token_type": "graduation",
             "trading_session": "NY",   "market_regime": "BEAR",     "smart_money_tier": "",
             "atr_at_entry": 0.000005, "entry_price": 0.00003, "opened_at": "2026-03-11T18:00:00"},
            {"score": 70, "entry_mc": 55000,  "entry_liquidity": 20000, "token_type": "momentum",
             "trading_session": "ASIA", "market_regime": "BULL",     "smart_money_tier": "ELITE",
             "atr_at_entry": 0.000001, "entry_price": 0.00006, "opened_at": "2026-03-11T02:00:00"},
        ]
        labels = ["grad score65 ASIA", "grad score10 NY BEAR", "momentum ELITE BULL"]
        for label, test in zip(labels, tests):
            r = l1_predictor.predict(test)
            print(f"  {label:30} → {r['signal']:12} L1prob:{r['l1_prob']:.1%}")
    else:
        print("Training failed — check data")
