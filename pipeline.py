from __future__ import annotations
from dotenv import load_dotenv
load_dotenv() # Loads TELEGRAM_BOT_TOKEN from your .env file

import asyncio
import json
import os
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any, Callable
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from premarket_auto_scanner import AutoPremarketScanner

IST = ZoneInfo("Asia/Kolkata")

class TelegramPremarketNotifier:
    def __init__(self, bot_token=None, chat_id=None) -> None:
        self.bot_token = (bot_token or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        self.chat_id = (chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def format_summary(self, report, top_n=8) -> str:
        run_ts = report.get("last_run_ist") or datetime.now(IST).isoformat()
        watchlist = report.get("watchlist", [])[:top_n]
        news_items = [n for n in report.get("news", []) if n.get("sentiment") in ("BULLISH", "BEARISH")][:5]

        lines = [
            "📊 *NODE09 PRE-MARKET SUMMARY*",
            f"🕒 `{run_ts}`",
            f"🔎 Scanned: `{report.get('scanned_symbols', 0)}` | Watchlist: `{report.get('watchlist_count', 0)}`",
            "",
            "*Top Watchlist Setups:*",
        ]

        if not watchlist:
            lines.append("• No gap/catalyst setups above threshold yet.")
        else:
            for item in watchlist:
                sym = item["symbol"]
                side = item["side"]
                tag = item["setup_tag"]
                gap = item["gap_pct"]
                rvol = item["premarket_rvol"]
                lines.append(f"• *{sym}* (`{side}` | `{tag}`) — Gap `{gap}%`, RVOL `{rvol}x`")

        if news_items:
            lines.append("")
            lines.append("*Key NSE News Catalysts:*")
            for n in news_items:
                sym = n.get("symbol", "MARKET")
                sent = n.get("sentiment", "NEUTRAL")
                hl = str(n.get("headline", ""))[:110]
                lines.append(f"• [{sent}] *{sym}*: {hl}")

        return "\n".join(lines)

    def send_report(self, report) -> bool:
        if not self.is_configured():
            print("❌ Telegram not configured")
            return False
        text = self.format_summary(report)
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = json.dumps({
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "Markdown"
        }).encode("utf-8")
        req = Request(url, data=payload, headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=8.0) as resp:
                print("✅ Telegram sent successfully")
                return 200 <= resp.status < 300
        except Exception as e:
            print(f"❌ Telegram error: {e}")
            return False

class Node709DayPipeline:
    def __init__(self, premarket_scanner, notifier=None) -> None:
        self.premarket = premarket_scanner
        self.notifier = notifier or TelegramPremarketNotifier()
        self._last_telegram_date = None

    def run_premarket_and_notify(self, snapshots, force_telegram=True, now_ist=None) -> dict:
        now = now_ist or datetime.now(IST)
        report = self.premarket.run_cycle(snapshots, now_ist=now)
        
        if force_telegram and self.notifier.send_report(report):
            self._last_telegram_date = now.date().isoformat()
            report["telegram_sent"] = True
        return report

# --- RUN IT ---
if __name__ == "__main__":
    scanner = AutoPremarketScanner()
    pipeline = Node709DayPipeline(scanner)
    print("🚀 Running pre-market scan...")
    pipeline.run_premarket_and_notify({}, force_telegram=True)
