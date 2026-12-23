(function(){
if(window.__liveSnd)return;window.__liveSnd=1;
// dashboard/headbar.js 의 SOUND 기능과 동일 (localStorage 키 tvSound 공유: 한쪽에서 켜면 다른 쪽도 ON 상태)
var css='.snd-box{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:#9aa3b2;flex:none}.snd-btn.on{background:#1f3a3a!important;border-color:#3d7c7c!important}.snd-last{font-variant-numeric:tabular-nums;white-space:nowrap;padding:2px 4px;border-radius:4px}.snd-last.flash{animation:sndf .7s ease-out}@keyframes sndf{from{background:#fff1a8;color:#000}to{background:transparent}}@media(max-width:640px){.snd-last{display:none}}';
var st=document.createElement('style');st.textContent=css;document.head.appendChild(st);
var eb=document.getElementById('editBtn');if(!eb)return;
var box=document.createElement('span');box.className='snd-box';box.innerHTML='<button id="sndBtn" class="snd-btn" type="button"></button><span id="sndLast" class="snd-last"></span>';
eb.parentNode.insertBefore(box,eb.nextSibling);
document.getElementById('sndBtn').addEventListener('click',function(){sndToggle();});
// ===== 큰 체결 소리 (BTC 무기한선물 100만 달러 이상 체결 시 종소리) =====
// 바이낸스·바이비트·OKX 공개 체결 스트림을 직접 받아, 한 건이 기준 금액 이상이면 소리를 냄.
// 매수(시장가 매수)는 코인 획득 소리, 매도는 하강 아르페지오. 금액이 크면 여러 번 울림.
const SND = { on: false, min: 1000000, ctx: null, bus: null, verb: null, cur: 0, ends: [], ws: [], last: null, timers: [] };
try { SND.on = localStorage.getItem('tvSound') === 'on'; } catch (e) {}
const UP_NOTES = [659.26, 830.61, 987.77, 1318.51], DN_NOTES = [493.88, 369.99, 293.66, 246.94];

function sndAudio() {
  if (!SND.ctx) {
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) return false;
    const ctx = SND.ctx = new C();
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -16; comp.ratio.value = 4; comp.attack.value = 0.003; comp.release.value = 0.2;
    comp.connect(ctx.destination);
    SND.bus = ctx.createGain(); SND.bus.gain.value = 1.4; SND.bus.connect(comp);
    // 짧은 잔향(노이즈를 점점 줄여 만든 울림)
    const n = Math.floor(ctx.sampleRate * 1.0), ir = ctx.createBuffer(2, n, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) { const d = ir.getChannelData(ch); for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 3.5); }
    const cv = ctx.createConvolver(); cv.buffer = ir;
    SND.verb = ctx.createGain(); SND.verb.gain.value = 0.18; SND.verb.connect(cv); cv.connect(comp);
  }
  if (SND.ctx.state === 'suspended') SND.ctx.resume();
  return true;
}

// 종소리 한 음: 기본음 + 2배·3배 배음이 빠르게 줄어듦
function sndBell(freq, vol, len, delay) {
  const ctx = SND.ctx, now = ctx.currentTime;
  SND.ends = SND.ends.filter(t => t > now);
  const busy = SND.ends.length;
  if (busy > 200) return;
  if (SND.cur < now) SND.cur = now + 0.02;
  const t0 = delay == null ? SND.cur : SND.cur + delay;
  if (delay == null) SND.cur += busy <= 10 ? 0.08 : busy <= 20 ? 0.04 : 0.02;
  SND.ends.push(t0 + len);
  [[1, 1], [2, 0.35], [3, 0.12]].forEach(([mul, amp], k) => {
    if (busy > 20 && k) return; // 소리가 많이 겹치면 배음은 생략
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = 'sine'; o.frequency.setValueAtTime(freq * mul, t0);
    const d = len / (1 + k * 0.8), v = Math.max(0.0011, vol * amp);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(v, t0 + 0.004);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + d);
    o.connect(g); g.connect(SND.bus); if (busy <= 20) g.connect(SND.verb);
    o.start(t0); o.stop(t0 + d + 0.03);
  });
}

// 한 음: 모양(type)·높이·시작 시각·길이·크기. 네모파는 저역 필터로 부드럽게
function sndNote(freq, type, t0, dur, vol, decay) {
  const ctx = SND.ctx, o = ctx.createOscillator(), g = ctx.createGain(), lp = ctx.createBiquadFilter();
  o.type = type; o.frequency.setValueAtTime(freq, t0);
  lp.type = 'lowpass'; lp.frequency.value = type === 'square' ? 3000 : 8000;
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(Math.max(0.0011, vol), t0 + 0.005);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
  o.connect(lp); lp.connect(g); g.connect(SND.bus);
  o.start(t0); o.stop(t0 + dur + 0.03);
}
// 상승(매수) = 코인 획득 "띵-딩!", 하락(매도) = 하강 아르페지오 "미-도-라-파-레"
function sndUp(t0, vol) {
  sndNote(987.77, 'square', t0, 0.12, vol * 0.5, 0.2);
  sndNote(1318.51, 'square', t0 + 0.08, 0.5, vol * 0.5, 0.15);
  return 0.6;
}
function sndDown(t0, vol) {
  [659.26, 523.25, 440, 349.23, 293.66].forEach((f, i) => sndNote(f, 'triangle', t0 + i * 0.09, 0.5, vol, 0.2));
  return 0.9;
}
function sndPlay(buy, vol, times) {
  const ctx = SND.ctx, now = ctx.currentTime;
  if (SND.cur < now) SND.cur = now + 0.02;
  if (SND.cur - now > 6) return; // 너무 많이 밀리면 건너뜀
  for (let k = 0; k < times; k++) SND.cur += (buy ? sndUp : sndDown)(SND.cur, vol) * (k < times - 1 ? 0.75 : 0.35);
}

function sndTrade(usd, buy, price, ex) {
  SND.last = { usd, buy, price, ex, t: Date.now() };
  sndLabel();
  if (!SND.on || !SND.ctx) return;
  const m = SND.min;
  // 100만 달러 이상 1번, 1,000만 달러 이상 2번, 1억 달러 이상 3번 울림. 금액이 클수록 조금 더 크게
  const times = usd >= m * 100 ? 3 : usd >= m * 10 ? 2 : 1;
  const vol = Math.min(0.5, 0.22 + Math.log10(usd / m) * 0.1);
  sndPlay(buy, vol, times);
}

// ---- 거래소 체결 스트림 ----
function sndConnect() {
  sndDisconnect();
  const open = (url, onopen, onmsg, name) => {
    let ws;
    try { ws = new WebSocket(url); } catch (e) { return; }
    ws.onopen = () => { ws._ok = true; sndLabel(); if (onopen) onopen(ws); };
    ws.onmessage = ev => { try { onmsg(JSON.parse(ev.data)); } catch (e) {} };
    ws.onclose = () => { if (SND.on && SND.ws.indexOf(ws) >= 0) SND.timers.push(setTimeout(() => { if (SND.on) sndConnect(); }, 5000)); };
    ws._name = name; SND.ws.push(ws);
  };
  // 바이낸스 USDT 무기한 (m=true 이면 매도 주도)
  open('wss://fstream.binance.com/market/ws/btcusdt@aggTrade', null, d => {
    if (d.e !== 'aggTrade') return;
    const p = +d.p, usd = p * +d.q;
    if (usd >= SND.min) sndTrade(usd, !d.m, p, 'Binance');
  }, 'binance');
  // 바이비트 USDT 무기한
  open('wss://stream.bybit.com/v5/public/linear', ws => {
    ws.send(JSON.stringify({ op: 'subscribe', args: ['publicTrade.BTCUSDT'] }));
    SND.timers.push(setInterval(() => { try { ws.send('{"op":"ping"}'); } catch (e) {} }, 20000));
  }, d => {
    if (!d.topic || !d.data) return;
    d.data.forEach(t => { const p = +t.p, usd = p * +t.v; if (usd >= SND.min) sndTrade(usd, t.S === 'Buy', p, 'Bybit'); });
  }, 'bybit');
  // OKX USDT 무기한 (계약 1개 = 0.01 BTC)
  open('wss://ws.okx.com/ws/v5/public', ws => {
    ws.send(JSON.stringify({ op: 'subscribe', args: [{ channel: 'trades', instId: 'BTC-USDT-SWAP' }] }));
    SND.timers.push(setInterval(() => { try { ws.send('ping'); } catch (e) {} }, 20000));
  }, d => {
    if (!d.data || !d.arg || d.arg.channel !== 'trades') return;
    d.data.forEach(t => { const p = +t.px, usd = p * +t.sz * 0.01; if (usd >= SND.min) sndTrade(usd, t.side === 'buy', p, 'OKX'); });
  }, 'okx');
}
function sndDisconnect() {
  const old = SND.ws; SND.ws = [];
  old.forEach(ws => { try { ws.close(); } catch (e) {} });
  SND.timers.forEach(t => { clearTimeout(t); clearInterval(t); }); SND.timers = [];
}

// ---- 버튼 ----
function sndFmt(usd) { return usd >= 1e6 ? '\u0024' + (usd / 1e6).toFixed(2) + 'M' : '\u0024' + Math.round(usd / 1e3) + 'K'; }
function sndLabel() {
  const b = document.getElementById('sndBtn'), l = document.getElementById('sndLast');
  if (b) { b.textContent = SND.on ? '🔊 Sound ON' : '🔇 Sound OFF'; b.className = 'snd-btn' + (SND.on ? ' on' : ''); }
  if (l) {
    const x = SND.last;
    if (!SND.on) l.textContent = 'BTC ≥ \u00241M 체결음';
    else if (!SND.ctx) l.textContent = '화면을 한 번 누르면 소리가 나요';
    else if (!x) l.textContent = '체결 기다리는 중… (거래소 연결 ' + SND.ws.filter(w => w._ok && w.readyState === 1).length + '/3)';
    else {
      l.innerHTML = '<b style="color:' + (x.buy ? '#16a34a' : '#dc2626') + '">' + (x.buy ? '▲ 매수 ' : '▼ 매도 ') + sndFmt(x.usd) + '</b> @' +
        Math.floor(x.price).toLocaleString('en-US') + ' · ' + x.ex;
      l.classList.remove('flash'); void l.offsetWidth; l.classList.add('flash');
    }
  }
}
function sndToggle() {
  SND.on = !SND.on;
  try { localStorage.setItem('tvSound', SND.on ? 'on' : 'off'); } catch (e) {}
  if (SND.on) { sndAudio(); sndConnect(); sndPlay(true, 0.3, 1); } else sndDisconnect();
  sndLabel();
}
// 예전에 켜 두었으면: 브라우저는 화면을 한 번 눌러야 소리를 허용하므로 첫 터치 때 다시 켬
if (SND.on) {
  sndConnect();
  const wake = () => { sndAudio(); sndLabel(); window.removeEventListener('pointerdown', wake, true); };
  window.addEventListener('pointerdown', wake, true);
}


sndLabel();
})();
