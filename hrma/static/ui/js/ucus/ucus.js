/* Uçuş ekranı (/yeni/ucus): seçili motorun aracı ve iki uçuşu tek düzende.
   Motor analiz ekranıyla aynı yoldan gelir (analiz/kaynak.js: son hesap ya da
   kayıtlı proje); istek gövdelerini eski uçuş panelleri kurar (kose.js).
   Hızlı uçuş düzlemseldir ve inişe kadar gider, tam uçuş 6 serbestlik
   derecelidir ve tepede biter; ekran ikisini adıyla ayırır. */
import { $, $$, T, TF, esc, nf, say, IK, ustBar, armaCiz, hap, hapBagla, tost } from '../cekirdek.js';
import * as P from '../proje.js';
import { sonHesap, projedenHesapla } from '../analiz/kaynak.js';
import { donusAdresi, eskiSerit, bakildi, hesapsizMotor, hesapsizYaz } from '../oturum.js';
import * as K from './kose.js';
import * as F from './form.js';
import * as M from './model.js';
import { motorla, eksikMetni } from './motor_hukum.js';
import { zamanKur } from './zaman.js';
import * as A from './arac.js';
import { sahne, destek, eksenler, acilar } from './sahne3b.js';
import { calkantiKarti, perdeOneriden } from './calkanti.js';
import { orkKarti } from './ork.js';
import * as C from './care.js';
import * as YUK from './yuk.js';
import * as YOR from './yorunge.js';
/* zaman çizgisi olmayan iki görünüm: kendi dosyasında çizilir, uçuşun ve motorun hazır verisini okur */
const EK = { yuk: YUK, yorunge: YOR };
/* iki görünümün kullanıcı girdileri projeyle birlikte saklanır; girilmemişse kayda alan eklenmez */
const ekKaydi = () => Object.fromEntries(Object.entries(EK).map(([a, m]) => [a, m.sakla()]).filter(q => q[1]));
const ekGeri = b => { const u = ((b && b.inputs && b.inputs.dynamic) || {}).flight || {}; Object.entries(EK).forEach(([a, m]) => m.geriYukle(u[a] || null)); };
const E = $('#ekran'), ADRES = '/yeni/ucus', TON = { iyi: IK.tamam, uyari: IK.uyari, kotu: IK.uyari, bilgi: IK.bilgi };
let motor = null, belge = null, U = {}, bayat = false, kosu = null, gor = 'ucus', kap = 'tam', plan = null, Z = null, G = null, yukleniyor = null, motorHata = '', orkSonuc = null, kosuNo = 0, hesapsiz = null;

/* ---------- iskelet ---------- */
const ad = () => motor || hesapsiz ? (motor ? motor.ad : hesapsiz.proje) || T('ui.adsiz') : T('ui.uc.motorSecilmedi');
const gorNav = () => { if (!motor) return ''; const t = donusAdresi(P.YOL[motor.tur], motor.ad); return `<nav class="gor" aria-label="${esc(T('ui.gorunumler'))}">${['calisma', 'cad', 'ates', 'sonuc'].map(g => `<a href="${esc(t)}#${g}">${esc(T('ui.gor.' + g))}</a>`).join('')}<a href="/yeni/analiz${motor.ad ? '?project=' + encodeURIComponent(motor.ad) + '&devam=1' : ''}">${esc(T('ui.uc.analiz'))}</a><a href="${esc(location.pathname + location.search)}" aria-current="page">${esc(T('ui.uc.ad'))}</a></nav>`; };
const ust = () => ustBar(`<details class="menu"><summary aria-label="${esc(T('ui.projeMenusu'))}"><span class="pr"></span>${IK.asagi}</summary><div class="acilir"><button data-is="ac">${esc(T('ui.projeAc'))}…</button>${motor ? `<button data-is="ork">${esc(T('ui.uc.orkAl'))}…</button>` : ''}${motor && motor.ad ? `<button data-is="kaydet">${esc(T('ui.uc.kaydet'))}</button><button data-is="yenile">${esc(T('ui.uc.motorYenile'))}</button>` : ''}</div></details>` + gorNav());
function kabuk() {
  E.innerHTML = ust() + (motor ? `<main class="uc"><aside class="sol"><div class="uc-form"></div><footer><button class="dug ana" data-is="ucur"></button></footer></aside><section class="uc-orta"><header class="uc-huk"><i></i><div><h2></h2><p class="uc-ned"></p><p class="uc-care"></p><button type="button" class="uc-git" data-is="parasut" hidden></button><p class="uc-bul" role="status" hidden></p><button type="button" class="uc-git" data-is="care" style="display:block" hidden></button></div><a class="dug" href="/launch-site" data-is="dunya"></a></header><div class="uc-bar"><div class="uc-gorn"></div><div class="uc-kaps"></div><p></p></div><div class="uc-sahne"><div class="uc-3b" tabindex="0"><div class="uc-yon" aria-hidden="true"></div><dl class="uc-aci"></dl><p class="uc-snot" hidden></p></div><figure class="uc-prof"></figure><div class="uc-arac" hidden></div><div class="uc-kapak" role="status" hidden></div></div><div class="uc-alt"></div><div class="uc-ek" data-ek="yuk" hidden></div><div class="uc-ek" data-ek="yorunge" hidden></div></section><aside class="sagp"><section class="secp uc-anl"><h2></h2><dl class="dl"></dl></section><section class="ceak uc-olay"><h2></h2><ol></ol></section><section class="ceak uc-son"><h2></h2><dl class="dl"></dl></section><div class="uc-ck"></div><div class="uc-ok"></div><section class="uyk uc-uy"></section></aside></main>` : '<main class="uc-sec"></main>');
  armaCiz(); $('.pr', E).textContent = ad(); document.title = `HRMA, ${T('ui.uc.ad')}`; seritKoy();
}
/* çalışma alanında girdi değişti, yeniden hesaplanmadı: uçan motor eskidir */
function seritKoy() { const e = $('.eskimot', E), s = motor && eskiSerit(motor, P.YOL[motor.tur]); if (e) e.remove(); E.classList.toggle('eskili', !!s); if (s) $('.ust', E).after(s); }
/* tarayıcının belleğinden dönen sayfa: bu arada yeniden hesaplanan motor okunur */
addEventListener('pageshow', e => { if (e.persisted && motor) sonHesap().then(s => s && s.tur === motor.tur && s.ad === (motor.ad || '') && s.zaman > motor.zaman ? location.reload() : seritKoy()); });

/* ---------- hüküm ---------- */
const sureS = () => Math.floor((performance.now() - kosu.t0) / 1000);
function hukumYaz() {
  const b = $('.uc-huk', E); if (!b) return; const i = $('i', b), h2 = $('h2', b), n = $('.uc-ned', b), c = $('.uc-care', b), g = $('.uc-git', b), koy = (ton, bas, ned, care) => { b.classList.remove('bayat'); g.hidden = true; i.innerHTML = TON[ton]; i.dataset.ton = ton; h2.textContent = bas; n.textContent = (ned || []).filter(Boolean).join(' '); c.textContent = (care || []).filter(Boolean).join(' '); c.hidden = !c.textContent; b.dataset.ton = ton; careYaz(b); };
  /* motorundan hafif araç Dünya küresine de gönderilmez: küre gövdeyi 0 sayıp başka bir aracı uçururdu */
  const dn = $('[data-is=dunya]', b); if (dn) dn.hidden = !!K.aracReddi() || (K.govdeKutlesi() || 0) < 0;
  const red = K.aracReddi(); if (red) return koy('kotu', T('ui.uc.h.ucurulamaz'), [red]); if (kosu) return koy('bilgi', T('ui.uc.k.' + kosu.adim), [kosu.metin || (U.hizli && !U.tam ? hizliOzet() : '')]);
  if (U.tamNeden) return koy('kotu', T(U.tamRet === 'vehicle_dry_mass_below_engine' ? 'ui.uc.h.hafif' : 'ui.uc.h.tamYok'), [U.tamNeden, U.hizli ? eksikMetni(motor) : ''], [U.tamRet === 'payload_needs_component_cg' ? T('ui.uc.c.bilesen') : '', U.hizli ? hizliOzet() : U.hizliNeden && U.hizliNeden !== U.tamNeden ? U.hizliNeden : '']); if (!U.tam) return koy('bilgi', T('ui.uc.h.bos'), [T('ui.uc.h.bosAlt')]);
  const h = motorla(M.hukum(U), motor), i2 = M.inis(U.hizli); const ek = [], fm = U.hizli && !bayat ? F.farkMetni() : ''; if (fm) ek.push(fm); const tf = !fm && !bayat && M.tepeFarki(U); if (tf) ek.push(TF('ui.uc.tepeFarki', { a: M.km(tf.b), b: M.km(tf.a) })); const ay = !bayat && M.ayrilma(U); if (ay) ek.push(ay); if (i2.v == null) ek.push(U.hizliNeden ? TF('ui.uc.hizliYok', { neden: U.hizliNeden }) : i2.neden); koy(bayat ? 'uyari' : h.ton, h.bas, [M.yalnizMotor(U.tam) ? TF('arac.engineOnlyNote', { s: nf(U.tam.vehicle_mass.flown_dry_mass_kg, 2) }) : '', ...h.neden, ...ek, bayat ? '' : (M.machUstu(U) || {}).kisa], bayat ? [T('ui.uc.bayat')] : h.care); b.classList.toggle('bayat', bayat); g.hidden = !(i2.v == null && U.hizli && K.alan('parachute_area') == null); g.textContent = T('ui.uc.parasutGir');
}
/* çare arama satırı: düğme, süren deneme ya da bulunan araç (care.js) */
function careYaz(b) {
  const d = $('[data-is=care]', b), p = $('.uc-bul', b), a = kosu && kosu.adim === 'care', r = kosu || bayat ? null : U.care;
  p.textContent = !r || r.durdu ? '' : r.arac ? TF('ui.uc.care.bulundu', { a: C.aracMetni(r.arac), n: nf(r.n) }) : r.neden ? r.neden : TF('ui.uc.care.yok', { n: nf(r.n) }); p.hidden = !p.textContent;
  d.hidden = !(a || !kosu && !bayat && C.careVar(U) && !(r && (r.yok || r.neden))); d.textContent = T(a ? 'ui.uc.care.dur' : r && r.arac ? 'ui.uc.care.uygula' : 'ui.uc.care.ara');
}
let careDur = false;
async function care() {
  if (kosu) { careDur = true; return; } if (U.care && U.care.arac) { C.uygula(U.care.arac); F.ozetle(); kos(); return; }
  const no = ++kosuNo; careDur = false; kosu = { adim: 'care', t0: performance.now(), metin: '' }; saat = setInterval(kosuYaz, 500); kosuYaz(); hukumYaz(); let r;
  try { r = await C.careAra(U.tamGovde, { dur: () => careDur || no !== kosuNo, ilerle: (n, a) => { kosu.metin = TF('ui.uc.care.deneme', { n: nf(n), a: C.aracMetni(a) }); hukumYaz(); } }); } catch (e) { console.error('HRMA ucus', e); r = { neden: e.message || String(e), n: 0 }; }
  clearInterval(saat); kosu = null; if (no !== kosuNo) return; U.care = r; hukumYaz(); kosuYaz(); sagYaz();
}
function hizliOzet() { const m = ((U.hizli.trajectory_data.performance || {}).trajectory_metrics) || {}; return say(m.max_altitude_above_launch_site_m) ? TF(m.launch_site_elevation_m > 0 ? 'ui.uc.hizliTepeYer' : 'ui.uc.hizliTepe', { d: M.km(m.max_altitude), h: M.km(m.max_altitude_above_launch_site_m) + (M.yalnizMotor(U.hizli) ? ` (${T('ui.uc.yalnizMotor')})` : '') }) : ''; }

/* ---------- zaman ve sahne ---------- */
const baglam = () => ({ motor, U, bayat, plan, kosuyor: !!kosu, kose: K, model: M, arac: A });
const seri = () => kap === 'tam' ? U.tam && M.tamSeri(U.tam) : U.hizli && M.hizliSeri(U.hizli);
const yokNeden = () => kap === 'hizli' ? { mach: T('ui.uc.y.duzMach'), alfa: T('ui.uc.y.duzAci'), marj: T('ui.uc.y.duzAci') } : { a: T('ui.uc.y.seri'), marj: T('ui.uc.y.seri') };
function kapsamYaz() {
  const g = $('.uc-gorn', E), k = $('.uc-kaps', E); if (!g) return; g.innerHTML = hap({ ucus: T('ui.uc.gor.ucus'), arac: T('ui.uc.gor.arac'), yuk: T('ui.uc.gor.yuk'), yorunge: T('ui.uc.gor.yorunge') }, gor, T('ui.uc.gorunum')); hapBagla(g.firstChild, v => { const e = gor; gor = v; if (EK[e] && !EK[v]) zamanYaz(Z && Z.seri() ? Z.seri().t[Z.an()] : null); else sahneYaz(); }); k.hidden = !!EK[gor];
  k.innerHTML = hap({ tam: T('ui.uc.kap.tam'), hizli: T('ui.uc.kap.hizli') }, kap, T('ui.uc.kapsam')); $$('button', k).forEach(b => { b.disabled = b.dataset.k === 'tam' ? !U.tam : !U.hizli; }); hapBagla(k.firstChild, v => { kap = v; zamanYaz(); }); $('.uc-bar p', E).textContent = EK[gor] ? T('ui.uc.not.' + gor) : gor === 'arac' ? T(plan && plan.parts && plan.parts.length ? 'ui.uc.not.arac' : 'ui.uc.not.aracZarf') : (kap === 'tam' ? U.tam : U.hizli) ? T('ui.uc.not.' + kap) : '';
}
function zamanYaz(an) {
  kapsamYaz(); const s = seri(), alt = $('.uc-alt', E); alt.hidden = !s || !!EK[gor]; if (!s) { sahneYaz(); return; } if (!Z || Z.kap !== alt) { Z = zamanKur(alt, anYaz); Z.kap = alt; } sahneYaz(); Z.koy(s, kap === 'tam' ? M.olaylar(U.tam, null) : M.hizliOlaylar(U.hizli), yokNeden(), an);
}
function sahneYaz() {
  kapsamYaz(); if (!$('.uc-arac', E)) return; $$('.uc-ek', E).forEach(e => { e.hidden = e.dataset.ek !== gor; }); $('.uc-sahne', E).hidden = !!EK[gor]; if (EK[gor]) { $('.uc-orta', E).dataset.gor = gor; $('.uc-alt', E).hidden = true; EK[gor].yaz($(`.uc-ek[data-ek=${gor}]`, E), baglam()); return; }
  const a = $('.uc-arac', E), b = $('.uc-3b', E), p = $('.uc-prof', E), k = $('.uc-kapak', E), s = seri(); if (!a) return; const u = gor === 'ucus'; $('.uc-orta', E).dataset.gor = gor; a.hidden = u; b.hidden = !u || !s; p.hidden = !u || !s; k.hidden = !u || !!s; if (k.hidden === false) k.textContent = kosu ? '' : T('ui.uc.h.bosAlt'); if (!u) { aracYaz(); return; } if (!s) return;
  const o = A.olcu(); if (!destek) { snot(T('ui.uc.webglYok')); } else { if (!G || G.el !== b) { if (G) G.yok(); G = sahne(b); G.el = b; const y = $('.uc-yon', b); G.yonBagla(l => { y.innerHTML = l.map(q => q.on ? `<span style="left:${q.x.toFixed(1)}px;top:${q.y.toFixed(1)}px">${esc(T('ui.uc.yon.' + q.a))}</span>` : '').join(''); }); } if (o) G.govde(o); } if (Z && Z.seri()) anYaz(Z.an());
}
const snot = m => { const e = $('.uc-snot', E); e.hidden = !m; e.textContent = m || ''; };
/* bir örneğin bütün gösterimi: 3B duruş, açılar, profil, okumalar */
function anYaz(i) {
  const s = Z.seri(); if (!s || i < 0) return; const q = s.durus && s.durus[i], v = s.hiz3 && s.hiz3[i], hv = v ? Math.hypot(...v) : null; let e = q ? eksenler(q) : null, yalniz = false;
  /* hız henüz yokken düzlemsel uçuşun yönü atış açısıdır (yanıttan) */
  if (!q && v && (hv > .5 || say(s.atis))) { const x = hv > .5 ? v.map(c => c / hv) : [0, Math.cos(s.atis), Math.sin(s.atis)], yan = Math.hypot(x[0], x[1]) < 1e-6 ? [1, 0, 0] : [-x[1] / Math.hypot(x[0], x[1]), x[0] / Math.hypot(x[0], x[1]), 0], z = [x[1] * yan[2] - x[2] * yan[1], x[2] * yan[0] - x[0] * yan[2], x[0] * yan[1] - x[1] * yan[0]]; e = [x, yan, z]; yalniz = true; }
  if (G) G.koy(e, v); const ac = e ? acilar(e[0]) : null, dl = $('.uc-aci', E), sat = [[T(yalniz ? 'ui.uc.a.yol' : 'ui.uc.a.yunus'), ac ? nf(ac.yunus, 1) + '°' : '–'], [T(yalniz ? 'ui.uc.a.yolAz' : 'ui.uc.a.azimut'), ac && ac.azimut != null ? nf(ac.azimut, 0) + '°' : '–'], [T('ui.uc.n.alfa'), s.alfa && s.alfa[i] != null ? nf(s.alfa[i], 1) + '°' : '–']];
  if (kap === 'hizli') sat.length = 1; dl.innerHTML = sat.map(([a, b]) => `<div><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join(''); if (destek) snot(yalniz ? T(kap === 'hizli' ? 'ui.uc.durusDuz' : 'ui.uc.durusYok') : s.durus && !q ? T('ui.uc.kesik') : '');
  profilYaz(s, i); $('.uc-anl h2', E).textContent = TF('ui.uc.an', { t: nf(s.t[i], 2) }); const O = [['h', M.km(s.h && s.h[i])], ['v', s.v[i] == null ? null : nf(s.v[i], 1) + ' m/s'], ['mach', s.mach && s.mach[i] != null ? nf(s.mach[i], 2) : null], ['a', s.a && s.a[i] != null ? nf(s.a[i], 1) + ' m/s²' : null], ['n', s.n && s.n[i] != null ? nf(s.n[i], 2) + ' g' : null], ['alfa', s.alfa && s.alfa[i] != null ? nf(s.alfa[i], 1) + '°' : null], ['marj', s.marj && s.marj[i] != null ? nf(s.marj[i], 2) + ' ' + T('ui.uc.kal') : null], ['q', s.q && s.q[i] != null ? nf(s.q[i] / 1000, 2) + ' kPa' : null], ['m', s.kutle && s.kutle[i] != null ? nf(s.kutle[i], 2) + ' kg' : null]];
  dlYaz($('.uc-anl .dl', E), O.filter(o => o[1] != null).map(([a, b]) => [T('ui.uc.n.' + a), b])); if (gor === 'arac') aracYaz(i); $$('.uc-olay li', E).forEach(l => l.toggleAttribute('data-gecti', +l.dataset.t <= s.t[i] && l.dataset.m === s.model));
}
const dlYaz = (dl, l) => { dl.innerHTML = l.map(() => '<div><dt></dt><dd></dd></div>').join(''); $$('div', dl).forEach((d, i) => { d.firstChild.textContent = l[i][0]; d.lastChild.textContent = l[i][1]; }); };
/* yandan yol: yatay uzaklık ⟷ irtifa, iki eksen aynı ölçekte */
function profilYaz(s, i) {
  const el = $('.uc-prof', E), W = el.clientWidth, H = el.clientHeight; if (!W || !H) return; const x = s.dogu ? s.kuzey.map((n, j) => n == null ? null : Math.hypot(n, s.dogu[j])) : s.kuzey.map(v => v == null ? null : Math.abs(v)), hm = Math.max(...s.h.filter(say), 1), xm = Math.max(...x.filter(say), 1), l = 14, t = 30, b = 30, k = Math.min((W - l - 20) / Math.max(xm, hm * .12), (H - t - b) / hm), x0 = Math.max(l, (W - xm * k) / 2), X = v => x0 + v * k, Y = v => H - b - v * k;
  let kalem = 'M', d = ''; x.forEach((v, j) => { if (v == null || s.h[j] == null) { kalem = 'M'; return; } d += kalem + X(v).toFixed(1) + ' ' + Y(s.h[j]).toFixed(1); kalem = 'L'; }); const var_ = x[i] != null && s.h[i] != null;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T('ui.uc.profil'))}"><text x="${l}" y="15">${esc(T('ui.uc.profil'))}</text><path d="M${l} ${H - b}H${W - 8}" stroke="rgba(222,238,244,.35)"/><path d="${d}" fill="none" stroke="#7d868e" stroke-width="1.6"/>${var_ ? `<circle cx="${X(x[i]).toFixed(1)}" cy="${Y(s.h[i]).toFixed(1)}" r="5" fill="#000" stroke="#45e2f5" stroke-width="2.4"/>` : ''}<text x="${l}" y="${H - 9}">${esc(var_ ? TF('ui.uc.profilOku', { x: M.km(x[i]), h: M.km(s.h[i]) }) : '')}</text></svg>`;
}
function aracYaz(i) {
  const el = $('.uc-arac', E), v = K.arac(), o = A.olcu(), S = !bayat && U.tam && U.tam.summary, s = kap === 'tam' && Z && !bayat ? Z.seri() : null, j = i == null ? (Z ? Z.an() : -1) : i, m = K.alan('sd_payload_m'), x = K.alan('sd_payload_x'); if (!el) return;
  A.ciz(el, { olcu: o, tanklar: v && o ? A.tanklar(v, o.L) : [], motor: o ? A.motorParcalari(plan, v, o.L) : null, cg: S ? { dolu: S.x_cg_full, bos: S.x_cg_empty, an: s && s.model === 'tam' && s.xcg && j >= 0 ? s.xcg[j] : null } : {}, cp: S ? S.x_cp : null, yuk: !K.bilesenKipi() && say(m) && m > 0 && say(x) ? { x, m } : null });
}

/* ---------- sağ sütun ---------- */
function sagYaz() {
  if (!$('.sagp', E)) return; const O = M.olaylar(U.tam, U.hizli), ol = $('.uc-olay ol', E); $('.uc-olay', E).hidden = !O.length; $('.uc-olay h2', E).textContent = T('ui.uc.olaylar'); ol.innerHTML = O.map(o => `<li data-t="${o.t}" data-m="${o.model}"><button type="button"><b>${esc(T('ui.uc.o.' + o.id))}</b><span>${esc(nf(o.t, o.t < 100 ? 2 : 1))} s</span><em>${esc([o.h == null ? '' : M.km(o.h), o.not].filter(Boolean).join(', '))}</em><i>${esc(o.model === 'hizli' ? T('ui.uc.duzlemsel') : '')}</i></button></li>`).join('');
  const S = U.tam && U.tam.summary, l = [], p = M.tepe(U), gk = U.tam && M.kesikAn(U.tam) != null; $('.uc-son', E).hidden = !S; $('.uc-son h2', E).textContent = T('ui.uc.sonuc'); if (S) {
    const ek = (a, v) => { if (v != null) l.push([a, v]); }; ek(T('ui.uc.n.tepe'), p && p.a != null ? M.km(p.a) : T('ui.uc.yayimlanmadi')); const sc = p && p.a != null ? M.sabitTepe(U.tam) : null; if (sc != null) ek(T('ui.uc.s.tepeSabit'), M.km(sc));
    const dz = M.tepeDeniz(U); if (dz) ek(T('ui.uc.s.tepeDeniz'), dz); const h = (U.hizli && U.hizli.trajectory_data.performance || {}).trajectory_metrics || {}; if (say(h.max_altitude_above_launch_site_m)) ek(T('ui.uc.s.tepeDuz'), M.km(h.max_altitude_above_launch_site_m));
    /* motor kütlesi aralığı: yayımlanan tepenin altında, aynı sıfırdan; tepe yayımlanmadıysa (çalkantı) 6-DOF bandı da yok */
    const bant = (y, ham, gosterilen, ad) => { const b = M.kutleBandi(y); if (b && say(ham) && say(gosterilen)) ek(TF(ad, { a: nf(b.m[0], 1), b: nf(b.m[1], 1) }), M.bantMetni({ a: b.a - ham + gosterilen, b: b.b - ham + gosterilen })); }; if (p) bant(U.tam, S.apogee, p.a, 'ui.uc.s.kutleBant'); bant(U.hizli, h.max_altitude, h.max_altitude_above_launch_site_m, 'ui.uc.s.kutleBantDuz'); if (!gk) { ek(T('ui.uc.s.vmax'), say(S.max_speed) ? nf(S.max_speed, 1) + ' m/s' : null); ek(T('ui.uc.s.mmax'), say(S.max_mach) ? nf(S.max_mach, 2) : null); ek(T('ui.uc.s.amax'), say(S.max_alpha_deg) ? nf(S.max_alpha_deg, 1) + '°' : null); }
    const yk = !gk && U.tam.flight_state; ek(T('ui.uc.s.nmax'), yk && say(yk.max_load_factor_g) ? `${nf(yk.max_load_factor_g, 1)} g` : null);
    ek(T('ui.uc.s.marjD'), say(S.static_margin_full) ? nf(S.static_margin_full, 2) + ' ' + T('ui.uc.kal') : null); ek(T('ui.uc.s.marjB'), say(S.static_margin_empty) ? nf(S.static_margin_empty, 2) + ' ' + T('ui.uc.kal') : null); ek(T('ui.uc.cgKisa'), say(S.x_cg_full) && say(S.x_cg_empty) ? `${nf(S.x_cg_full, 3)} / ${nf(S.x_cg_empty, 3)} m` : null); ek(T('ui.uc.cp'), say(S.x_cp) ? nf(S.x_cp, 3) + ' m' : null); ek(T('ui.uc.s.tw'), say(S.thrust_to_weight_at_ignition) ? nf(S.thrust_to_weight_at_ignition, 2) : null); const i = M.inis(U.hizli); ek(T('ui.uc.s.inis'), i.v != null ? nf(i.v, 1) + ' m/s' : T('ui.uc.hesaplanmadi')); dlYaz($('.uc-son .dl', E), l); }
  calkantiKarti($('.uc-ck', E), U.tam, { perdeli: K.perdeVar(), ucur: perde => { K.perdeKoy(perde); kos(); }, mesgul: !!kosu }); orkKarti($('.uc-ok', E), orkSonuc, { yakin: () => { orkSonuc = null; sagYaz(); }, motor: () => K.eskiOge('sd_ork_use_motor'), eksik: K.tablodaMotorYok(), ekle: () => { K.motoruTabloyaEkle(); F.ozetle(); degisti(); sagYaz(); } }); notYaz();
}
/* panellerin kendi notları: aracın nereden kurulduğu, itki kaynağı, uyarılar */
function notYaz() {
  const k = $('.uc-uy', E), sat = [[T('ui.uc.notArac'), [...K.notlar(!!U.tam), K.kutleKalemi()]], [T('ui.uc.notTam'), [...(U.tam ? K.rozetler() : []), (M.machUstu(U) || {}).uzun]], [T('ui.uc.notHizli'), U.hizli ? K.yorungeNotlari() : []]].map(([b, l]) => [b, l.filter(Boolean)]).filter(q => q[1].length); k.hidden = !sat.length; k.innerHTML = '<h2></h2>' + sat.map(() => `<details><summary>${IK.bilgi}<span></span></summary></details>`).join(''); $('h2', k).textContent = T('ui.uc.dayanak'); $$('details', k).forEach((d, i) => { $('span', d).textContent = sat[i][0]; sat[i][1].forEach(m => { const p = document.createElement('p'); p.textContent = m; d.append(p); }); });
}

/* ---------- koşu ---------- */
let saat = 0;
function kosuYaz() { const b = $('[data-is=ucur]', E); if (!b) return; b.disabled = !!kosu || !!K.aracReddi(); b.textContent = kosu ? `${T('ui.uc.hesaplaniyor')} ${sureS()} s` : T('ui.uc.ucur'); }
async function kos() {
  if (kosu || !motor || K.aracReddi()) { hukumYaz(); return; } const sk = K.sahaKusuru(); if (sk) { U = { tamNeden: sk }; bayat = false; hukumYaz(); zamanYaz(); sagYaz(); F.odakla(K.SAHA); return; } const no = ++kosuNo, an = null; U = {}; bayat = false; kosu = { adim: 'hizli', t0: performance.now() }; saat = setInterval(kosuYaz, 500); E.classList.add('kosuyor'); kosuYaz(); hukumYaz(); zamanYaz(); sagYaz(); const bitir = () => { clearInterval(saat); kosu = null; E.classList.remove('kosuyor'); };
  try {
    K.esliGuncelle(); const h = await K.yorungeUc(); if (h.yanit) U.hizli = h.yanit; else U.hizliNeden = h.neden; U.hizliGovde = h.govde; kosu.adim = 'tam'; if (U.hizli) { kap = 'hizli'; zamanYaz(an); } hukumYaz(); sagYaz();
    const t = await K.altiDofUc(); K.esliGuncelle(); U.tamGovde = t.govde; if (t.yanit) { U.tam = t.yanit; kap = 'tam'; } else { U.tamNeden = t.neden; U.tamRet = (t.ret && t.ret.error) || ''; } F.ozetle();
  } catch (e) { console.error('HRMA ucus', e); U.tamNeden = e.message || String(e); } bitir(); if (U.tam) document.dispatchEvent(new CustomEvent('hrma:ucus', { detail: U })); hukumYaz(); zamanYaz(an); sagYaz(); kosuYaz();
}
function degisti() { if (!U.tam && !U.hizli && !U.tamNeden) return; if (!bayat) { bayat = true; hukumYaz(); } if (gor === 'arac') aracYaz(); }

/* ---------- motor ve proje ---------- */
async function motorYok() {
  const p = $('.uc-sec', E); if (hesapsiz && !yukleniyor) { hesapsizYaz(p, hesapsiz, P.YOL[hesapsiz.tur]); return; } p.innerHTML = '<h2></h2><p></p><div class="uc-liste"></div>'; $('h2', p).textContent = yukleniyor ? TF('ui.uc.motorHesap', { ad: yukleniyor.ad }) : motorHata ? T('ui.uc.motorOlmadi') : T('ui.uc.motorSec'); $('p', p).textContent = yukleniyor ? T('ui.uc.motorAdim.' + yukleniyor.adim) : motorHata || T('ui.uc.motorSecAlt'); if (yukleniyor) return; const k = $('.uc-liste', p); let l; try { l = (await P.liste()).filter(q => !q.corrupt && P.YOL[q.motor_type]); } catch (e) { k.textContent = TF('ui.projeOkunamadi', { neden: e.message }); return; } if (!l.length) { k.textContent = T('ui.projeYok'); return; }
  const t = document.createElement('table'), tb = document.createElement('tbody'); t.className = 'spt'; l.slice(0, 12).forEach(q => { const r = document.createElement('tr'), o = P.ozet(q), h = m => { const d = document.createElement('td'); d.textContent = m; r.append(d); }; h(q.name); h(P.TURAD(q.motor_type)); h(o.itki ? o.itki + ' kN' : ''); h(o.isp ? 'Isp ' + o.isp + ' s' : ''); const d = document.createElement('td'), a = document.createElement('a'); a.className = 'dug'; a.href = ADRES + '?project=' + encodeURIComponent(q.name); a.textContent = T('ui.uc.ucur'); a.setAttribute('aria-label', TF('ui.uc.ucurAd', { ad: q.name })); d.append(a); r.append(d); r.onclick = e => { if (!e.target.closest('a')) location.href = a.href; }; tb.append(r); }); t.append(tb); k.replaceChildren(t);
}
/* hibritin yanıtında CAD planının okuduğu motor bloğu `motor` altındadır; bütünü gönderilince plan boş dönüyor, araçta motor yerine zarf çiziliyordu */
async function planAl(k) { try { const m = k.tur === 'hybrid' && k.sonuc.motor ? Object.assign({ fuel_type: (k.govde || {}).fuel_type }, k.sonuc.motor) : k.sonuc, r = await fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: k.tur, results: m }) }); return r.ok ? await r.json() : null; } catch (e) { return null; } }
/* projede düzlemsel uçuşun kütlesi elle yazılıp saklandıysa ona dokunulmaz */
const elleDuzlemsel = b => { const u = b && b.inputs && b.inputs.dynamic && b.inputs.dynamic.flight; return !!(u && !u.duzlemsel_araca_esli && Array.isArray(u.trajectory_user_typed) && u.trajectory_user_typed.length); };
async function motorKoy(k, b) {
  bakildi(k); hesapsiz = null; Object.values(EK).forEach(m => m.sifirla()); motor = k; belge = b || null; yukleniyor = null; motorHata = ''; kabuk(); await K.kur(k, belge); ekGeri(belge); K.eslik(!elleDuzlemsel(belge)); F.kur($('.uc-form', E), degisti); orkBagla(); if (location.hash === '#ork') { orkSonuc = { secilecek: true, ac: IS.ork }; gor = 'arac'; } yaz(); planAl(k).then(p => { plan = p; if (gor === 'arac') sahneYaz(); }); await kos();
}
async function belgeAl(adi) { try { return (await P.yukle(adi)).project || null; } catch (e) { return null; } }
async function projeAc(adi) { yukleniyor = { ad: adi, adim: 'form' }; motor = null; kabuk(); motorYok(); try { const k = await projedenHesapla(adi, new AbortController().signal, m => { yukleniyor.adim = m; motorYok(); }); await motorKoy(k, await belgeAl(adi)); } catch (e) { console.error('HRMA ucus motor', e); yukleniyor = null; motor = null; motorHata = e.message; kabuk(); motorYok(); } }
/* Fırlatma Sahası'nın okuduğu kayıt: aynı araç, yük ve kurulum; gövde ve
   kuru kütle bu formdaki değerler, kanat yalnız elle yazıldıysa (yoksa saha
   aynı kuralı kullanır) */
export function sahaKaydi() {
  const H = window.FlightHandoff, r = H.readLast(); if (!r || !r.vehicle) return null; H.syncPayload(); const k = H.readLast(), v = k.vehicle, a = K.alan, g = v.airframe_resolved = Object.assign({}, v.airframe_resolved || {}), d = a('sd_body_d'), L = a('sd_body_l'), m = a('sd_dry_m'); if (say(d)) g.body_diameter_m = d; if (say(L)) g.body_length_m = L; if (say(m) && say(v.engine_inert_mass)) g.airframe_dry_mass_kg = Math.max(0, +(m - v.engine_inert_mass).toFixed(3));
  const f = {}; [['sd_fin_root', 'fin_root_chord'], ['sd_fin_tip', 'fin_tip_chord'], ['sd_fin_span', 'fin_span'], ['sd_fin_sweep', 'fin_sweep']].forEach(([i, n]) => { const e = K.eskiOge(i); if (e && e.dataset.userOverride === 'true' && say(a(i))) f[n] = a(i); }); f.fin_count = +K.eskiOge('sd_fin_count').value; v.airframe = Object.assign({}, v.airframe || {}, f); localStorage.setItem(H.STORAGE_KEY, JSON.stringify(k)); return k;
}
async function kaydet() {
  const adi = motor.ad, b = await belgeAl(adi); if (!b) { tost(T('ui.uc.kayitYok')); return; } const i = Object.assign({}, b.inputs || {}), al = Object.assign({}, i.fields || {}), elle = []; K.alanTanimlari().forEach(({ alan }) => { const e = K.eskiOge(alan); al[alan] = e.value; if (e.dataset.userOverride === 'true') elle.push(alan); }); if (!K.bilesenKipi() && !(K.govdeKutlesi() < 0)) { const y = K.alan('sd_payload_m'); al.airframe_mass = K.govdeKutlesi() || ''; al.payload_mass = y > 0 ? y : ''; } i.fields = al; i.dynamic = Object.assign({}, i.dynamic || {}, { flight: Object.assign({}, (i.dynamic || {}).flight || {}, { format: 1, launch_site_altitude_m: K.saha(), sixdof: K.panelDurumu(), trajectory_user_typed: K.eslikVar() ? [] : elle, duzlemsel_araca_esli: K.eslikVar() }, ekKaydi()) });
  try { await P.kaydet(adi, Object.assign({}, b, { inputs: i }), true); belge = b; tost(TF('ui.kaydedildi', { ad: adi })); } catch (e) { tost(TF('ui.uc.kayitOlmadi', { neden: e.message })); }
}
function orkBagla() { const f = K.eskiOge('sd_ork_file'); K.dinle('/api/import/ork', r => setTimeout(() => { orkSonuc = { ad: f.files[0] ? f.files[0].name : '', kod: r.kod, y: r.yanit, neden: K.eskiOge('sd_ork_status').textContent.trim(), rapor: K.eskiOge('sd_ork_report') }; if (r.kod === 200 && r.yanit && r.yanit.aero) K.kuralDamgasiSil(); f.value = ''; F.ozetle(); gor = 'arac'; bayat = true; hukumYaz(); sahneYaz(); sagYaz(); const c = $('.uc-ok', E); if (c) c.scrollIntoView({ block: 'nearest' }); }, 60)); }
const IS = { ac: async () => { const p = await P.projeAcPenceresi(); if (p) location.href = ADRES + '?project=' + encodeURIComponent(p.name); }, yenile: () => projeAc(motor.ad), ucur: kos, ork: () => K.eskiOge('sd_ork_file').click(), kaydet, dunya: () => sahaKaydi(), parasut: () => F.odakla('parachute_area'), care };

/* ---------- kuruluş ---------- */
function yaz() { if (!motor) { motorYok(); return; } K.notlariYenile(); F.yaz(); const d = $('[data-is=dunya]', E); d.textContent = T('ui.uc.dunya'); d.hidden = !!K.aracReddi(); hukumYaz(); zamanYaz(Z && Z.seri() ? Z.seri().t[Z.an()] : null); sagYaz(); kosuYaz(); }
E.addEventListener('click', e => { const b = e.target.closest('[data-is]'); if (b && IS[b.dataset.is]) { IS[b.dataset.is](); return; } const o = e.target.closest('.uc-olay li'); if (o && Z) { if (kap !== o.dataset.m) { kap = o.dataset.m; zamanYaz(+o.dataset.t); } else { const s = Z.seri(); Z.dur(); Z.git(M.enYakin(s.t, +o.dataset.t)); } } });
window.I18N.onChange(() => setTimeout(() => { const f = $('.uc-form', E); if (!motor) { kabuk(); motorYok(); return; } $('.ust', E).outerHTML = ust(); armaCiz(); $('.pr', E).textContent = ad(); document.title = `HRMA, ${T('ui.uc.ad')}`; seritKoy(); if (f) yaz(); }, 0));
new ResizeObserver(() => { if (!motor || !Z || !Z.seri()) return; if (gor === 'arac') aracYaz(); else profilYaz(Z.seri(), Math.max(0, Z.an())); }).observe(E);
async function kur() {
  const q = new URLSearchParams(location.search).get('project'), s = await sonHesap(); hesapsiz = q ? null : hesapsizMotor(s); if (hesapsiz) { kabuk(); motorYok(); } else if (q && !(s && s.ad === q)) await projeAc(q); else if (s) { try { await motorKoy(s, s.ad ? await belgeAl(s.ad) : null); } catch (e) { console.error('HRMA ucus', e); motor = null; motorHata = e.message; kabuk(); motorYok(); } } else { kabuk(); motorYok(); } document.documentElement.dataset.hazir = '1';
}
/* sınama yüzeyi */
window.HRMAUcus = { durum: () => ({ U, bayat, kap, gor, kosuyor: !!kosu, motor }), kos, zaman: () => Z, sahne: () => G, gorunum: g => { gor = g; sahneYaz(); }, kapsam: k => { kap = k; zamanYaz(); }, sahaKaydi, perdeOneriden, kose: K, model: M };
kur();
