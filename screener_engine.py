import numpy as np
from dataclasses import dataclass, asdict
from typing import List, Dict, Any
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

@dataclass
class Strategy:
    code: str
    bucket: str
    label: str
    min_rvol: float

@dataclass
class Hit:
    symbol: str
    strategy: str
    bucket: str
    side: str
    ltp: float
    entry: float
    stop_loss: float
    target_1r2: float
    target_1r3: float
    target_1r4: float
    score: int
    rationale: str
    news_sentiment: str = ""
    news_headline: str = ""

# 19-Strategy Registry (from Node709 Manual v7.0.9)
STRATEGY_REGISTRY_19 = [
    # INTRADAY (3)
    Strategy("KULLAMAGI_ORB", "INTRADAY", "Kullamagi Opening Range Breakout", 1.5),
    Strategy("AZIZ_VWAP_MOMENTUM", "INTRADAY", "Aziz VWAP + EMA(9/21) + RSI Momentum", 1.5),
    Strategy("BAND_3_6_MOMENTUM", "INTRADAY", "+3% to +6% Bullish / -3% to -6% Bearish Band", 1.5),
    # SWING (5)
    Strategy("ATH_ALPHA_BREAKOUT", "SWING", "52W/ATH & Alpha I Leadership Breakout", 1.5),
    Strategy("RASCHKE_ADX_PULLBACK", "SWING", "Raschke ADX(14) Trend Pullback", 1.3),
    Strategy("KOTEGAWA_25MA_MR", "SWING", "Kotegawa 25-Day MA Mean Reversion", 1.2),
    Strategy("SECTOR_ROTATION_LEADER", "SWING", "Sector Rotation Relative Strength Leader", 1.4),
    Strategy("BLOCK_DEAL_ABSORPTION", "SWING", "Post-09:30 Block-Deal Volume Absorption", 2.0),
    # OPTIONS (11)
    Strategy("SCHWARTZ_BREADTH_MOMENTUM", "OPTION", "Schwartz Breadth Momentum Option", 1.5),
    Strategy("INDEX_ORB_BREAKOUT_OPT", "OPTION", "Index ORB Breakout Option", 1.5),
    Strategy("VWAP_RECLAIM_OPT", "OPTION", "VWAP Reclaim Option", 1.4),
    Strategy("EMA_MOMENTUM_CROSS_OPT", "OPTION", "EMA Momentum Cross Option", 1.4),
    Strategy("RSI_60_RANGE_BREAKOUT_OPT", "OPTION", "RSI 60 Range Breakout Option", 1.5),
    Strategy("HIGH_RVOL_EXPANSION_OPT", "OPTION", "High RVOL Expansion Option", 1.8),
    Strategy("ELEVATED_VOL_BREAKOUT_OPT", "OPTION", "Elevated Volatility Breakout Option", 1.5),
    Strategy("ATM_STRADDLE_EXPANSION_OPT", "OPTION", "ATM Straddle / Range Expansion Option", 1.3),
    Strategy("PCR_MAX_PAIN_REVERSION_OPT", "OPTION", "PCR & Max Pain Reversion Option", 1.2),
    Strategy("OI_BUILDUP_BREAKOUT_OPT", "OPTION", "OI Buildup & Unwinding Breakout Option", 1.5),
    Strategy("EXPIRY_GAMMA_SCALP_OPT", "OPTION", "Expiry Session Tight-Risk Option", 1.6),
]

def scan_equity(symbol: str, open_, high, low, close, volume, prev_close: float, now_ist: datetime) -> List[Hit]:
    """Core scanner logic. Returns list of Hits."""
    hits = []
    if len(close) < 20 or prev_close <= 0:
        return hits

    ltp = close[-1]
    pct_change = ((ltp - prev_close) / prev_close) * 100
    
    # Simple logic for demonstration (Manual v7.0.9 logic is complex, this is the bridge)
    # 1. Check Band Momentum (+3% to +6%)
    if 3.0 <= pct_change <= 6.0:
        hits.append(Hit(symbol, "BAND_3_6_MOMENTUM", "INTRADAY", "LONG", ltp, ltp, ltp*0.99, ltp*1.02, ltp*1.03, ltp*1.04, 75, f"Bullish band breakout: {pct_change:.2f}%"))
    
    # 2. Check ORB (Simplified: High of first 5 candles broken)
    if len(high) >= 5 and ltp > max(high[:5]) and pct_change > 1.0:
        hits.append(Hit(symbol, "KULLAMAGI_ORB", "INTRADAY", "LONG", ltp, ltp, min(low[:5]), ltp*1.02, ltp*1.03, ltp*1.04, 80, "ORB Breakout"))

    # 3. Check Swing (New High)
    if ltp == max(high) and pct_change > 2.0:
        hits.append(Hit(symbol, "ATH_ALPHA_BREAKOUT", "SWING", "LONG", ltp, ltp, ltp*0.98, ltp*1.02, ltp*1.03, ltp*1.04, 70, "52W/ATH Breakout"))

    return hits

def fetch_nse_google_news(symbols: List[str] = None) -> List[Dict]:
    """Stub for news fetcher."""
    return []
