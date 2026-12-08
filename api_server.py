import os, json
from bottle import Bottle, request, response, run
from screener_engine import STRATEGY_REGISTRY_19, scan_equity, fetch_nse_google_news, Hit
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np

IST = ZoneInfo("Asia/Kolkata")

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
    return {"service": "Node709 Screener", "version": "v7.0.9-bridge", "status": "running"}

@app.route('/api/strategies')
def list_strategies():
    return {"ok": True, "count": len(STRATEGY_REGISTRY_19), "strategies": [asdict(s) for s in STRATEGY_REGISTRY_19]}

@app.route('/api/signals')
def get_signals():
    bucket = request.query.get('bucket')
    min_score = int(request.query.get('min_score', 60))
    
    dump_file = 'ohlcv_dump.json'
    if not os.path.exists(dump_file):
        return {"ok": True, "bucket": bucket, "min_score": min_score, "signals": [], "count": 0, "note": "No data yet."}
    
    try:
        data = json.load(open(dump_file))
    except Exception as e:
        return {"ok": False, "error": f"Failed to read {dump_file}: {e}"}
    
    signals = []
    for symbol, ohlcv in data.items():
        if 'error' in ohlcv: continue
        try:
            opens = np.array(ohlcv['open'])
            highs = np.array(ohlcv['high'])
            lows = np.array(ohlcv['low'])
            closes = np.array(ohlcv['close'])
            volumes = np.array(ohlcv['volume'])
            prev_close = ohlcv['prev_close']
            
            hits = scan_equity(symbol, opens, highs, lows, closes, volumes, prev_close, datetime.now(IST))
            for hit in hits:
                if hit.score >= min_score:
                    if bucket and hit.bucket != bucket: continue
                    signals.append(asdict(hit))
        except Exception as e:
            continue
    
    signals.sort(key=lambda x: x["score"], reverse=True)
    return {"ok": True, "bucket": bucket, "min_score": min_score, "signals": signals, "count": len(signals)}

@app.route('/api/news')
def get_news():
    symbols = request.query.get('symbols')
    sym_list = [s.strip() for s in symbols.split(",")] if symbols else None
    items = fetch_nse_google_news(symbols=sym_list)
    return {"ok": True, "count": len(items), "items": items}

@app.hook('after_request')
def enable_cors():
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'

if __name__ == "__main__":
    port = int(os.environ.get('PORT', 8000))
    print(f"Node709 API running on http://0.0.0.0:{port}")
    run(app, host='0.0.0.0', port=port)
