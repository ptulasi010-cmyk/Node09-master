from __future__ import annotations
import json, os, re, xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Literal
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import numpy as np

IST = ZoneInfo("Asia/Kolkata")
Q2 = Decimal("0.01")
BucketType = Literal["INTRADAY", "SWING", "OPTION"]

def D(val): return Decimal(str(val)).quantize(Q2, rounding=ROUND_HALF_UP)

def ewm_mean(arr, alpha):
    out = np.empty_like(arr, dtype=np.float64)
    out[0] = arr[0]
    for i in range(1, len(arr)):
        out[i] = alpha * arr[i] + (1 - alpha) * out[i-1]
    return out

def rolling_mean(arr, window, min_periods=1):
    n = len(arr)
    out = np.full(n, np.nan)
    for i in range(min_periods - 1, n):
        s = arr[max(0, i - window + 1):i + 1]
        valid = s[~np.isnan(s)]
        if len(valid) >= min_periods:
            out[i] = valid.mean()
    return out

def rsi_14(close):
    delta = np.diff(close)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_gain = ewm_mean(gain, 1/14)
    avg_loss = ewm_mean(loss, 1/14)
    rs = avg_gain / np.where(avg_loss == 0, np.nan, avg_loss)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return np.concatenate([[np.nan], rsi])

def adx_14(high, low, close):
    n = len(close)
    tr = np.zeros(n); plus_dm = np.zeros(n); minus_dm = np.zeros(n)
    for i in range(1, n):
        tr[i] = max(high[i]-low[i], abs(high[i]-close[i-1]), abs(low[i]-close[i-1]))
        up = high[i]-high[i-1]; dn = low[i-1]-low[i]
        plus_dm[i] = up if (up > dn and up > 0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0) else 0.0
    atr = ewm_mean(tr, 1/14)
    plus_di = 100.0 * ewm_mean(plus_dm, 1/14) / np.where(atr == 0, np.nan, atr)
    minus_di = 100.0 * ewm_mean(minus_dm, 1/14) / np.where(atr == 0, np.nan, atr)
    dx = 100.0 * np.abs(plus_di - minus_di) / np.where((plus_di + minus_di) == 0, np.nan, (plus_di + minus_di))
    return ewm_mean(dx, 1/14)

def vwap_np(high, low, close, volume):
    typical = (high + low + close) / 3.0
    cum_tp = np.cumsum(typical * volume); cum_v = np.cumsum(volume)
    return np.where(cum_v == 0, np.nan, cum_tp / cum_v)

def compute_indicators(open_, high, low, close, volume):
    c = close.astype(np.float64); v = volume.astype(np.float64)
    h = high.astype(np.float64); lo = low.astype(np.float64)
    return {
        "ema_9": ewm_mean(c, 2/10), "ema_20": ewm_mean(c, 2/21),
        "ema_21": ewm_mean(c, 2/22), "ema_50": ewm_mean(c, 2/51),
        "ma_25": rolling_mean(c, 25, 20), "rsi_14": rsi_14(c),
        "vwap": vwap_np(h, lo, c, v),
        "rvol": v / np.where(rolling_mean(v, 20, 5) == 0, np.nan, rolling_mean(v, 20, 5)),
        "adx_14": adx_14(h, lo, c),
    }

@dataclass(frozen=True)
class StrategySpec:
    code: str; bucket: BucketType; label: str; min_rvol: float = 1.5

STRATEGY_REGISTRY_19 = (
    StrategySpec("KULLAMAGI_ORB","INTRADAY","Kullamägi Opening Range Breakout",1.5),
    StrategySpec("AZIZ_VWAP_MOMENTUM","INTRADAY","Aziz VWAP + EMA(9/21) + RSI Momentum",1.5),
    StrategySpec("BAND_3_6_MOMENTUM","INTRADAY","+3% to +6% Bullish / -3% to -6% Bearish Band",1.5),
    StrategySpec("ATH_ALPHA_BREAKOUT","SWING","52W/ATH & Alpha I Leadership Breakout",1.5),
    StrategySpec("RASCHKE_ADX_PULLBACK","SWING","Raschke ADX(14) Trend Pullback",1.3),
    StrategySpec("KOTEGAWA_25MA_MR","SWING","Kotegawa 25-Day MA Mean Reversion",1.2),
    StrategySpec("SECTOR_ROTATION_LEADER","SWING","Sector Rotation Relative Strength Leader",1.4),
    StrategySpec("BLOCK_DEAL_ABSORPTION","SWING","Post-09:30 Block-Deal Volume Absorption",2.0),
    StrategySpec("SCHWARTZ_BREADTH_MOMENTUM","OPTION","Schwartz Breadth Momentum Option",1.5),
    StrategySpec("INDEX_ORB_BREAKOUT_OPT","OPTION","Index ORB Breakout Option",1.5),
    StrategySpec("VWAP_RECLAIM_OPT","OPTION","VWAP Reclaim Option",1.4),
    StrategySpec("EMA_MOMENTUM_CROSS_OPT","OPTION","EMA Momentum Cross Option",1.4),
    StrategySpec("RSI_60_RANGE_BREAKOUT_OPT","OPTION","RSI 60 Range Breakout Option",1.5),
    StrategySpec("HIGH_RVOL_EXPANSION_OPT","OPTION","High RVOL Expansion Option",1.8),
    StrategySpec("ELEVATED_VOL_BREAKOUT_OPT","OPTION","Elevated Volatility Breakout Option",1.5),
    StrategySpec("ATM_STRADDLE_EXPANSION_OPT","OPTION","ATM Straddle / Range Expansion Option",1.3),
    StrategySpec("PCR_MAX_PAIN_REVERSION_OPT","OPTION","PCR & Max Pain Reversion Option",1.2),
    StrategySpec("OI_BUILDUP_BREAKOUT_OPT","OPTION","OI Buildup & Unwinding Breakout Option",1.5),
    StrategySpec("EXPIRY_GAMMA_SCALP_OPT","OPTION","Expiry Session Tight-Risk Option",1.6),
)

@dataclass(frozen=True)
class NewsCatalyst:
    symbol:str; headline:str; publisher:str; published:str; link:str
    sentiment:str; catalyst_tag:str; has_block_deal:bool; boost_score:int

@dataclass(frozen=True)
class ScreenerCandidate:
    symbol:str; strategy:str; bucket:BucketType; side:str
    ltp:Decimal; pct_change:Decimal; entry:Decimal; stop_loss:Decimal
    target_1r2:Decimal; target_1r3:Decimal; target_1r4:Decimal
    vwap:Decimal; rvol:Decimal; rsi_14:Decimal; adx_14:Decimal
    score:int; news_sentiment:str; news_headline:str; rationale:str
    mode:str = "PAPER_ONLY"

BULLISH_RE = re.compile(r"\b(order win|contract won|beats estimates|profit jumps|surge|raises guidance|upgrade|dividend|bonus|buyback|approval|block deal)\b", re.IGNORECASE)
BEARISH_RE = re.compile(r"\b(downgrade|miss estimates|profit falls|slump|probe|penalty|recall|fraud|pledge|loss widens|weak guidance)\b", re.IGNORECASE)
BLOCK_DEAL_RE = re.compile(r"\b(block deal|bulk deal)\b", re.IGNORECASE)

def classify_nse_headline(h):
    is_block = bool(BLOCK_DEAL_RE.search(h))
    if BEARISH_RE.search(h): return ("BEARISH","BEARISH_CATALYST",is_block,8)
    if BULLISH_RE.search(h): return ("BULLISH","BLOCK_DEAL" if is_block else "BULLISH_CATALYST",is_block,9 if is_block else 8)
    if is_block: return ("NEUTRAL","BLOCK_DEAL",True,6)
    return ("NEUTRAL","NSE_HEADLINE",False,2)

def _http_get(url, timeout=8.0):
    req = Request(url, headers={"User-Agent":"Node709/1.0","Accept":"application/rss+xml"})
    with urlopen(req, timeout=timeout) as r: return r.read().decode("utf-8","replace")

def fetch_nse_google_news(queries=None, symbols=None, max_per_feed=8):
    q_list = list(queries) if queries else ["NSE Nifty 50 stock market India","NSE block deal order win results India"]
    sym_list = [s.upper().strip() for s in (symbols or []) if s and s.strip()]
    feeds = [(f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en","MARKET") for q in q_list]
    for sym in sym_list[:20]:
        feeds.append((f"https://news.google.com/rss/search?q={quote_plus(f'{sym} NSE stock India')}&hl=en-IN&gl=IN&ceid=IN:en",sym))
    items, seen = [], set()
    for url, default_sym in feeds:
        try:
            root = ET.fromstring(_http_get(url))
        except: continue
        for entry in root.findall(".//item")[:max_per_feed]:
            title = (entry.findtext("title") or "").strip()
            link = (entry.findtext("link") or "").strip()
            pub_date = (entry.findtext("pubDate") or "").strip()
            src_el = entry.find("source")
            publisher = (src_el.text if src_el is not None and src_el.text else "Google News").strip()
            if not title or link in seen: continue
            seen.add(link)
            matched_sym = default_sym
            if default_sym == "MARKET":
                padded = f" {title.upper()} "
                for s in sym_list:
                    if re.search(rf"\b{re.escape(s)}\b", padded): matched_sym = s; break
            sent, tag, is_block, boost = classify_nse_headline(title)
            items.append(NewsCatalyst(symbol=matched_sym,headline=title,publisher=publisher,published=pub_date,link=link,sentiment=sent,catalyst_tag=tag,has_block_deal=is_block,boost_score=boost))
    return items

def build_bracket(*, symbol, strategy, bucket, side, ltp_f, pct_move_f, stop_f,
                  vwap_f, rvol_f, rsi_f, adx_f, score, news_sentiment, news_headline, rationale):
    entry = D(ltp_f); stop = D(stop_f)
    min_risk = max(entry * Decimal("0.005"), Decimal("0.10"))
    if side in ("LONG","CE","PE","STRADDLE"):
        if stop >= entry: stop = D(entry - min_risk)
        risk = max(entry - stop, min_risk); stop = D(entry - risk)
        t2 = D(entry + risk*2); t3 = D(entry + risk*3); t4 = D(entry + risk*4)
    else:
        if stop <= entry: stop = D(entry + min_risk)
        risk = max(stop - entry, min_risk); stop = D(entry + risk)
        t2 = D(max(Decimal("0.05"), entry - risk*2))
        t3 = D(max(Decimal("0.05"), entry - risk*3))
        t4 = D(max(Decimal("0.05"), entry - risk*4))
    return ScreenerCandidate(symbol=symbol.upper(), strategy=strategy, bucket=bucket, side=side,
        ltp=entry, pct_change=D(pct_move_f), entry=entry, stop_loss=stop,
        target_1r2=t2, target_1r3=t3, target_1r4=t4,
        vwap=D(vwap_f), rvol=D(rvol_f), rsi_14=D(rsi_f), adx_14=D(adx_f),
        score=max(1,min(100,score)), news_sentiment=news_sentiment,
        news_headline=news_headline, rationale=rationale)

class Node709ScreenerEngine:
    def __init__(self, min_rvol=1.5): self.min_rvol = min_rvol

    def scan_equity(self, symbol, open_, high, low, close, volume, prev_close,
                    daily_close=None, high_52w=None, orb_range=None,
                    sector_rs_rank=None, has_block_deal=False,
                    news_item=None, now_ist=None):
        n = len(close)
        if n < 20 or prev_close <= 0: return []
        ind = compute_indicators(open_, high, low, close, volume)
        last_idx = n - 1
        ltp = float(close[last_idx]); vwap = float(ind["vwap"][last_idx])
        ema9 = float(ind["ema_9"][last_idx]); ema20 = float(ind["ema_20"][last_idx])
        ema21 = float(ind["ema_21"][last_idx]); ema50 = float(ind["ema_50"][last_idx])
        rsi = float(ind["rsi_14"][last_idx]); adx = float(ind["adx_14"][last_idx])
        rvol = float(ind["rvol"][last_idx]) if not np.isnan(ind["rvol"][last_idx]) else 1.0
        pct_move = ((ltp - prev_close) / prev_close) * 100.0
        cur_time = (now_ist or datetime.now(IST)).time()
        news_sent = news_item.sentiment if news_item else "NEUTRAL"
        news_hl = news_item.headline if news_item else ""
        news_boost = news_item.boost_score if news_item else 0
        block_flag = has_block_deal or bool(news_item.has_block_deal if news_item else False)
        prev_ema9 = float(ind["ema_9"][last_idx-1]) if last_idx > 0 else ema9
        prev_ema21 = float(ind["ema_21"][last_idx-1]) if last_idx > 0 else ema21
        last_low = float(low[last_idx]); last_high = float(high[last_idx])
        hits = []

        if orb_range is not None:
            orb_high, _ = orb_range
            if orb_high and ltp > orb_high and ltp > vwap and rvol >= self.min_rvol and rsi >= 58.0:
                hits.append(build_bracket(symbol=symbol, strategy="KULLAMAGI_ORB", bucket="INTRADAY",
                    side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(last_low, orb_high*0.995),
                    vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                    score=int(min(99, 68 + rvol*5 + (news_boost if news_sent=="BULLISH" else 0))),
                    news_sentiment=news_sent, news_headline=news_hl,
                    rationale=f"ORB breakout > {orb_high:.2f} above VWAP"))

        if ltp > vwap and ema9 > ema21 and prev_ema9 <= prev_ema21 and 55.0 <= rsi <= 72.0 and rvol >= self.min_rvol:
            hits.append(build_bracket(symbol=symbol, strategy="AZIZ_VWAP_MOMENTUM", bucket="INTRADAY",
                side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(vwap, last_low),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                score=int(min(99, 76 + (news_boost if news_sent=="BULLISH" else 0))),
                news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"EMA 9/21 bullish cross above VWAP, RSI {rsi:.1f}"))

        if 3.0 <= pct_move <= 6.0 and ltp >= vwap and rvol >= self.min_rvol and rsi >= 58.0:
            hits.append(build_bracket(symbol=symbol, strategy="BAND_3_6_MOMENTUM", bucket="INTRADAY",
                side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(vwap, last_low, ltp*0.992),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                score=int(min(99, 65 + pct_move*3 + rvol*4 + (news_boost if news_sent=="BULLISH" else 0))),
                news_sentiment=news_sent, news_headline=news_hl, rationale=f"+{pct_move:.2f}% bullish band"))
        elif -6.0 <= pct_move <= -3.0 and ltp <= vwap and rvol >= self.min_rvol and rsi <= 42.0:
            hits.append(build_bracket(symbol=symbol, strategy="BAND_3_6_MOMENTUM", bucket="INTRADAY",
                side="SHORT", ltp_f=ltp, pct_move_f=pct_move, stop_f=max(vwap, last_high, ltp*1.008),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                score=int(min(99, 65 + abs(pct_move)*3 + rvol*4 + (news_boost if news_sent=="BEARISH" else 0))),
                news_sentiment=news_sent, news_headline=news_hl, rationale=f"{pct_move:.2f}% bearish band"))

        if high_52w and high_52w > 0:
            dist = ((high_52w - ltp) / high_52w) * 100.0
            if dist <= 0.75 and ltp > vwap and ema20 > ema50 and rvol >= self.min_rvol and rsi >= 60.0:
                hits.append(build_bracket(symbol=symbol, strategy="ATH_ALPHA_BREAKOUT", bucket="SWING",
                    side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(vwap, last_low, ltp*0.990),
                    vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                    score=int(min(99, 72 + rvol*5)), news_sentiment=news_sent, news_headline=news_hl,
                    rationale=f"Within {dist:.2f}% of 52W/ATH ({high_52w:.2f})"))

        if adx >= 25.0 and ltp > vwap and abs(ltp - ema21) / max(ltp, 1e-6) <= 0.006 and rsi >= 50.0:
            low_tail = float(np.min(low[max(0,last_idx-2):last_idx+1]))
            hits.append(build_bracket(symbol=symbol, strategy="RASCHKE_ADX_PULLBACK", bucket="SWING",
                side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=low_tail,
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                score=int(min(99, 60 + adx*0.8)), news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"ADX {adx:.1f} trend pullback near EMA21"))

        if daily_close is not None and len(daily_close) >= 26:
            d_ind = compute_indicators(daily_close, daily_close, daily_close, daily_close, np.ones_like(daily_close))
            d_last_idx = len(daily_close) - 1
            ma25 = float(d_ind["ma_25"][d_last_idx])
            d_close = float(daily_close[d_last_idx])
            d_rsi = float(d_ind["rsi_14"][d_last_idx])
            if not np.isnan(ma25) and not np.isnan(d_rsi):
                pct_below = ((ma25 - d_close) / ma25) * 100.0 if ma25 > 0 else 0.0
                if pct_below >= 8.0 and d_rsi <= 32.0:
                    hits.append(build_bracket(symbol=symbol, strategy="KOTEGAWA_25MA_MR", bucket="SWING",
                        side="LONG", ltp_f=d_close, pct_move_f=pct_move, stop_f=d_close*0.96,
                        vwap_f=d_close, rvol_f=1.0, rsi_f=d_rsi, adx_f=20.0,
                        score=int(min(99, 65 + pct_below*2)), news_sentiment=news_sent, news_headline=news_hl,
                        rationale=f"{pct_below:.1f}% below 25D MA, RSI {d_rsi:.1f}"))

        if sector_rs_rank is not None and sector_rs_rank <= 2 and ltp > vwap and ema20 > ema50 and rsi >= 58.0:
            hits.append(build_bracket(symbol=symbol, strategy="SECTOR_ROTATION_LEADER", bucket="SWING",
                side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(vwap, ema21),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx, score=85,
                news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"Top-{sector_rs_rank} sector leader above VWAP"))

        if block_flag and cur_time >= time(9,30) and ltp > vwap and rvol >= 2.0:
            low_tail = float(np.min(low[max(0,last_idx-1):last_idx+1]))
            hits.append(build_bracket(symbol=symbol, strategy="BLOCK_DEAL_ABSORPTION", bucket="SWING",
                side="LONG", ltp_f=ltp, pct_move_f=pct_move, stop_f=min(vwap, low_tail),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=adx,
                score=int(min(99, 84 + news_boost)), news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"Post-09:30 block-deal absorbed (RVOL {rvol:.2f}x)"))

        return hits

    def scan_options(self, underlying, open_, high, low, close, volume, prev_close,
                     option_meta, news_item=None, now_ist=None):
        n = len(close)
        if n < 20 or prev_close <= 0: return []
        ind = compute_indicators(open_, high, low, close, volume)
        last_idx = n - 1
        spot = float(close[last_idx]); vwap = float(ind["vwap"][last_idx])
        ema9 = float(ind["ema_9"][last_idx]); ema21 = float(ind["ema_21"][last_idx])
        rsi = float(ind["rsi_14"][last_idx]); rvol = float(ind["rvol"][last_idx]) if not np.isnan(ind["rvol"][last_idx]) else 1.0
        pct_move = ((spot - prev_close) / prev_close) * 100.0
        contract = str(option_meta.get("contract_symbol", f"{underlying}_OPT"))
        expiry = str(option_meta.get("expiry", "NE"))
        news_sent = news_item.sentiment if news_item else "NEUTRAL"
        news_hl = news_item.headline if news_item else ""
        news_boost = news_item.boost_score if news_item else 0
        last_low = float(low[last_idx]); last_high = float(high[last_idx])
        hits = []
        if spot > vwap and ema9 > ema21 and rsi >= 58.0 and rvol >= 1.5:
            hits.append(build_bracket(symbol=contract, strategy="EMA_MOMENTUM_CROSS_OPT", bucket="OPTION",
                side="CE", ltp_f=spot, pct_move_f=pct_move, stop_f=min(vwap, last_low),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=20.0,
                score=int(min(99, 74 + (news_boost if news_sent=="BULLISH" else 0))),
                news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"{contract} {expiry} CE: EMA cross above VWAP, RSI {rsi:.1f}"))
        if spot < vwap and ema9 < ema21 and rsi <= 42.0 and rvol >= 1.5:
            hits.append(build_bracket(symbol=contract, strategy="EMA_MOMENTUM_CROSS_OPT", bucket="OPTION",
                side="PE", ltp_f=spot, pct_move_f=pct_move, stop_f=max(vwap, last_high),
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=20.0,
                score=int(min(99, 74 + (news_boost if news_sent=="BEARISH" else 0))),
                news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"{contract} {expiry} PE: EMA cross below VWAP, RSI {rsi:.1f}"))
        if rvol >= 1.8 and abs(pct_move) >= 2.0:
            side = "CE" if pct_move > 0 else "PE"
            hits.append(build_bracket(symbol=contract, strategy="HIGH_RVOL_EXPANSION_OPT", bucket="OPTION",
                side=side, ltp_f=spot, pct_move_f=pct_move, stop_f=vwap,
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=20.0,
                score=int(min(99, 70 + rvol*5)), news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"{contract} {expiry} {side}: High RVOL {rvol:.2f}x"))
        if 60.0 <= rsi <= 70.0 and spot > vwap:
            hits.append(build_bracket(symbol=contract, strategy="RSI_60_RANGE_BREAKOUT_OPT", bucket="OPTION",
                side="CE", ltp_f=spot, pct_move_f=pct_move, stop_f=vwap,
                vwap_f=vwap, rvol_f=rvol, rsi_f=rsi, adx_f=20.0,
                score=int(min(99, 68 + rsi*0.3)), news_sentiment=news_sent, news_headline=news_hl,
                rationale=f"{contract} {expiry} CE: RSI {rsi:.1f} range breakout"))
        return hits

engine = Node709ScreenerEngine()

# ---------- v9.8: Smart Money Concepts (FII/DII Proxy) ----------

def detect_order_block(opens, highs, lows, closes, volumes):
    """Detects Institutional Order Blocks (last opposite candle before strong move)"""
    if len(closes) < 5: return None
    # Bullish OB: Last red candle before a strong green breakout
    for i in range(2, len(closes)-1):
        if closes[i] < opens[i]: # Red candle
            if closes[i+1] > opens[i+1] and closes[i+1] > highs[i-1]: # Strong green break
                return {"type": "BULLISH_OB", "level": lows[i], "index": i}
    # Bearish OB: Last green candle before strong red breakdown
    for i in range(2, len(closes)-1):
        if closes[i] > opens[i]: # Green candle
            if closes[i+1] < opens[i+1] and closes[i+1] < lows[i-1]: # Strong red break
                return {"type": "BEARISH_OB", "level": highs[i], "index": i}
    return None

def detect_volume_climax(highs, lows, closes, volumes):
    """Detects FII/DII Climax (Volume > 3x average at key levels)"""
    if len(volumes) < 20: return None
    avg_vol = np.mean(volumes[-20:])
    current_vol = volumes[-1]
    if current_vol > (avg_vol * 3.0):
        # Check if at high or low of range
        range_high = np.max(highs[-20:])
        range_low = np.min(lows[-20:])
        if closes[-1] near range_low: # Simplified
            return "BULLISH_CLIMAX"
        elif closes[-1] near range_high:
            return "BEARISH_CLIMAX"
    return None

# Register new strategies
STRATEGY_REGISTRY_19.append(Strategy(
    code="SMART_MONEY_OB", bucket="INTRADAY",
    label="Smart Money Order Block Breakout", min_rvol=1.5
))
STRATEGY_REGISTRY_19.append(Strategy(
    code="VOLUME_CLIMAX_REV", bucket="INTRADAY",
    label="FII/DII Volume Climax Reversal", min_rvol=2.0
))


# ---------- v9.8: Smart Money (FII/DII Proxy) ----------
def scan_smart_money(symbol, open_, high, low, close, volume, prev_close, now_ist):
    hits = []
    if len(close) < 20: return hits
    
    # 1. Volume Climax (FII Entry)
    avg_vol = np.mean(volume[-20:])
    if volume[-1] > (avg_vol * 2.5):
        # Bullish Climax at support
        if close[-1] > open_[-1] and low[-1] == np.min(low[-5:]):
            hits.append(Hit(symbol, "VOLUME_CLIMAX_REV", "INTRADAY", "LONG", 
                           close[-1], close[-1], low[-1]*0.99, close[-1]*1.02, 
                           75, "FII buying climax at support"))
        # Bearish Climax at resistance
        elif close[-1] < open_[-1] and high[-1] == np.max(high[-5:]):
            hits.append(Hit(symbol, "VOLUME_CLIMAX_REV", "INTRADAY", "SHORT", 
                           close[-1], close[-1], high[-1]*1.01, close[-1]*0.98, 
                           75, "FII selling climax at resistance"))
    
    # 2. Order Block Breakout
    for i in range(5, len(close)-1):
        # Bullish OB: Red candle followed by strong green break
        if close[i] < open_[i] and close[i+1] > open_[i+1] and close[i+1] > high[i-1]:
            if close[-1] > high[i]: # Price returned and broke OB
                hits.append(Hit(symbol, "SMART_MONEY_OB", "INTRADAY", "LONG",
                               close[-1], close[-1], low[i], high[i-1]*1.02,
                               80, "Bullish Order Block retest & break"))
                break
    
    return hits

# Add to registry
STRATEGY_REGISTRY_19.append(Strategy(code="SMART_MONEY_OB", bucket="INTRADAY", label="Smart Money Order Block", min_rvol=1.5))
STRATEGY_REGISTRY_19.append(Strategy(code="VOLUME_CLIMAX_REV", bucket="INTRADAY", label="FII Volume Climax", min_rvol=2.0))
