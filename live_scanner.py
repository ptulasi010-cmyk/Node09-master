import os, json, numpy as np
from datetime import datetime
from zoneinfo import ZoneInfo
from screener_engine import engine, fetch_nse_google_news

IST = ZoneInfo("Asia/Kolkata")
DUMP_FILE = 'ohlcv_dump.json'

def scan_from_dump(min_score=60):
    if not os.path.exists(DUMP_FILE):
        return {"ok": False, "error": f"{DUMP_FILE} not found. Run GET /api/dump/ohlcv on Node.js first."}
    
    data = json.load(open(DUMP_FILE))
    signals = []
    
    for symbol, ohlcv in data.items():
        if 'error' in ohlcv:
            continue
        try:
            opens = np.array(ohlcv['open'])
            highs = np.array(ohlcv['high'])
            lows = np.array(ohlcv['low'])
            closes = np.array(ohlcv['close'])
            volumes = np.array(ohlcv['volume'])
            prev_close = ohlcv['prev_close']
            
            if len(closes) < 20 or prev_close <= 0:
                continue
            
            hits = engine.scan_equity(
                symbol=symbol,
                open_=opens, high=highs, low=lows, close=closes, volume=volumes,
                prev_close=prev_close,
                now_ist=datetime.now(IST)
            )
            
            for hit in hits:
                if hit.score >= min_score:
                    signals.append({
                        "symbol": hit.symbol,
                        "strategy": hit.strategy,
                        "bucket": hit.bucket,
                        "side": hit.side,
                        "ltp": float(hit.ltp),
                        "entry": float(hit.entry),
                        "stop_loss": float(hit.stop_loss),
                        "target_1r2": float(hit.target_1r2),
                        "target_1r3": float(hit.target_1r3),
                        "target_1r4": float(hit.target_1r4),
                        "score": hit.score,
                        "rationale": hit.rationale,
                        "news_sentiment": hit.news_sentiment,
                        "news_headline": hit.news_headline
                    })
        except Exception as e:
            continue
    
    signals.sort(key=lambda x: x["score"], reverse=True)
    return {"ok": True, "count": len(signals), "signals": signals}

if __name__ == "__main__":
    result = scan_from_dump(min_score=60)
    print(f"📊 Found {result.get('count', 0)} signals")
    for sig in result.get('signals', [])[:10]:
        print(f"  {sig['symbol']} | {sig['strategy']} | {sig['side']} | Score: {sig['score']} | {sig['rationale']}")
