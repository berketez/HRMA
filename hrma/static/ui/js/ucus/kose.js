/* Eski uçuş panelleriyle köprü. İki uçuşun istek gövdesini eski sayfaların
   kendi kuralları kurar (hrma/ui_ucus.py kurallar, sixdof_panel.js); bu dosya
   onlara görünmeyen bir ev verir, girdilerini ekrana taşınmak üzere sunar ve
   ağdan geçen gövde ile yanıtı yakalar. Gövde burada kurulmaz. */
import { $, T, TF, nf, esc } from '../cekirdek.js';

const GOVDE_UCLARI = ['/api/six-dof-analysis', '/api/trajectory-analysis', '/api/import/ork'];
/* sıvı motorun eski panelinde paraşüt yok; doluysa gövdeye eklenir, boşken
   gövde eskisiyle birebirdir */
export const PARASUT = ['parachute_area', 'parachute_cd', 'parachute_deploy_delay'];
/* Fırlatma yerinin deniz seviyesinden yüksekliği (m). Eski panelde yoktur:
   alan ekranındır (form.js), iki uçuşun gövdesine burada eklenir; 0 iken
   gövdeler eskisiyle birebirdir. Sınır ekranın sınırıdır. */
export const SAHA = 'uc_saha_m', SAHA_SINIR = [0, 5000];
let sahaBas = 0;
export const sahaBasta = () => sahaBas;
export const saha = () => deger(SAHA) || 0;
/* sınır dışında ya da sayı olmayan yükseklikle uçuş başlamaz */
export function sahaKusuru() { const e = document.getElementById(SAHA); if (!e) return ''; const t = String(e.value).trim(), v = t === '' ? (e.validity && e.validity.badInput ? NaN : 0) : Number(t); return v >= SAHA_SINIR[0] && v <= SAHA_SINIR[1] ? '' : TF('ui.uc.sahaSinir', { a: nf(SAHA_SINIR[0]), b: nf(SAHA_SINIR[1]) }); }
const asilFetch = window.fetch.bind(window), dinleyen = {};
let kayit = null, ev = null, esli = false, ayri = null, perde = null, perdeMotoru = null, sonHata = '';

const yolu = u => { try { return new URL(typeof u === 'string' ? u : u.url, location.href).pathname; } catch (e) { return ''; } };
async function araFetch(u, s) {
  const yol = yolu(u); if (!GOVDE_UCLARI.includes(yol)) return asilFetch(u, s);
  let govde = null; try { govde = typeof s.body === 'string' ? JSON.parse(s.body) : null; } catch (e) { govde = null; }
  if (yol === '/api/trajectory-analysis' && govde && (kayit.tur === 'liquid' || esli)) { const ek = kayit.tur === 'liquid' ? sayilar(PARASUT) : {}; if (esli && kayit.tur !== 'hybrid' && deger('sd_elev') !== null) ek.launch_angle = deger('sd_elev'); if (esli && deger('sd_rail') > 0 && govde.launch_rail_length === undefined) ek.launch_rail_length = deger('sd_rail'); if (Object.keys(ek).length) { Object.assign(govde, ek); s = Object.assign({}, s, { body: JSON.stringify(govde) }); } }
  /* hibritin düzlemsel uçuşunda aynı bilgi kendi alanındadır (traj_alt_start, esliGuncelle) */
  if (govde && saha() > 0) { const ad = yol === '/api/six-dof-analysis' ? 'launch_altitude' : yol === '/api/trajectory-analysis' && kayit.tur !== 'hybrid' ? 'trajectory_start_altitude' : ''; if (ad) { govde[ad] = saha(); s = Object.assign({}, s, { body: JSON.stringify(govde) }); } }
  /* eski sayfalar eğriyi {time, thrust} diye kurar; nozulu yerde ayrılan motorun akış verisi aracın kendi eğrisindedir */
  const egri = govde && govde.thrust_curve, au = egri && !egri.nozzle_flow ? (((arac() || {}).flight_thrust || {}).thrust_curve || {}) : {}; if (au.nozzle_flow && Array.isArray(egri.time) && au.time.length === egri.time.length && au.time[au.time.length - 1] === egri.time[egri.time.length - 1]) { egri.nozzle_flow = au.nozzle_flow; s = Object.assign({}, s, { body: JSON.stringify(govde) }); }
  const r = await asilFetch(u, s); let y = null; try { y = await r.clone().json(); } catch (e) { y = null; }
  (dinleyen[yol] || []).forEach(f => f({ govde, kod: r.status, yanit: y })); return r;
}
window.fetch = araFetch;
/* eski sayfanın kuralları sunucu metnini bununla kaçışlar; tanımsızken String'e
   düşüp ret iletisini HTML olarak basıyorlardı (T16) */
window.escapeNoticeText = window.escapeNoticeText || esc;
export const dinle = (yol, f) => { (dinleyen[yol] = dinleyen[yol] || []).push(f); };
/* çizimler bu ekranın kendisinindir; panellerin Plotly çağrıları boşa gider */
const cizimsiz = { newPlot: () => Promise.resolve(), react: () => Promise.resolve(), relayout: () => Promise.resolve(), purge: () => {}, Plots: { resize: () => {} } };
window.Plotly = window.Plotly || cizimsiz;

const deger = id => { const e = document.getElementById(id); if (!e || String(e.value).trim() === '') return null; const v = parseFloat(e.value); return Number.isFinite(v) ? v : null; };
function sayilar(l) { const o = {}; l.forEach(k => { const v = deger(k); if (v !== null) o[k] = v; }); return o; }
/* Motorun formu hesabın kendi gövdesidir: bu ekranda motor değişmez, yalnız
   uçuş alanları güncellenir (eski sayfada aynı formun parçasıdırlar). */
function motorFormu() {
  const g = Object.assign({}, kayit.govde); if (kayit.tur === 'hybrid') { g.wind_direction = deger('wind_direction'); PARASUT.forEach(k => { g[k] = deger(k); }); g.wind_speed = deger('wind_speed'); g.launch_angle = deger('launch_angle'); }
  return g;
}
const K = window.HRMAUcusKose = { fetch: araFetch, cizimsiz, motorFormu, yok: () => {}, hata: m => { sonHata = String(m); }, T, TF, kural: null };

/* ---------- kuruluş ---------- */
const betik = u => new Promise((ok, no) => { const s = document.createElement('script'); s.src = u; s.onload = ok; s.onerror = () => no(new Error(u)); document.head.append(s); });
function eklenen(id, etiket = 'div') { const e = document.createElement(etiket); e.id = id; ev.append(e); return e; }

/* k: { tur, ad, govde, sonuc }; proje: kayıtlı proje belgesi ya da null */
export async function kur(k, proje) {
  kayit = k; ev = document.createElement('div'); ev.id = 'eskiUcus'; ev.className = 'uc-eski'; ev.setAttribute('aria-hidden', 'true'); document.body.append(ev);
  window.AnalysisDock._setMotorType(k.tur); await betik('/yeni/ucus/kurallar/' + k.tur + '.js'); if (!K.kural) throw new Error('kurallar/' + k.tur + '.js');
  /* yörünge alanları (tanımları eski sayfanın HTML'inden) */
  const alanKabi = eklenen('uc-yor'); K.kural.alanlar.forEach(f => { const i = document.createElement('input'); i.id = f.alan; Object.entries(f.nitelik).forEach(([a, v]) => i.setAttribute(a, v)); const l = document.createElement('label'), e = document.createElement('span'); l.htmlFor = f.alan; e.dataset.i18n = f.etiket.anahtar; e.textContent = T(f.etiket.anahtar, f.etiket.metin); l.append(e); alanKabi.append(l, i); });
  ['trajectory_plots', 'trajectory_plot', 'trajectory_recovery'].forEach(i => eklenen(i));
  /* dinleyici düğümün kendisindedir: düğüm ekrana taşınınca da çalışır */
  const F = window.FlightHandoff; [...alanKabi.querySelectorAll('input')].forEach(i => i.addEventListener('input', e => { if (F.isUserEdit(e)) i.dataset.userOverride = 'true'; if (i.id === 'final_mass') K.kural.doldur(k.sonuc); }));
  if (K.kural.aracTanimi) window.HRMAVehicleSpec = K.kural.aracTanimi;
  /* perde: Fırlatma Sahası'nın gönderdiği alan (calkanti.perde_dizileri) */
  const asil = window.HRMACalkanti.sixdofBlok; window.HRMACalkanti.sixdofBlok = () => { const b = asil(); if (b && perde && perdeMotoru === window.currentResults) b.perde_dizileri = perde; return b; };
  /* kütle kipi motora aittir: önceki motorda seçilen Bileşen kipi yeni motorun boş tablosuyla açılmaz */
  try { localStorage.removeItem('hrma.sixdof.massMode'); } catch (e) { /* gizli kip */ }
  notlariIzle(); alanlariDoldur(k, proje); const capa = K.kural.secenek.anchorId; if (capa) eklenen(capa); window.SixDofPanel.init({ ...K.kural.secenek, hostWritesTotals: true });
  { const u = proje && proje.inputs && proje.inputs.dynamic && proje.inputs.dynamic.flight, h = u && Number.isFinite(u.launch_site_altitude_m) ? u.launch_site_altitude_m : k.tur === 'hybrid' ? deger('traj_alt_start') : 0; sahaBas = h > 0 ? h : 0; }
  if (proje) { const u = proje.inputs && proje.inputs.dynamic && proje.inputs.dynamic.flight, elle = (u && u.trajectory_user_typed) || []; elle.forEach(i => { const e = document.getElementById(i); if (e) e.dataset.userOverride = 'true'; }); window.SixDofPanel.projeDurumunuKur((u && u.sixdof) || null); }
  window.currentResults = k.sonuc; window.currentRequest = motorFormu(); K.kural.doldur(k.sonuc);
  await F.publish(k.sonuc, { motor_type: k.tur, motor_name: k.ad || undefined }); if (k.tur === 'liquid') K.kural.doldur(k.sonuc); govdeVeYuk(k, proje);
}
/* kayıtlı alanlar: önce proje dosyası, yoksa hesabın gövdesi (hibrit formu
   uçuş alanlarını taşır; katıda rüzgâr ve paraşüt) */
const aracButcesi = k => (k.sonuc && k.sonuc.vehicle_mass_budget) || {};
function alanlariDoldur(k, proje) {
  const but = aracButcesi(k), yeni = !!(proje && proje.inputs && proje.inputs.fields && 'airframe_mass' in proje.inputs.fields), kuru = but.input_mode && but.input_mode !== 'total' ? but.dry_mass_kg : (k.govde || {}).vehicle_mass_dry;
  const g = k.govde || {}, p = (proje && proje.inputs && proje.inputs.fields) || {}, es = k.tur === 'hybrid' ? { final_mass: Number.isFinite(kuru) ? +kuru.toFixed(3) : null, reference_area: Number.isFinite(g.vehicle_reference_area_m2) ? +(g.vehicle_reference_area_m2 * 1e6).toFixed(3) : null } : {};
  K.kural.alanlar.forEach(({ alan }) => { const e = document.getElementById(alan), v = p[alan] !== undefined && !(yeni && alan === 'final_mass') ? p[alan] : es[alan] != null ? es[alan] : g[alan]; if (v !== undefined && v !== null && typeof v !== 'object') e.value = String(v); });
}

/* ---------- koşu ---------- */
export const arac = () => window.FlightHandoff.vehicleFor(window.currentResults);
export const aracReddi = () => window.FlightHandoff.vehicleRefusalText(window.currentResults);
/* Eski panellerin cümlelerinde geçen panel adları bu ekranda yoktur: iki uçuşun
   buradaki adıyla yazılır. Cümle koşu anındaki dildedir, iki dil birden aranır. */
const YENI_AD = [
  [/Same thrust as the Trajectory panel\. That panel is a planar point-mass model/g, 'Same thrust as the planar flight. The planar flight is a point-mass model'], [/uses this panel's own drag coefficient/g, 'uses the drag coefficient entered here'],
  [/the Trajectory panel's/g, "the planar flight's"], [/the Trajectory panel/g, 'the planar flight'], [/Trajectory panel/g, 'Planar flight'], [/\b6-DOF panel\b/g, '6-DOF flight'], [/\b(on|by|in) this panel\b/g, '$1 this screen'], [/\bthis panel's\b/g, "this screen's"],
  [/Yörünge paneliyle aynı itki\. O panel tutum dinamiği olmayan düzlemsel nokta-kütle modelidir/g, 'Düzlemsel uçuşla aynı itki. Düzlemsel uçuş, tutum dinamiği olmayan nokta kütle modelidir'], [/bu panelin kendi sürükleme katsayısını/g, 'burada girilen sürükleme katsayısını'],
  [/Yörünge panelinin/g, 'Düzlemsel uçuşun'], [/Yörünge paneli/g, 'Düzlemsel uçuş'], [/6-DOF paneli/g, '6-DOF uçuşu'], [/bu panelde/g, 'bu ekranda']];
export const yeniAd = t => YENI_AD.reduce((a, [r, y]) => a.replace(r, y), String(t || ''));
const metin = id => { const e = document.getElementById(id); return e ? yeniAd(e.textContent.replace(/\s+/g, ' ').trim()) : ''; };
/* Yörünge: { govde, yanit } ya da { neden } */
export async function yorungeUc() {
  let y = null; const f = v => { y = v; }; dinle('/api/trajectory-analysis', f); sonHata = ''; const kap = document.getElementById('trajectory_plots'); kap.textContent = ''; window.currentRequest = motorFormu();
  try { await K.kural.yorunge(); } finally { dinleyen['/api/trajectory-analysis'].pop(); }
  if (y && y.kod === 200 && y.yanit && y.yanit.status === 'success') return y; return { govde: y && y.govde, neden: kutleReddi(y && y.yanit) || sonHata || metin('trajectory_plots') || T('ui.uc.nedenYok') };
}
/* 6-DOF: { govde, yanit } ya da { neden } */
export async function altiDofUc() {
  let y = null; const f = v => { y = v; }; dinle('/api/six-dof-analysis', f);
  try { await window.SixDofPanel.run(); } finally { dinleyen['/api/six-dof-analysis'].pop(); }
  if (y && y.kod === 200 && y.yanit && y.yanit.status === 'success') return y; return { govde: y && y.govde, yanit: null, ret: y && y.yanit, neden: kutleReddi(y && y.yanit) || hataMetni() || T('ui.uc.nedenYok') };
}
const hataMetni = () => [metin('sd_status').replace(/^(hata|error): /i, ''), metin('sd_errors').replace(/^- /, '')].filter(Boolean).join(' ');
/* Aynı uca, verilen gövdeyle: panelin alanları ve notları değişmez (care.js) */
export async function dogrudanUc(govde) {
  const r = await asilFetch('/api/six-dof-analysis', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(govde) }); try { return await r.json(); } catch (e) { return null; }
}
export const perdeKoy = p => { perde = p; perdeMotoru = p ? window.currentResults : null; };
export const perdeVar = () => !!perde && perdeMotoru === window.currentResults;
/* panelin yazdığı notlar ve rozetler (kendi dilinde, yanıttan) */
export const rozetler = () => [...document.querySelectorAll('#sd_badges > span')].map(e => yeniAd(e.textContent.replace(/\s+/g, ' ').trim())).filter(Boolean);
/* Araç kurulurken yazılan "koşu başlatılmadı" satırı alan düzelince panelde
   kalıyor; uçuş çözüldüyse o satır artık doğru değildir. */
const BASLAMADI = /The run is not started|[Kk]oşu başlatılmadı|[Kk]oşu başlamadı/;
export const notlar = uctu => ['sd_seed_note', 'sd_engine_note'].map(i => { const e = document.getElementById(i); return !e ? '' : yeniAd(e.textContent.split('\n').filter(m => !(uctu && BASLAMADI.test(m))).join(' ').replace(/\s+/g, ' ').trim()); }).filter(Boolean);
export const yorungeNotlari = () => [...document.querySelectorAll('#trajectory_plots_kunye > div, #trajectory_plot_kunye > div')].map(e => yeniAd(e.textContent.trim())).filter(Boolean);
/* düzlemsel uçuşun notları koşu anında yazılır; dil değişince aynı yanıtla yeniden kurulur */
let sonNot = null;
function notlariIzle() { const F = window.FlightHandoff, f = F.renderTrajectoryNotes; if (typeof f !== 'function' || f.izli) return; F.renderTrajectoryNotes = function (...a) { sonNot = a[1] ? a : null; return f.apply(F, a); }; F.renderTrajectoryNotes.izli = f; }
export function notlariYenile() { if (sonNot) window.FlightHandoff.renderTrajectoryNotes.izli.apply(window.FlightHandoff, sonNot); }
/* ---------- 3.1.0 (G1): gövde kütlesi ----------
   Kuru kütle alanı motor + tank + gövdedir; ekranda gövde ayrı girilir
   (#uc_govde_m, form.js) ve toplam burada yazılır. Motorun payı araç
   yanıtındandır; gövde kütlesi varsayılmaz. */
export const motorKuru = () => { const a = arac(), m = a && a.engine_inert_mass; return Number.isFinite(m) && m > 0 ? m : null; };
const GOVDE_PAY = 5e-3; /* alanın yazıldığı basamak (flight_vehicle.CG_DRY_MASS_FIELD_TOL_KG) */
/* motordan gelmeyen kütle: null = girilmedi, eksi = motorun altında */
export function govdeKutlesi() { const d = deger('sd_dry_m'), m = motorKuru(); if (d === null || m === null) return null; return Math.abs(d - m) <= GOVDE_PAY + 1e-9 ? null : +(d - m).toFixed(3); }
export function govdeYaz(v, hane = 3) { const e = document.getElementById('sd_dry_m'), m = motorKuru(); if (!e || m === null) return; e.value = (m + (v || 0)).toFixed(hane); if (v) e.dataset.userOverride = 'true'; else delete e.dataset.userOverride; e.dispatchEvent(new Event('input', { bubbles: true })); }
/* Motorun formunda (hibrit) ya da kayıtlı projede (üç tür) ayrı girilen gövde
   ve faydalı yük bu aracın alanlarına yazılır. Yükün yeri girilmediyse gövdenin
   ortasına konur: ağırlık merkezi, yeri bilinmeyen kütle için zaten bunu
   varsayar (flight_vehicle.CG_LAYOUT_BASIS), sayı değişmez, alan düzeltilebilir. */
function govdeVeYuk(k, proje) {
  const f = (proje && proje.inputs && proje.inputs.fields) || {}, b = aracButcesi(k), it = a => { const q = (b.items || []).find(x => x.key === a); return q ? q.mass_kg : null; }, form = b.input_mode === 'components', g = form ? it('airframe') : parseFloat(f.airframe_mass), y = form ? it('payload') : parseFloat(f.payload_mass);
  const m = document.getElementById('sd_payload_m'), x = document.getElementById('sd_payload_x'), L = deger('sd_body_l'); if (y > 0 && m && x && deger('sd_payload_m') === null && L !== null) { m.value = String(y); if (deger('sd_payload_x') === null) x.value = (L / 2).toFixed(2); [m, x].forEach(e => { e.dataset.userOverride = 'true'; }); }
  const mk = motorKuru(), gv = g > 0 ? g : 0, yk = y > 0 ? y : 0; if (mk === null || !(gv + yk)) return;
  govdeYaz(gv, k.tur === 'hybrid' ? 2 : 3); /* basamak eski panelin tohumununki */
  /* katı ve sıvı: düzlemsel uçuşun toplamları (FlightHandoff.seedVehicleMass kuralı) */
  const p = (arac() || {}).propellant_mass, son = document.getElementById('traj_final_mass'), ilk = document.getElementById('traj_initial_mass'); if (k.tur !== 'hybrid' && son && ilk) { son.value = (mk + gv + yk).toFixed(3); if (p > 0) ilk.value = (mk + gv + yk + p).toFixed(3); [son, ilk].forEach(e => { e.dataset.userOverride = 'true'; }); }
}
/* kütle dökümü: [anahtar, kg]; toplamlar sunucunun kuralıyla (flight_vehicle.vehicle_mass_budget) */
export function kutleDokumu() {
  const a = arac(); if (!a || motorKuru() === null || bilesenKipi()) return null; const it = (a.engine_inert_mass_items || []).filter(q => q && q.mass_kg > 0).map(q => [/^engine_dry/.test(q.key) ? 'motor' : q.key, q.mass_kg]), g = govdeKutlesi(), y = deger('sd_payload_m'), kal = kalanItici(), p = deger('sd_prop_m'), kuru = (deger('sd_dry_m') || 0) + (y || 0) + kal;
  return { satir: [...it, ['govde', g], ['yuk', y > 0 ? y : null], ...(kal ? [['kalan', kal]] : [])], kuru, itici: p, kalkis: p === null ? null : kuru + p, motorKuru: motorKuru() + kal, yalniz: g === null || g === 0, eksi: g !== null && g < 0 };
}
/* motorundan hafif araç reddi, ekranın dilinde */
export function kutleReddi(r) { const p = r && r.error === 'vehicle_dry_mass_below_engine' && r.message_params; return p ? TF('arac.belowEngine', { d: nf(p.dry_kg, 2), m: nf(p.minimum_kg, 2) }) : ''; }
export const kutleKalemi = () => metin('traj_final_mass_kutle_kalemi') || metin('final_mass_kutle_kalemi') || metin('sd_dry_m_kutle_kalemi');
/* formda duran alanın değeri (ekrandaki düğümün kendisi) */
export const alan = deger;
/* Toplam ⟷ Bileşen. Motorun tablosunda faydalı yük ve yanmayan itici de birer
   satırdır; Toplam kipinde ikisi ayrı eklenir. Satırı duran kalem dönüşte
   alandan düşülür, yoksa her gidiş dönüşte araca bir kez daha binerdi. .ork
   tablosunda bu satırlar yoktur, orada bir şey düşülmez. */
const SATIR_PAY = 1e-5; /* tablo kütleyi 6 basamakla yazar (motoruTabloyaEkle) */
const satirdaVar = m => m > 0 && [...document.querySelectorAll('#sd_comp_body tr')].some(t => !t.querySelector('.sd-c-prop').checked && Math.abs(parseFloat(t.querySelector('.sd-c-mass').value) - m) < SATIR_PAY) ? m : 0;
export function kutleKipi(k) {
  const once = bilesenKipi(), r = document.querySelector(`input[name=sd_mass_mode][value=${k}]`); if (!r || once === (k === 'component')) return; r.checked = true; r.dispatchEvent(new Event('change', { bubbles: true })); if (!once) return;
  const e = document.getElementById('sd_dry_m'), d = deger('sd_dry_m'); if (d === null) return; const fark = satirdaVar(deger('sd_payload_m') || 0) + satirdaVar(kalanItici()); if (!fark) return; e.value = (d - fark).toFixed(3); e.dataset.userOverride = 'true'; e.dispatchEvent(new Event('input', { bubbles: true }));
}
export const bilesenKipi = () => { const e = document.getElementById('sd_comp_wrap'); return !!e && e.style.display !== 'none'; };
/* Tabloda motor var mı: yanan itici satırı yoksa 6-DOF koşmaz (.ork'un kendi
   bileşenlerinde bu motor yoktur) */
export const tablodaMotorYok = () => bilesenKipi() && ![...document.querySelectorAll('#sd_comp_body .sd-c-prop')].some(e => e.checked);
/* Motorun kütle satırları (flight_vehicle.component_table_rows, kuyruktan)
   bugünkü gövde boyuyla tablonun sonuna eklenir */
export function motoruTabloyaEkle() {
  const v = arac(), L = deger('sd_body_l'), l = v && v.airframe_resolved && v.airframe_resolved.component_rows; if (!Array.isArray(l) || L === null) return false;
  l.forEach(r => { document.getElementById('sd_comp_add').click(); const t = document.querySelector('#sd_comp_body tr:last-child'), y = (s, d) => { t.querySelector(s).value = d; }; y('.sd-c-name', T('sixdof.comp.' + r.key, r.key)); y('.sd-c-mass', String(+r.mass_kg.toFixed(6))); y('.sd-c-x', String(+(L - r.x_from_tail_m).toFixed(3))); t.querySelector('.sd-c-prop').checked = r.propellant === true; t.dispatchEvent(new Event('input', { bubbles: true })); }); return true;
}
export const alanTanimlari = () => K.kural.alanlar;
export const bicimsiz = v => String(v == null ? '' : v);
/* ---------- düzlemsel uçuşun aracı ⟷ ekrandaki araç ----------
   Eski sayfalarda düzlemsel uçuşun kütlesi, kesiti ve sürüklemesi ayrı
   alanlardır; ikisi ayrışırsa iki uçuş iki ayrı aracın sayısını verir. */
const ADLAR = () => kayit.tur === 'hybrid' ? { ilk: 'initial_mass', son: 'final_mass', cd: 'drag_coefficient', alan: 'reference_area', carpan: 1e6 } : { ilk: 'traj_initial_mass', son: 'traj_final_mass', cd: 'traj_drag_coeff', alan: 'traj_ref_area', carpan: 1 };
/* hibritte tankta kalan oksitleyici ve yanmayan tane araçla uçar; kuru kütle alanında yoktur */
export function kalanItici() { const a = kayit.tur === 'hybrid' && arac(), k = a && a.flight_thrust && a.flight_thrust.propellant_residual_kg; return Number.isFinite(k) && k > 0 ? k : 0; }
function aracinDuzlemseli() { const d = deger('sd_dry_m'), p = deger('sd_prop_m'), c = deger('sd_body_d'), cd = deger('sd_cd0'), y = bilesenKipi() ? 0 : deger('sd_payload_m') || 0, kal = kalanItici(); return [d, p, c, cd].some(v => v === null) ? null : { son: d + y, ilk: d + y + p + kal, cd, alan: Math.PI / 4 * c * c }; }
/* ayrışan büyüklükler: [{ k, duz, arac }]; pay, alanların yazıldığı basamaktır */
export function duzlemselFark() { const v = aracinDuzlemseli(), A = ADLAR(); if (!v) return []; const o = [['ilk', deger(A.ilk), v.ilk, 2e-3], ['cd', deger(A.cd), v.cd, 1e-3], ['alan', deger(A.alan) === null ? null : deger(A.alan) / A.carpan, v.alan, 5e-3 * v.alan]]; return o.filter(([, a, b, t]) => a !== null && Math.abs(a - b) > t).map(([k, duz, ar]) => ({ k, duz, arac: ar })); }
export function duzlemseliEsle() {
  const v = aracinDuzlemseli(), A = ADLAR(); if (!v) return false; const yaz = (id, x, b) => { const e = document.getElementById(id); if (e) { e.value = x.toFixed(b); e.dataset.userOverride = 'true'; } };
  if (kayit.tur === 'hybrid') { const m = document.getElementById('sd_dry_m'); if (m.dataset.userOverride !== 'true') { m.dataset.userOverride = 'true'; m.dataset.esKilit = '1'; m.addEventListener('input', () => { delete m.dataset.esKilit; }, { once: true }); } yaz(A.son, v.son, 3); K.kural.doldur(kayit.sonuc); } else { yaz(A.son, v.son, 3); yaz(A.ilk, v.ilk, 3); } yaz(A.cd, v.cd, 3); yaz(A.alan, v.alan * A.carpan, kayit.tur === 'hybrid' ? 0 : 5); return true;
}
/* Düzlemsel uçuş ekrandaki aracı uçursun mu. Açıkken kütle, kesit,
   sürükleme (hibritte atış açısı ve rüzgâr da) araçtan dolar; kapanınca
   alanlar eşlemeden önceki değerlerine döner ve gövde eski sayfanınkidir. */
const YOR_ALAN = () => [...Object.values(ADLAR()).filter(v => typeof v === 'string'), 'launch_angle', 'wind_speed', 'traj_alt_start'].filter(i => document.getElementById(i));
export const eslikVar = () => esli;
/* Hibritte kuru kütle, son kütleden geri dolmasın diye geçici damgalanır;
   kullanıcının yazdığı değer değildir: eşlik kapanınca ve kayıtta kalkar */
function kilitAc() { const m = document.getElementById('sd_dry_m'); if (!m || !m.dataset.esKilit) return false; delete m.dataset.esKilit; delete m.dataset.userOverride; return true; }
export function panelDurumu() { const k = kilitAc(), d = window.SixDofPanel.projeDurumu(); if (k) { const m = document.getElementById('sd_dry_m'); m.dataset.userOverride = 'true'; m.dataset.esKilit = '1'; } return d; }
export function eslik(v) {
  if (v === esli) return; if (v) ayri = YOR_ALAN().map(i => { const e = document.getElementById(i); return [i, e.value, e.dataset.userOverride]; });
  esli = v; if (v) { esliGuncelle(); return; } kilitAc(); (ayri || []).forEach(([i, d, u]) => { const e = document.getElementById(i); e.value = d; if (u) e.dataset.userOverride = u; else delete e.dataset.userOverride; });
}
export function esliGuncelle() { if (!esli || !duzlemseliEsle()) return; if (kayit.tur === 'hybrid') [['launch_angle', 'sd_elev'], ['wind_speed', 'sd_wind'], ['traj_alt_start', SAHA]].forEach(([a, b]) => { const v = deger(b); if (v !== null) document.getElementById(a).value = v; }); }
/* .ork'tan gelen kanat ölçüsünün üstünde önceki koşunun kural damgası
   kalırsa eski panel dosyadaki kanadı göndermez, kendi kuralını uçurur */
export function kuralDamgasiSil() { ['sd_fin_root', 'sd_fin_tip', 'sd_fin_span', 'sd_fin_sweep', 'sd_fin_pos'].forEach(id => { const e = document.getElementById(id); if (e) delete e.dataset.finRule; }); }
export const eskiOge = id => document.getElementById(id);
export const kap = () => $('#eskiUcus');
