/* Analiz ekranı (/yeni/analiz): seçili motorun analizleri tek düzende.
   Motor kaynak.js'ten (kayıtlı proje ya da son hesap); her analiz kendi
   dosyasında: uygun mu, girdi alanları, istek gövdesi, koşu, hüküm, görsel,
   sayılar, ayrıntı. Koşular birbirinden bağımsızdır. */
import { $, $$, T, TF, esc, nf, say, IK, ustBar, armaCiz, tost } from '../cekirdek.js';
import * as P from '../proje.js';
import { grafik } from '../grafik.js';
import { sonHesap, projedenHesapla } from './kaynak.js';
import { Durduruldu } from './kosu.js';
import { donusAdresi, eskiSerit, bakildi, hesapsizMotor, hesapsizYaz } from '../oturum.js';
import cfd from './cfd.js';
import akis3b from './akis3b.js';
import jet3b from './jet3b.js';
import yanma from './yanma.js';
import oda from './oda.js';
import yapisal from './yapisal.js';
import gerilme3b from './gerilme3b.js';
import titresim from './titresim.js';
import isil from './isil.js';
import calkanti from './calkanti.js';
import belirsizlik from './belirsizlik.js';
import tarama from './tarama.js';
import turbopompa from './turbopompa.js';
import kararlilik from './kararlilik.js';
import gecici from './gecici.js';
const AN = [cfd, akis3b, jet3b, yanma, oda, kararlilik, gecici, yapisal, gerilme3b, titresim, isil, calkanti, turbopompa, belirsizlik, tarama], E = $('#ekran'), ADRES = '/yeni/analiz', TON = { iyi: IK.tamam, uyari: IK.uyari, kotu: IK.uyari, bilgi: IK.bilgi };
let motor = null, sec = 'cfd', D = {}, yukleniyor = null, motorHata = '', temizle = [], hesapsiz = null;
const an = id => AN.find(a => a.id === id), motorSuzgeci = k => window.AnalysisDock._setMotorType(k.tur);

/* ---------- durum ---------- */
function sifirla(k) { Object.values(D).forEach(d => d.kes && d.kes.abort()); motor = k; D = {}; if (!k) return; bakildi(k); hesapsiz = null; motorSuzgeci(k); window.currentResults = k.sonuc; window.UncertaintyPanel._setOutputAmbientFromInputs(k.govde); AN.forEach(a => ilkHal(a, k)); }
function ilkHal(a, k) { const neden = a.uygun(k), hazir = !neden && a.hazir ? a.hazir(k) : null; D[a.id] = { hal: neden ? 'yok' : hazir ? 'tamam' : 'bos', neden, y: hazir, sabit: !!hazir && !a.yeniden, v: {} }; if (!neden && (!hazir || a.yeniden)) a.alanlar(k).forEach(f => { D[a.id].v[f.id] = f.deger; }); if (a.onerilen && !neden && (!hazir || a.yeniden)) Object.assign(D[a.id].v, a.onerilen(k, D[a.id].v)); }
/* Analizin sunucuya sorması gereken bir şey varsa (3B gerilme: motorda hangi parçalar var) ekrana ilk girişte sorulur */
function sorgula(a) { const k = motor, d = k && D[a.id]; if (!d || !a.hazirla || d.soruldu) return; d.soruldu = true; d.hal = 'sor'; a.hazirla(k).then(() => { if (motor !== k || D[a.id] !== d) return; ilkHal(a, k); D[a.id].soruldu = true; kenarYaz(); if (sec === a.id) panoYaz(); }); }
/* Birden çok parçalı analiz (a.bolum): her parçanın sonucu kendi yerinde durur */
function bolumDegis(a, d, eski, yeni) { const S = d.bolumler || (d.bolumler = {}); S[eski] = { hal: d.hal, y: d.y, neden: d.neden, not: d.not }; Object.assign(d, { hal: 'bos', y: null, neden: '', not: '' }, S[yeni]); }
/* kutu metni → değer: seçici metin kalır, sayı alanı boşsa verilmemiştir (Merkez readForm kuralı) */
function degerler(a) { const v = {}; a.alanlar(motor).forEach(f => { const h = D[a.id].v[f.id]; if (f.sec) { v[f.id] = h; return; } const n = parseFloat(String(h).replace(',', '.')); if (isFinite(n)) v[f.id] = n; }); return v; }

/* ---------- iskelet ---------- */
const ad = () => motor || hesapsiz ? (motor ? motor.ad : hesapsiz.proje) || T('ui.adsiz') : T('ui.az.motorSecilmedi');
const gorNav = () => { if (!motor) return ''; const t = donusAdresi(P.YOL[motor.tur], motor.ad); return `<nav class="gor" aria-label="${esc(T('ui.gorunumler'))}">${['calisma', 'cad', 'ates', 'sonuc'].map(g => `<a href="${esc(t)}#${g}">${esc(T('ui.gor.' + g))}</a>`).join('')}<a href="#${sec}" aria-current="page">${esc(T('ui.az.ad'))}</a><a href="/yeni/ucus${motor.ad ? '?project=' + encodeURIComponent(motor.ad) : ''}">${esc(T('ui.ucus'))}</a></nav>`; };
const ust = () => ustBar(`<details class="menu"><summary aria-label="${esc(T('ui.projeMenusu'))}"><span class="pr"></span>${IK.asagi}</summary><div class="acilir"><button data-is="ac">${esc(T('ui.projeAc'))}…</button>${motor && motor.ad ? `<button data-is="yenile">${esc(T('ui.az.motorYenile'))}</button>` : ''}</div></details>` + gorNav());
function kabuk() { E.innerHTML = ust() + `<div class="sonuc an"><nav class="kenar" aria-label="${esc(T('ui.az.analizler'))}"></nav><main class="pano"></main></div>`; armaCiz(); $('.pr', E).textContent = ad(); document.title = `HRMA, ${T('ui.az.ad')}`; seritKoy(); }
/* çalışma alanında girdi değişti, yeniden hesaplanmadı: buradaki motor eskidir */
function seritKoy() { const e = $('.eskimot', E), s = motor && eskiSerit(motor, P.YOL[motor.tur]); if (e) e.remove(); E.classList.toggle('eskili', !!s); if (s) $('.ust', E).after(s); }
/* tarayıcının belleğinden dönen sayfa: bu arada yeniden hesaplanan motor okunur */
addEventListener('pageshow', e => { if (e.persisted && motor) sonHesap().then(s => s && s.tur === motor.tur && s.ad === (motor.ad || '') && s.zaman > motor.zaman ? location.reload() : seritKoy()); });
function kenarYaz() {
  const k = $('.kenar', E); k.innerHTML = AN.map(a => { const d = D[a.id]; return `<button data-an="${a.id}" ${a.id === sec ? 'aria-current="true"' : ''} ${motor ? '' : 'disabled'} class="${d ? d.hal : ''}"><span>${esc(T('ui.az.' + a.id))}</span><em></em></button>`; }).join('') + `<div class="kdip"><p class="an-mot"></p></div>`;
  AN.forEach(a => { const d = D[a.id], e = $(`[data-an=${a.id}] em`, k); e.textContent = !d ? '' : d.hal === 'tamam' ? (a.yok && a.yok(d.y) ? '–' : a.ozet(d.y)) : d.hal === 'kosuyor' ? sure(d) : d.hal === 'yok' || d.hal === 'sor' ? (d.hal === 'yok' ? '–' : '') : d.hal === 'hata' ? '!' : ''; });
  const m = $('.an-mot', k); if (motor) { m.append(T({ hybrid: 'ui.hibrit', solid: 'ui.kati', liquid: 'ui.sivi' }[motor.tur])); const s = document.createElement('span'); s.textContent = TF('ui.az.hesapSaati', { s: new Date(motor.zaman).toLocaleTimeString(window.I18N.lang === 'tr' ? 'tr-TR' : 'en-GB', { hour: '2-digit', minute: '2-digit' }) }); m.append(s); }
}
const sure = d => { const s = Math.floor((performance.now() - d.t0) / 1000); return d.top ? `${nf(100 * d.yap / d.top)} %` : `${s} s`; };

/* ---------- girdi satırı ---------- */
function alanHtml(a, f) { const v = D[a.id].v[f.id], b = `anf_${a.id}_${f.id}`; return `<div class="an-al" data-f="${f.id}"><label for="${b}" ${f.ipucu ? `title="${esc(f.ipucu)}"` : ''}>${esc(f.ad)}</label><span class="k">${f.sec ? `<select id="${b}">${f.sec.map(([o, m]) => `<option value="${esc(o)}" ${o === v ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select>` : `<input id="${b}" type="number" step="${f.tam ? 1 : 'any'}" value="${esc(v)}" placeholder="${esc(f.yer || '')}">${f.birim ? `<i>${esc(f.birim)}</i>` : ''}`}</span></div>`; }
function sakla(a) { if (!a.sakla) return; const g = a.sakla(D[a.id].v, motor); Object.entries(g).forEach(([f, s]) => { const e = $(`.an-al[data-f=${f}]`, E); if (e) e.hidden = s; }); }

/* ---------- pano ---------- */
/* İsteğe bağlı kancalar: etiket() başlıkta kalıcı damga; ornekVar(k) kayıtlı
   örneğin adı, ornekAl/ornekCiz ayrı görünüm (motorun sonucu D[id].y'ye
   dokunmaz); araKur(g, birak) koşarken ara sonuç çizen işlev; basla(k) henüz
   koşulmamışken yazılacak satırlar. */
function bezeli(bol, a, d) {
  if (a.etiket) { const e = document.createElement('em'); e.className = 'ya-etk'; e.textContent = a.etiket(); $('.an-huk h2', bol).append(e); }
  if (a.ornekVar && a.ornekVar(motor)) { const b = document.createElement('button'); b.className = 'dug'; b.type = 'button'; b.dataset.ornek = ''; b.textContent = T(d.ornek ? 'ui.az.y.ornekKapat' : 'ui.az.y.ornekAc'); $('.an-bas', bol).append(b); }
}
async function ornekYaz(p, a, d) {
  const bol = document.createElement('section'); bol.className = 'sbol an-bol'; bol.dataset.hal = 'ornek'; bol.innerHTML = '<header class="pbas an-bas"><div class="an-huk"><h2><span></span></h2><p></p></div></header><div class="an-gov"></div>'; $('h2 span', bol).textContent = T('ui.az.y.ornekBas'); $('.an-huk p', bol).textContent = T('ui.az.y.ornekAlt'); bezeli(bol, a, d); p.replaceChildren(bol); const g = $('.an-gov', bol);
  try { if (!d.ornekY) { neden(g, T('ui.az.y.ornekYukle'), []); d.ornekY = await a.ornekAl(a.ornekVar(motor)); } if (!bol.isConnected || !d.ornek) return; a.ornekCiz(g, d.ornekY, f => temizle.push(f)); } catch (e) { if (bol.isConnected) neden(g, T('ui.az.gorselYok'), [e.message]); }
}
function panoYaz() {
  temizle.splice(0).forEach(f => f()); const p = $('.pano', E); p.scrollTop = 0; if (!motor) { motorYok(p); return; } const a = an(sec); sorgula(a); const d = D[sec]; if (d.ornek) { ornekYaz(p, a, d); return; } const bol = document.createElement('section'); bol.className = 'sbol an-bol'; bol.dataset.hal = d.hal; const eksik = d.hal === 'tamam' && a.yok ? a.yok(d.y) : null, h = d.hal === 'tamam' && !eksik ? a.hukum(d.y) : null, F = d.hal === 'yok' || d.hal === 'sor' || d.sabit ? [] : a.alanlar(motor), engel = a.engel && F.length ? a.engel(motor, d.v) : null, ana = F.filter(f => f.ana), yan = F.filter(f => !f.ana);
  bol.innerHTML = `<header class="pbas an-bas"><div class="an-huk"><h2>${h ? `<i data-ton="${h.ton}">${TON[h.ton]}</i>` : ''}<span></span></h2><p></p></div></header>${F.length ? `<form class="an-form">${ana.map(f => alanHtml(a, f)).join('')}<div class="an-dug"><button class="dug ana" data-kos type="submit" ${d.hal === 'kosuyor' || engel ? 'hidden' : ''}></button><button class="dug" data-dur type="button" ${d.hal === 'kosuyor' ? '' : 'hidden'}>${esc(T('ui.az.durdur'))}</button></div>${yan.length ? `<details class="an-yan" ${d.yanAcik ? 'open' : ''}><summary>${IK.ac}${esc(T('ui.az.girdiler'))}</summary><div>${yan.map(f => alanHtml(a, f)).join('')}</div></details>` : ''}</form>` : d.hal !== 'yok' && d.hal !== 'sor' && !d.sabit ? `<div class="an-form"><div class="an-dug"><button class="dug ana" data-kos ${d.hal === 'kosuyor' ? 'hidden' : ''}></button><button class="dug" data-dur type="button" ${d.hal === 'kosuyor' ? '' : 'hidden'}>${esc(T('ui.az.durdur'))}</button></div></div>` : ''}<div class="an-gov"></div>`;
  $('h2 span', bol).textContent = h ? h.metin : eksik ? eksik.metin : T('ui.az.' + a.id); $('.an-huk p', bol).textContent = h ? a.alt(d.y) : T('ui.az.ne.' + a.id); const kb = $('[data-kos]', bol); if (kb) kb.textContent = T(d.hal === 'tamam' || d.hal === 'hata' ? 'ui.az.yenidenKos' : 'ui.az.kos'); bezeli(bol, a, d); p.replaceChildren(bol); sakla(a); const bs = a.bolum && $(`.an-al[data-f=${a.bolum}] select`, bol); if (bs) bs.disabled = d.hal === 'kosuyor';
  const g = $('.an-gov', bol); if (d.hal === 'sor') neden(g, T('ui.az.g3.soruluyor'), []); else if (engel) neden(g, T('ui.az.uymaz'), [engel]); else if (d.hal === 'kosuyor') { g.innerHTML = '<div class="an-neden an-dur" role="status"></div>'; durumYaz(); d.araYaz = a.araKur ? a.araKur(g, f => temizle.push(f)) : null; if (d.araYaz && d.ara) d.araYaz(d.ara); } else if (d.hal === 'yok') neden(g, T('ui.az.uymaz'), [d.neden], d.git); else if (d.hal === 'hata') neden(g, T('ui.az.hesaplanamadi'), [d.neden]); else if (d.hal === 'bos') { neden(g, T(d.not ? 'ui.az.durduruldu' : 'ui.az.hesaplanmadi'), d.not ? [d.not] : [].concat(a.basla ? a.basla(d.v, motor) : T('ui.az.basla.' + a.id))); if (a.bosEk) a.bosEk($('.an-neden', g), motor, d.v, y => { if (D[a.id] !== d) return; Object.assign(d, { hal: 'tamam', y }); Object.entries(Object.assign({ level: y.level }, y.inputs)).forEach(([f, v]) => { if (f in d.v) d.v[f] = String(v); }); kenarYaz(); if (sec === a.id) panoYaz(); }); } else if (eksik) neden(g, T('ui.az.eksikBaslik'), eksik.satir.length ? eksik.satir : [T('ui.az.nedenYok')]); else if (d.hal === 'tamam') sonucKur(g, a, d.y);
}
function neden(g, baslik, satir) { const k = document.createElement('div'); k.className = 'an-neden'; const b = document.createElement('b'); b.textContent = baslik; k.append(b); satir.filter(Boolean).forEach(s => { const p = document.createElement('p'); p.textContent = s; k.append(p); }); g.replaceChildren(k); }
function sayiYaz(dl, l) { dl.innerHTML = l.map(s => `<div><dt></dt><dd class="dg${s.dar ? ' dar' : ''}">${s.v == null ? `<span class="yok">${esc(s.yok || T('ui.verilmedi'))}</span>` : `${esc(s.v)}${s.b ? `<small> ${esc(s.b)}</small>` : ''}`}</dd><dd class="alt"></dd></div>`).join(''); $$('dt', dl).forEach((e, i) => { e.textContent = l[i].ad; }); $$('.alt', dl).forEach((e, i) => { e.textContent = l[i].alt || ''; }); }
function sonucKur(g, a, y) {
  g.innerHTML = '<div class="an-ana"><div class="an-gor"><div class="an-ust"></div><div class="an-sahne"></div><p class="an-not" hidden></p><div class="oku an-oku"></div></div><dl class="dortlu"></dl></div><figure class="istg an-alt" hidden><header><h3></h3><div class="oku"></div></header></figure><details class="an-ay"><summary></summary><div></div></details>';
  const dl = $('.dortlu', g), S = () => { const l = a.sayilar(y); dl.hidden = !l.length; $('.an-ana', g).classList.toggle('tek', !l.length); sayiYaz(dl, l); }; S(); const alt = $('.an-alt', g), yer = [];
  const kap = { kok: g, ust: $('.an-ust', g), sahne: $('.an-sahne', g), oku: $('.an-oku', g), oku2: $('.an-alt .oku', g), birak: f => temizle.push(f), yenile: () => panoYaz(), sayilar: S, not: m => { const n = $('.an-not', g); n.hidden = !m; n.textContent = m; }, neden: m => neden($('.an-gor', g), T('ui.az.gorselYok'), [m]), altBaslik: m => { alt.hidden = false; $('h3', alt).textContent = m; }, graf: () => { let e = yer[0]; if (!e) { e = document.createElement('div'); alt.append(e); yer.push(e); } return e; } };
  a.ciz(kap, y); const ay = $('.an-ay', g), ic = $('.an-ay>div', g); $('summary', ay).innerHTML = IK.ac + esc(T('ui.az.ayrinti')); let kuruldu = false; ay.ontoggle = () => { if (!ay.open || kuruldu) return; kuruldu = true; a.ayrinti(y, ekleyici(ic)); if (!ic.children.length) { const p = document.createElement('p'); p.className = 'acikla'; p.textContent = T('ui.az.ayrintiYok'); ic.append(p); } };
}
/* çözücünün cümlesindeki iç ad (istek alanı, modül) kullanıcıya düz sözle yazılır */
const sade = s => { const tr = window.I18N.lang === 'tr'; return s.replace(/outer_ambient \{[^}]*\}/g, tr ? 'ısı taşınım katsayısı, ortam sıcaklığı ve yayma katsayısı' : 'the convection coefficient, the ambient temperature and the emissivity').replace(/\bmaterials_db\b/g, tr ? 'malzeme tablosu' : 'materials table').replace(/^(\d+) analyses are already running \(limit (\d+)\)\. Stop one or wait for it\.$/, (t, n, l) => tr ? `Şu an ${n} analiz koşuyor, aynı anda en çok ${l} koşabilir. Birini durdurun ya da bitmesini bekleyin.` : t); };
/* ayrıntı bölümü: bütün metinler textContent */
const ekleyici = k => { const bas = b => { const s = document.createElement('section'), h = document.createElement('h3'); h.textContent = b; s.append(h); k.append(s); return s; }, liste = (b, l) => { l = [...new Set(l.filter(q => typeof q === 'string' && q.trim()).map(q => q.trim()))]; if (!l.length) return; const s = bas(b), u = document.createElement('ul'); l.forEach(q => { const i = document.createElement('li'); i.textContent = q; u.append(i); }); s.append(u); }, SR = v => typeof v === 'string' ? sade(String(window.I18N.serverText ? window.I18N.serverText(v) : v)) : '';
  return { metinler: (b, l) => liste(b, (l || []).map(SR)), rozetler: (b, t) => liste(b, [...t.children].filter(e => e.style.display !== 'none').map(e => e.textContent.replace(/\s+/g, ' '))),
    tablo: (b, u, l) => { if (!l.length) return; const s = bas(b), w = document.createElement('div'), t = document.createElement('table'); w.className = 'an-tk'; t.className = 'ceat'; const sat = (h, ta) => { const r = document.createElement('tr'); h.forEach(v => { const d = document.createElement(ta); d.textContent = v; r.append(d); }); return r; }, th = document.createElement('thead'), tb = document.createElement('tbody'); th.append(sat(u, 'th')); l.forEach(q => tb.append(sat(q, 'td'))); t.append(th, tb); w.append(t); s.append(w); },
    cizim: (b, f) => { const s = bas(b), ok = document.createElement('div'), g = document.createElement('div'); ok.className = 'oku'; s.append(ok, g); f(g, ok); },
    grafik: (b, o) => { const s = bas(b), ok = document.createElement('div'), g = document.createElement('div'); ok.className = 'oku'; s.append(ok, g); grafik(g, Object.assign({ okuEl: ok }, o)); } }; };

/* ---------- koşu ---------- */
let saat = 0;
function durumYaz() {
  const d = D[sec], k = $('.an-dur', E); if (!k || !d || d.hal !== 'kosuyor') return; if (!k.firstChild) k.innerHTML = '<b></b><progress hidden></progress><span></span>'; const p = $('progress', k), s = Math.floor((performance.now() - d.t0) / 1000), g = sureMetni(s), yaz = (e, m) => { if (e.textContent !== m) e.textContent = m; };
  p.hidden = !d.top; if (d.top) { p.max = d.top; p.value = d.yap; } else p.removeAttribute('value');
  yaz($('b', k), d.top ? `${nf(d.yap)} / ${nf(d.top)}` : g); yaz($('span', k), d.kesiliyor ? T('ui.az.duruyor') : d.top ? `${d.adim}, ${TF('ui.az.gecen', { s: g })}` : d.adim || T('ui.az.ilerlemeYok')); const db = $('[data-dur]', E); if (db) db.disabled = !!d.kesiliyor;
}
const sureMetni = s => s < 60 ? s + ' s' : window.UncertaintyPanel._sureMetni(s);
function tikla() { const k = Object.entries(D).filter(([, d]) => d.hal === 'kosuyor'); if (!k.length) { clearInterval(saat); saat = 0; return; } durumYaz(); k.forEach(([i, d]) => { const e = $(`[data-an=${i}] em`, E); if (e) e.textContent = sure(d); }); }
async function kos(id) {
  const a = an(id), d = D[id], M = motor; if (!d || ['kosuyor', 'yok', 'sor'].includes(d.hal) || d.sabit) return; const kes = new AbortController(), v = degerler(a); Object.assign(d, { hal: 'kosuyor', kes, t0: performance.now(), adim: '', top: 0, yap: 0, y: null, neden: '', not: '', kesiliyor: false, uzak: null, ara: null, araYaz: null });
  const h = { sinyal: kes.signal, adim: m => { d.adim = m; }, ilerle: (n, t, m) => { d.yap = n; d.top = t; d.adim = m; }, is: i => { d.is = i; }, iptal: f => { d.uzak = f; }, ara: q => { d.ara = q; if (sec === id && d.araYaz && !d.ornek) d.araYaz(q); } }; if (!saat) saat = setInterval(tikla, 250); if (sec === id) panoYaz(); kenarYaz();
  /* hata ayıklama ve sınama: gövde kurulamazsa istek gitmez, neden yazılır */
  try { const y = await a.kos(M, v, h); if (motor !== M || D[id] !== d) return; Object.assign(d, { hal: 'tamam', y, sure: (performance.now() - d.t0) / 1000 }); }
  catch (e) { if (motor !== M || D[id] !== d) return; if (e instanceof Durduruldu) Object.assign(d, { hal: 'bos', not: e.message || T('ui.az.durdurNot') }); else { console.error('HRMA analiz', id, e); Object.assign(d, { hal: 'hata', neden: e.message || String(e) }); } }
  if (sec === id) panoYaz(); kenarYaz();
}
function durdur(id) { const d = D[id]; if (!d || d.hal !== 'kosuyor') return; if (d.uzak) { d.kesiliyor = true; durumYaz(); d.uzak().catch(() => {}); return; } d.kes.abort(); }

/* ---------- motor seçimi ---------- */
async function motorYok(p) {
  const b = document.createElement('section'); b.className = 'sbol an-sec'; if (hesapsiz && !yukleniyor) { hesapsizYaz(b, hesapsiz, P.YOL[hesapsiz.tur]); p.replaceChildren(b); return; } b.innerHTML = '<h2></h2><p></p><div class="an-liste"></div>'; $('h2', b).textContent = yukleniyor ? TF('ui.az.motorHesap', { ad: yukleniyor.ad }) : motorHata ? T('ui.az.motorOlmadi') : T('ui.az.motorSec'); $('p', b).textContent = yukleniyor ? T('ui.az.motorAdim.' + yukleniyor.adim) : motorHata || T('ui.az.motorSecAlt'); p.replaceChildren(b); if (yukleniyor) return; const k = $('.an-liste', b);
  let l; try { l = (await P.liste()).filter(q => !q.corrupt && P.YOL[q.motor_type]); } catch (e) { k.textContent = TF('ui.projeOkunamadi', { neden: e.message }); return; } if (!l.length) { k.textContent = T('ui.projeYok'); return; }
  const t = document.createElement('table'); t.className = 'spt'; const tb = document.createElement('tbody'); l.slice(0, 12).forEach(q => { const r = document.createElement('tr'), o = P.ozet(q), h = m => { const d = document.createElement('td'); d.textContent = m; r.append(d); }; h(q.name); h(P.TURAD(q.motor_type)); h(o.itki ? o.itki + ' kN' : ''); h(o.isp ? 'Isp ' + o.isp + ' s' : ''); const d = document.createElement('td'), a = document.createElement('a'); a.className = 'dug'; a.href = ADRES + '?project=' + encodeURIComponent(q.name); a.textContent = T('ui.az.analizEt'); a.setAttribute('aria-label', TF('ui.az.analizEtAd', { ad: q.name })); d.append(a); r.append(d); r.onclick = e => { if (!e.target.closest('a')) location.href = a.href; }; tb.append(r); }); t.append(tb); k.replaceChildren(t);
}
async function projeAc(adi) { yukleniyor = { ad: adi, adim: 'form' }; motorHata = ''; motor = null; hepsi(); const kes = new AbortController(); try { const k = await projedenHesapla(adi, kes.signal, m => { yukleniyor.adim = m; const p = $('.an-sec p', E); if (p) p.textContent = T('ui.az.motorAdim.' + m); }); yukleniyor = null; sifirla(k); } catch (e) { console.error('HRMA analiz motor', e); yukleniyor = null; motorHata = e.message; } hepsi(); }
const IS = { ac: async () => { const p = await P.projeAcPenceresi(); if (p) location.href = ADRES + '?project=' + encodeURIComponent(p.name); }, yenile: () => projeAc(motor.ad) };

/* ---------- kuruluş ---------- */
function hepsi() { kabuk(); kenarYaz(); panoYaz(); gorunurKart(); }
function git(id) { if (!an(id)) return; sec = id; history.replaceState(null, '', location.pathname + location.search + '#' + id); $$('.kenar [data-an]', E).forEach(b => b.toggleAttribute('aria-current', b.dataset.an === id)); const c = $('.gor [aria-current]', E); if (c) c.href = '#' + id; gorunurKart(); panoYaz(); }
/* dar pencerede kart listesi yana kayan tek satırdır: seçili kart görünür kalır */
function gorunurKart() { const k = $('.kenar', E), b = $('[aria-current]', k); if (b && k.scrollWidth > k.clientWidth) k.scrollLeft = b.offsetLeft - (k.clientWidth - b.offsetWidth) / 2; }
E.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.dataset.an) git(b.dataset.an); if (b.dataset.is) IS[b.dataset.is](); if ('dur' in b.dataset) durdur(sec); if ('kos' in b.dataset && !b.closest('form')) kos(sec); if ('ornek' in b.dataset) { D[sec].ornek = !D[sec].ornek; panoYaz(); $('[data-ornek]', E).focus(); } });
E.addEventListener('submit', e => { if (!e.target.matches('.an-form')) return; e.preventDefault(); kos(sec); });
E.addEventListener('input', e => { const f = e.target.closest('.an-al'); if (!f) return; const a = an(sec), v = D[sec].v, eski = v[f.dataset.f]; v[f.dataset.f] = e.target.value; if (a.bolum === f.dataset.f && eski !== e.target.value) { bolumDegis(a, D[sec], eski, e.target.value); panoYaz(); kenarYaz(); $(`.an-al[data-f=${a.bolum}] select`, E).focus(); return; } if (a.onerilen && (f.dataset.f === 'param_type' || f.dataset.f === 'param2_type')) { Object.assign(v, a.onerilen(motor, v, f.dataset.f)); panoYaz(); $(`.an-al[data-f=${f.dataset.f}] select`, E).focus(); return; } sakla(a); });
E.addEventListener('toggle', e => { if (e.target.matches('.an-yan')) D[sec].yanAcik = e.target.open; }, true);
addEventListener('hashchange', () => { const h = location.hash.slice(1); if (an(h) && h !== sec) git(h); });
addEventListener('beforeunload', () => { Object.values(D).forEach(d => { if (d.hal === 'kosuyor' && d.is) navigator.sendBeacon(d.is[0] === '/' ? d.is : `/api/uncertainty-analysis/jobs/${encodeURIComponent(d.is)}/cancel`, new Blob(['{}'], { type: 'application/json' })); }); });
window.I18N.onChange(() => setTimeout(hepsi, 0));
async function kur() {
  const h = location.hash.slice(1); if (an(h)) sec = h; const q = new URLSearchParams(location.search).get('project'), s = await sonHesap(), donus = new URLSearchParams(location.search).has('devam') || performance.getEntriesByType('navigation')[0].type === 'reload';
  /* Uçuş'tan geçiş (devam=1) aynı motordur: kaydedilmemiş girdiyle hesaplanmışsa kayıtlı proje yeniden çözülmez */
  hesapsiz = q ? null : hesapsizMotor(s); if (hesapsiz) hepsi(); else if (q && !(s && s.ad === q && donus)) await projeAc(q); else { if (s) sifirla(s); hepsi(); } document.documentElement.dataset.hazir = '1';
}
/* sınama yüzeyi: hesap yanıtı verilerek açılış ve yanıt yerleştirme */
window.HRMAAnaliz = { motorKoy: k => { sifirla(k); hepsi(); }, sorgula: id => sorgula(an(id)), yanitKoy: (id, y) => { Object.assign(D[id], { hal: 'tamam', y }); if (id !== sec) git(id); else panoYaz(); kenarYaz(); }, durum: id => D[id], git, kos };
kur();
