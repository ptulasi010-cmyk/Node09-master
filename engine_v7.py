import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from dataclasses import dataclass, asdict
from typing import List, Dict, Any

IST = ZoneInfo("Asia/Kolkata")

# --- 1. THE 19-STRATEGY REGISTRY (Auditable) ---
STRATEGY_REGISTRY = [
    # INTRADAY (3)
    {"id": "KULLAMAGI_ORB", "name": "Kullamagi Opening Range Breakout", "bucket": "INTRADAY", "enabled": True},
    {"id": "AZIZ_VWAP_MOMENTUM", "name": "Aziz VWAP + EMA(9/21) + RSI Momentum", "bucket": "INTRADAY", "enabled": True},
    {"id": "BAND_3_6_MOMENTUM", "name": "+3% to +6% Bullish / -3% to -6% Bearish Band", "bucket": "INTRADAY", "enabled": True},
    # SWING (5)
    {"id": "ATH_ALPHA_BREAKOUT", "name": "52W/ATH & Alpha I Leadership Breakout", "bucket": "SWING", "enabled": True},
    {"id": "RASCHKE_ADX_PULLBACK", "name": "Raschke ADX(14) Trend Pullback", "bucket": "SWING", "enabled": True},
    {"id": "KOTEGAWA_25MA_MR", "name": "Kotegawa 25-Day MA Mean Reversion", "bucket": "SWING", "enabled": True},
    {"id": "SECTOR_ROTATION_LEADER", "name": "Sector Rotation Relative Strength Leader", "bucket": "SWING", "enabled": True},
    {"id": "BLOCK_DEAL_ABSORPTION", "name": "Post-09:30 Block-Deal Volume Absorption", "bucket": "SWING", "enabled": True},
    # OPTIONS (11)
    {"id": "SCHWARTZ_BREADTH_MOMENTUM", "name": "Schwartz Breadth Momentum Option", "bucket": "OPTION", "enabled": True},
    {"id": "INDEX_ORB_BREAKOUT_OPT", "name": "Index ORB Breakout Option", "bucket": "OPTION", "enabled": True},
    {"id": "VWAP_RECLAIM_OPT", "name": "VWAP Reclaim Option", "bucket": "OPTION", "enabled": True},
    {"id": "EMA_MOMENTUM_CROSS_OPT", "name": "EMA Momentum Cross Option", "bucket": "OPTION", "enabled": True},
    {"id": "RSI_60_RANGE_BREAKOUT_OPT", "name": "RSI 60 Range Breakout Option", "bucket": "OPTION", "enabled": True},
    {"id": "HIGH_RVOL_EXPANSION_OPT", "name": "High RVOL Expansion Option", "bucket": "OPTION", "enabled": True},
    {"id": "ELEVATED_VOL_BREAKOUT_OPT", "name": "Elevated Volatility Breakout Option", "bucket": "OPTION", "enabled": True},
    {"id": "ATM_STRADDLE_EXPANSION_OPT", "name": "ATM Straddle / Range Expansion Option", "bucket": "OPTION", "enabled": True},
    {"id": "PCR_MAX_PAIN_REVERSION_OPT", "name": "PCR & Max Pain Reversion Option", "bucket": "OPTION", "enabled": True},
    {"id": "OI_BUILDUP_BREAKOUT_OPT", "name": "OI Buildup & Unwinding Breakout Option", "bucket": "OPTION", "enabled": True},
    {"id": "EXPIRY_GAMMA_SCALP_OPT", "name": "Expiry Session Tight-Risk Option", "bucket": "OPTION", "enabled": True},
]

assert len(STRATEGY_REGISTRY) == 19, f"Registry must have exactly 19 strategies, found {len(STRATEGY_REGISTRY)}"

# --- 2. STRICT ISOLATION: 19 Independent Ledgers ---
INITIAL_CAPITAL = 10000000.00 # Rs 1 Crore per strategy

class StrategyLedger:
    def __init__(self, strategy_id: str):
        self.strategy_id = strategy_id
        self.capital = INITIAL_CAPITAL
        self.positions = {} # symbol -> {side, qty, entry_price}
        self.trades_closed = 0
        self.pnl_gross = 0.0
        self.pnl_net = 0.0 # After NSE costs
        self.decisions_log = []

    def log_decision(self, symbol: str, signal: str, accepted: bool, reason: str):
        """MANDATORY: Log every decision, even if rejected (Shadow Mode)."""
        self.decisions_log.append({
            "timestamp": datetime.now(IST).isoformat(),
            "symbol": symbol,
            "signal": signal,
            "accepted": accepted,
            "reason": reason
        })

# Initialize 19 isolated ledgers
LEDGERS: Dict[str, StrategyLedger] = {
    s["id"]: StrategyLedger(s["id"]) for s in STRATEGY_REGISTRY
}

# --- 3. SESSION GATE & FEED HEALTH ---
def is_nse_session_active() -> bool:
    now = datetime.now(IST)
    # NSE Regular Session: 09:15 to 15:30 IST (Mon-Fri)
    if now.weekday() >= 5: return False # Sat/Sun
    start = now.replace(hour=9, minute=15, second=0, microsecond=0)
    end = now.replace(hour=15, minute=30, second=0, microsecond=0)
    return start <= now <= end

def get_feed_health() -> str:
    # Stub: In Phase 3, this will check Dhan/Angel websocket heartbeat
    return "CONNECTED"

# --- 4. CORE SCANNER LOOP (Shadow Mode Ready) ---
def process_live_bar(symbol: str, ltp: float, volume: float, strategy_id: str):
    """
    Called for every symbol, for every strategy.
    Enforces isolation and mandatory logging.
    """
    if strategy_id not in LEDGERS:
        return {"error": "Strategy not in registry"}
    
    ledger = LEDGERS[strategy_id]
    
    # Example logic: Simple Breakout (Placeholder for v7.0.9 complex logic)
    signal = "BREAKOUT" if volume > 100000 else None
    
    if signal:
        # Check if already holding position (Max 1 per symbol rule)
        if symbol in ledger.positions:
            ledger.log_decision(symbol, signal, False, "ALREADY_HOLDING_POSITION")
            return {"status": "rejected", "reason": "ALREADY_HOLDING_POSITION"}
        
        # Accept signal (Paper Fill)
        ledger.log_decision(symbol, signal, True, "SIGNAL_ACCEPTED")
        ledger.positions[symbol] = {"side": "LONG", "qty": 10, "entry_price": ltp}
        return {"status": "filled", "price": ltp}
    else:
        ledger.log_decision(symbol, "NO_SIGNAL", False, "NO_CONDITION_MET")
        return {"status": "no_signal"}

def get_leaderboard() -> List[Dict[str, Any]]:
    """Returns the live dashboard data for all 19 strategies."""
    return [
        {
            "strategy_id": s["id"],
            "name": s["name"],
            "capital": ledger.capital,
            "open_positions": len(ledger.positions),
            "trades_closed": ledger.trades_closed,
            "pnl_net": ledger.pnl_net,
            "decisions_logged": len(ledger.decisions_log)
        }
        for s, ledger in [(s, LEDGERS[s["id"]]) for s in STRATEGY_REGISTRY]
    ]

if __name__ == "__main__":
    print(f"✅ Node709 v7.0.9 Engine Initialized")
    print(f"✅ Loaded {len(STRATEGY_REGISTRY)} strategies")
    print(f"✅ Initialized {len(LEDGERS)} isolated ledgers (₹1Cr each)")
    print(f"✅ NSE Session Active: {is_nse_session_active()}")
