require('dotenv').config();
const express = require('express');
const cors = require('cors');
const path = require('path');
const { KiteConnect } = require('kiteconnect');
let DatabaseSync;
try { ({ DatabaseSync } = require('node:sqlite')); }
catch (e) { console.error('node:sqlite unavailable. Run: node --experimental-sqlite server.js'); process.exit(1); }

const app = express();
app.use(cors()); app.use(express.json());
const kite = new KiteConnect({ api_key: process.env.KITE_API_KEY });
let userAccessToken = null;

/* ---------- Telegram Alerts ---------- */
const TG_TOKEN = process.env.TELEGRAM_BOT_TOKEN;
const TG_CHAT  = process.env.TELEGRAM_CHAT_ID;
function tg(msg){
  if(!TG_TOKEN || !TG_CHAT) return;
  fetch('https://api.telegram.org/bot'+TG_TOKEN+'/sendMessage',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({chat_id:TG_CHAT,text:msg,parse_mode:'HTML'})
  }).catch(e=>console.log('TG fail:',e.message));
}

/* ---------- SQLite ---------- */
const db = new DatabaseSync('desk.db');
db.exec(`CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT,symbol TEXT,seg TEXT,side TEXT,qty INTEGER,price REAL,tca_total REAL,mode TEXT,status TEXT,order_id TEXT);
CREATE TABLE IF NOT EXISTS quota(seg TEXT PRIMARY KEY,used INTEGER,day TEXT);`);
const today = () => new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
['intraday','swing','options'].forEach(s=>{
  const row = db.prepare('SELECT * FROM quota WHERE seg=?').get(s);
  if(!row) db.prepare('INSERT INTO quota(seg,used,day) VALUES(?,?,?)').run(s,0,today());
  else if(row.day!==today()) db.prepare('UPDATE quota SET used=0,day=? WHERE seg=?').run(today(),s);
});
const usedOf = s => db.prepare('SELECT used FROM quota WHERE seg=?').get(s).used;
const incQuota = s => db.prepare('UPDATE quota SET used=used+1 WHERE seg=?').run(s);

/* ---------- TCA (Apr-2026) ---------- */
const CFG={caps:{intraday:5,swing:2,options:8},vix:{caution:19,high:26},
 stt:{optSell:0.0015,optBuy:0.0003,intradaySell:0.00025,delivery:0.001},
 brokerage:20,exch:{equity:0.0000325,options:0.00035},sebi:0.0000001,gst:0.18,stamp:{buy:0.00015,sell:0.00005}};
function tca(seg,side,tv){const c={stt:0,exch:0};
 if(seg==='options'){c.stt=side==='SELL'?tv*CFG.stt.optSell:tv*CFG.stt.optBuy;c.exch=tv*CFG.exch.options;}
 else{c.exch=tv*CFG.exch.equity;if(side==='SELL'&&seg==='intraday')c.stt=tv*CFG.stt.intradaySell;if(seg==='delivery')c.stt=tv*CFG.stt.delivery;}
 c.broker=Math.min(CFG.broker,tv*0.0003);c.sebi=tv*CFG.sebi;c.stamp=tv*(side==='BUY'?CFG.stamp.buy:CFG.stamp.sell);
 c.gst=(c.broker+c.exch+c.sebi)*CFG.gst;c.total=c.stt+c.exch+c.broker+c.sebi+c.gst+c.stamp;return c;}

/* ---------- Routes ---------- */
app.get('/',(_q,res)=>res.sendFile(path.join(__dirname,'index.html')));
app.get('/auth',(_q,res)=>res.redirect(kite.getLoginURL()));
app.get('/callback',async(req,res)=>{try{
 const d=await kite.generateSession(req.query.request_token,process.env.KITE_API_SECRET);
 userAccessToken=d.access_token;kite.setAccessToken(userAccessToken);
 tg('🔗 <b>Kite Linked</b>\nBroker session active.');
 res.send('<h2 style="color:#22d3ee;text-align:center;margin-top:50px;font-family:sans-serif">✓ Broker Linked</h2>');
}catch(e){res.status(400).send('Auth failed: '+e.message);}});

app.get('/api/market',async(_q,res)=>{
 let vix=null,nifty=null;
 if(userAccessToken){try{kite.setAccessToken(userAccessToken);
  const q=await kite.getQuote(['NSE:NIFTY 50','NSE:INDIAVIX']);
  nifty=q[0]?.last_price; vix=q[1]?.last_price;}catch(e){}}
 res.json({nifty,vix,linked:!!userAccessToken,
  used:{intraday:usedOf('intraday'),swing:usedOf('swing'),options:usedOf('options')}});
});

app.get('/api/ledger',(_q,res)=>res.json(db.prepare('SELECT * FROM orders ORDER BY id DESC LIMIT 200').all()));

app.post('/api/order',async(req,res)=>{
 const {symbol,seg,side,qty,price,mode}=req.body;
 if(usedOf(seg)>=CFG.caps[seg]){
  tg(`⚠️ <b>QUOTA FULL</b>\n${seg.toUpperCase()} limit hit: ${CFG.caps[seg]}/${CFG.caps[seg]}\nRejected: ${side} ${qty} ${symbol}`);
  return res.status(422).json({error:`${seg.toUpperCase()} quota full`});
 }
 const tv=qty*price, c=tca(seg,side,tv);
 const ts=new Date().toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour12:false});
 if(mode==='PAPER_ONLY'){
  db.prepare('INSERT INTO orders(ts,symbol,seg,side,qty,price,tca_total,mode,status,order_id) VALUES(?,?,?,?,?,?,?,?,?,?)')
    .run(ts,symbol,seg,side,qty,price,c.total,'PAPER','FILLED','P'+Date.now());
  incQuota(seg);
  tg(`📄 <b>PAPER FILLED</b>\n${side} ${qty} ${symbol} @ ₹${price}\nSeg: ${seg.toUpperCase()} · TCA ₹${c.total.toFixed(2)}\nQuota: ${usedOf(seg)}/${CFG.caps[seg]}`);
  return res.json({message:`PAPER FILLED ${side} ${qty} ${symbol} @ ₹${price} · TCA ₹${c.total.toFixed(2)}`});
 }
 if(process.env.LIVE_TRADING_ENABLED!=='true') return res.status(403).json({error:'LIVE blocked: set LIVE_TRADING_ENABLED=true in .env'});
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
  tg(`🔴 <b>LIVE PIPELINE OK</b>\nOrder ${o.order_id} placed & cancelled @ ₹${safePrice}\nSymbol: ${symbol}`);
  res.json({message:`LIVE pipeline OK · placed & cancelled order ${o.order_id} @ ₹${safePrice}`});
 }catch(e){tg(`❌ <b>LIVE REJECT</b>\n${symbol}: ${e.message}`);res.status(500).json({error:'Broker: '+e.message});}
});

app.listen(process.env.PORT||3000,()=>{
  console.log('🚀 v9.2 (Telegram) live on http://localhost:'+(process.env.PORT||3000));
  tg('🚀 <b>Node09-Master v9.2</b>\nServer started · Telegram alerts ON');
});
