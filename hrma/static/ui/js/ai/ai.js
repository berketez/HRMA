/* Yapay zekâ paneli: üç motor ekranının ortak bileşeni.

   Sağdan açılır; kullanıcının KENDİ kurduğu Codex ya da Claude komut satırı
   aracıyla konuşur (sunucu tarafı hrma/ai_bridge/). Burada yazılan yalnız
   çerçeve ve ekranla bağdır; iki parça olduğu gibi kullanılır:
     static/js/ai_bridge_panel.js   sohbet, araç satırları, onay kartı
     static/js/ai_assistant.js      bağlam paketi, öneri şeması, önce/sonra
                                    tablosu, onaylı uygulama, kopyala-yapıştır
   İkisi panel İLK açıldığında yüklenir; açılmadan köprüye ne istek gider ne
   süreç başlar.

   Ekrandan okuduğu, üç ekranın zaten yayımladığıdır:
     <html data-ekran>, #form alanları, window.currentResults, #ekran.bayat,
     #hesapla. Proje ile saklanan hedef: #ekran[data-hedef].
   Kanca: import('./ai/ai.js') (cekirdek.js yaması; kati.js ve sivi.js kendi
   satırlarıyla da getirir, modül bir kez koşar).

   Bu panelde giriş kutusu YOKTUR: giriş ya sağlayıcının kendi sayfasında ya
   da kullanıcının terminalinde yapılır. */
import { $, $$, T, TF, IK, tost } from '../cekirdek.js';

const E = document.getElementById('ekran'), EKRAN = document.documentElement.dataset.ekran;
const TUR = { hibrit: 'hybrid', kati: 'solid', sivi: 'liquid' }[EKRAN];
const HESAP_ISLEVI = 'hrmaYeniHesapla', YONERGE = { claude: 'claude' };
const D = { kap: null, sohbet: null, yardimci: null, uyarilar: null, acik: false, kuruluyor: null };

const oge = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
const dugme = (sinif, metin, f) => { const b = oge('button', sinif, metin); b.type = 'button'; if (f) b.addEventListener('click', f); return b; };
const getir = (etiket, o) => new Promise((t, h) => { const e = document.createElement(etiket); Object.assign(e, o); e.onload = t; e.onerror = () => h(new Error(o.src || o.href)); document.head.append(e); });

/* ---------- ekranla bağ ---------- */
const alanlar = () => Object.fromEntries($$('#form input[id],#form select[id]').map(e => [e.id, e.type === 'checkbox' ? e.checked : e.value]));
const projeAdi = () => new URLSearchParams(location.search).get('project') || null;
/* bağlamın alan listesi ve proje adı eski sayfada proje şeridinden okunur; yeni ekranda karşılığı form ve adres çubuğudur */
/* birim yeni formda etikette değil kutunun içindedir ([data-birim]). Kapalı
   başlık altındaki alan "ekranda değil" sayılmasın diye başlıklar bu çağrı
   boyunca açılır (çizim araya girmez). */
function acikFormla(f) { const l = $$('#form .ic[hidden],.calis[hidden]'); l.forEach(k => { k.hidden = false; }); try { return f(); } finally { l.forEach(k => { k.hidden = true; }); } }
function seritle(f) { $$('#form [data-birim]').forEach(i => { const e = document.getElementById(i.dataset.birim); if (e) e.dataset.unit = i.textContent.trim(); }); const eski = window.HRMAProjectBar; window.HRMAProjectBar = { _buildPayload: () => ({ inputs: { fields: alanlar() } }), _state: { savedName: projeAdi() } }; try { return f(); } finally { if (eski === undefined) delete window.HRMAProjectBar; else window.HRMAProjectBar = eski; } }
const bekle = ms => new Promise(t => setTimeout(t, ms));
/* "Uygula ve hesapla": ekranın kendi Hesapla düğmesi; dönüş hesap bitince */
window[HESAP_ISLEVI] = async () => { await bekle(90); $('#hesapla').click(); await bekle(60); while ($('#hesapla') && $('#hesapla').disabled) await bekle(120); };

/* Uyarılar ekranda okunan kümedir: her motorun kendi veri.js'i */
async function uyariOkuyucu() {
  const m = await import(TUR === 'liquid' ? '../sivi_veri.js' : TUR === 'solid' ? '../kati/veri.js' : '../hibrit/veri.js');
  const oku = TUR === 'solid' ? m.uyarilar : y => m.modelKur(y, {}, null).UYAR;
  return y => oku(y).map(u => ({ code: u.kod || null, severity: u.s === 'kritik' ? 'critical' : u.s === 'bilgi' ? 'info' : 'warning', text: u.m }));
}

/* ---------- kopyala-yapıştır yardımcısı (bağlam ve öneri de ondan) ---------- */
function yardimciKur() {
  const H = window.HRMAAI, k = oge('div'); k.dataset.motorType = TUR; k.dataset.hrmaVersion = document.documentElement.dataset.surum || '';
  Object.assign(H.ADAPTORLER[TUR], { hesapIslevi: HESAP_ISLEVI, uyarilar: D.uyarilar });
  const p = new H._Panel(document, k); p.kur(); p.acKapa(true);
  ['baglam', 'denetle', 'uygula', 'formDegerleri', 'devam', 'kopyala'].forEach(a => { const f = p[a].bind(p); p[a] = (...x) => acikFormla(() => seritle(() => f(...x))); });
  p.sonucDurumu = r => !r ? 'not_calculated' : E.classList.contains('bayat') ? 'stale' : 'calculated';
  const uygula = p.uygula; p.uygula = h => { const n = uygula(h); if (n) { document.dispatchEvent(new Event('ui:form-yazildi')); if (!h) tost(T('ui.ai.uygulandi')); oneriYaz(); } return n; };
  p.hedef.value = E.dataset.hedef || ''; p.hedef.addEventListener('input', () => { E.dataset.hedef = p.hedef.value; document.dispatchEvent(new Event('ui:form-yazildi')); });
  /* "Öneriyi denetle" kopyala-yapıştır yolunun içinde: tablo orada görünür */
  $('[data-ai-act=check]', k).addEventListener('click', () => { const y = $('.hrma-ai-paste', k).parentNode; if (p.onizleme.parentNode !== y) y.append(p.onizleme); oneriYaz(); }, true);
  return p;
}
/* sohbetten gelen öneri: yazışmanın üstünde açılan tabla; "Uygula" denmeden form değişmez */
function oneriAc(metin) { const p = D.yardimci, y = $('.aip-oneri div', D.kap); p.yap.value = metin; y.append(p.onizleme, p.durum); p.denetle(); oneriYaz(); $('.aip-oneri', D.kap).focus(); return true; }
function oneriYaz() { const o = $('.aip-oneri', D.kap), p = D.yardimci; if (o) o.hidden = !(o.contains(p.onizleme) && p.onizleme.firstChild); }
function oneriKapat() { D.yardimci.onizleme.replaceChildren(); D.yardimci.sonOnizleme = null; oneriYaz(); }

/* ---------- sohbet ---------- */
async function anahtarAl() { const r = await fetch('/api/ui/ai/anahtar', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-HRMA-UI': '1' }, body: '{}', cache: 'no-store', credentials: 'same-origin' }), d = await r.json().catch(() => ({})); if (!r.ok || !d.anahtar) throw new Error(d.error || 'HTTP ' + r.status); return d.anahtar; }
const HAZIR = [['ozet', 'ui.ai.ozet', 'ui.ai.ozetIstem'], ['uyari', 'ui.ai.uyari', 'ui.ai.uyariIstem'], ['oneri', 'ui.ai.oneri', 'ui.ai.oneriIstem']];
function sor(istem) { const s = D.sohbet; s.inputEl.value = istem; s.ctxBox.checked = true; s.send(); }

function sohbetKur(kap, anahtar) {
  const s = window.HRMAAiBridge.mount(kap, { token: anahtar, getContext: () => D.yardimci.metniKur(D.yardimci.baglam()), onProposal: oneriAc });
  const hz = oge('div', 'aip-hazir'); hz.setAttribute('role', 'group'); HAZIR.forEach(([k, , i]) => { const b = dugme('dug', '', () => sor(T(i))); b.dataset.hz = k; hz.append(b); });
  const on = oge('section', 'aip-oneri'), ob = oge('header'), ok = dugme('aip-x', '×', oneriKapat); on.tabIndex = -1; on.hidden = true; ob.append(oge('h3'), ok); on.append(ob, oge('div'));
  s.box.insertBefore(on, s.inputEl.closest('form')); s.box.insertBefore(hz, s.inputEl.closest('form'));
  D.sohbet = s;
  /* giriş: kutu yok; ne yapılacağı yazar. loginHelp kod kutusu kurardı, burada yalnız cümle döner */
  s.loginHelp = () => oge('p', '', T('ui.ai.girisSuruyor'));
  const kurulum = s.renderSetup.bind(s);
  s.renderSetup = key => { const once = s.setupKey; kurulum(key); if (s.setupKey !== once) kurulumYaz(s); };
  const durum = s.renderState.bind(s); s.renderState = () => { durum(); hazirYaz(); };
  const etiket = s.relabel.bind(s); s.relabel = () => { etiket(); cerceveYaz(); };
  s.relabel();
}
function kurulumYaz(s) {
  const d = s.state, k = s.setupEl; if (!d || d.checking || d.login.active) return;
  const p = $('p', k), g = d.problem === 'not_installed' ? 'kur' : !d.problem && d.auth === 'signed_out' ? 'giris' : ''; if (!g || !p) return;
  p.textContent = T(`ui.ai.${g}.${s.provider}`);
  if (g === 'giris' && YONERGE[s.provider]) { const b = $('.hrma-aib-primary', k); if (b) b.remove(); const c = oge('code', 'aip-komut', YONERGE[s.provider]); p.after(c); }
}
function hazirYaz() {
  const s = D.sohbet, y = window.currentResults, acik = !s.sendBtn.hidden && !s.sendBtn.disabled;
  $$('.aip-hazir button', D.kap).forEach(b => { b.disabled = !acik || !y; b.title = y ? (E.classList.contains('bayat') ? T('ui.ai.bayat') : '') : T('ui.ai.onceHesapla'); });
}

/* ---------- çerçeve ---------- */
function cerceveYaz() {
  if (!D.kap) return; const k = D.kap;
  k.setAttribute('aria-label', T('ui.ai.baslik')); $('.aip-bas h2', k).textContent = T('ui.ai.baslik'); const x = $('.aip-bas .aip-x', k); x.setAttribute('aria-label', T('ui.ai.kapat')); x.title = T('ui.ai.kapat');
  $('.aip-kopya>summary span', k).textContent = T('ui.ai.kopya'); $('.aip-kopya>p', k).textContent = T('ui.ai.kopyaNot');
  const h = $('.aip-hazir', k); if (h) { h.setAttribute('aria-label', T('ui.ai.hazir')); HAZIR.forEach(([a, m]) => { $(`[data-hz=${a}]`, h).textContent = T(m); }); }
  const o = $('.aip-oneri', k); if (o) { $('h3', o).textContent = T('ui.ai.oneriBas'); const b = $('.aip-x', o); b.setAttribute('aria-label', T('ui.ai.oneriKapat')); b.title = T('ui.ai.oneriKapat'); }
}
async function kur() {
  await Promise.all([getir('script', { src: '/static/js/ai_bridge_panel.js' }), window.HRMAAI ? 0 : getir('script', { src: '/static/js/ai_assistant.js' }), uyariOkuyucu().then(f => { D.uyarilar = f; })]);
  const k = oge('aside', 'aip'), b = oge('header', 'aip-bas'), g = oge('div', 'aip-govde'), d = oge('details', 'aip-kopya'), s = oge('summary'); k.id = 'aip';
  s.innerHTML = IK.ac; s.append(oge('span')); b.append(oge('h2'), dugme('aip-x', '×', kapat)); D.kap = k;
  D.yardimci = yardimciKur(); d.append(s, oge('p'), D.yardimci.kap); k.append(b, g, d); document.body.append(k);
  /* odak gönderirken pasifleşen düğmedeyse belgeye düşer: Escape orada da dinlenir */
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && D.acik && (k.contains(e.target) || e.target === document.body) && !$('.menu[open]') && !$('#hrmaAiModal') && !$('dialog[open]')) { e.stopPropagation(); kapat(); } });
  cerceveYaz();
  try { sohbetKur(g, await anahtarAl()); } catch (e) { const p = oge('p', 'aip-hata', TF('ui.ai.acilamadi', { neden: e.message })); p.setAttribute('role', 'alert'); g.append(p); d.open = true; }
}
async function ac() {
  if (D.acik) return; D.acik = true; dugmeYaz();
  try { await (D.kuruluyor = D.kuruluyor || kur()); } catch (e) { D.kuruluyor = null; D.acik = false; dugmeYaz(); tost(TF('ui.ai.acilamadi', { neden: e.message }), 8000); return; }
  if (!D.acik) return;
  D.kap.hidden = false; document.body.classList.add('aip-acik'); if (D.sohbet) { D.sohbet.open(); D.sohbet.inputEl.focus({ preventScroll: true }); } else $('.aip-x', D.kap).focus();
}
function kapat() { if (!D.acik) return; D.acik = false; document.body.classList.remove('aip-acik'); if (D.kap) D.kap.hidden = true; if (D.sohbet) D.sohbet.close(); dugmeYaz(); const b = $('.aipb'); if (b) b.focus(); }

/* ---------- üst çubuktaki düğme ---------- */
function dugmeYaz() { const b = $('.ust .aipb', E); if (b) { b.setAttribute('aria-expanded', D.acik); b.classList.toggle('a', D.acik); } }
let izlenen = null;
function dugmeKur() {
  const u = $('.ust', E), y = u && ($('.akm', u) || $('.menu', u)); if (!y) return; let b = $('.aipb', u);
  if (!b) { b = dugme('aipb', T('ui.ai.dugme'), () => D.acik ? kapat() : ac()); b.setAttribute('aria-controls', 'aip'); }
  if (y.nextElementSibling !== b) y.after(b); dugmeYaz();
  if (u !== izlenen) { izlenen = u; new MutationObserver(dugmeKur).observe(u, { childList: true }); }   /* "Dışa aktar" sonradan gelir */
}
if (E && TUR && !window.__hrmaAip) {
  window.__hrmaAip = 1; await Promise.all([getir('link', { rel: 'stylesheet', href: '/static/ui/css/ai.css' }), getir('script', { src: '/static/ui/i18n/i18n_ui_ai.js' })]); dugmeKur();
  /* üst çubuk dil değişince yeniden kurulur */
  new MutationObserver(l => { if (l.some(q => q.type === 'childList')) dugmeKur(); else if (D.sohbet && D.acik) hazirYaz(); }).observe(E, { childList: true, attributes: true, attributeFilter: ['class'] });
}
export { ac, kapat };
