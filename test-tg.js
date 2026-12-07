require('dotenv').config();

const token = process.env.TELEGRAM_BOT_TOKEN;
const chat = process.env.TELEGRAM_CHAT_ID;

console.log('--- DEBUG INFO ---');
console.log('Token found:', !!token);
console.log('Chat ID found:', !!chat);
console.log('Chat ID value:', chat);

if (!token || !chat) {
  console.error('❌ ERROR: Check your .env file. Token or Chat ID is missing.');
  process.exit(1);
}

console.log('Sending message...');

fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ chat_id: chat, text: '✅ Node09 Telegram Test Successful!' })
})
.then(res => res.json())
.then(data => {
  console.log('Telegram API Response:', data);
  if(data.ok) console.log('🎉 SUCCESS! Check your Telegram app.');
  else console.log('❌ FAILED. Response:', data);
})
.catch(err => console.error('Network Error:', err));
