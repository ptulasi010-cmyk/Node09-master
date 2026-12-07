# Node09-Master v9.4 — Startup Checklist

## Start the system (2 Termux sessions)
Session 1: cd Node09-master && python api_server.py &
Session 2: cd Node09-master && node server.js

## Open dashboard
http://localhost:3000 → Connect Kite → login

## Get signals
1. http://localhost:3000/api/dump/ohlcv  (fetches data from Zerodha)
2. http://localhost:8000/api/signals     (runs 19-strategy engine)
3. Dashboard → ⚡ Live Signals tab

## If Python dies
python api_server.py &

## If Node dies
node server.js

## Telegram bot
@Tt_bot on Telegram — alerts fire automatically
