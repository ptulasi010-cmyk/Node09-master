import random
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

class AutoPremarketScanner:
    def __init__(self):
        self.latest_report = {"watchlist": [], "news": []}

    def run_cycle(self, snapshots, now_ist=None):
        # Mock logic to generate test data
        symbols = ["RELIANCE", "TCS", "HDFCBANK", "INFY"]
        watchlist = []
        for s in symbols:
            if random.random() > 0.3:
                watchlist.append({
                    "symbol": s,
                    "side": "BUY" if random.random() > 0.5 else "SELL",
                    "setup_tag": "GAP_UP" if random.random() > 0.5 else "BLOCK_DEAL",
                    "gap_pct": round(random.uniform(0.5, 2.0), 2),
                    "premarket_rvol": round(random.uniform(1.5, 3.0), 2),
                    "orb_watch_high": round(random.uniform(2900, 3100), 2),
                    "orb_watch_low": round(random.uniform(2800, 2900), 2)
                })
        
        self.latest_report = {
            "last_run_ist": (now_ist or datetime.now(IST)).isoformat(),
            "watchlist": watchlist,
            "news": [{"symbol": "NSE", "sentiment": "BULLISH", "headline": "Mock news: Nifty hits all time high"}],
            "scanned_symbols": 30,
            "watchlist_count": len(watchlist)
        }
        return self.latest_report
