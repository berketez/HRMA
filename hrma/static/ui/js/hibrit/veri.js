/* /calculate yanıtı → ekran modeli.
   Yanıtta (ve CAD planında) olan değer taşınır; olmayan alan null kalır ve
   ekrana basılmaz. Türetilen iki şey vardır ve ikisi de geometridir: sıvı
   düzeyi = m/(ρ·A), CAD kesitinde zamanın portu. */
import { T, TF, SRV, nf, say, uyariTr, uyariDuz } from '../cekirdek.js';
import { seriAra } from '../jet.js';

export const yol = (o, y) => y.split('.').reduce((a, k) => (a && typeof a === 'object' && k in a) ? a[k] : null, o);
export const sayi = (o, y) => { const v = yol(o, y); return say(v) ? v : null; };
/* Yanma sonunda oksitleyici akısı İKİ ayrı koşulda vardır: motorun g_ox_final alanı tasarım debisini
   sabit tutar; tank boşalırken debi düşer. Boşalma çözümü akı yayımlamaz, debi ve port çapı yayımlar:
   G = ṁ_ox/(N·πD²/4). Yalnız dairesel portta (kesit alanı çaptan bilinir). Dönüş: [sabit, boşalma] */
export function sonAki(m, Z) {
  const q = Z && Z.bosalma && Z.ox && Z.port ? Z.ox.length - 1 : -1, D = q >= 0 ? Z.port[q] / 1000 : null, N = sayi(m, 'port_count') || 1, tip = yol(m, 'grain_design.grain_type');
  return [sayi(m, 'g_ox_final'), q >= 0 && say(Z.ox[q]) && D > 0 && (!tip || tip === 'cylindrical_bore') ? Z.ox[q] / (N * Math.PI * D * D / 4) : null];
}
const dizi = v => Array.isArray(v) && v.length > 1 && v.some(say) ? v.map(q => say(q) ? q : null) : null;

/* ---------- motor kesiti, mm (CAD planının profilleri) ---------- */
function kesit(plan) {
  const p = n => plan && plan.parts.find(q => q.name === n && q.geometry && q.geometry.profile_rz_mm), pr = q => q.geometry.profile_rz_mm, nz = p('nozzle_housing'), ev = p('case_tube'); if (!nz || !ev) return null;
  const np = pr(nz), ic = np.slice(0, np.length / 2), ib = ic.reduce((a, q, i) => q[1] < ic[a][1] ? i : a, 0), gr = p('fuel_grain'), on = p('forward_closure'), pl = p('injector_plate'), tum = plan.parts.filter(q => q.geometry && q.geometry.profile_rz_mm), R = Math.max(...tum.flatMap(q => pr(q).map(k => k[1])));
  const g = gr && pr(gr), xs = g && g.map(q => q[0]), rs = g && g.map(q => q[1]), r = x => x <= ic[0][0] ? ic[0][1] : seriAra(x, ic.map(k => k[0]), ic.map(k => k[1]));
  return { ic, r, R, L: ic[ic.length - 1][0], xg: ic[0][0], xT: ic[ib][0], Rt: ic[ib][1], Re: ic[ic.length - 1][1], t: np[np.length - 1][1] - np[0][1], FL: on ? -Math.min(...pr(on).map(q => q[0])) : 0, plaka: pl ? Math.max(...pr(pl).map(q => q[0])) : 0, tane: g ? { a: Math.min(...xs), b: Math.max(...xs), r0: Math.min(...rs), R: Math.max(...rs), duzen: null } : null, parcalar: tum };
}

/* ---------- zaman serileri: kendinden basınçlı tankta boşalma çözümü,
   regüle beslemede itki eğrisi + port geçmişi ---------- */
function zaman(m) {
  const b = m.tank_blowdown && m.tank_blowdown.status === 'modelled' ? m.tank_blowdown : null, e = m.thrust_curve || {}, ph = m.port_history || {}, os = m.of_shift_performance || {}, t = b ? b.time_s : e.time; if (!Array.isArray(t) || t.length < 2) return null;
  const al = (x, y) => { const d = dizi(y); if (!d || !Array.isArray(x)) return null; return x.length === t.length && x.every((v, i) => v === t[i]) ? d : t.map(q => seriAra(q, x, d)); }, n = k => b ? dizi(b[k]) : null, z = { t, bosalma: !!b, son: b ? b.end_event : null };
  z.F = n('thrust_N') || al(e.time, e.thrust); z.pc = n('chamber_pressure_bar') || al(e.time, e.pressure); z.of = n('of_ratio') || al(os.time, os.of_ratio); z.port = (n('port_diameter_m') || al(ph.time, ph.port_diameter) || []).map(v => v == null ? null : v * 1000); if (!z.port.length) z.port = null;
  z.isp = al(os.time, os.isp); z.ox = n('mdot_ox_kg_s'); z.fu = n('mdot_fuel_kg_s'); z.debi = al(e.time, e.mass_flow); z.pt = n('tank_pressure_bar'); z.Tt = n('tank_temperature_K');
  const s = b && b.oxidizer_inventory, st = m.oxidizer_tank_slosh && m.oxidizer_tank_slosh.status === 'modelled' ? m.oxidizer_tank_slosh : null;
  if (s && Array.isArray(s.liquid_mass_time_s) && dizi(s.liquid_mass_kg)) { z.sivi = t.map(q => seriAra(q, s.liquid_mass_time_s, s.liquid_mass_kg)); if (st && dizi(s.liquid_density_kg_m3) && say(st.tank_diameter_m)) { const A = Math.PI * st.tank_diameter_m ** 2 / 4; z.duzey = t.map((q, i) => z.sivi[i] / seriAra(q, s.liquid_mass_time_s, s.liquid_density_kg_m3) / A); z.tankBoy = sayi(st, 'tank_length_m'); z.tankCap = st.tank_diameter_m; } }
  /* port düzeni: her portun yanan kalınlığı, mm (boşalma çözümü ya da regüle yürüyüş) */
  const pw = b ? b.port_web_mm : ph.web_mm; if (pw && typeof pw === 'object') z.web = Object.fromEntries(Object.entries(pw).map(([k, v]) => [k, b ? dizi(v) : al(ph.time, v)]).filter(a => a[1]));
  return z;
}
/* kesiti tek daire olmayan tane: yanıttaki düzen; eski N daireli tanede delikler CAD planından */
function taneDuzeni(m, plan, K, Z) {
  if (!K || !K.tane) return; const t = K.tane, g = plan.parts.find(q => q.name === 'fuel_grain').geometry, d = yol(m, 'grain_design.port_layout'), p0 = sayi(m, 'port_diameter_initial'), il = g.kind === 'extrude_section' ? g.ports[0].primitives : [];
  if (d && d.dimensions) t.duzen = d; else if (il.length > 1 && il.every(q => q.type === 'circle')) { t.duzen = { shape: 'circular_ring', dimensions: { count: il.length, port_diameter_mm: 2 * il[0].r_mm, pitch_radius_mm: Math.hypot(...il[0].center_mm), center_diameter_mm: 0 } }; if (Z && Z.port) Z.web = { outer: Z.port.map(v => v == null ? null : v / 2 - il[0].r_mm) }; }
  if (t.duzen && p0 != null) t.r0 = p0 * 500;   /* yazılan port ölçüsü çözücünün (hidrolik) çapıdır */
}

/* ---------- nozul istasyonları (yarı 1B çözüm) ---------- */
function istasyon(m, K) { const s = yol(m, 'nozzle_flow_quasi1d.stations'), x = s && dizi(s.x_m); if (!K || !x) return null; const o = { x: x.map(v => K.xg + v * 1000), M: dizi(s.mach), T: dizi(s.temperature_K), p: (dizi(s.pressure_Pa) || []).map(v => v == null ? null : v / 1e5) }; if (!o.p.length) o.p = null; return o; }

const renkHex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const RAMPA = { sicak: ['#3b1408', '#6f260b', '#a8430d', '#d9661a', '#f0862a', '#ffa94a'], ay: ['#2a2d33', '#50545c', '#7b7f87', '#a8abb0', '#d2d2d0', '#faf6ec'] };
export const rampa = (ad, t) => { const s = RAMPA[ad]; t = Math.max(0, Math.min(1, t)) * (s.length - 1); const i = Math.min(s.length - 2, Math.floor(t)), f = t - i, a = renkHex(s[i]), b = renkHex(s[i + 1]); return [0, 1, 2].map(j => a[j] + (b[j] - a[j]) * f); };
export const rampaCss = A => `linear-gradient(90deg,${RAMPA[A.rampa].join(',')})`;
function alanlar(ist) {
  if (!ist) return {}; const o = { T: { ad: T('ui.sicaklik'), tam: T('ui.sicaklikTam'), birim: 'K', d: 0, rampa: 'sicak' }, p: { ad: T('ui.h.basinc'), tam: T('ui.h.basincTam'), birim: 'bar', d: 2, rampa: 'sicak' }, M: { ad: T('ui.mach'), tam: T('ui.machTam'), birim: '', d: 2, rampa: 'ay' } };
  for (const k in o) { const A = o[k], y = ist[k]; if (!y || y.some(v => v == null)) { delete o[k]; continue; } A.y = y; A.min = Math.min(...y); A.max = Math.max(...y); A.deger = x => seriAra(x, ist.x, y); A.renk = w => rampa(A.rampa, (w - A.min) / ((A.max - A.min) || 1)); }
  return o;
}

/* ---------- uyarılar: eski sayfanın listesi (collectResultWarnings + validation) ---------- */
/* Delik boyu girilmediğinde akış katsayısı varsayılan bir L/D ile okunur; uyarı
   ile enjektör kartı bu değeri aynı sözle anar (denetim yapılmadı, değer varsayım). */
export const varsayilanLd = devre => devre && typeof devre.l_over_d === 'number' && /^module default/.test(devre.l_over_d_basis || '') ? devre.l_over_d : null;
function delikBoyu(w, y) {
  const ham = typeof w === 'string' ? w : w && w.message, v = varsayilanLd(yol(y, 'motor.injector_design_detail.ox_circuit'));
  return v == null || !/^L\/D band check NOT ISSUED: no plate thickness/.test(ham || '') ? null : { b: T('ui.h.ldDenetimYok'), g: TF('ui.h.ldDenetimNot', { v: nf(v, 2) }) };
}
function uyarilar(y) {
  const K = window.HibritKural, v = y.validation || {}, o = [], gorulen = new Set(), ek = (l, s) => (Array.isArray(l) ? l : []).forEach(w => { const m = K.metin(uyariTr(w)); if (!m || gorulen.has(m)) return; gorulen.add(m); o.push(Object.assign({ s: s || (K.kritik(w) ? 'kritik' : K.bilgi(w) ? 'bilgi' : 'uyari'), m, kod: (w && w.code) || '' }, delikBoyu(w, y))); });
  ek(v.critical_warnings, 'kritik'); ek(v.regular_warnings, 'uyari'); ek(K.uyarilar(y));
  o.forEach(u => { if (u.b) return; const ad = u.kod && window.I18N.has('ui.w.' + u.kod) ? T('ui.w.' + u.kod) : ''; if (ad) { u.b = ad; u.g = u.m; return; } const k = /^(.{12,110}?[^\s.]{2}[.:;])\s+(?=\S)/.exec(u.m); if (k) { u.b = k[1].replace(/[:;]$/, ''); if ((u.b.match(/\(/g) || []).length > (u.b.match(/\)/g) || []).length) u.b = u.b.slice(0, u.b.lastIndexOf('(')).trim(); u.g = u.m; } else if (u.m.length > 120) { u.b = u.m.slice(0, u.m.lastIndexOf(' ', 104)) + '…'; u.g = u.m; } else { u.b = u.m; u.g = ''; } });
  const sira = { kritik: 0, uyari: 1, bilgi: 2 }; return o.sort((a, b) => sira[a.s] - sira[b.s]);
}

/* ---------- çıkış durumu (jet): çözücünün kendi alanları ---------- */
function cikis(m) {
  const n = yol(m, 'nozzle_design.performance') || {}, c = { me: n.exit_mach, pe: n.exit_pressure, ve: n.exit_velocity, te: say(n.exit_temperature_k) ? n.exit_temperature_k : 0, gamma: sayi(m, 'combustion_analysis.performance.chamber_gamma'), tc: sayi(m, 'chamber_temperature'), de: say(m.exit_diameter) ? m.exit_diameter * 1000 : null, teta: [sayi(m, 'motor_geometry.nozzle_angles.divergent_half_angle_deg'), sayi(m, 'nozzle_angles.divergent_half_angle_deg')].find(say) };
  if (say(c.gamma)) c.not = TF('ui.h.cikisFark.jet', { g: nf(c.gamma, 3) }); return ['me', 'pe', 've', 'gamma', 'tc', 'de', 'teta'].every(k => say(c[k])) ? c : null;
}

export function modelKur(y, govde, plan) {
  const m = y.motor || {}, K = kesit(plan), mm = k => say(m[k]) ? m[k] * 1000 : null, Z = zaman(m), ist = istasyon(m, K), _d = taneDuzeni(m, plan, K, Z), ap = (yol(m, 'altitude_performance.altitude_performance') || []).filter(a => a && say(a.altitude) && a.pressure > 0).sort((a, b) => a.altitude - b.altitude), cs = 'structural_analysis.chamber_analysis.';
  return {
    y, m, govde, plan, K, Z, ist, ALAN: alanlar(ist), UYAR: uyariDuz(uyarilar(y)), cikis: cikis(m), irtifa: ap,
    itki: sayi(m, 'thrust'), itkiV: sayi(m, 'thrust_altitude_analysis.vacuum_thrust'), isp: sayi(m, 'isp'), ispV: sayi(m, 'vacuum_isp'), deniz: yol(m, 'design_ambient.is_sea_level') !== false, impuls: sayi(m, 'total_impulse'), impulsIst: sayi(m, 'total_impulse_requested_Ns'), cstar: sayi(m, 'c_star'), debi: sayi(m, 'mdot_total'), oks: sayi(m, 'mdot_ox'), yak: sayi(m, 'mdot_f'), yanma: sayi(m, 'burn_time'), besleme: sayi(m, 'liquid_feed_time_s'), kuyruk: sayi(m, 'gas_tail_time_s'), itici: sayi(m, 'propellant_mass_loaded_kg') != null ? sayi(m, 'propellant_mass_loaded_kg') : sayi(m, 'propellant_mass_total'),
    dt: mm('throat_diameter'), de: mm('exit_diameter'), dc: mm('chamber_diameter'), lc: mm('chamber_length'), lg: mm('grain_length'), p0: mm('port_diameter_initial'), p1: mm('port_diameter_final'), pc: sayi(m, 'chamber_pressure'), tc: sayi(m, 'chamber_temperature'), of: sayi(m, 'of_ratio'), eps: sayi(m, 'expansion_ratio'),
    sf: sayi(m, cs + 'hoop_safety_factor'), sfHedef: sayi(m, cs + 'design_safety_factor_target'), sfToto: yol(m, cs + 'safety_factor_is_tautological') === true, sfGecersiz: yol(m, cs + 'model_validity_limit_exceeded') === true, et: sayi(m, cs + 'wall_thickness_used_mm'), cember: sayi(m, cs + 'hoop_stress'), izin: sayi(m, cs + 'allowable_stress'),
    cea: Array.isArray(yol(y, 'cea_comparison.rows')) ? y.cea_comparison.rows : [], varsayilan: Array.isArray(y.defaults_applied) ? y.defaults_applied : []
  };
}
export const malzemeAdi = (m, n) => { const p = m.plan && m.plan.parts.find(q => q.name === n), k = p && p.material && p.material.key; return !p ? null : p.role === 'propellant' ? secenekAdi('fuel_type', m.govde.fuel_type) : malzemeCevir(k, p.material_name); };
/* malzeme adı: formun malzeme kaydındaki çeviri anahtarı; kayıtta yoksa sunucunun adı */
let KAYIT = null;
export function malzemeCevir(anahtar, ad) { if (!KAYIT) { KAYIT = new Map(); try { Object.values(JSON.parse(document.getElementById('hybridMaterialRegistry').dataset.registry)).forEach(a => (a.options || []).forEach(o => { KAYIT.set(o.material_key, o.i18n_key); KAYIT.set(o.name, o.i18n_key); })); } catch (e) { /* kayıt yoksa sunucu adı */ } } const k = KAYIT.get(anahtar) || KAYIT.get(ad); const z = 'ui.h.mz.' + String(ad || anahtar || '').toLowerCase().replace(/\(.*?\)/g, '').trim().replace(/[^a-z0-9]+/g, '_'); return k && window.I18N.has(k) ? T(k) : window.I18N.has(z) ? T(z) : ad ? SRV(ad) : anahtar ? SRV(anahtar) : null; }
export const secenekAdi = (id, v) => { const e = document.getElementById(id), o = e && [...e.options].find(x => x.value === v); return o ? o.textContent.trim() : v ? String(v) : null; };

/* CAD planı + yanıt → 3B motor kaydı (motor.js) */
export function motorKaydi(m) { if (!m || !m.plan || !m.cikis || !m.K) return null; const g = m.ist && m.ist.T ? m.ist.x.map((x, i) => [x, m.ist.T[i]]) : null; return { tur: 'hibrit', parcalar: m.K.parcalar.filter(p => /^revolve/.test(p.geometry.kind) || (p.name === 'fuel_grain' && m.K.tane && m.K.tane.duzen)), cikis: m.cikis, gaz: g }; }
