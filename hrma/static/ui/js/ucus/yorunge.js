/* Yörünge görünümü (uçuş ekranı): motor üst kademe olarak ateşlenir. ucus.js
   çağırır: yaz(el, baglam), sifirla() (motor değişti), sakla() (projeye
   yazılacak girdiler ya da null), geriYukle(kayit).
   Bütün sonuç sayıları POST /api/orbit-insertion yanıtındandır
   (hrma/analysis/orbit_insertion.py); burada yörünge hesaplanmaz, yanıtın
   yolu Dünya merkezinden tek ölçekle çizilir. */
import { $, $$, T, TF, SRV, dil, esc, nf, say, IK, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';

const UC = '/api/orbit-insertion';
/* Hazır başlangıç durumları yayımlanmış iki uçuştandır (kaynak metni sözlükte):
   Pegasus User's Guide 8.2, Şekil 3-1, üçüncü kademe ateşlemesi: 397,5 nmi,
   14 980 ft/s, 2,2°; görev 741 km dairesel. NASA SP-4029, Apollo 11, S-II/S-IVB
   ayrılması: 101,175 nmi, 22 699,6 ft/s (uzaya göre), 0,611°; yörünge
   98,9 × 100,4 nmi. İki hız da eylemsizdir. */
export const DURUM = { pegasus: { h: 736.2, v: 4566, aci: 2.2, hp: 741, ha: 741 }, s4b: { h: 187.4, v: 6919, aci: .61, hp: 183, ha: 186 } };
/* hesabın en alçak başlangıcı; orbit_insertion.MIN_START_ALTITUDE_M aynası (bekçi: tests/ui/test_ui_yorunge.py) */
export const EN_AZ_KM = 50;
const ATES = ['start', 'apogee', 'best'], RENK = { sure: '#8a969e', yakis: '#ffa63d', yol: '#eef3f5', hedef: '#45e2f5', kayip: '#ff9a8f' };
/* hız bütçesinin dört parçası; renk sırası koyu zeminde renk körlüğü sınamasından geçti */
const PAY = [['gained', 'gained_m_s', '#1fa3b5'], ['gravity', 'gravity_loss_m_s', '#d1762a'], ['steering', 'steering_loss_m_s', '#7f7cf0'], ['drag', 'drag_loss_m_s', '#c4588f']];

/* null = girilmedi: hazır durumdan ya da uçuş formundan gelir */
const ILK = () => ({ durum: 'pegasus', h: null, v: null, aci: null, cerceve: null, enlem: null, azimut: null, ates: 'best', hp: null, ha: null, yapi: null, yuk: null });
const BASLANGIC = ['h', 'v', 'aci', 'cerceve', 'enlem', 'azimut'], SAYI = ['h', 'v', 'aci', 'enlem', 'azimut', 'hp', 'ha', 'yapi', 'yuk'];
let G = ILK(), S = {}, EL = null, B = null, no = 0, saat = 0;

/* ---------- girdiler ---------- */
/* Aracın kendi uçuşunun tepesi: 6-DOF yere göre uçar, tepede düşey hız sıfırdır */
function kendi() {
  const y = B.U && B.U.tam, s = y && y.summary, M = B.model; if (B.kosuyor) return { neden: T('ui.yor.kendi.suruyor') }; if (!s) return { neden: T('ui.yor.kendi.yok') }; if (B.bayat) return { neden: T('ui.yor.kendi.bayat') };
  if (!say(s.apogee) || !say(s.apogee_time) || M.kesikAn(y) != null) return { neden: T('ui.yor.kendi.tepeYok') };
  const h = (say(s.apogee_msl_m) ? s.apogee_msl_m : s.apogee + (s.launch_site_elevation_m || 0)) / 1000; if (h < EN_AZ_KM) return { neden: TF('ui.yor.kendi.alcak', { h: nf(h, h < 10 ? 2 : 1), s: nf(EN_AZ_KM) }) };
  const q = M.tamSeri(y), i = M.enYakin(q.t, s.apogee_time), w = q.hiz3 && q.hiz3[i], v = w ? Math.hypot(w[0], w[1]) : q.v[i]; if (!say(v)) return { neden: T('ui.yor.kendi.tepeYok') };
  return { h: +h.toFixed(1), v: +v.toFixed(1), aci: 0, azimut: w && v > 0 ? +((Math.atan2(w[0], w[1]) * 180 / Math.PI + 360) % 360).toFixed(1) : null };
}
/* uçuş formundaki gövde ve yük; bileşen tablosunda ikisi ayrı alan değildir */
function formdan() { const K = B.kose; if (!K || K.bilesenKipi()) return { yapi: null, yuk: null }; const g = K.govdeKutlesi(), y = K.alan('sd_payload_m'); return { yapi: say(g) && g >= 0 ? g : null, yuk: say(y) && y > 0 ? y : null }; }
/* Ekrandaki etkin değerler: kullanıcının yazdığı, yoksa hazır durum ya da form */
function etkin() {
  const f = formdan(), o = { durum: G.durum, ates: G.ates, yapi: G.yapi ?? f.yapi, yuk: G.yuk ?? f.yuk }, d = DURUM[G.durum], hd = d || DURUM.pegasus; o.hp = G.hp ?? hd.hp; o.ha = G.ha ?? hd.ha;
  if (d) return Object.assign(o, { h: d.h, v: d.v, aci: d.aci, cerceve: 'inertial', enlem: null, azimut: null });
  if (G.durum === 'ucus') { const k = kendi(); return Object.assign(o, { h: k.h ?? null, v: k.v ?? null, aci: k.aci ?? null, cerceve: 'earth_relative', enlem: G.enlem, azimut: G.azimut ?? k.azimut ?? null, neden: k.neden }); }
  return Object.assign(o, { h: G.h, v: G.v, aci: G.aci, cerceve: G.cerceve || 'inertial', enlem: G.enlem, azimut: G.azimut });
}
const govde = (o = etkin()) => {
  const yere = o.cerceve === 'earth_relative', start = { altitude_m: +(o.h * 1000).toFixed(3), speed_m_s: o.v, speed_frame: o.cerceve, flight_path_angle_deg: o.aci }; if (yere) { start.latitude_deg = o.enlem; start.azimuth_deg = o.azimut; }
  return { motor_type: B.motor.tur, stage: { payload_mass_kg: o.yuk, structure_mass_kg: o.yapi }, start, ignition: { mode: o.ates }, steering: { mode: 'auto' }, target: { perigee_km: o.hp, apogee_km: o.ha }, find_max_payload: true };
};
/* istek gitmeden önce eksik olanlar: [alan, cümle] */
function eksikler(o = etkin()) {
  const red = B.kose && B.kose.aracReddi(); if (red) return [['', red]]; if (o.neden) return [['', o.neden]]; const l = ['h', 'v', 'aci', ...(o.cerceve === 'earth_relative' ? ['enlem', 'azimut'] : []), 'hp', 'ha', 'yapi', 'yuk'].filter(a => !say(o[a]));
  return l.map(a => [a, T('ui.yor.eksik.' + a, TF('ui.yor.eksik', { ad: T('ui.yor.al.' + a) }))]);
}
const eskimis = () => !!S.y && (S.motor !== B.motor || S.anahtar !== JSON.stringify(govde()));

export function sakla() { const o = {}, i = ILK(); Object.keys(i).forEach(a => { if (G[a] !== i[a]) o[a] = G[a]; }); return Object.keys(o).length ? o : null; }
export function geriYukle(kayit) {
  G = ILK(); if (!kayit || typeof kayit !== 'object') return; SAYI.forEach(a => { if (say(kayit[a])) G[a] = kayit[a]; }); if (['pegasus', 's4b', 'ucus', 'elle'].includes(kayit.durum)) G.durum = kayit.durum; if (ATES.includes(kayit.ates)) G.ates = kayit.ates; if (['inertial', 'earth_relative'].includes(kayit.cerceve)) G.cerceve = kayit.cerceve;
}
export function sifirla() { no++; if (S.kos) S.kos.k.abort(); clearInterval(saat); G = ILK(); S = {}; EL = null; }

/* ---------- istek ---------- */
async function kos() {
  if (S.kos || eksikler().length) { yenile(); return; } const n = ++no, k = new AbortController(), g = govde(), m = B.motor; S.denendi = true; S.hata = null; S.durdu = false; S.kos = { k, t0: performance.now() }; clearInterval(saat); saat = setInterval(dugmeYaz, 500); yenile();
  try {
    const r = await fetch(UC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({ results: m.sonuc }, g)), signal: k.signal }); let y = null; try { y = await r.json(); } catch (e) { if (e.name === 'AbortError') throw e; } if (n !== no) return;
    if (r.ok && y && y.status === 'success') { S.y = y; S.motor = m; S.anahtar = JSON.stringify(g); S.bak = null; S.sec = null; } else { S.y = null; S.hata = { y, kod: r.status, anahtar: JSON.stringify(g) }; }
  } catch (e) { if (n !== no) return; if (e.name === 'AbortError') S.durdu = true; else { console.error('HRMA yorunge', e); S.y = null; S.hata = { ag: e.message || String(e), anahtar: JSON.stringify(g) }; } }
  S.kos = null; clearInterval(saat); yenile();
}
const durdur = () => { if (S.kos) S.kos.k.abort(); };
/* ret gövdesi → okunur cümleler; alan adı ve sınır ekrandaki adıyla ve birimiyle */
const ALAN = { 'start.altitude_m': ['h', 1e-3, 'km'], 'start.speed_m_s': ['v', 1, 'm/s'], 'start.flight_path_angle_deg': ['aci', 1, '°'], 'start.latitude_deg': ['enlem', 1, '°'], 'start.azimuth_deg': ['azimut', 1, '°'], 'target.perigee_km': ['hp', 1, 'km'], 'target.apogee_km': ['ha', 1, 'km'], 'stage.structure_mass_kg': ['yapi', 1, 'kg'], 'stage.payload_mass_kg': ['yuk', 1, 'kg'], 'ignition.mode': ['ates', 1, ''] };
const birimli = (v, k, b) => { const x = v * k, u = b === '°' ? '°' : ' ' + b; return nf(x, x % 1 ? (Math.abs(x) < 1000 ? 1 : 0) : 0) + u; };
function hataAl() { const y = (S.hata && S.hata.y) || {}; return (Array.isArray(y.invalid_fields) ? y.invalid_fields : []).filter(f => ALAN[f.field]); }
function hataMetni() {
  const h = S.hata; if (h.ag) return [TF('ui.yor.ret.ag', { neden: h.ag })]; const y = h.y || {}, l = hataAl();
  if (window.I18N.has('ui.yor.ret.' + y.error)) { const f = l[0] || {}, a = ALAN[f.field]; return [TF('ui.yor.ret.' + y.error, { m: a && say(f.maximum) ? birimli(f.maximum, a[1], a[2]) : '–' })]; }
  if (l.length) return l.map(f => { const [a, k, b] = ALAN[f.field], p = { ad: T('ui.yor.al.' + a), a: say(f.minimum) ? birimli(f.minimum, k, b) : '–', b: say(f.maximum) ? birimli(f.maximum, k, b) : '–' }; return TF('ui.yor.sinir.' + (f.reason === 'below_minimum' && f.field === 'stage.payload_mass_kg' ? 'sifir' : f.reason), p, SRV(y.message || '')); });
  return [SRV(y.message) || T('ui.yor.ret.orbit_not_solved')];
}

/* ---------- hüküm ---------- */
const km = v => nf(v, Math.abs(v) < 100 && v % 1 ? 1 : 0), ms = v => nf(v, 0) + ' m/s', kg = v => !say(v) ? '–' : nf(v, Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2) + ' kg';
function hukum() {
  if (S.kos) return { ton: 'bilgi', bas: T('ui.yor.h.suruyor'), alt: [] }; if (S.hata && S.hata.anahtar === JSON.stringify(govde())) return { ton: 'kotu', bas: T('ui.yor.h.olmadi'), alt: hataMetni() };
  if (!S.y) { const e = eksikler(); return e.length ? { ton: 'bilgi', bas: T('ui.yor.h.eksik'), alt: e.map(q => q[1]) } : { ton: 'bilgi', bas: T(S.durdu ? 'ui.yor.h.durdu' : 'ui.yor.h.hazir'), alt: [T('ui.yor.h.hazirAlt')] }; }
  const y = S.y, c = y.verdict.code, m = y.verdict.margin || {}, o = y.orbit, d = m.delta_v_m_s, t = etkinHedef(), ek = say(d) && d < 0 ? TF('ui.yor.h.eksikHiz', { d: ms(-d) }) : '', alt = [], son = b => ek ? b + ', ' + ek : b, h = { ton: 'kotu', alt };
  if (c === 'orbit') { h.ton = 'iyi'; h.bas = TF('ui.yor.h.girer', { p: km(o.perigee_km), a: km(o.apogee_km) }); if (say(d)) alt.push(TF(y.burnout.cutoff ? 'ui.yor.h.pay' : 'ui.yor.h.payKati', { t, d: ms(d), m: kg(m.propellant_kg) })); }
  else if (c === 'orbit_target_missed') { h.ton = 'uyari'; h.bas = son(TF('ui.yor.h.hedefsiz', { p: km(o.perigee_km), a: km(o.apogee_km) })); alt.push(TF('ui.yor.h.hedefti', { t })); }
  else if (c === 'escape') { h.ton = 'uyari'; h.bas = T('ui.yor.h.kacar'); alt.push(TF('ui.yor.h.hedefti', { t })); }
  else if (c === 'impact_before_burnout') h.bas = T('ui.yor.h.carpar');
  else { const u = y.suborbital || {}, atm = o.perigee_km >= 0; h.bas = son(atm ? TF('ui.yor.h.atmosfer', { p: km(o.perigee_km) }) : TF('ui.yor.h.duser', { h: km(u.highest_altitude_km) })); if (say(d) && d < 0) alt.push(TF('ui.yor.h.ihtiyac', { t, n: ms(y.delta_v.needed_to_target_m_s), v: ms(y.delta_v.available_m_s) })); }
  if (!(say(d)) && m.reason) alt.push(T('ui.yor.n.' + m.reason, '')); h.eski = eskimis(); if (h.eski) alt.unshift(T('ui.yor.h.eski')); return h;
}
const etkinHedef = () => { const g = S.anahtar ? JSON.parse(S.anahtar).target : etkin(); return `${km(g.perigee_km ?? g.hp)} × ${km(g.apogee_km ?? g.ha)} km`; };
function hukumYaz() {
  const h = hukum(), k = $('.yo-huk', EL); k.dataset.ton = h.ton; k.classList.toggle('eski', !!h.eski); $('i', k).innerHTML = { iyi: IK.tamam, uyari: IK.uyari, kotu: IK.uyari, bilgi: IK.bilgi }[h.ton]; $('h2', k).textContent = h.bas.replace(/(\d) (km|m\/s)/g, '$1\u00a0$2'); const p = $('.yo-ned', k); p.replaceChildren(...h.alt.filter(Boolean).map(m => { const e = document.createElement('span'); e.textContent = m; return e; }));
  /* sonucu bağlayan uyarılar hükmün altında, bilgi notları sağ sütunda */
  $('.yo-care', EL).innerHTML = S.kos || !S.y ? '' : (S.y.warnings || []).filter(w => w.severity !== 'info').map(w => `<p data-kod="${esc(w.code)}">${IK.uyari}<span>${esc(kodlu('u', w))}</span></p>`).join('');
  const q = $('.yo-enc', EL), y = S.kos ? null : S.y, m = y && y.max_payload; q.hidden = !m; if (!m) return; q.classList.toggle('eski', !!h.eski); $('dt', q).textContent = T('ui.yor.enc.ad'); $('dd', q).textContent = m.status === 'ok' ? kg(m.kg) : m.status === 'none' ? T('ui.yor.enc.yok') : '–';
  const ar = (l, b) => `${nf(l[0], b)}\u2060–\u2060${nf(l[1], b)}\u00a0kg`, l = m.status === 'ok' ? [say(m.kg_with_reserve) ? TF('ui.yor.enc.yedekli', { y: ms(m.reserve_m_s), m: kg(m.kg_with_reserve) }) : '', Array.isArray(m.kg_range) && m.kg_range.every(say) ? TF('ui.yor.enc.aralik', { a: ar(m.kg_range, m.kg_range[1] >= 100 ? 0 : 1) }) : ''].filter(Boolean) : [m.status === 'none' && m.reason === 'delta_v_too_low' && say(m.available_without_payload_m_s) ? TF('ui.yor.enc.yuksuz', { v: ms(m.available_without_payload_m_s) }) : T(m.status === 'none' && m.reason === 'burnout_below_target_altitude' ? 'ui.yor.enc.alcak' : 'ui.yor.n.' + m.reason, '')];
  $('p', q).replaceChildren(...l.map(t => { const e = document.createElement('span'); e.textContent = t; return e; }));
}

/* ---------- çizim ---------- */
/* Yanıtın yolu (km, Dünya merkezli) kutupsal açılır; başlangıç üstte, uçuş sağa doğru */
function yol(y) {
  const R = ((y.assumptions || []).find(q => q.code === 'spherical_earth') || { params: {} }).params.radius_km, t = y.track, l = []; if (!say(R)) return null; let f = 0, o = null;
  t.x_km.forEach((x, i) => { const z = t.y_km[i], a = Math.atan2(z, x); if (o !== null) { let d = a - o; if (d > Math.PI) d -= 2 * Math.PI; if (d < -Math.PI) d += 2 * Math.PI; f += d; } o = a; l.push({ r: Math.hypot(x, z), f, faz: t.phase[i] }); }); return { R, l };
}
const guzel = v => { const p = 10 ** Math.floor(Math.log10(v)), m = v / p; return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p; };
/* Etiketler: her birine sekiz yön ve üç uzaklık denenir; başka etikete, işarete ve yola en az değen yer seçilir */
function yerlestir(et, dolu, nokta, W, H) {
  const YON8 = [[1, -1], [-1, -1], [1, 1], [-1, 1], [0, -1], [0, 1], [1, 0], [-1, 0]]; const k = et.map(e => ({ x: e.x - 9, y: e.y - 9, w: 18, h: 18 })); let s = '';
  et.forEach((e, n) => {
    const w = e.m.length * 7 + 8, h = 18; let iyi = null; [14, 30, 52].forEach(d => YON8.forEach(([a, b], j) => {
      const cx = e.x + a * d, cy = e.y + b * d, x = a > 0 ? cx : a < 0 ? cx - w : cx - w / 2, y = b > 0 ? cy : b < 0 ? cy - h : cy - h / 2; if (x < 4 || y < 4 || x + w > W - 4 || y + h > H - 4) return; const degen = q => x < q.x + q.w && x + w > q.x && y < q.y + q.h && y + h > q.y;
      const c = d * .25 + j * .1 + 400 * dolu.filter(degen).length + 200 * k.filter((q, i) => i !== n && degen(q)).length + 6 * nokta.filter(q => q[0] > x && q[0] < x + w && q[1] > y && q[1] < y + h).length; if (!iyi || c < iyi.c) iyi = { c, x, y, d, cx, cy };
    })); if (!iyi || iyi.c >= 400) return; dolu.push({ x: iyi.x, y: iyi.y, w, h }); if (iyi.d > 14 || et.some((q, i) => i !== n && Math.hypot(q.x - e.x, q.y - e.y) < 48)) s += `<path d="M${e.x.toFixed(1)} ${e.y.toFixed(1)}L${iyi.cx.toFixed(1)} ${iyi.cy.toFixed(1)}" stroke="rgba(222,238,244,.4)"/>`; s += `<text class="b" x="${(iyi.x + w / 2).toFixed(1)}" y="${(iyi.y + 13).toFixed(1)}" text-anchor="middle" data-et="${e.t}">${esc(e.m)}</text>`;
  }); return s;
}
function cizimYaz() {
  const el = $('.yo-sahne', EL), y = S.y, W = el.clientWidth, H = el.clientHeight, bar = $('.yo-bak', EL); el._yol = null; bar.hidden = !y; $('.yo-anah', EL).hidden = !y; if (!y) { $('svg', el) && $('svg', el).remove(); $('.yo-oku', EL).textContent = ''; return; } if (!W || !H) return;
  const Q = yol(y), c = y.verdict.code; if (!Q || Q.l.length < 2) return; const R = Q.R, l = Q.l, nS = y.series.time_s.length, dusen = !!(y.suborbital && y.suborbital.fall_downrange_km != null), bak = S.bak || (dusen || c === 'impact_before_burnout' ? 'yakin' : 'tum'), yak = bak === 'yakin';
  if (bar.dataset.dil !== dil() + bak) { bar.dataset.dil = dil() + bak; bar.innerHTML = hap({ yakin: T('ui.yor.bak.yakin'), tum: T('ui.yor.bak.tum') }, bak, T('ui.yor.bak')); hapBagla(bar.firstChild, v => { S.bak = v; cizimYaz(); }); }
  /* yakından: süzülüş + yakış (düşüyorsa düşüş de) ve altlarındaki yer; bütünden: Dünya ve yolun tamamı */
  const gor = yak && !dusen ? l.slice(0, nS) : l, f0 = gor[0].f, f1 = gor[gor.length - 1].f, don = yak || dusen ? (f0 + f1) / 2 : l[nS - 1].f, xy = (r, f) => [r * Math.sin(f - don), r * Math.cos(f - don)], kut = gor.map(q => xy(q.r, q.f)); if (yak) for (let i = 0; i <= 24; i++) kut.push(xy(R, f0 + (f1 - f0) * i / 24)); else for (let i = 0; i < 72; i++) kut.push(xy(R, i * Math.PI / 36));
  const xs = kut.map(q => q[0]), ys = kut.map(q => q[1]), a = Math.min(...xs), b = Math.max(...xs), p = Math.min(...ys), u = Math.max(...ys), ust = yak ? 60 : 42, alt = yak ? 44 : 34, yan = yak ? 84 : 60, k = Math.min((W - 2 * yan) / Math.max(b - a, 1), (H - ust - alt) / Math.max(u - p, 1)), cx = W / 2 - (a + b) / 2 * k, cy = ust + (H - ust - alt - (u - p) * k) / 2 + u * k, E = (r, f) => { const q = xy(r, f); return [cx + q[0] * k, cy - q[1] * k]; }, n1 = v => v.toFixed(1), cizgi = L => 'M' + L.map(q => E(q.r, q.f).map(n1).join(' ')).join('L');
  const faz = f => l.map((q, i) => [q, i]).filter(q => q[0].faz === f).map(q => q[1]), ara = (i, j) => l.slice(Math.max(0, i), j + 1), yk = faz('burn'), sz = faz('coast'), yr = faz('orbit');
  /* Dünya merkezli çember: yakından bakışta yarıçap on binlerce piksel olur, yalnız çerçevedeki yayı çizilir */
  const kenarY = (r, x) => { const d = (r * k) ** 2 - (x - cx) ** 2; return d > 0 ? cy - Math.sqrt(d) : null; }, yay = (r, nit, dolgu) => { if (r * k < W) return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(r * k)}" ${nit}/>`; const q = []; for (let j = 0; j <= 80; j++) { const x = -8 + (W + 16) * j / 80, y = kenarY(r, x); if (y != null) q.push(n1(x) + ' ' + n1(y)); } return `<path d="M${q.join('L')}${dolgu ? `V${H + 8}H-8Z` : ''}" ${nit}/>`; };
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T('ui.yor.cizimAd'))}" data-k="${k}" data-r="${R}" data-bak="${bak}" data-cx="${cx}" data-cy="${cy}">` + yay(R, 'class="yer" fill="#0e1317" stroke="#59646d" stroke-width="1.3"', true); const dolu = [{ x: 0, y: 0, w: 230, h: 36 }, { x: W - 270, y: 0, w: 270, h: 32 }];
  /* irtifa yayları: yalnız yakından; adı yayın sol kenarı kestiği yerde, hedef çizgisinin üstüne düşen yazılmaz */
  const hm = Math.max(...gor.map(q => q.r)) - R, hd = JSON.parse(S.anahtar).target;
  if (yak) { const ad = Math.max(guzel(hm / 3), guzel(24 / k)); for (let h = ad; h <= hm * 1.12; h += ad) { s += yay(R + h, 'fill="none" stroke="rgba(222,238,244,.13)"'); const m = nf(h) + ' km', yy = kenarY(R + h, 12); if (yy != null && yy > 58 && yy < H - 40 && !(Math.abs(hd.perigee_km - hd.apogee_km) < 1 && Math.abs(h - hd.perigee_km) * k < 24)) { s += `<text x="12" y="${n1(yy - 5)}" data-et="yay">${esc(m)}</text>`; dolu.push({ x: 8, y: yy - 19, w: m.length * 7 + 8, h: 18 }); } } }
  const daire = Math.abs(hd.perigee_km - hd.apogee_km) < 1; if (daire) { s += yay(R + hd.perigee_km, `class="hedef" fill="none" stroke="${RENK.hedef}" stroke-opacity=".75" stroke-width="1.3" stroke-dasharray="6 5"`); }
  if (yr.length) s += `<path class="yol" d="${cizgi(ara(yr[0] - 1, yr[yr.length - 1]))}" fill="none" stroke="${RENK.yol}" stroke-width="1.8" stroke-linejoin="round"/>`; if (sz.length) s += `<path class="suz" d="${cizgi(ara(sz[0], sz[sz.length - 1] + 1))}" fill="none" stroke="${RENK.sure}" stroke-width="1.8" stroke-dasharray="2 4" stroke-linecap="round"/>`; if (yk.length) s += `<path class="yak" d="${cizgi(ara(yk[0], yk[yk.length - 1]))}" fill="none" stroke="${RENK.yakis}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/>`;
  /* gidiş yönü */
  if (yr.length > 8) { const i = yr[Math.floor(yr.length * (dusen ? .45 : .22))], [x0, y0] = E(l[i - 1].r, l[i - 1].f), [x1, y1] = E(l[i + 1].r, l[i + 1].f), t = Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI; s += `<path transform="translate(${n1((x0 + x1) / 2)} ${n1((y0 + y1) / 2)}) rotate(${t.toFixed(1)})" d="M-4 -5L4 0L-4 5" fill="none" stroke="${RENK.yol}" stroke-width="1.8"/>`; }
  /* işaretler */
  const et = [], ek = (t, i, m, r) => { const [x, z] = E(l[i].r, l[i].f); et.push({ t, x, y: z, m, r }); }, irt = i => l[i].r - R, enb = l.reduce((m, q, i) => q.r > l[m].r ? i : m, 0), son = yk[yk.length - 1];
  if (yak) { if (sz.length) ek('bas', 0, TF('ui.yor.et.bas', { h: km(irt(0)) }), RENK.sure); if (yk.length) ek('ates', yk[0], T('ui.yor.et.ates'), RENK.yakis); } if (c !== 'impact_before_burnout') ek('son', son, T('ui.yor.et.son'), RENK.yakis);
  if (dusen) { if (!yak || Math.hypot(...[0, 1].map(j => E(l[enb].r, l[enb].f)[j] - E(l[son].r, l[son].f)[j])) > 26) ek('tepe', enb, TF('ui.yor.et.tepe', { h: km(irt(enb)) }), RENK.yol); ek('dusus', l.length - 1, T('ui.yor.et.dusus'), RENK.kayip); } else if (c === 'impact_before_burnout') ek('dusus', son, T('ui.yor.et.dusus'), RENK.kayip);
  else if (!yak && yr.length && c !== 'escape') { const o = y.orbit, i0 = yr.reduce((m, i) => l[i].r < l[m].r ? i : m, yr[0]), i1 = yr.reduce((m, i) => l[i].r > l[m].r ? i : m, yr[0]); if (o.apogee_km - o.perigee_km < 1) ek('yorunge', yr[Math.floor(yr.length / 2)], TF('ui.yor.et.daire', { h: km(o.perigee_km) }), RENK.yol); else { ek('enberi', i0, TF('ui.yor.et.enberi', { h: km(o.perigee_km) }), RENK.yol); ek('enote', i1, TF('ui.yor.et.enote', { h: km(o.apogee_km) }), RENK.yol); } }
  /* çakışan iki nokta tek etikette yazılır */
  for (let i = 0; i < et.length; i++) for (let j = et.length - 1; j > i; j--) if (Math.hypot(et[i].x - et[j].x, et[i].y - et[j].y) < 9) { et[i].m += ', ' + et[j].m.charAt(0).toLocaleLowerCase(dil()) + et[j].m.slice(1); et[i].t += ' ' + et[j].t; et.splice(j, 1); }
  et.forEach(e => { s += `<circle data-p="${e.t}" cx="${n1(e.x)}" cy="${n1(e.y)}" r="4.5" fill="${e.r}" stroke="#060708" stroke-width="2"/>`; });
  /* ölçek çubuğu, yol gibi aynı k ile */
  const ob = guzel(110 / k), om = nf(ob) + ' km'; s += `<path class="olcek" d="M14 ${H - 19}v6H${n1(14 + ob * k)}v-6" fill="none" stroke="#c3c7cb"/><text x="${n1(22 + ob * k)}" y="${H - 12}">${esc(om)}</text>`; dolu.push({ x: 8, y: H - 30, w: ob * k + om.length * 7 + 26, h: 26 });
  if (!yak) s += `<text x="${n1(cx)}" y="${n1(cy + 4)}" text-anchor="middle">${esc(T('ui.yor.et.dunya'))}</text>`;
  s += yerlestir(et, dolu, l.map(q => E(q.r, q.f)), W, H) + '<g class="imlec"></g></svg>'; $('svg', el) && $('svg', el).remove(); el.insertAdjacentHTML('afterbegin', s); el._yol = { E, l, R, nS, W, H }; isaretle(S.sec);
}
/* seçili an: çizimde ve üç eğride aynı örnek */
function isaretle(i) {
  const el = $('.yo-sahne', EL), q = el && el._yol, g = q && $('.imlec', el), o = $('.yo-oku', EL); if (!q) return; if (i == null || !q.l[i]) { g.innerHTML = ''; o.textContent = ''; return; } const [x, z] = q.E(q.l[i].r, q.l[i].f), s = S.y.series; g.innerHTML = `<circle cx="${x.toFixed(1)}" cy="${z.toFixed(1)}" r="6" fill="#000" stroke="#45e2f5" stroke-width="2.4"/>`;
  o.textContent = i < q.nS ? TF('ui.yor.oku', { t: nf(s.time_s[i], 1), h: nf(s.altitude_m[i] / 1000, 1), v: nf(s.speed_inertial_m_s[i]), a: nf(s.flight_path_angle_deg[i], 1) }) : TF('ui.yor.okuYol', { h: nf(q.l[i].r - q.R) });
}
function sec(i, kim) { S.sec = i; isaretle(i); if (i < S.y.series.time_s.length) $$('.yo-gr [data-cz]', EL).forEach(g => { if (g !== kim && g._izle) g._izle(i); }); }

/* ---------- hız bütçesi ---------- */
function butceYaz() {
  const k = $('.yo-dv', EL), y = S.y; k.hidden = !y; if (!y) return; const d = y.delta_v, sur = !(y.not_modelled || []).some(q => q.code === 'drag'), n = d.needed_to_target_m_s, tam = Math.max(d.available_m_s || 0, n || 0, d.ideal_m_s), pay = PAY.map(([a, f, r]) => [a, d[f], r]), poz = pay.reduce((t, q) => t + Math.max(0, q[1] || 0), 0), en = Math.max(tam, poz);
  $('h3', k).textContent = TF('ui.yor.dv.bas', { v: ms(d.ideal_m_s) }); const eks = say(n) && n > d.available_m_s ? n - d.available_m_s : 0, art = d.available_m_s - d.ideal_m_s, g = say(n) && n > d.available_m_s ? TF('ui.yor.dv.eksik', { n: ms(n), e: ms(eks) }) : art > .5 ? TF('ui.yor.dv.artan', { v: ms(art) }) : say(n) ? TF('ui.yor.dv.gerek', { n: ms(n) }) : ''; $('header p', k).textContent = g;
  $('.yo-cub', k).innerHTML = pay.filter(q => q[1] > 0).map(([a, v, r]) => `<i data-pay="${a}" style="flex-grow:${v.toFixed(3)};background:${r}" title="${esc(T('ui.yor.dv.' + a) + ' ' + ms(v))}"></i>`).join('') + (en - poz > .5 ? `<i class="${eks ? 'eks' : 'art'}" style="flex-grow:${(en - poz).toFixed(3)}" title="${esc(g)}"></i>` : '');
  $('.yo-dl', k).innerHTML = pay.map(([a, v, r]) => `<div data-pay="${a}"><dt><i style="background:${r}"></i>${esc(T('ui.yor.dv.' + a))}</dt><dd>${esc(a === 'drag' && !sur ? T('ui.yor.dv.yok') : nf(v, Math.abs(v) < 10 && Math.abs(v) >= .05 ? 1 : 0) + ' m/s')}</dd></div>`).join('');
}

/* ---------- eğriler ---------- */
function egriYaz() {
  const k = $('.yo-gr', EL), y = S.y; k.hidden = !y; if (!y || !k.clientWidth) return; const s = y.series, t = s.time_s, i0 = y.ignition && y.ignition.time_s, ref = say(i0) && i0 > .02 * t[t.length - 1] ? [{ x: i0, ad: T('ui.yor.et.ates') }] : [], son = S.sec != null && S.sec < t.length ? S.sec : t.length - 1, h = EL.clientHeight > 780 ? 156 : 128;
  /* son sayı eksenin en dar açıklığıdır: neredeyse sabit eğride eksen sayıları birbirinin aynı yazılmasın */
  const L = [['irtifa', s.altitude_m.map(v => v / 1000), 'km', 1, 1], ['hiz', s.speed_inertial_m_s, 'm/s', 0, 10], ['aci', s.flight_path_angle_deg, '°', 1, 1]];
  if (k.dataset.dil !== dil()) { k.dataset.dil = dil(); k.innerHTML = L.map(([a]) => `<figure data-g="${a}"><header><h3>${esc(T('ui.yor.g.' + a))}</h3><b></b></header><div data-cz></div></figure>`).join(''); }
  L.forEach(([a, v, b, n, dar]) => { const f = $(`[data-g=${a}]`, k), g = $('[data-cz]', f), aci = a === 'aci', c2 = aci ? s.pitch_deg : null, hp = [...v, ...(c2 || [])].filter(say), en = (Math.max(...hp) + Math.min(...hp)) / 2; grafik(g, { x: t, y: v, h, xl: T('ui.yor.g.t'), yl: b === '°' ? T('ui.yor.g.derece') : b, ref: aci || a === 'hiz' ? ref.map(q => ({ x: q.x, ad: '' })) : ref, pad: { l: 52, r: 10, t: 22, b: 40 }, sec: son, okuEl: $('header b', f), oku: i => esc(nf(v[i], n) + (b === '°' ? '°' : ' ' + b)), cizgi2: c2 && c2.some(say) ? { y: c2, renk: RENK.yakis, ad: '' } : null, ekY: [...hp.filter((q, i) => i >= v.length), en - dar / 2, en + dar / 2], onSec: i => sec(i, g) }); });
}

/* ---------- sayılar ---------- */
const satir = l => l.filter(q => q && q[1] != null).map(([a, b]) => `<div><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join('');
/* sunucunun kodlu cümlesi: sözlükteki karşılığı, yoksa kendi metni */
const prm = p => Object.fromEntries(Object.entries(p || {}).map(([a, v]) => [a, say(v) ? nf(v, Number.isInteger(+v.toFixed(6)) || Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2) : v]));
const kodlu = (on, q) => TF(`ui.yor.${on}.${q.code}`, prm(q.params), SRV(q.text || q.code));
const KAYNAK = [['WGS 84', 'wgs'], ['Bryson', 'bryson'], ['Sutton', 'sutton'], ['Pegasus', 'pegasus'], ['IPS', 'ips'], ['NASA SP-4029', 'sp4029']];
function sayilarYaz() {
  const k = $('.yo-sag', EL), y = S.y; if (!y) { k.innerHTML = `<section><h2>${esc(T('ui.yor.s.yok'))}</h2><p>${esc(T('ui.yor.s.yokAlt'))}</p></section>`; return; }
  const o = y.orbit, u = y.suborbital, g = y.ignition || {}, b = y.burnout, m = y.mass, e = y.engine, a = q => T('ui.yor.s.' + q), kmb = v => say(v) ? km(v) + ' km' : null, sn = v => say(v) ? nf(v, v < 100 ? 1 : 0) + ' s' : '–', der = v => say(v) ? nf(v, 1) + '°' : '–', yere = S.anahtar && JSON.parse(S.anahtar).start.speed_frame === 'earth_relative';
  const L = [[a('yorunge'), satir([u && [a('tepe'), kmb(u.highest_altitude_km)], u && say(u.fall_time_after_burnout_s) && [a('dusus'), nf(u.fall_time_after_burnout_s / 60, 1) + ' ' + a('dk')], u && say(u.fall_downrange_km) && [a('dususYol'), kmb(u.fall_downrange_km)], [a('enberi'), o.perigee_km < 0 ? TF('ui.yor.s.yerIci', { h: km(-o.perigee_km) }) : kmb(o.perigee_km)], [a('enote'), kmb(o.apogee_km) || a('kapaliDegil')], [a('yariEksen'), kmb(o.semi_major_axis_km)], [a('dismerkez'), say(o.eccentricity) ? nf(o.eccentricity, 4) : null], [a('periyot'), say(o.period_min) ? nf(o.period_min, 1) + ' ' + a('dk') : null], yere && [a('egiklik'), der(o.inclination_deg)]])],
    [a('yakis'), `<table><thead><tr><td></td><th>${esc(a('ates'))}</th><th>${esc(a('son'))}</th></tr></thead><tbody>${[['zaman', sn(g.time_s), sn(b.time_s)], ['irtifa', kmb(g.altitude_m / 1000) || '–', kmb(b.altitude_m / 1000) || '–'], ['hiz', ms(g.speed_inertial_m_s), ms(b.speed_inertial_m_s)], ['aci', der(g.flight_path_angle_deg), der(b.flight_path_angle_deg)], ['kutle', kg(m.initial_kg), kg(b.mass_kg)]].map(([q, x, z]) => `<tr><td>${esc(a(q))}</td><td>${esc(x)}</td><td>${esc(z)}</td></tr>`).join('')}</tbody></table>` + '<dl class="dl">' + satir([[a('sure'), sn(b.burn_duration_s)], [a('yatay'), kmb(b.downrange_m / 1000)], b.cutoff && [a('kalan'), kg(b.propellant_left_kg)]]) + '</dl>'],
    [a('kutleler'), satir([[a('yuk'), kg(m.payload_kg)], [a('yapi'), kg(m.structure_kg)], [a(B.motor.tur === 'solid' ? 'motorKati' : 'motor'), kg(m.engine_dry_kg)], Array.isArray(m.engine_dry_range_kg) && m.engine_dry_range_kg.every(say) && [a('motorAralik'), `${nf(m.engine_dry_range_kg[0], m.engine_dry_range_kg[1] >= 100 ? 0 : 1)}–${kg(m.engine_dry_range_kg[1])}`], [a('yakit'), kg(m.propellant_kg)], [a('toplam'), kg(m.initial_kg)], [a('sonKutle'), kg(m.final_kg)]])],
    [a('motorVak'), satir([[a('itki'), say(e.thrust_vacuum_N) ? nf(e.thrust_vacuum_N / 1000, 2) + ' kN' : '–'], [a('isp'), say(e.isp_vacuum_s) ? nf(e.isp_vacuum_s, 1) + ' s' : '–'], [a('yanma'), sn(e.burn_time_s)], [a('genisleme'), say(e.expansion_ratio) ? nf(e.expansion_ratio, 1) : '–']])]];
  const liste = l => l.map(m => `<p>${esc(m)}</p>`).join(''), W = (y.warnings || []).filter(w => w.severity === 'info');
  k.innerHTML = L.map(([h, ic]) => `<section><h2>${esc(h)}</h2>${/^<table/.test(ic) ? ic : `<dl class="dl">${ic}</dl>`}</section>`).join('') + (W.length ? `<section class="yo-uy"><h2>${esc(a('uyari'))}</h2>${W.map(w => `<p data-kod="${esc(w.code)}">${IK.bilgi}<span>${esc(kodlu('u', w))}</span></p>`).join('')}</section>` : '') + `<section class="yo-yok"><h2>${esc(a('hesapYok'))}</h2><ul>${(y.not_modelled || []).map(q => `<li data-kod="${esc(q.code)}">${esc(kodlu('m', q))}</li>`).join('')}</ul></section><section><details class="yo-var"><summary>${esc(a('varsayim'))}</summary>${liste((y.assumptions || []).map(q => kodlu('v', q)))}</details><details><summary>${esc(a('kaynak'))}</summary>${liste((y.sources || []).map(q => { const r = KAYNAK.find(z => q.startsWith(z[0])); return r ? T('ui.yor.k.' + r[1], q) : q; }))}</details></section>`;
}

/* ---------- girdi sütunu ---------- */
const alanSatiri = (a, b, e = '') => `<div class="al" data-al="${a}"><label for="yo_${a}">${esc(T('ui.yor.al.' + a))}</label><span class="k"><input type="number" id="yo_${a}" step="any" ${e}><i>${b}</i></span></div>`;
function iskelet() {
  EL.dataset.dil = dil(); const sc = (id, l) => `<select id="${id}">${l.map(([v, m]) => `<option value="${v}">${esc(m)}</option>`).join('')}</select>`, a = k => esc(T('ui.yor.' + k));
  EL.innerHTML = `<form class="yo-gir" novalidate><div class="yo-gk"><h2>${a('g1')}</h2><div class="al tam"><label for="yo_durum">${a('al.durum')}</label><span class="k">${sc('yo_durum', ['pegasus', 's4b', 'ucus', 'elle'].map(d => [d, T('ui.yor.durum.' + d)]))}</span></div>${alanSatiri('h', 'km')}${alanSatiri('v', 'm/s')}<div class="al gen" data-al="cerceve"><label for="yo_cerceve">${a('al.cerceve')}</label><span class="k">${sc('yo_cerceve', [['inertial', T('ui.yor.cer.inertial')], ['earth_relative', T('ui.yor.cer.earth_relative')]])}</span></div>${alanSatiri('aci', '°')}${alanSatiri('enlem', '°')}${alanSatiri('azimut', '°')}<p class="yo-kay"></p><button type="button" class="dug yo-kendi">${a('kendi')}</button><p class="yo-kn"></p>
<h2>${a('g2')}</h2><div class="yo-ates"></div><p class="yo-an"></p><h2>${a('g3')}</h2>${alanSatiri('hp', 'km')}${alanSatiri('ha', 'km')}<h2>${a('g4')}</h2>${alanSatiri('yapi', 'kg', 'min="0"')}${alanSatiri('yuk', 'kg', 'min="0"')}<p class="yo-fn"></p><button type="button" class="yo-form">${a('formdaki')}</button></div><footer><button class="dug ana" type="submit"></button></footer></form>
<div class="yo-orta"><header class="yo-huk"><i></i><div><h2></h2><p class="yo-ned" role="status"></p><div class="yo-care"></div></div><dl class="yo-enc" hidden><dt></dt><dd></dd><p></p></dl></header><div class="yo-ciz"><div class="yo-ust"><div class="yo-bak" hidden></div><p class="yo-oku"></p></div><div class="yo-sahne"></div><p class="yo-anah" hidden>${[['sure', 'suzulus'], ['yakis', 'yakis'], ['yol', 'sonra'], ['hedef', 'hedef']].map(([r, m]) => `<span data-an="${m}"><i style="border-top:${r === 'yakis' ? 3 : 2}px ${r === 'yol' || r === 'yakis' ? 'solid' : 'dashed'} ${RENK[r]}"></i>${a('an.' + m)}</span>`).join('')}</p></div><section class="yo-dv" hidden><header><h3></h3><p></p></header><div class="yo-cub"></div><dl class="yo-dl"></dl></section><div class="yo-gr" hidden></div></div><aside class="yo-sag"></aside>`;
  $('.yo-ates', EL).innerHTML = hap(Object.fromEntries(ATES.map(q => [q, T('ui.yor.ates.' + q)])), G.ates, T('ui.yor.g2')); $$('.yo-ates button', EL).forEach(b => { b.type = 'button'; }); hapBagla($('.yo-ates', EL).firstChild, v => { G.ates = v; yenile(); });
  $('form', EL).addEventListener('submit', e => { e.preventDefault(); if (S.kos) durdur(); else kos(); }); $('#yo_durum', EL).addEventListener('change', e => durumSec(e.target.value)); $('.yo-kendi', EL).onclick = () => durumSec('ucus'); $('.yo-form', EL).onclick = () => { G.yapi = G.yuk = null; yenile(true); };
  $('#yo_cerceve', EL).addEventListener('change', e => { elleAl(); G.cerceve = e.target.value; yenile(); });
  SAYI.forEach(q => $('#yo_' + q, EL).addEventListener('input', e => { const v = e.target.value.trim() === '' ? null : +e.target.value; if (['h', 'v', 'aci'].includes(q)) elleAl(); G[q] = say(v) ? v : null; if (v === null && !BASLANGIC.includes(q)) bosalt.add(q); else bosalt.delete(q); yenile(); }));
  EL.firstChild.addEventListener('focusout', () => setTimeout(() => { if (bosalt.size) { bosalt.clear(); yenile(); } }, 0));
  const sh = $('.yo-sahne', EL), yakin = e => { const q = sh._yol; if (!q || !S.y) return; const r = sh.getBoundingClientRect(), x = e.clientX - r.left, z = e.clientY - r.top; let i = -1, d = 26; q.l.forEach((p, j) => { const [a1, b1] = q.E(p.r, p.f), u = Math.hypot(a1 - x, b1 - z); if (u < d) { d = u; i = j; } }); if (i >= 0) sec(i); }; sh.addEventListener('pointermove', yakin); sh.addEventListener('pointerdown', yakin);
  let en = '', bek = 0; new ResizeObserver(() => { const y = sh.clientWidth + 'x' + sh.clientHeight; if (y === en || !sh.clientWidth) return; en = y; cancelAnimationFrame(bek); bek = requestAnimationFrame(() => { if (sh.isConnected && EL && EL.contains(sh)) cizimYaz(); }); }).observe(sh);
}
/* silinen kutu, form ya da hazır değerle kendiliğinden geri dolmaz: kullanıcı kutudan çıkana kadar boş kalır */
const bosalt = new Set();
/* hazır durumdaki bir sayı değişince bütün başlangıç "elle" olur: öteki sayılar yerinde kalır */
function elleAl() { if (G.durum === 'elle') return; const o = etkin(); BASLANGIC.forEach(a => { G[a] = o[a] ?? null; }); const d = DURUM[G.durum]; if (d) { G.hp = G.hp ?? d.hp; G.ha = G.ha ?? d.ha; } G.durum = 'elle'; }
function durumSec(d) { if (d === 'elle') elleAl(); else { BASLANGIC.forEach(a => { G[a] = null; }); G.durum = d; if (DURUM[d]) G.hp = G.ha = null; } yenile(true); }
function girdiYaz(hepsi) {
  const o = etkin(), yere = o.cerceve === 'earth_relative', kotu = new Set([...(S.hata && S.hata.anahtar === JSON.stringify(govde(o)) ? hataAl().map(f => ALAN[f.field][0]) : [])]);
  SAYI.forEach(a => { const e = $('#yo_' + a, EL), v = bosalt.has(a) && document.activeElement === e ? null : o[a]; if (hepsi || document.activeElement !== e) { const t = say(v) ? String(+v.toFixed(3)) : ''; if (e.value !== t) e.value = t; } e.toggleAttribute('aria-invalid', kotu.has(a)); e.closest('.al').classList.toggle('dg', kotu.has(a)); });
  $('#yo_durum', EL).value = G.durum; $('#yo_cerceve', EL).value = o.cerceve; ['enlem', 'azimut'].forEach(a => { $(`[data-al=${a}]`, EL).hidden = !yere; }); $$('.yo-ates button', EL).forEach(b => b.setAttribute('aria-pressed', b.dataset.k === G.ates));
  const ky = $('.yo-kay', EL); ky.textContent = DURUM[G.durum] ? T('ui.yor.kay.' + G.durum) : yere ? T('ui.yor.kay.yere') : ''; ky.hidden = !ky.textContent; const k = kendi(), kb = $('.yo-kendi', EL), kn = $('.yo-kn', EL); kb.disabled = !!k.neden || G.durum === 'ucus'; kb.hidden = G.durum === 'ucus' && !k.neden; kn.textContent = k.neden || ''; kn.hidden = !k.neden; $('#yo_durum option[value=ucus]', EL).disabled = !!k.neden && G.durum !== 'ucus';
  $('.yo-an', EL).textContent = T('ui.yor.atesNot.' + G.ates); const f = formdan(), fark = (G.yapi != null && f.yapi != null && G.yapi !== f.yapi) || (G.yuk != null && f.yuk != null && G.yuk !== f.yuk), fn = $('.yo-fn', EL), fr = (G.yapi == null && f.yapi != null) || (G.yuk == null && f.yuk != null); fn.textContent = fr ? T(G.yapi == null && f.yapi != null && G.yuk == null && f.yuk != null ? 'ui.yor.formdan' : G.yapi == null && f.yapi != null ? 'ui.yor.formdanYapi' : 'ui.yor.formdanYuk') : ''; fn.hidden = !fr; $('.yo-form', EL).hidden = !fark;
}
function dugmeYaz() { const b = EL && $('.yo-gir footer .dug', EL); if (!b) return; b.disabled = !S.kos && !!eksikler().length; b.textContent = S.kos ? TF('ui.yor.durdur', { s: nf(Math.floor((performance.now() - S.kos.t0) / 1000)) }) : T('ui.yor.hesapla'); }
/* girdi değişince: sütun, hüküm ve solukluk; çizim ve sayılar yalnız yanıt değişince yeniden kurulur */
let cizilen = null;
function yenile(hepsi) {
  if (!EL || !EL.isConnected) return; girdiYaz(hepsi); hukumYaz(); dugmeYaz(); const e = !!S.kos || eskimis(); $('.yo-orta', EL).classList.toggle('eski', e && !!S.y); $('.yo-sag', EL).classList.toggle('eski', e && !!S.y); const an = [EL, S.y, EL.dataset.dil, EL.clientWidth, EL.clientHeight]; if (cizilen && cizilen.every((v, i) => v === an[i])) return; cizilen = an; butceYaz(); egriYaz(); sayilarYaz(); cizimYaz(); const t = $('[data-an=hedef]', EL), h = S.anahtar && JSON.parse(S.anahtar).target; if (h) { t.hidden = Math.abs(h.perigee_km - h.apogee_km) >= 1; t.lastChild.textContent = TF('ui.yor.an.hedef', { h: km(h.perigee_km) }); } $('[data-an=suzulus]', EL).hidden = !(S.y && S.y.track.phase.includes('coast'));
}

export function yaz(el, baglam) {
  B = baglam; if (!B.motor) { el.textContent = ''; return; } if (EL !== el || el.dataset.dil !== dil() || !el.firstChild) { EL = el; iskelet(); cizilen = null; } yenile();
  /* ilk açılışta eksik girdi yoksa kendiliğinden bir kez koşar; uçuş sürerken beklenir */
  if (!S.y && !S.hata && !S.kos && !S.denendi && !B.kosuyor && !eksikler().length) kos();
}
/* sınama yüzeyi */
window.HRMAYorunge = { durum: () => ({ G: Object.assign({}, G), y: S.y, hata: S.hata, kosuyor: !!S.kos, eski: S.y ? eskimis() : false, sec: S.sec }), govde: () => govde(), etkin: () => etkin() };
