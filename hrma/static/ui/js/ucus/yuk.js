/* Yük ve gövde görünümü (uçuş ekranı): son tam uçuşun yükleri altında gövde,
   kanat ve motor dayanıyor mu. Uçan istek gövdesi (U.tamGovde) olduğu gibi,
   yanına structural_loads bloğu konarak aynı uca yeniden gönderilir; hüküm,
   eğriler ve tablo yanıttandır, burada dayanım hesabı yoktur.
   ucus.js çağırır: yaz(el, baglam), sifirla() (motor değişti), sakla()
   (projeye yazılacak girdiler ya da null), geriYukle(kayit). */
import { $, $$, T, TF, SRV, IK, dil, esc, nf, say, hap, hapBagla, malzemeTr } from '../cekirdek.js';

const UC = '/api/six-dof-analysis', YOLLAR = ['auto', 'airframe', 'motor_case'], VARSAYILAN_MALZEME = 'aluminum_6061';
const BOS = () => ({ govde: '', cidar: '', kanat: '', kalinlik: '', yanal: '', hedef: '', yol: 'auto' });
/* girdi → isteğin alanı (422 yanıtı aynı adla döner) */
const ALAN = { govde: 'airframe.material', cidar: 'airframe.wall_thickness_mm', kanat: 'fins.material', kalinlik: 'fins.thickness_mm', yanal: 'user_lateral_load_g', hedef: 'airframe.design_safety_factor', yol: 'airframe.load_path' };
const BIRIM = { cidar: 'mm', kalinlik: 'mm', yanal: 'g', hedef: '' }, SIRA = ['govde', 'cidar', 'yanal', 'yol', 'kanat', 'kalinlik', 'hedef'];
const varsa = (k, y) => window.I18N.has(k) ? T(k) : y;

/* girdiler, sonuç, hata (cümlesi yazılırken kurulur: dil değişebilir), süren istek, son bağlam */
let G = BOS(), R = null, H = null, Q = null, B = null, EL = null, hal = 'zarf', imlec = -1, MLZ = null, saat = 0, izle = null, izlenen = null, boyut = null, cizim = null;

/* ---------- girdi ve istek ---------- */
const sayi = v => { const s = String(v).trim(); return s === '' ? null : Number(s); };
const blok = () => ({ user_lateral_load_g: sayi(G.yanal), airframe: { material: G.govde || VARSAYILAN_MALZEME, wall_thickness_mm: sayi(G.cidar), design_safety_factor: sayi(G.hedef), load_path: G.yol }, fins: { material: G.kanat || VARSAYILAN_MALZEME, thickness_mm: sayi(G.kalinlik) } });
const imza = () => JSON.stringify(blok());
const ucusVar = () => !!(B && B.U.tam && B.U.tamGovde);
/* uçuşun girdileri değişti, yeniden uçurulmadı: ekranın kendi hükmü de böyle işaretlenir */
const ucusEski = () => { const h = $('.uc-huk'); return !!(B && B.bayat) || !!(h && h.classList.contains('bayat')); };
const bayatMi = () => !!R && (!ucusVar() || R.ucus !== B.U.tam || R.imza !== imza() || ucusEski());

function durdur() { if (Q) { const x = Q.x; Q = null; x.abort(); } clearInterval(saat); }
/* Uçuş köprüsü (kose.js) window.fetch'i dinler ve gelen yanıtı uçuşun yanıtı
   sayar; bu istek uçuş değildir, o yüzden XMLHttpRequest ile gider. */
function hesapla() {
  if (Q || !ucusVar() || ucusEski()) return; const kotu = $$('input', EL).filter(e => e.validity.badInput).map(e => e.dataset.g);
  if (kotu.length) { H = { ucus: B.U.tam, imza: imza(), yazim: true, alan: () => Object.fromEntries(kotu.map(a => [a, TF('ui.yuk.r.sayiDegil', { alan: T('ui.yuk.g.' + a) })])) }; tazele(); return; }
  const x = new XMLHttpRequest(), q = Q = { x, ucus: B.U.tam, imza: imza(), t0: performance.now(), olcu: B.arac.olcu(), tank: null }, m = B.motor; H = null;
  try { const v = B.kose.arac(); q.tank = q.olcu && v ? B.arac.tanklar(v, q.olcu.L) : []; } catch (e) { q.tank = []; }
  const son = f => { if (Q !== q) return; Q = null; clearInterval(saat); f(); imlec = -1; tazele(); };
  x.open('POST', UC); x.setRequestHeader('Content-Type', 'application/json');
  x.onload = () => son(() => { let y = null; try { y = JSON.parse(x.responseText); } catch (e) { y = null; } const s = y && y.structural_loads, k = (y && y.invalid_fields) || (s && s.invalid_fields); if (x.status === 200 && s && !(k && k.length)) { R = { ucus: q.ucus, imza: q.imza, y: s, olcu: q.olcu, tank: q.tank }; if (hal !== 'zarf' && !(s.cases || []).some(c => c.id === hal)) hal = 'zarf'; return; } H = { ucus: q.ucus, imza: q.imza, ...(k && k.length ? { alan: () => alanHatasi(k) } : { metin: () => y && (y.message || y.error) ? SRV(y.message || y.error) : TF('ui.yuk.r.http', { kod: x.status }) }) }; });
  x.onerror = () => son(() => { H = { ucus: q.ucus, imza: q.imza, metin: () => T('ui.yuk.r.baglanti') }; });
  x.send(JSON.stringify(Object.assign({}, B.U.tamGovde, { structural_loads: Object.assign({ motor: { motor_type: m.tur, results: m.sonuc } }, blok()) })));
  saat = setInterval(sureYaz, 500); tazele();
}
/* 422'nin alan listesi → alan başına okunur cümle */
function alanHatasi(l) {
  const o = {}; l.forEach(f => { const yol = String(f.field || '').replace(/^structural_loads\./, ''), a = Object.keys(ALAN).find(k => ALAN[k] === yol) || yol, ad = varsa('ui.yuk.g.' + a, yol), b = BIRIM[a] ? ' ' + BIRIM[a] : '';
    o[a] = say(f.minimum) && say(f.maximum) ? TF(f.minimum > 0 ? 'ui.yuk.r.aralik' : 'ui.yuk.r.ust', { alan: ad, a: kisa(f.minimum), b: kisa(f.maximum) + b }) : say(f.minimum) ? TF('ui.yuk.r.alt', { alan: ad, a: kisa(f.minimum) + b }) : /material/.test(yol) ? TF('ui.yuk.r.malzeme', { alan: ad }) : TF('ui.yuk.r.deger', { alan: ad }); }); return o;
}
const kisa = v => nf(v, Number.isInteger(v) ? 0 : Math.abs(v) < 10 ? 2 : 1);

/* ---------- adlar ve cümleler ---------- */
const malzeme = k => { if (!k) return '–'; const id = MLZ && MLZ.find(q => q.id === k || q.name === k), a = id ? id.id : k; return varsa('adv.mat.' + a, malzemeTr(id ? id.name : String(k))); };
const HANE = [[/_mm$/, 2], [/_kg$/, 2], [/_deg$/, 1], [/_K$/, 0], [/_MPa$/, 0], [/^mach$|_mach$/, 2], [/_m$|_m_s$|_g_per_m_s$/, 2]];
/* yapışma gerilmesi küçüktür: kPa yazılır */
const kPa = p => Object.fromEntries(Object.entries(p || {}).flatMap(([k, v]) => /^bond_\w+_MPa$/.test(k) && say(v) ? [[k, v], [k.replace(/MPa$/, 'kPa'), v * 1000]] : [[k, v]]));
const par = p => Object.fromEntries(Object.entries(kPa(p)).map(([k, v]) => [k, k === 'case' ? varsa('ui.yuk.hal.' + v, v) : k === 'cases' && Array.isArray(v) ? v.map(c => varsa('ui.yuk.hal.' + c, c)).join(', ') : k === 'part' ? varsa('ui.yuk.p.' + v, v) : k === 'material' ? malzeme(v) : k === 'path' ? varsa('ui.yuk.pt.' + v, v) : k === 'reason' ? varsa('ui.yuk.yn.' + v, v) : say(v) ? nf(v, (HANE.find(h => h[0].test(k)) || [0, v % 1 ? 2 : 0])[1]) : v == null ? '–' : v]));
/* kodlu cümle sözlükten; sözlükte olmayan yeni kod sunucunun cümlesiyle yazılır */
const cumle = (tur, m) => { const kod0 = typeof m === 'string' ? m : m.code, kod = kod0 === 'alpha_above_linear_limit' && !say((m.params || {}).alpha_deg) ? kod0 + '0' : kod0, k = `ui.yuk.${tur}.${kod}`; return window.I18N.has(k) ? TF(k, par(m.params)) : m.text ? SRV(m.text) : kod; };
const neden = (b, ust) => { const k = b && b.reason; if (!k) return ''; const d = b.reason_detail || (ust && ust.reason === k && ust.reason_detail) || { code: k, params: b.params || Object.assign({}, b), text: b.text }; return cumle('n', d); };
/* emniyet: hedefin hemen altındaki sayı hedefe yuvarlanıp "tutuyor" gibi okunmaz */
const emn = (v, h) => !say(v) ? '–' : v >= 100 ? '> 100' : say(h) && v < h && v.toFixed(2) === h.toFixed(2) ? nf(Math.floor(v * 1000) / 1000, 3) : nf(v, v >= 10 ? 1 : 2);

/* ---------- hüküm ---------- */
function yer(y) {
  const v = y.verdict, a = y.airframe || {}, f = y.fins || {}, m = y.motor || {};
  if (v.where === 'airframe') return say(a.governing_x_m) ? TF('ui.yuk.y.airframe', { x: nf(a.governing_x_m, 2) }) : T('ui.yuk.y.airframe0');
  if (v.where === 'fins') return f.governing === 'flutter' ? (f.flutter_at && say(f.flutter_at.mach) ? TF('ui.yuk.y.flutter', { m: nf(f.flutter_at.mach, 2) }) : T('ui.yuk.y.flutter0')) : T('ui.yuk.y.root');
  return varsa('ui.yuk.y.' + m.governing_part, T('ui.yuk.y.motor'));
}
const basincli = y => y.verdict.where === 'motor' && !!(y.motor || {}).governed_by_pressure;
/* dosyadan ya da elle verilen itkiyle uçuşta bu motorun yeri istek gövdesinde yoktur (flight_handoff.js) */
const baskaItki = y => /^(mass_layout_missing|engine_envelope_missing)$/.test(y.reason) && !say(((B.U || {}).tamGovde || {}).engine_od_m);
function hukum(y) {
  const v = y.verdict || {}, s = v.status, L = []; if (y.status !== 'ok') return { ton: 'uyari', bas: T('ui.yuk.h.yok'), ned: [baskaItki(y) ? T('ui.yuk.n.baskaItki') : neden(y, y)] };
  const say2 = say(v.minimum_safety_factor), halde = v.case && !basincli(y) && !(v.where === 'fins' && (y.fins || {}).governing === 'flutter') ? varsa('ui.yuk.hd.' + v.case, '') : '', p = { s: emn(v.minimum_safety_factor, v.target), h: emn(v.target), yer: [yer(y), halde].filter(Boolean).join(', ') };
  /* "motor.engine_mount" = hesaplanan parçanın içinde sınanamayan birleşim */
  const hepsi = v.not_evaluated_parts || [], bos = hepsi.filter(k => !k.includes('.')), ic = ((y.motor || {}).not_evaluated || []).filter(n => hepsi.includes('motor.' + n.part)).map(n => varsa('ui.yuk.p.' + n.part, n.part)), sin = ic.length ? TF('ui.yuk.h.sinanmayan', { p: ic.join(', ') }) : '';
  const kr = topla((y.warnings || []).filter(w => w.severity === 'critical' && w.code !== v.reason)).map(w => cumle('u', w));
  if (s === 'ok' || s === 'below_target' || s === 'fails') {
    if (basincli(y)) L.push(T('ui.yuk.h.basinc')); if (s !== 'ok' && v.where === 'motor') L.push(T(basincli(y) ? 'ui.yuk.h.motorCareB' : 'ui.yuk.h.motorCare'));
    if (s !== 'ok' && !say2) { const b = y[v.where || ['airframe', 'fins', 'motor'].find(k => (y[k] || {}).status === s)] || {}; return { ton: 'kotu', bas: T('ui.yuk.h.' + s + '0'), ned: [neden(b, y), ...kr] }; }
    return { ton: s === 'ok' ? 'iyi' : s === 'fails' ? 'kotu' : 'uyari', bas: TF('ui.yuk.h.' + s, p), ned: [...L, ...kr, s === 'ok' ? sin : ''] };
  }
  const ek = say2 ? TF('ui.yuk.h.kalan', p) : '';
  if (v.reason === 'no_lateral_load') return { ton: 'uyari', bas: T('ui.yuk.h.yanalsiz'), ned: [cumle('u', (y.warnings || []).find(w => w.code === v.reason) || v.reason), ek, ...kr] };
  return { ton: 'uyari', bas: bos.length ? TF('ui.yuk.h.eksik', { p: bos.map(k => T('ui.yuk.p.' + k)).join(', ') }) : T('ui.yuk.h.yok'), ned: [...bos.map(k => neden(y[k], y)), ek, ...kr] };
}

/* ---------- iskelet ---------- */
const IS = { durdur: () => { durdur(); tazele(); } };
function iskelet() {
  EL.innerHTML = `<div class="yk"><header class="yk-huk"><i></i><div><h3 role="status"></h3><p class="yk-ned"></p></div><span class="yk-dg"></span></header><form class="yk-gir" novalidate>${SIRA.map(a => `<label class="yk-al" data-a="${a}"><span></span><span class="k">${a === 'govde' || a === 'kanat' || a === 'yol' ? `<select data-g="${a}"></select>` : `<input type="number" data-g="${a}" min="0" step="any"><i></i>`}</span></label>`).join('')}<button type="submit" class="dug"></button><p class="yk-ret" role="alert" hidden></p></form><div class="yk-ic"><div class="yk-ust"><div class="yk-hal"></div><p class="yk-kos"></p></div><div class="yk-ciz" tabindex="0"></div><section class="yk-tab"></section><section class="yk-not"></section></div></div>`;
  EL._dil = dil(); $$('.yk-al', EL).forEach(l => { const a = l.dataset.a; l.firstChild.textContent = T('ui.yuk.g.' + a); l.title = varsa('ui.yuk.gi.' + a, ''); const b = $('.k>i', l); if (b) { b.textContent = BIRIM[a]; b.hidden = !BIRIM[a]; } });
  const f = $('.yk-gir', EL), al = e => { const a = e.target.dataset.g; if (!a) return; G[a] = e.target.value; if (H && H.yazim) H = null; tazele(); }; f.addEventListener('input', al); f.addEventListener('change', al);
  f.addEventListener('submit', e => { e.preventDefault(); hesapla(); });
  $('.yk-dg', EL).addEventListener('click', e => { const b = e.target.closest('[data-yk]'); if (b) IS[b.dataset.yk](); });
  const c = $('.yk-ciz', EL); c.addEventListener('pointermove', e => { if (!cizim) return; imlecKoy(cizim.enYakin(e.clientX - c.getBoundingClientRect().left)); }); c.addEventListener('pointerleave', () => { if (document.activeElement !== c) imlecKoy(-1); }); c.addEventListener('blur', () => imlecKoy(-1));
  c.addEventListener('keydown', e => { const y = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!y || !cizim) return; e.preventDefault(); imlecKoy(cizim.kay(imlec, y)); });
  if (boyut) boyut.disconnect(); let w0 = 0; boyut = new ResizeObserver(() => { if (c.clientWidth !== w0) { w0 = c.clientWidth; ciz(); } }); boyut.observe(c);
}
/* katalog: sunucunun gövdeye uygun saydığı kayıtlar (airframe_strength.resolve_material ile aynı ölçüt) */
const uygun = m => ['structural', 'shell'].every(t => (m.tags || []).includes(t)) && m.cryogenic_ductility !== 'always_brittle' && !m.strength_modes_mixed;
async function malzemeler() {
  if (MLZ) return; MLZ = []; try { const y = await (await fetch('/api/materials')).json(); MLZ = Object.entries(y.materials || {}).filter(([, m]) => uygun(m)).map(([id, m]) => ({ id, name: m.name })); } catch (e) { console.error('HRMA yuk malzeme', e); } if (EL) { secenekler(); icerik(); }
}
function secenekler() {
  const l = MLZ && MLZ.length ? MLZ : [{ id: VARSAYILAN_MALZEME, name: VARSAYILAN_MALZEME }], s = l.map(m => [m.id, malzeme(m.id)]).sort((a, b) => a[1].localeCompare(b[1], dil()));
  ['govde', 'kanat'].forEach(a => { const e = $(`[data-g=${a}]`, EL); e.replaceChildren(...s.map(([v, m]) => new Option(m, v))); e.value = G[a] || VARSAYILAN_MALZEME; });
  const y = $('[data-g=yol]', EL); y.replaceChildren(...YOLLAR.map(v => new Option(T('ui.yuk.yol.' + v), v))); y.value = G.yol; yolAdi();
}
/* kendiliğinden seçimin yanında HRMA'nın seçtiği yol */
function yolAdi() { const o = $('[data-g=yol] option[value=auto]', EL), c = R && !bayatMi() && G.yol === 'auto' && R.y.load_path; if (!o) return; const m = c ? TF('ui.yuk.yol.autoC', { y: T('ui.yuk.yol.' + c.path) }) : T('ui.yuk.yol.auto'); if (o.textContent !== m) o.textContent = m; }

/* ---------- ekranın tazelenmesi ---------- */
const TON = { iyi: IK.tamam, uyari: IK.uyari, kotu: IK.uyari, bilgi: IK.bilgi };
const sureYaz = () => { const p = EL && Q && $('.yk-ned', EL); if (p) p.textContent = TF('ui.yuk.h.sure', { t: Math.floor((performance.now() - Q.t0) / 1000) }); };
function tazele() {
  if (!EL || !B || !$('.yk', EL)) return; const b = $('.yk-huk', EL), eski = bayatMi(), var_ = ucusVar(), uEski = ucusEski(), ha = H && var_ && H.ucus === B.U.tam && H.imza === imza() ? H : null; let h, dg = '';
  const ucur = `<button type="button" class="dug ana" data-is="ucur">${esc(T('ui.uc.ucur'))}</button>`;
  if (B.kosuyor && !var_) h = { ton: 'bilgi', bas: T('ui.yuk.h.ucuyor'), ned: [R ? T('ui.yuk.h.oncekiUcus') : ''] };
  else if (!var_) { h = { ton: 'bilgi', bas: T('ui.yuk.h.once'), ned: [B.U.tamNeden || T('ui.yuk.h.onceAlt')] }; dg = ucur; }
  else if (uEski) { h = R && R.y.status === 'ok' ? hukum(R.y) : { bas: T('ui.yuk.h.once') }; h = { ton: 'uyari', bas: h.bas, ned: [T(R ? 'ui.yuk.h.ucusEski' : 'ui.yuk.h.ucusEski0')] }; dg = ucur; }
  else if (Q) { h = { ton: 'bilgi', bas: T('ui.yuk.h.hesap'), ned: [] }; dg = `<button type="button" class="dug" data-yk="durdur">${esc(T('ui.yuk.durdur'))}</button>`; }
  else if (ha) h = { ton: 'kotu', bas: T(ha.alan ? 'ui.yuk.h.girdi' : 'ui.yuk.h.olmadi'), ned: [ha.metin ? ha.metin() : ''] };
  else if (R) {
    h = hukum(R.y); const u = B.model.hukum(B.U);   /* uçuşun kendisi geçersizse ona dayanan hüküm yeşil görünmez */
    if (u.ton === 'kotu') { h.ned.unshift(TF('ui.yuk.h.ucusKotu', { u: u.bas })); if (h.ton === 'iyi') h.ton = 'uyari'; }
    if (eski) h = { ton: 'uyari', bas: h.bas, ned: [T('ui.yuk.h.eski')] };
  }
  else h = { ton: 'bilgi', bas: T('ui.yuk.h.bos'), ned: [T('ui.yuk.h.bosAlt')] };
  b.dataset.ton = h.ton; $('i', b).innerHTML = TON[h.ton]; $('h3', b).textContent = h.bas; const n = $('.yk-ned', b); n.replaceChildren(...h.ned.filter(Boolean).map(m => { const e = document.createElement('span'); e.textContent = m; return e; })); n.hidden = !Q && !n.textContent; $('.yk-dg', b).innerHTML = dg; if (Q) sureYaz();
  const y = $('.yk', EL), kapali = !var_ || uEski; y.toggleAttribute('data-bayat', eski || (!!Q && !!R)); $('.yk-gir', y).hidden = !var_ && !R;
  const s = $('.yk-gir button', y); s.textContent = T(R || H ? 'ui.yuk.yeniden' : 'ui.yuk.hesapla'); s.disabled = kapali || !!Q; s.classList.toggle('ana', !s.disabled && (!R || eski));
  const r = $('.yk-ret', y), al = ha && ha.alan ? ha.alan() : {}; r.textContent = Object.values(al).join(' '); r.hidden = !r.textContent; $$('.yk-al', y).forEach(l => { l.classList.toggle('dg', !!al[l.dataset.a]); $('[data-g]', l).setAttribute('aria-invalid', String(!!al[l.dataset.a])); });
  yerYazilari(); yolAdi(); icerik();
}
/* boş kutu ne anlama gelir: HRMA'nın seçtiği değer sonuçtan yazılır */
function yerYazilari() {
  const y = R && !bayatMi() ? R.y : null, a = (y && y.airframe) || {}, f = (y && y.fins) || {}, w = { cidar: a.wall_source === 'sized' && say(a.wall_thickness_mm) ? TF('ui.yuk.yy.secti', { v: nf(a.wall_thickness_mm, 1) }) : a.reason === 'no_tube_between_nose_and_engine' ? T('ui.yuk.yy.boruYok') : T('ui.yuk.yy.secer'), kalinlik: f.thickness_source === 'sized' && say(f.thickness_mm) ? TF('ui.yuk.yy.secti', { v: nf(f.thickness_mm, 1) }) : f.reason === 'no_fins' ? T('ui.yuk.yy.kanatYok') : T('ui.yuk.yy.secer'), yanal: T('ui.yuk.yy.ucustan'), hedef: G.hedef === '' && say(f.target ?? a.target) ? TF('ui.yuk.yy.secti', { v: nf(f.target ?? a.target, 1) }) : T('ui.yuk.yy.secer') };
  Object.entries(w).forEach(([k, m]) => { const e = $(`input[data-g=${k}]`, EL); if (e.placeholder !== m) e.placeholder = m; if (e.value !== G[k] && document.activeElement !== e) e.value = G[k]; }); ['govde', 'kanat', 'yol'].forEach(k => { const e = $(`select[data-g=${k}]`, EL); if (document.activeElement !== e) e.value = G[k] || (k === 'yol' ? 'auto' : VARSAYILAN_MALZEME); });
}
function icerik() {
  const ic = $('.yk-ic', EL), y = R && R.y, acik = !!y && y.status === 'ok' && y.x_m.length > 1; ic.hidden = !acik; if (!acik) { cizim = null; return; } const iz = MLZ ? MLZ.length : 0; if (ic._r === R && ic._m === iz && ic._p === B.plan) return; ic._r = R; ic._m = iz; ic._p = B.plan;
  const hb = $('.yk-hal', EL), l = { zarf: T('ui.yuk.hk.zarf') }; y.cases.forEach(c => { l[c.id] = varsa('ui.yuk.hk.' + c.id, c.id); }); hb.innerHTML = hap(l, hal, T('ui.yuk.halSec')); hapBagla(hb.firstChild, k => { hal = k; halYaz(); ciz(); });
  halYaz(); ciz(); tablo(); notlar();
}
const g2 = v => nf(v, Math.abs(v) >= 10 ? 1 : 2) + ' g';
function halYaz() {
  const c = R.y.cases.find(q => q.id === hal), e = $('.yk-kos', EL); if (!c) { e.textContent = T('ui.yuk.zarfAlt'); return; }
  e.textContent = `${varsa('ui.yuk.hal.' + c.id, c.id)}: ` + [TF('ui.yuk.ks.t', { t: nf(c.time_s, 2) }), 'Mach ' + nf(c.mach, 2), nf(c.dynamic_pressure_Pa / 1000, 1) + ' kPa', say(c.alpha_deg) ? TF('ui.yuk.ks.alfa', { a: nf(c.alpha_deg, 1) }) : '', TF('ui.yuk.ks.eks', { g: g2(c.axial_acceleration_g) }), TF('ui.yuk.ks.yan', { g: g2(c.lateral_acceleration_g) })].filter(Boolean).join(', ');
}

/* ---------- çizim: araç ve altında, aynı x ekseninde üç eğri ---------- */
const EGRI = [['moment_Nm', 'N·m', 'kN·m'], ['shear_N', 'N', 'kN'], ['axial_N', 'N', 'kN']], RENK = { ok: '#eef3f5', below_target: '#dfe95f', fails: '#ff7a6b' };
const olcek = m => m >= 1e4 ? [1000, 1] : [1, 0], hane = m => m >= 100 ? 0 : m >= 10 ? 1 : m >= 1 ? 2 : 3;
function tikler(a, b, n) { const r = (b - a) / n, p = 10 ** Math.floor(Math.log10(r)), m = r / p, s = (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p, o = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + s * 1e-6; v += s) o.push(+v.toFixed(9)); return o; }
const onda = t => { const s = t.length > 1 ? Math.abs(t[1] - t[0]) : Math.abs(t[0]) || 1; return s >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(s) - 1e-9)); };
/* yükü taşıyan cidar: boru aralıkları ve kasa yanıttan, gövdenin kendisi olan tank motorun parça kaydından */
function tasiyan(y, L) {
  const o = [], a = y.airframe || {}, m = y.motor || {}, yol = y.load_path || {}; (a.segments || []).forEach(s => o.push({ ad: T('ui.yuk.p.airframe'), a: s.x0_m, b: s.x1_m })); if (yol.path === 'motor_case') o.push({ ad: T('ui.yuk.p.motorKasa'), a: yol.engine_x0_m, b: L });
  (m.parts || []).filter(p => /^tank_/.test(p.id) && p.carries_airframe_moment).forEach(p => { const k = p.id === 'tank_fuel' ? /^(fuel_tank|tank_fuel)$/ : /^(oxidizer_tank|tank_oxidizer)$/, l = y.mass_items.filter(q => k.test(String(q.id).replace(/^tank_structure\./, ''))); if (l.length) o.push({ ad: T('ui.yuk.p.' + p.id), a: Math.min(...l.map(q => q.x0_m)), b: Math.max(...l.map(q => q.x1_m)) }); });
  return o.filter(s => say(s.a) && say(s.b) && s.b > s.a).sort((p, q) => p.a - q.a);
}
function ciz() {
  const el = EL && $('.yk-ciz', EL); if (!el || !R || R.y.status !== 'ok') return; const W = el.clientWidth; if (!W) return;
  const y = R.y, X0 = y.x_m, o = R.olcu, L = o ? Math.max(o.L, X0[X0.length - 1]) : X0[X0.length - 1], l = 62, r = 16, kx = (W - l - r) / L, X = x => l + x * kx, f1 = v => v.toFixed(1), A = B.arac; let v = '', yy = 0;
  const kotu = y.verdict.status, vurgu = RENK[kotu] || '#dfe95f', nerede = y.verdict.where, tas = tasiyan(y, L);
  if (o) {
    const Rg = o.d / 2, acik = o.kanat ? Rg + o.kanat.s : Rg, ky = Math.min(kx, 132 / (2 * acik)), oran = ky / kx, y0 = 10 + acik * ky, P = p => p.map(([x, q]) => f1(X(x)) + ' ' + f1(y0 - q * ky)).join('L'), ters = p => p.map(([x, q]) => [x, -q]);
    const b = A.burun(o.tip, o.Ln, Rg), govde = [...b, [o.L, Rg], [o.L, -Rg], ...ters(b).reverse()], kn = nerede === 'fins';
    if (o.kanat) { const q = o.kanat, k = c => `<path data-p="kanat" d="M${P([[q.x, Rg], [q.x + q.m, Rg + q.s], [q.x + q.m + q.ct, Rg + q.s], [q.x + q.cr, Rg]].map(([x, z]) => [x, z * c]))}Z" fill="#5b646d" stroke="${kn ? vurgu : '#0b0d0f'}" stroke-width="${kn ? 1.8 : 1}"/>`; v += q.n === 3 ? k(1) + k(-.5) : k(1) + k(-1); }
    v += `<path data-p="govde" d="M${P(govde)}Z" fill="#30363c" stroke="#aeb6be" stroke-width="1.2" stroke-linejoin="round"/>`;
    (R.tank || []).forEach(t => { const h = t.r * ky, a = X(t.x0), w = (t.x1 - t.x0) * kx; v += `<rect data-p="tank" x="${f1(a)}" y="${f1(y0 - h)}" width="${f1(w)}" height="${f1(2 * h)}" rx="${f1(Math.min(h * .5, w * .25))}" fill="#22282d" stroke="#8f98a1"/>`; });
    const m = B.motor && A.motorParcalari(B.plan, B.kose.arac(), o.L); if (m) v += `<g data-p="motor" fill="#8b949d" stroke="${nerede === 'motor' ? vurgu : '#0b0d0f'}" stroke-width="${nerede === 'motor' ? .9 : .5}">` + m.parca.map(p => `<path d="${m.zarf ? `M${P(p.nokta)}L${P(ters(p.nokta).reverse())}Z` : `M${P(p.nokta)}ZM${P(ters(p.nokta))}Z`}" fill-opacity="${m.zarf ? .35 : /grain|propellant/i.test(p.rol) ? .45 : .9}"/>`).join('') + '</g>';
    v += `<path d="M${f1(X(0))} ${f1(y0)}H${f1(X(o.L))}" stroke="rgba(222,238,244,.22)" stroke-dasharray="10 4 2 4"/>`; yy = y0 + acik * ky + 16;
    /* taşıyan cidarın şeridi */
    tas.forEach(s => { const a = X(s.a) + 1, z = X(s.b) - 1, g = s.ad.length * 6.7; v += `<path d="M${f1(a)} ${f1(yy - 4)}v8M${f1(z)} ${f1(yy - 4)}v8M${f1(a)} ${f1(yy)}H${f1(z)}" stroke="#7d868e"/>` + (z - a > g + 12 ? `<rect x="${f1((a + z) / 2 - g / 2 - 4)}" y="${f1(yy - 8)}" width="${f1(g + 8)}" height="16" fill="#000"/><text x="${f1((a + z) / 2)}" y="${f1(yy + 4)}" text-anchor="middle">${esc(s.ad)}</text>` : ''); }); if (tas.length) yy += 12;
    if (oran < .97) { v += `<text class="kc" x="${W - r}" y="${f1(yy + 12)}" text-anchor="end">${esc(TF('ui.yuk.olcekNot', { p: dil() === 'tr' ? '%' + nf(100 * oran, 0) : nf(100 * oran, 0) + '%' }))}</text>`; yy += 14; }
  }
  const ust = 32, boy = 74, zarf = hal === 'zarf', E = EGRI.map(([k, b0, b1], i) => { const d = zarf ? y.envelope[k] : y[k][hal], en = d.reduce((m, q) => Math.max(m, Math.abs(q)), 0), [bol, bi] = olcek(en), iE = d.findIndex(q => Math.abs(q) === en); return { k, d, en, bol, birim: bi ? b1 : b0, iE, h: hane(en / bol), t: yy + i * (ust + boy) + ust }; });
  E.forEach(e => {
    const lo = Math.min(0, ...e.d), hi = Math.max(0, ...e.d), pay = (hi - lo) * .06 || 1, a = lo < 0 ? lo - pay : 0, z = hi > 0 ? hi + pay : 0, Y = e.Y = q => e.t + boy - (q - a) / ((z - a) || 1) * boy, tk = e.en ? tikler(a / e.bol, z / e.bol, 2) : [0], dn = onda(tk);
    v += tk.map(q => `<path d="M${l} ${f1(Y(q * e.bol))}H${W - r}" stroke="rgba(222,238,244,${q === 0 ? .4 : .1})"/><text x="${l - 9}" y="${f1(Y(q * e.bol) + 4)}" text-anchor="end">${nf(q, dn)}</text>`).join('');
    let yol = 'M'; e.d.forEach((q, i) => { yol += (i ? 'L' : '') + f1(X(X0[i])) + ' ' + f1(Y(q)); }); v += `<path d="${yol}L${f1(X(X0[X0.length - 1]))} ${f1(Y(0))}L${f1(X(X0[0]))} ${f1(Y(0))}Z" fill="rgba(222,238,244,.07)"/><path data-e="${e.k}" d="${yol}" fill="none" stroke="#eef3f5" stroke-width="1.8" stroke-linejoin="round"/>`;
    v += `<text class="b" x="${l}" y="${f1(e.t - 11)}">${esc(TF('ui.yuk.e.' + (e.k === 'axial_N' && !zarf ? 'axialIsaret' : e.k), { b: e.birim }))}</text><text class="o" data-o="${e.k}" x="${W - r}" y="${f1(e.t - 11)}" text-anchor="end"></text>`;
  });
  const alt = yy + 3 * (ust + boy), xt = tikler(0, L, W < 560 ? 4 : 8), dx = onda(xt), wx = nerede === 'airframe' ? y.airframe.governing_x_m : nerede === 'motor' && !basincli(y) ? (((y.motor.parts || []).find(p => p.id === y.motor.governing_part) || {}).lateral || {}).x_m : null;
  v += `<path d="M${l} ${f1(alt)}H${W - r}" stroke="rgba(222,238,244,.4)"/>` + xt.map(q => `<path d="M${f1(X(q))} ${f1(alt)}v5" stroke="rgba(222,238,244,.4)"/><text x="${f1(X(q))}" y="${f1(alt + 19)}" text-anchor="middle">${nf(q, dx)}</text>`).join('') + `<text class="kc" x="${W - r}" y="${f1(alt + 36)}" text-anchor="end">${esc(T('ui.yuk.eksen'))}</text>`;
  if (say(wx)) { const sg = X(wx) > W - 130; v += `<path data-p="zayif" data-x="${wx}" d="M${f1(X(wx))} 6V${f1(alt)}" stroke="${vurgu}" stroke-width="1.3" stroke-dasharray="5 4"/><text x="${f1(X(wx) + (sg ? -7 : 7))}" y="13" text-anchor="${sg ? 'end' : 'start'}" style="fill:${vurgu}">${esc(T('ui.yuk.zayif'))}</text>`; }
  const Hh = Math.ceil(alt + 42); el.style.height = Hh + 'px'; el.setAttribute('aria-label', TF('ui.yuk.cizimAd', { h: hal === 'zarf' ? T('ui.yuk.hk.zarf') : varsa('ui.yuk.hal.' + hal, hal) })); el.innerHTML = `<svg viewBox="0 0 ${W} ${Hh}" role="img" data-kx="${kx}" data-l="${l}">${v}<g class="im"></g></svg>`;
  const oku = i => {
    E.forEach(e => { const t = $(`[data-o=${e.k}]`, el), j = i < 0 ? e.iE : i, d = nf(e.d[j] / e.bol, e.h) + ' ' + e.birim, x = nf(X0[j], 2); t.textContent = !e.en ? T('ui.yuk.sifir') : i < 0 ? TF('ui.yuk.enb', { v: d, x }) : TF('ui.yuk.oku', { v: d, x }) + (zarf && e.k === 'moment_Nm' && y.envelope.case[j] ? ', ' + varsa('ui.yuk.hd.' + y.envelope.case[j], y.envelope.case[j]) : ''); });
    $('.im', el).innerHTML = i < 0 ? '' : `<path d="M${f1(X(X0[i]))} 6V${f1(alt)}" stroke="rgba(222,238,244,.55)"/>` + E.map(e => `<circle cx="${f1(X(X0[i]))}" cy="${f1(e.Y(e.d[i]))}" r="4" fill="#000" stroke="#eef3f5" stroke-width="2"/>`).join('');
  };
  cizim = { oku, enYakin: px => { const x = (px - l) / kx; let b = 0; X0.forEach((q, i) => { if (Math.abs(q - x) < Math.abs(X0[b] - x)) b = i; }); return b; }, kay: (i, yon) => { if (i < 0) return E[0].iE; const hd = X0[i] + yon * L / 60; let j = i + yon; while (j > 0 && j < X0.length - 1 && (yon > 0 ? X0[j] < hd : X0[j] > hd)) j += yon; return Math.max(0, Math.min(X0.length - 1, j)); } }; if (imlec >= X0.length) imlec = -1; oku(imlec);
}
function imlecKoy(i) { if (i === imlec) return; imlec = i; if (cizim) cizim.oku(i); }

/* ---------- parça tablosu ---------- */
const halKisa = c => !c ? '–' : c === 'pressure' ? T('ui.yuk.hk.pressure') : varsa('ui.yuk.hk.' + c, c), mm = v => nf(v, v % 1 ? (Math.abs(v * 10 % 1) > 1e-6 ? 2 : 1) : 0) + ' mm';
/* parçanın notu; sayısı parça kaydındadır */
const NOT_SAYI = { motor_lateral_ok_if_held_at_both_ends: p => (p.held_at_both_ends || {}).safety_factor_combined, motor_lateral_published_factor_is_hoop_only: p => p.pressure_only_von_mises_safety_factor, motor_lateral_grain_snug_fit: p => p.loose_fit_safety_factor };
function notu(p) { const k = 'ui.yuk.no.' + p.note_code, f = NOT_SAYI[p.note_code], v = f && f(p); return !p.note_code || !window.I18N.has(k) || (f && !say(v)) ? '' : TF(k, { v: emn(v) }); }
function satirlar(y) {
  const o = [], a = y.airframe || {}, f = y.fins || {}, m = y.motor || {}, sec = s => T(s === 'sized' ? 'ui.yuk.secti' : 'ui.yuk.girilen');
  if (say(a.minimum_safety_factor)) o.push({ id: 'airframe', ad: T('ui.yuk.p.airframe'), alt: `${malzeme(a.material_key || a.material)}, ${mm(a.wall_thickness_mm)} ${sec(a.wall_source)}`, bas: null, bir: a.minimum_safety_factor, hedef: a.target, s: a.status, sinir: T('ui.yuk.gv.' + a.governing), hal: a.governing_case || a.case, x: a.governing_x_m });
  else o.push({ id: 'airframe', ad: T('ui.yuk.p.airframe'), yok: neden(a, y), s: a.status });
  if (say(f.flutter_safety_factor) || say(f.root_safety_factor)) { const alt = `${malzeme(f.material_key || f.material)}, ${mm(f.thickness_mm)} ${sec(f.thickness_source)}`; const dur = s => !say(s) ? 'not_evaluated' : s < 1 ? 'fails' : s < f.target * (1 - 1e-9) ? 'below_target' : 'ok';
    o.push({ id: 'flutter', ad: T('ui.yuk.p.flutter'), alt, bir: f.flutter_safety_factor, hedef: f.target, s: dur(f.flutter_safety_factor), sinir: varsa('ui.yuk.gv.' + f.flutter_governing, T('ui.yuk.gv.flutter')), hal: null, halM: f.flutter_at && say(f.flutter_at.mach) ? 'Mach ' + nf(f.flutter_at.mach, 2) : null }, { id: 'root', ad: T('ui.yuk.p.root'), alt: '', bir: f.root_safety_factor, hedef: f.target, s: dur(f.root_safety_factor), sinir: T('ui.yuk.gv.root_bending'), hal: f.root_case || f.case }); }
  else o.push({ id: 'fins', ad: T('ui.yuk.p.fins'), yok: neden(f, y), s: f.status });
  (m.parts || []).forEach(p => o.push({ id: p.id, ad: varsa('ui.yuk.p.' + p.id, p.id), alt: notu(p), bas: p.safety_factor_pressure_only, bir: p.safety_factor_combined, hedef: p.target, s: p.status, sinir: varsa('ui.yuk.kr.' + p.criterion, varsa('ui.yuk.gv.' + p.governing, p.governing)), hal: p.governed_by_pressure ? 'pressure' : p.case, x: p.governed_by_pressure ? null : (p.lateral || {}).x_m }));
  if (!(m.parts || []).length) o.push({ id: 'motor', ad: T('ui.yuk.p.motor'), yok: neden(m, y), s: m.status });
  /* son satırlar: sınanamayan ve bu motorda olmayan birleşimler, nedeniyle */
  [...(m.not_evaluated || []), ...(m.not_applicable || [])].filter(n => n.part !== 'motor').forEach(n => o.push({ id: 'yok-' + n.part, ad: varsa('ui.yuk.p.' + n.part, n.part), yok: neden(n, y), s: 'not_evaluated' })); return o;
}
function tablo() {
  const y = R.y, k = $('.yk-tab', EL), B_ = ['parca', 'basinc', 'birlesik', 'hedef', 'sinir', 'hal'], isr = s => s === 'fails' || s === 'below_target' ? `<span class="yk-is" data-s="${s}">${IK.uyari}</span>` : '';
  k.innerHTML = `<h4>${esc(T('ui.yuk.t.bas'))}</h4><div class="yk-kay"><table><thead><tr>${B_.map(b => `<th scope="col">${esc(T('ui.yuk.t.' + b))}</th>`).join('')}</tr></thead><tbody>${satirlar(y).map(s => `<tr data-id="${esc(s.id)}" data-s="${esc(s.s || '')}"><th scope="row">${isr(s.s)}${esc(s.ad)}${s.alt ? `<small>${esc(s.alt)}</small>` : ''}</th>${s.yok != null ? `<td colspan="5" class="yok">${esc(s.yok || T('ui.uc.hesaplanmadi'))}</td>` : `<td>${s.bas === undefined ? '' : emn(s.bas, s.hedef)}</td><td class="bir">${emn(s.bir, s.hedef)}</td><td>${emn(s.hedef)}</td><td class="mt">${esc(s.sinir || '–')}</td><td class="mt">${esc(s.halM || halKisa(s.hal))}${say(s.x) ? `, <span class="nw">${nf(s.x, 2)} m</span>` : ''}</td>`}</tr>`).join('')}</tbody></table></div>${kesitler(y)}`;
  const a = y.airframe || {}, mc = a.mass_check, p = document.createElement('p'); p.className = 'yk-ktl'; const kg = v => nf(v, v < 10 ? 2 : 1) + ' kg'; p.textContent = [mc && say(mc.tube_kg) ? TF('ui.yuk.kt.boru', { m: kg(mc.tube_kg) }) : '', say(mc ? mc.fins_kg : (y.fins || {}).mass_kg) ? TF('ui.yuk.kt.kanat', { m: kg(mc && say(mc.fins_kg) ? mc.fins_kg : y.fins.mass_kg) }) : '', mc && say(mc.entered_airframe_kg) ? TF(mc.ok ? 'ui.yuk.kt.uyar' : 'ui.yuk.kt.uymaz', { m: kg(mc.entered_airframe_kg) }) : ''].filter(Boolean).join(' '); p.hidden = !p.textContent; p.toggleAttribute('data-kotu', !!mc && mc.ok === false); k.append(p);
}
function kesitler(y) {
  const l = (y.airframe || {}).sections || []; if (!l.length) return ''; const s = v => nf(v, Math.abs(v) >= 100 ? 0 : 1);
  return `<details class="yk-kes"><summary>${IK.ac}<span>${esc(T('ui.yuk.ks.bas'))}</span></summary><div class="yk-kay"><table><thead><tr>${['aralik', 'eksenel', 'egilme', 'mises', 'akma', 'burkulma', 'hal'].map(b => `<th scope="col">${esc(T('ui.yuk.ks.' + b))}</th>`).join('')}</tr></thead><tbody>${l.map(q => `<tr><th scope="row">${nf(q.x0_m, 2)} – ${nf(q.x1_m, 2)} m</th><td>${s(q.axial_stress_MPa)}</td><td>${s(q.bending_stress_MPa)}</td><td>${s(q.von_mises_MPa)}</td><td>${emn(q.yield_safety_factor)}</td><td>${emn((q.buckling || {}).safety_factor)}</td><td class="mt">${esc(halKisa(q.case))}</td></tr>`).join('')}</tbody></table></div></details>`;
}

/* ---------- uyarılar, hesaba katılmayanlar, kabuller ---------- */
/* yalnız parçası ya da yük hâli ayrı olan uyarılar tek cümlede toplanır */
function topla(l) {
  const o = [], ad = { part: v => varsa('ui.yuk.p.' + v, v), case: v => varsa('ui.yuk.hal.' + v, v) };
  l.forEach(w => { const p = Object.assign({}, w.params), n = ['part', 'case'].find(k => p[k]), b = n && ad[n](p[n]); if (n) delete p[n]; const k = w.code + JSON.stringify(p), e = n && o.find(q => q.k === k); if (e) e.w.params[n] += ', ' + b; else o.push({ k, w: n ? Object.assign({}, w, { params: Object.assign(p, { [n]: b }) }) : w }); }); return o.map(q => q.w);
}
function notlar() {
  const y = R.y, k = $('.yk-not', EL), sira = { critical: 0, warning: 1, info: 2 }, tek = l => [...new Set(l)], w = topla((y.warnings || []).slice().sort((a, b) => (sira[a.severity] ?? 1) - (sira[b.severity] ?? 1))), dikkat = tek(w.filter(q => q.severity !== 'info' && q.severity !== 'critical').map(q => cumle('u', q))), bilgi = tek(w.filter(q => q.severity === 'info').map(q => cumle('u', q))), yok = tek((y.not_modelled || []).map(q => cumle('m', q))), kab = tek([...(y.assumptions || []), ...((y.motor || {}).assumptions || [])].map(q => cumle('k', q)));
  const li = l => `<ul>${l.map(m => `<li>${esc(m)}</li>`).join('')}</ul>`, ac = (b, l) => l.length ? `<details><summary>${IK.ac}<span>${esc(b)}</span></summary>${li(l)}</details>` : '';
  k.innerHTML = (dikkat.length ? `<div class="yk-dik"><h4>${esc(T('ui.yuk.nt.dikkat'))}</h4>${li(dikkat)}</div>` : '') + (yok.length ? `<div class="yk-yok"><h4>${esc(T('ui.yuk.nt.yokBas'))}</h4>${li(yok.map(m => m.charAt(0).toLocaleUpperCase(dil()) + m.slice(1)))}</div>` : '') + `<div class="yk-ay">${ac(T('ui.yuk.nt.kabul'), [...kab, ...bilgi])}${ac(T('ui.yuk.nt.kaynak'), y.sources || [])}</div>`;
}

/* ---------- ucus.js'in çağırdıkları ---------- */
export function sifirla() { durdur(); G = BOS(); R = H = null; hal = 'zarf'; imlec = -1; if (EL) EL.replaceChildren(); }
/* yalnız varsayılandan ayrılan girdiler; hiçbiri değişmediyse kayda alan eklenmez */
export function sakla() { const v = BOS(), o = {}; Object.keys(v).forEach(k => { if (G[k] !== v[k] && !(k !== 'yol' && G[k] === VARSAYILAN_MALZEME)) o[ALAN[k]] = k in BIRIM ? sayi(G[k]) : G[k]; }); return Object.keys(o).length ? o : null; }
export function geriYukle(kayit) { if (!kayit || typeof kayit !== 'object') return; Object.entries(ALAN).forEach(([k, y]) => { const v = kayit[y]; if (k in BIRIM ? say(v) : typeof v === 'string' && (k !== 'yol' || YOLLAR.includes(v))) G[k] = String(v); }); }
export function yaz(el, baglam) {
  EL = el; B = baglam; if (!B.motor) { el.replaceChildren(); return; } if (!$('.yk', el) || el._dil !== dil()) { iskelet(); secenekler(); } malzemeler();
  /* soldaki girdiler uçuşu eskitince ucus.js bu görünümü yeniden çağırmaz; ekranın hüküm başlığı izlenir */
  const h = $('.uc-huk'); if (h && h !== izlenen) { izlenen = h; if (izle) izle.disconnect(); let e0 = ucusEski(); izle = new MutationObserver(() => { const e = ucusEski(); if (e !== e0) { e0 = e; if (B) B = Object.assign({}, B, { bayat: e }); if (EL && !EL.hidden) tazele(); } }); izle.observe(h, { attributes: true, attributeFilter: ['class'] }); }
  if (Q && Q.ucus !== B.U.tam) durdur();
  if (!Q && ucusVar() && !ucusEski() && !B.kosuyor && (!R || R.ucus !== B.U.tam) && !(H && H.ucus === B.U.tam)) { hesapla(); if (Q) return; } tazele();
}
