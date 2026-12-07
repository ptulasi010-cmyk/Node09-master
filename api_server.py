import os, json
from bottle import Bottle, request, response, run
from screener_engine import engine, STRATEGY_REGISTRY_19, fetch_nse_google_news
from dataclasses import asdict

# Load .env
if os.path.exists('.env'):
    for line in open('.env'):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())

app = Bottle()

@app.route('/')
def root():
    return {"service": "Node709 Screener", "version": "1.0", "status": "running"}

@app.route('/api/strategies')
def list_strategies():
    return {"ok": True, "count": len(STRATEGY_REGISTRY_19),
            "strategies": [asdict(s) for s in STRATEGY_REGISTRY_19]}

@app.route('/api/signals')
def get_signals():
    bucket = request.query.get('bucket')
    min_score = int(request.query.get('min_score', 60))
    
    # Read from the JSON dump file created by Node.js
    dump_file = 'ohlcv_dump.json'
    if not os.path.exists(dump_file):
        return {"ok": True, "bucket": bucket, "min_score": min_score,
                "signals": [], "count": 0,
                "note": "No data yet. Hit /api/dump/ohlcv on Node.js (port 3000) after logging into Kite."}
    
    try:
        data = json.load(open(dump_file))
    except Exception as e:
        return {"ok": False, "error": f"Failed to read {dump_file}: {e}"}
    
    import numpy as np
    from datetime import datetime
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
    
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
    
    if bucket:
        signals = [s for s in signals if s['bucket'] == bucket]
    
    return {"ok": True, "bucket": bucket, "min_score": min_score,
            "signals": signals, "count": len(signals)}

@app.route('/api/news')
def get_news():
    symbols = request.query.get('symbols')
    sym_list = [s.strip() for s in symbols.split(",")] if symbols else None
    items = fetch_nse_google_news(symbols=sym_list)
    return {"ok": True, "count": len(items), "items": [asdict(i) for i in items]}

@app.hook('after_request')
def enable_cors():
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'

if __name__ == "__main__":
    print("Node709 API running on http://0.0.0.0:8000")
    run(app, host='0.0.0.0', port=8000)
