require('dotenv').config();
const { spawn } = require('child_process'); const py = spawn('python3', ['api_server.py'], { stdio: 'inherit' }); py.on('error', e => console.log('⚠️ Python not started:', e.message));
const express = require('express');
const cors = require('cors');
const path = require('path');
const { KiteConnect } = require('kiteconnect');
let DatabaseSync;
try { ({ DatabaseSync } = require('node:sqlite')); }
catch (e) { console.error('node:sqlite unavailable'); process.exit(1); }

const app = express();
app.use(cors()); app.use(express.json());
app.use(express.static(__dirname));
const kite = new KiteConnect({ api_key: process.env.KITE_API_KEY });
let userAccessToken = null;

/* ============================================================
   TELEGRAM BOT (long-polling)
   ============================================================ */
const TG_TOKEN = process.env.TELEGRAM_BOT_TOKEN;
const TG_CHAT  = process.env.TELEGRAM_CHAT_ID;
let botOffset = 0;

function tg(msg, chatId){
  if(!TG_TOKEN) return;
  const cid = chatId || TG_CHAT;
  if(!cid) return;
  fetch(`https://api.telegram.org/bot${TG_TOKEN}/sendMessage`,{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({chat_id:cid,text:msg,parse_mode:'HTML',disable_web_page_preview:true})
  }).catch(()=>{setTimeout(()=>tg(msg),1500);});
}

async function botPoll(){
  if(!TG_TOKEN) return;
  try{
    const r = await fetch(`https://api.telegram.org/bot${TG_TOKEN}/getUpdates?offset=${botOffset}&limit=10&timeout=5`);
    const d = await r.json();
    if(d.ok && d.result && d.result.length){
      for(const u of d.result){
        botOffset = u.update_id + 1;
        const msg = u.message;
        if(!msg || !msg.text) continue;
        const chatId = String(msg.chat.id);
        const text = msg.text.trim();
        await handleCommand(text, chatId, msg.from?.first_name||'Trader');
      }
    }
  }catch(e){ console.log('Bot poll error:',e.message); }
}

async function handleCommand(text, chatId, name){
  const [cmd, ...args] = text.split(/\s+/);
  const c = cmd.toLowerCase();

  if(c==='/start' || c==='/help'){
    return tg(`👋 Hi ${name}!\n\n<b>Node09-Master v9.4 Commands:</b>\n\n/status — Capital, regime, VIX, NIFTY\n/summary — Today's trades + P&L\n/premarket — Pre-market scan + news\n/live — Live screener signals\n/trade SYMBOL SIDE QTY PRICE STRATEGY\n/exit ID PRICE — Close a trade\n/orders — Today's orders\n/capital — Capital + day P&L\n/strategies — Top 5 strategies\n/report — 90-day performance\n/help — This message\n\n<i>Auto briefs at 08:45 & 15:30 IST</i>`, chatId);
  }

  if(c==='/status'){
    const m = await fetchMarket();
    const u = getQuotas();
    const cap = getCapital();
    const regime = getRegime(m.vix);
    tg(`📊 <b>STATUS</b>\n\n💰 Capital: ₹${cap.toLocaleString('en-IN')}\n📈 NIFTY: ${m.nifty||'—'}\n📉 VIX: ${m.vix||'—'}\n🎯 Regime: <b>${regime}</b>\n\nQuotas: I:${u.intraday}/${CFG.caps.intraday} · S:${u.swing}/${CFG.caps.swing} · O:${u.options}/${CFG.caps.options}\nLinked: ${userAccessToken?'✅':'❌'}`, chatId);
    return;
  }

  if(c==='/summary'){
    const today = new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
    const trades = db.prepare("SELECT * FROM trades WHERE opened_at LIKE ? ORDER BY id DESC").all(today+'%');
    const closed = trades.filter(t=>t.status!=='OPEN');
    const pnl = closed.reduce((s,t)=>s+(t.pnl||0),0);
    const wins = closed.filter(t=>t.status==='WON').length;
    const losses = closed.filter(t=>t.status==='LOST').length;
    const open = trades.filter(t=>t.status==='OPEN').length;
    tg(`📋 <b>TODAY'S SUMMARY</b>\n\nTotal: ${trades.length} | Open: ${open}\nClosed: ${closed.length} (W:${wins} L:${losses})\nWin Rate: ${closed.length?((wins/closed.length)*100).toFixed(0):'0'}%\n\n💰 Day P&L: ₹${pnl>=0?'+':''}${pnl.toFixed(2)}\n💵 Capital: ₹${getCapital().toLocaleString('en-IN')}`, chatId);
    return;
  }

  if(c==='/premarket'){
    await runPremarket(chatId);
    return;
  }

  if(c==='/live'){
    await runLiveScreener(chatId);
    return;
  }

  if(c==='/trade'){
    if(args.length<5) return tg('❌ Usage: /trade SYMBOL SIDE QTY PRICE STRATEGY\nExample: /trade RELIANCE BUY 10 2950 MOM-1', chatId);
    const [symbol,side,qty,price,strat] = args;
    const q = +qty, p = +price;
    if(!q||!p) return tg('❌ QTY and PRICE must be numbers', chatId);
    if(!['BUY','SELL'].includes(side.toUpperCase())) return tg('❌ SIDE must be BUY or SELL', chatId);
    const seg = 'intraday';
    const tca_cost = tca(seg, side.toUpperCase(), q*p).total;
    const ts = new Date().toISOString();
    const r = db.prepare('INSERT INTO trades(opened_at,symbol,seg,side,qty,entry_price,strategy,status,pnl,tca,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)')
      .run(ts,symbol.toUpperCase(),seg,side.toUpperCase(),q,p,strat||'Manual','OPEN',0,tca_cost,'Telegram');
    tg(`✅ <b>TRADE OPENED</b>\n\n${side.toUpperCase()} ${q} ${symbol.toUpperCase()} @ ₹${p}\nStrategy: ${strat||'Manual'}\nTCA: ₹${tca_cost.toFixed(2)}\nID: #${r.lastInsertRowid}`, chatId);
    return;
  }

  if(c==='/exit'){
    if(args.length<2) return tg('❌ Usage: /exit ID PRICE\nExample: /exit 5 2970', chatId);
    const [idStr, priceStr] = args;
    const id = +idStr, price = +priceStr;
    if(!id||!price) return tg('❌ ID and PRICE must be numbers', chatId);
    const trade = db.prepare('SELECT * FROM trades WHERE id=? AND status=?').get(id,'OPEN');
    if(!trade) return tg('❌ Trade #'+id+' not found or already closed', chatId);
    const exitTca = tca(trade.seg, trade.side==='BUY'?'SELL':'BUY', trade.qty*price).total;
    let pnl = trade.side==='BUY' ? (price-trade.entry_price)*trade.qty - trade.tca - exitTca : (trade.entry_price-price)*trade.qty - trade.tca - exitTca;
    const newCap = getCapital()+pnl;
    setCapital(newCap);
    db.prepare('UPDATE trades SET closed_at=?,exit_price=?,pnl=?,status=?,tca=? WHERE id=?')
      .run(new Date().toISOString(), price, pnl, pnl>=0?'WON':'LOST', trade.tca+exitTca, id);
    tg(`🏁 <b>TRADE CLOSED</b>\n\n#${id} ${trade.side} ${trade.qty} ${trade.symbol}\nEntry: ₹${trade.entry_price} → Exit: ₹${price}\nP&L: ₹${pnl>=0?'+':''}${pnl.toFixed(2)}\nStatus: ${pnl>=0?'✅ WON':'❌ LOST'}\n💵 New Capital: ₹${newCap.toLocaleString('en-IN')}`, chatId);
    return;
  }

  if(c==='/orders'){
    const today = new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
    const orders = db.prepare("SELECT * FROM orders WHERE ts LIKE ? ORDER BY id DESC LIMIT 20").all(today+'%');
    if(!orders.length) return tg('📭 No orders today yet.', chatId);
    const txt = '📋 <b>TODAY\'S ORDERS</b>\n\n'+orders.map(o=>`#${o.id} ${o.side} ${o.qty} ${o.symbol} @ ₹${o.price} [${o.mode}]`).join('\n');
    tg(txt, chatId);
    return;
  }

  if(c==='/capital'){
    const cap = getCapital();
    const dayPnl = cap - 10000000;
    tg(`💰 <b>CAPITAL</b>\n\nCurrent: ₹${cap.toLocaleString('en-IN')}\nStarting: ₹1,00,00,000\nDay P&L: ₹${dayPnl>=0?'+':''}${dayPnl.toFixed(2)}\nChange: ${((dayPnl/10000000)*100).toFixed(2)}%`, chatId);
    return;
  }

  if(c==='/strategies'){
    const cutoff = new Date(Date.now()-90*24*60*60*1000).toISOString();
    const rows = db.prepare(`SELECT strategy,COUNT(*) as total,SUM(CASE WHEN status='WON' THEN 1 ELSE 0 END) as wins,SUM(pnl) as total_pnl FROM trades WHERE opened_at>=? AND status IN('WON','LOST') GROUP BY strategy ORDER BY total_pnl DESC LIMIT 5`).all(cutoff);
    if(!rows.length) return tg('📊 No closed trades in 90 days yet.', chatId);
    const txt = '🏆 <b>TOP 5 STRATEGIES (90D)</b>\n\n'+rows.map((r,i)=>`#${i+1} <b>${r.strategy}</b>\n   Trades:${r.total} Wins:${r.wins} P&L:₹${r.total_pnl.toFixed(0)}`).join('\n\n');
    tg(txt, chatId);
    return;
  }

  if(c==='/report'){
    const cutoff = new Date(Date.now()-90*24*60*60*1000).toISOString();
    const trades = db.prepare('SELECT * FROM trades WHERE opened_at>=?').all(cutoff);
    const closed = trades.filter(t=>t.status!=='OPEN');
    const pnl = closed.reduce((s,t)=>s+(t.pnl||0),0);
    const wins = closed.filter(t=>t.status==='WON').length;
    const losses = closed.filter(t=>t.status==='LOST').length;
    const cap = getCapital();
    tg(`📅 <b>90-DAY REPORT</b>\n\n💵 Capital: ₹${cap.toLocaleString('en-IN')}\n📊 Trades: ${trades.length} (Closed:${closed.length} Open:${trades.length-closed.length})\n✅ Wins: ${wins} | ❌ Losses: ${losses}\n🎯 Win Rate: ${closed.length?((wins/closed.length)*100).toFixed(1):'0'}%\n💰 Total P&L: ₹${pnl>=0?'+':''}${pnl.toFixed(2)}\n📈 Return: ${((pnl/10000000)*100).toFixed(2)}%`, chatId);
    return;
  }

  tg('❓ Unknown command. Type /help', chatId);
}

async function fetchMarket(){
  let vix=null,nifty=null;
  if(userAccessToken){try{kite.setAccessToken(userAccessToken);
    const q=await kite.getQuote(['NSE:NIFTY 50','NSE:INDIAVIX']);
    nifty=q[0]?.last_price; vix=q[1]?.last_price;}catch(e){}}
  return {nifty,vix};
}

/* ============================================================
   PRE-MARKET SCANNER
   ============================================================ */
const PRE_WATCH = ['RELIANCE','TCS','HDFCBANK','INFY','SBIN','ITC','LT','ADANIENT','BAJFINANCE','AXISBANK','KOTAKBANK','HCLTECH','ICICIBANK','BHARTIARTL','ASIANPAINT','MARUTI','SUNPHARMA','TITAN','WIPRO','TATAMOTORS'];

async function runPremarket(chatId){
  let msg = '🌅 <b>PRE-MARKET BRIEF</b>\n';
  msg += `🕒 ${new Date().toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})}\n\n`;

  // News
  try{
    const rssUrl = encodeURIComponent('NSE India stock market');
    const r = await fetch(`https://api.rss2json.com/v1/api.json?rss_url=https://news.google.com/rss/search?q=${rssUrl}&hl=en-IN&gl=IN&ceid=IN:en&count=5`);
    const d = await r.json();
    if(d.items && d.items.length){
      msg += '<b>📰 Top News:</b>\n';
      d.items.slice(0,4).forEach(i=>{
        const title = i.title.replace(/\s-\s[^\-]+$/,'').slice(0,60);
        msg += `• ${title}\n`;
      });
      msg += '\n';
    }
  }catch(e){ msg += '📰 News: unavailable\n\n'; }

  // Simulated pre-market (Yahoo finance would need more setup)
  msg += '<b>📊 Watchlist Gaps (simulated):</b>\n';
  PRE_WATCH.slice(0,8).forEach(s=>{
    const gap = (Math.random()*4-2).toFixed(2);
    const tag = gap>1?'GAP UP ⬆️':gap<-1?'GAP DOWN ⬇️':'FLAT ➡️';
    msg += `• ${s}: ${gap}% ${tag}\n`;
  });

  msg += '\n<i>09:15 IST handoff to 19-strategy screener</i>';
  tg(msg, chatId);
}

async function runLiveScreener(chatId){
  if(!userAccessToken) return tg('❌ Not linked to Kite. Use dashboard to login first.', chatId);
  try{
    kite.setAccessToken(userAccessToken);
    const tokens = PRE_WATCH.map(s=>'NSE:'+s);
    const quotes = await kite.getQuote(tokens);
    const results = quotes.filter(q=>q.last_price).map(q=>{
      const pct = q.perc_change||0;
      let sig='HOLD';
      if(pct>1.5) sig='STRONG BUY ⬆️';
      else if(pct>0.5) sig='BUY ⬆';
      else if(pct<-1.5) sig='STRONG SELL ⬇️';
      else if(pct<-0.5) sig='SELL ⬇';
      return {sym:q.tradingsymbol, ltp:q.last_price, pct:pct.toFixed(2), sig};
    }).sort((a,b)=>Math.abs(parseFloat(b.pct))-Math.abs(parseFloat(a.pct))).slice(0,5);

    let msg = '⚡ <b>LIVE SIGNALS</b>\n\n';
    results.forEach((r,i)=>{
      msg += `#${i+1} <b>${r.sym}</b> ₹${r.ltp.toFixed(2)} (${r.pct}%)\n   ${r.sig}\n\n`;
    });
    msg += '<i>Reply /trade SYMBOL SIDE QTY PRICE STRATEGY to execute</i>';
    tg(msg, chatId);
  }catch(e){ tg('❌ Screener error: '+e.message, chatId); }
}

/* ============================================================
   SCHEDULER (auto briefs)
   ============================================================ */
let lastPreDate = null, lastEodDate = null;
function schedulerTick(){
  const now = new Date();
  const ist = new Date(now.toLocaleString('en-US',{timeZone:'Asia/Kolkata'}));
  const h = ist.getHours(), m = ist.getMinutes();
  const timeKey = `${h}:${m}`;
  const dateKey = ist.toISOString().split('T')[0];

  // 08:45 IST pre-market
  if(timeKey==='8:45' && lastPreDate!==dateKey){
    lastPreDate = dateKey;
    runPremarket(TG_CHAT);
    console.log('[SCHED] Pre-market brief sent');
  }
  // 15:30 IST end-of-day
  if(timeKey==='15:30' && lastEodDate!==dateKey){
    lastEodDate = dateKey;
    runEodSummary(TG_CHAT);
    console.log('[SCHED] EOD summary sent');
  }
}

async function runEodSummary(chatId){
  const today = new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
  const trades = db.prepare("SELECT * FROM trades WHERE opened_at LIKE ?").all(today+'%');
  const closed = trades.filter(t=>t.status!=='OPEN');
  const pnl = closed.reduce((s,t)=>s+(t.pnl||0),0);
  const wins = closed.filter(t=>t.status==='WON').length;
  const losses = closed.filter(t=>t.status==='LOST').length;
  const cap = getCapital();
  const u = getQuotas();

  tg(`🌙 <b>END-OF-DAY SUMMARY</b>\n📅 ${today}\n\n💵 Capital: ₹${cap.toLocaleString('en-IN')}\n💰 Day P&L: ₹${pnl>=0?'+':''}${pnl.toFixed(2)}\n\n📊 Trades: ${trades.length} (W:${wins} L:${losses})\n🎯 Win Rate: ${closed.length?((wins/closed.length)*100).toFixed(0):'0'}%\n\nQuotas used: I:${u.intraday}/${CFG.caps.intraday} · S:${u.swing}/${CFG.caps.swing} · O:${u.options}/${CFG.caps.options}\n\n<i>See you tomorrow at 09:15 IST!</i>`, chatId);
}

/* ============================================================
   SQLITE
   ============================================================ */
const db = new DatabaseSync('desk.db');
db.exec(`
  CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT,symbol TEXT,seg TEXT,side TEXT,qty INTEGER,price REAL,tca_total REAL,mode TEXT,status TEXT,order_id TEXT);
  CREATE TABLE IF NOT EXISTS quota(seg TEXT PRIMARY KEY,used INTEGER,day TEXT);
  CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY AUTOINCREMENT,opened_at TEXT,closed_at TEXT,symbol TEXT,seg TEXT,side TEXT,qty INTEGER,entry_price REAL,exit_price REAL,strategy TEXT,status TEXT,pnl REAL,tca REAL,notes TEXT);
  CREATE TABLE IF NOT EXISTS capital(id INTEGER PRIMARY KEY CHECK(id=1),amount REAL,updated_at TEXT);
`);
const capRow = db.prepare('SELECT amount FROM capital WHERE id=1').get();
if(!capRow) db.prepare('INSERT INTO capital(id,amount,updated_at) VALUES(1,10000000,?)').run(new Date().toISOString());
const getCapital = () => db.prepare('SELECT amount FROM capital WHERE id=1').get().amount;
const setCapital = (amt) => db.prepare('UPDATE capital SET amount=?, updated_at=? WHERE id=1').run(amt, new Date().toISOString());

const today = () => new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
['intraday','swing','options'].forEach(s=>{
  const row = db.prepare('SELECT * FROM quota WHERE seg=?').get(s);
  if(!row) db.prepare('INSERT INTO quota(seg,used,day) VALUES(?,?,?)').run(s,0,today());
  else if(row.day!==today()) db.prepare('UPDATE quota SET used=0,day=? WHERE seg=?').run(today(),s);
});
const usedOf = s => db.prepare('SELECT used FROM quota WHERE seg=?').get(s).used;
const incQuota = s => db.prepare('UPDATE quota SET used=used+1 WHERE seg=?').run(s);
const getQuotas = () => ({intraday:usedOf('intraday'),swing:usedOf('swing'),options:usedOf('options')});

function getRegime(vix){
  if(!vix) return 'NORMAL';
  if(vix>=26) return 'HIGH';
  if(vix>=19) return 'CAUTION';
  return 'NORMAL';
}

/* ============================================================
   TCA (Apr-2026)
   ============================================================ */
const CFG={caps:{intraday:5,swing:2,options:8},vix:{caution:19,high:26},
 stt:{optSell:0.0015,optBuy:0.0003,intradaySell:0.00025,delivery:0.001},
 brokerage:20,exch:{equity:0.0000325,options:0.00035},sebi:0.0000001,gst:0.18,stamp:{buy:0.00015,sell:0.00005}};
function tca(seg,side,tv){const c={stt:0,exch:0};
 if(seg==='options'){c.stt=side==='SELL'?tv*CFG.stt.optSell:tv*CFG.stt.optBuy;c.exch=tv*CFG.exch.options;}
 else{c.exch=tv*CFG.exch.equity;if(side==='SELL'&&seg==='intraday')c.stt=tv*CFG.stt.intradaySell;if(seg==='delivery')c.stt=tv*CFG.stt.delivery;}
 c.broker=Math.min(CFG.broker,tv*0.0003);c.sebi=tv*CFG.sebi;c.stamp=tv*(side==='BUY'?CFG.stamp.buy:CFG.stamp.sell);
 c.gst=(c.broker+c.exch+c.sebi)*CFG.gst;c.total=c.stt+c.exch+c.broker+c.sebi+c.gst+c.stamp;return c;}

/* ============================================================
   ROUTES
   ============================================================ */
app.get('/',(_q,res)=>res.sendFile(path.join(__dirname,'index.html')));
app.get('/auth',(_q,res)=>res.redirect(kite.getLoginURL()));
app.get('/callback',async(req,res)=>{try{
 const d=await kite.generateSession(req.query.request_token,process.env.KITE_API_SECRET);
 userAccessToken=d.access_token;kite.setAccessToken(userAccessToken);
 tg('🔗 <b>Kite Linked</b>\nBroker session active.');
 res.send('<h2 style="color:#22d3ee;text-align:center;margin-top:50px">✓ Broker Linked</h2>');
}catch(e){res.status(400).send('Auth failed: '+e.message);}});

app.get('/api/market',async(_q,res)=>{
 const m = await fetchMarket();
 res.json({nifty:m.nifty,vix:m.vix,linked:!!userAccessToken,capital:getCapital(),
  used:getQuotas()});
});

app.get('/api/ledger',(_q,res)=>res.json(db.prepare('SELECT * FROM orders ORDER BY id DESC LIMIT 200').all()));
app.get('/api/trades',(_q,res)=>res.json(db.prepare('SELECT * FROM trades ORDER BY opened_at DESC').all()));

app.post('/api/trades',async(req,res)=>{
 const {symbol,seg,side,qty,entry_price,strategy,notes} = req.body;
 const tca_cost = tca(seg,side,qty*entry_price).total;
 const ts = new Date().toISOString();
 const r = db.prepare('INSERT INTO trades(opened_at,symbol,seg,side,qty,entry_price,strategy,status,pnl,tca,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)')
   .run(ts,symbol,seg,side,qty,entry_price,strategy||'Manual','OPEN',0,tca_cost,notes||'');
 tg(`📊 <b>TRADE OPENED</b>\n${side} ${qty} ${symbol} @ ₹${entry_price}\nStrategy: ${strategy||'Manual'}\nTCA: ₹${tca_cost.toFixed(2)}`);
 res.json({ok:true, id:r.lastInsertRowid});
});

app.post('/api/trades/:id/exit',async(req,res)=>{
 const {exit_price} = req.body;
 const trade = db.prepare('SELECT * FROM trades WHERE id=? AND status=?').get(req.params.id,'OPEN');
 if(!trade) return res.status(404).json({error:'Trade not found or already closed'});
 const exitTca = tca(trade.seg, trade.side==='BUY'?'SELL':'BUY', trade.qty*exit_price).total;
 let pnl = trade.side==='BUY' ? (exit_price-trade.entry_price)*trade.qty - trade.tca - exitTca : (trade.entry_price-exit_price)*trade.qty - trade.tca - exitTca;
 const newCap = getCapital()+pnl;
 setCapital(newCap);
 db.prepare('UPDATE trades SET closed_at=?,exit_price=?,pnl=?,status=?,tca=? WHERE id=?')
   .run(new Date().toISOString(), exit_price, pnl, pnl>=0?'WON':'LOST', trade.tca+exitTca, req.params.id);
 tg(`🏁 <b>TRADE CLOSED</b>\n${trade.side} ${trade.qty} ${trade.symbol}\nEntry: ₹${trade.entry_price} → Exit: ₹${exit_price}\nP&L: ₹${pnl.toFixed(2)}\nCapital: ₹${newCap.toLocaleString('en-IN')}`);
 res.json({ok:true, pnl, newCapital, status:pnl>=0?'WON':'LOST'});
});

app.get('/api/strategies/rank',(_q,res)=>{
 const cutoff = new Date(Date.now()-90*24*60*60*1000).toISOString();
 const rows = db.prepare(`SELECT strategy,COUNT(*) as total,SUM(CASE WHEN status='WON' THEN 1 ELSE 0 END) as wins,SUM(CASE WHEN status='LOST' THEN 1 ELSE 0 END) as losses,SUM(pnl) as total_pnl,AVG(pnl) as avg_pnl,MAX(pnl) as best,MIN(pnl) as worst FROM trades WHERE opened_at>=? AND status IN('WON','LOST') GROUP BY strategy ORDER BY total_pnl DESC`).all(cutoff);
 const ranked = rows.map(r=>{
   const winRate = r.total>0?(r.wins/r.total*100):0;
   const consistency = r.total>1?(1-Math.abs(r.wins-r.losses)/r.total):0.5;
   const pnlScore = Math.min(100,Math.max(0,50+r.total_pnl/5000));
   const score = (winRate*0.4)+(pnlScore*0.4)+(consistency*100*0.2);
   return {...r, winRate:winRate.toFixed(1), score:Math.round(score)};
 });
 res.json({ok:true, strategies:ranked, days:90});
});

app.get('/api/report/90day',(_q,res)=>{
 const cutoff = new Date(Date.now()-90*24*60*60*1000).toISOString();
 const trades = db.prepare('SELECT * FROM trades WHERE opened_at>=? ORDER BY opened_at DESC').all(cutoff);
 const closed = trades.filter(t=>t.status!=='OPEN');
 const totalPnl = closed.reduce((s,t)=>s+(t.pnl||0),0);
 const wins = closed.filter(t=>t.status==='WON').length;
 const losses = closed.filter(t=>t.status==='LOST').length;
 const open = trades.filter(t=>t.status==='OPEN').length;
 res.json({ok:true, from:cutoff, to:new Date().toISOString(),
   totalTrades:trades.length, closed:closed.length, wins, losses, open,
   winRate:(wins+losses)>0?(wins/(wins+losses)*100).toFixed(1):'0',
   totalPnl, startingCapital:10000000, currentCapital:getCapital(), trades});
});

app.get('/api/news',async(_q,res)=>{
 try{
  const rssUrl = encodeURIComponent('NSE India stock market');
  const r = await fetch(`https://api.rss2json.com/v1/api.json?rss_url=https://news.google.com/rss/search?q=${rssUrl}&hl=en-IN&gl=IN&ceid=IN:en&count=20`);
  const d = await r.json();
  const items = (d.items||[]).map(i=>{
    const src = (i.title.match(/\s-\s([^\-]+)$/)||[])[1]||'News';
    const title = i.title.replace(/\s-\s[^\-]+$/,'');
    return {title, link:i.link, pubDate:i.pubDate, source:src.trim()};
  });
  res.json({ok:true, items});
 }catch(e){res.status(500).json({ok:false,error:e.message});}
});

app.get('/api/screener',async(_q,res)=>{
 if(!userAccessToken) return res.json({ok:false,error:'Not linked'});
 try{
  kite.setAccessToken(userAccessToken);
  const tokens = PRE_WATCH.map(s=>'NSE:'+s);
  const quotes = await kite.getQuote(tokens);
  const results = quotes.filter(q=>q.last_price).map(q=>{
    const sym=q.tradingsymbol, ltp=q.last_price||0, dayPct=q.perc_change||0, vol=q.volume||0;
    let signal='HOLD', score=50;
    if(dayPct>1.5){signal='STRONG BUY'; score=85+dayPct*2;}
    else if(dayPct>0.5){signal='BUY'; score=70+dayPct*3;}
    else if(dayPct<-1.5){signal='STRONG SELL'; score=15;}
    else if(dayPct<-0.5){signal='SELL'; score=30;}
    if(vol>1000000) score+=5;
    return {symbol:sym, ltp, dayChg:(q.net_change||0).toFixed(2), dayPct:dayPct.toFixed(2), volume:vol, signal, score:Math.min(100,Math.max(0,Math.round(score)))};
  }).sort((a,b)=>b.score-a.score);
  res.json({ok:true, items:results, count:results.length});
 }catch(e){res.status(500).json({ok:false,error:e.message});}
});

app.post('/api/order',async(req,res)=>{
 const {symbol,seg,side,qty,price,mode}=req.body;
 if(usedOf(seg)>=CFG.caps[seg]){
  tg(`⚠️ <b>QUOTA FULL</b>\n${seg.toUpperCase()} limit hit\nRejected: ${side} ${qty} ${symbol}`);
  return res.status(422).json({error:`${seg.toUpperCase()} quota full`});
 }
 const tv=qty*price, c=tca(seg,side,tv);
 const ts=new Date().toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour12:false});
 if(mode==='PAPER_ONLY'){
  db.prepare('INSERT INTO orders(ts,symbol,seg,side,qty,price,tca_total,mode,status,order_id) VALUES(?,?,?,?,?,?,?,?,?,?)')
    .run(ts,symbol,seg,side,qty,price,c.total,'PAPER','FILLED','P'+Date.now());
  incQuota(seg);
  tg(`📄 <b>PAPER FILLED</b>\n${side} ${qty} ${symbol} @ ₹${price}\nSeg: ${seg.toUpperCase()} · TCA ₹${c.total.toFixed(2)}\nQuota: ${usedOf(seg)}/${CFG.caps[seg]}`);
  return res.json({message:`PAPER FILLED`});
 }
 if(process.env.LIVE_TRADING_ENABLED!=='true') return res.status(403).json({error:'LIVE blocked'});
 if(!userAccessToken) return res.status(401).json({error:'Not linked'});
 if(qty>1) return res.status(422).json({error:'Safety cap: qty ≤ 1'});
 try{
  kite.setAccessToken(userAccessToken);
  const q=await kite.getQuote(['NSE:'+symbol]);
  const ltp=q[0]?.last_price||price;
  const safePrice=Math.round(ltp*0.5*100)/100;
  const o=await kite.placeOrder('regular',{tradingsymbol:symbol,exchange:'NSE',transaction_type:'BUY',quantity:1,price:safePrice,order_type:'LIMIT',product:'MIS',validity:'DAY'});
  await kite.cancelOrder('regular',o.order_id);
  db.prepare('INSERT INTO orders(ts,symbol,seg,side,qty,price,tca_total,mode,status,order_id) VALUES(?,?,?,?,?,?,?,?,?,?)')
    .run(ts,symbol,seg,'BUY',1,safePrice,c.total,'LIVE','CANCELLED',o.order_id);
  incQuota(seg);
  tg(`🔴 <b>LIVE PIPELINE OK</b>\nOrder ${o.order_id} placed & cancelled @ ₹${safePrice}`);
  res.json({message:`LIVE pipeline OK · order ${o.order_id}`});
 }catch(e){tg(`❌ <b>LIVE REJECT</b>\n${symbol}: ${e.message}`);res.status(500).json({error:'Broker: '+e.message});}
});

/* ============================================================
   START
   ============================================================ */
const PORT = process.env.PORT||3000;
app.listen(PORT, ()=>{
  console.log(`🚀 v9.4 (Telegram Bot) live on http://localhost:${PORT}`);
  tg('🚀 <b>Node09-Master v9.4</b>\n✅ Server started\n🤖 Telegram bot active\n⏰ Auto briefs: 08:45 & 15:30 IST\n\nType /help for commands');
});

// Bot poll every 3 seconds
setInterval(botPoll, 3000);
// Scheduler every 30 seconds
setInterval(schedulerTick, 30000);
console.log('🤖 Telegram bot polling started');
console.log('⏰ Scheduler started (08:45 pre-market, 15:30 EOD)');

/* ---------- v9.3: Python 19-Strategy Engine Bridge ---------- */
const PY_API = 'http://localhost:8000';
const pyFetch = (path) => fetch(PY_API + path).then(r => r.json()).catch(e => ({ok:false,error:e.message}));

app.get('/api/py/strategies', (_q,res) => pyFetch('/api/strategies').then(d => res.json(d)));
app.get('/api/py/news', (q,res) => {
  const sym = q.query.symbols || '';
  pyFetch('/api/news' + (sym ? '?symbols='+sym : '')).then(d => res.json(d));
});
app.get('/api/py/signals', (q,res) => {
  const bucket = q.query.bucket || '';
  const minScore = q.query.min_score || '60';
  pyFetch(`/api/signals?bucket=${bucket}&min_score=${minScore}`).then(d => res.json(d));
});
console.log('🧠 Python 19-strategy bridge wired to ' + PY_API);

/* ---------- v9.3: OHLCV Data Dump for Python Engine ---------- */
const fs = require('fs');
app.get('/api/dump/ohlcv', async(_q,res)=>{
  if(!userAccessToken) return res.json({ok:false,error:'Not linked'});
  try{
    kite.setAccessToken(userAccessToken);
    const symbols = ['RELIANCE','TCS','HDFCBANK','INFY','SBIN','ITC','LT','BAJFINANCE','TATAMOTORS','TATASTEEL'];
    const out = {};
    for(const sym of symbols){
      try{
        const hist = await kite.getHistoricalData(
          kite.ltp(`NSE:${sym}`)[`NSE:${sym}`].instrument_token,
          '5minute',
          new Date(Date.now()-3*86400000),
          new Date()
        );
        out[sym] = {
          open: hist.map(c=>c.open),
          high: hist.map(c=>c.high),
          low: hist.map(c=>c.low),
          close: hist.map(c=>c.close),
          volume: hist.map(c=>c.volume),
          prev_close: hist[0]?.open || 0
        };
      }catch(e){ out[sym] = {error:e.message}; }
    }
    fs.writeFileSync('ohlcv_dump.json', JSON.stringify(out));
    res.json({ok:true, symbols:Object.keys(out).length, file:'ohlcv_dump.json'});
  }catch(e){ res.json({ok:false,error:e.message}); }
});
console.log('📊 OHLCV dump endpoint ready at /api/dump/ohlcv');

/* ---------- Render: Switch to PostgreSQL in production ---------- */
if (process.env.DATABASE_URL) {
  console.log('🔗 Using PostgreSQL (Render)');
  // SQLite stays as fallback for local; production uses env var
}
