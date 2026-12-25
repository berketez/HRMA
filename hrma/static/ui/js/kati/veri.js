/* /calculate_solid yanıtı → ekran modeli.
   Yalnız yanıtta (ve CAD planında) olan değer taşınır; olmayan alan null kalır.
   Türetilen iki şey: Kn(t) = yanma alanı / etkin boğaz alanı (yanıtın kendi
   Kn_initial'ini vermiyorsa kullanılmaz) ve yanma cephesi (tane.js). */
import { T, TF, SRV, say, nf, uyariDuz } from '../cekirdek.js';
import { MLZ } from '../motor.js';
import { RAMPA, planCokgen } from '../sivi_veri.js';

export const yol = (o, y) => y.split('.').reduce((a, k) => (a && typeof a === 'object' && k in a) ? a[k] : null, o);
export const sayi = (o, y) => { const v = yol(o, y); return say(v) ? v : null; };
const dizi = v => Array.isArray(v) && v.length > 1 && v.some(say) ? v.map(q => say(q) ? q : null) : null;

/* Barut ve kasa malzemelerinin görünüşü (ortak MLZ tablosunda olmayanlar; yalnız renk, ölçü değil) */
const BARUT = { renk: '#b9a58a', m: 0, p: .7, iz: .2 };
Object.assign(MLZ, {
  apcp: { ad: 'APCP', renk: '#8d7a6c', m: 0, p: .66, iz: .2 }, apcp_nonaluminized: { ad: 'APCP', renk: '#c9b79d', m: 0, p: .66, iz: .2 },
  knsb: { ad: 'KNSB', renk: '#e2d6b8', m: 0, p: .7, iz: .2 }, knsu: { ad: 'KNSU', renk: '#d9c08a', m: 0, p: .62, iz: .2 }, black_powder: { ad: 'Kara barut', renk: '#4b4a4d', m: 0, p: .8, iz: .2 },
  aluminum: { ad: 'Alüminyum', renk: '#c9ccd0', m: 1, p: .32, iz: 1 }, titanium: { ad: 'Titanyum', renk: '#a7a5a2', m: 1, p: .36, iz: 1 }, composite: { ad: 'Kompozit', renk: '#2f3236', m: .1, p: .55, iz: .8 }
}, Object.assign({}, MLZ));
/* Sıcaklık rampası: ortak "sicak" rampasının tepesi krem renklidir ve barutla karışır; turuncuda biter */
RAMPA.kor = ['#1f0c07', '#5a200b', '#94390c', '#c65a12', '#e8852a'];
export const barutRengi = k => (MLZ[k] || BARUT).renk;
/* plan malzeme anahtarı → MLZ kaydı: tanınmayan barut metal görünmesin */
export function malzemeyiTanit(parcalar) {
  parcalar.forEach(p => {
    const k = p.material && p.material.key;
    if (!k || MLZ[k]) return;
    if (p.role === 'propellant') MLZ[k] = Object.assign({ ad: k }, BARUT);
    else if (/^al_/.test(k)) MLZ[k] = MLZ.aluminum;
    else if (/^ti_/.test(k)) MLZ[k] = MLZ.titanium;
    else if (/^(steel|ss)_/.test(k)) MLZ[k] = MLZ.steel;
  });
}

/* ---------- zaman eğrileri ---------- */
function egriler(y) {
  const c = y.thrust_curve || {}, t = dizi(c.time);
  if (!t) return null;
  const al = (k, f = v => v) => { const v = dizi(c[k]); return v && v.length === t.length ? v.map(q => q == null ? null : f(q)) : null; };
  const o = { t, F: al('thrust'), p: al('pressure'), A: al('burn_area', v => v * 1e4), mdot: al('mass_flow'), port: al('port_area', v => v * 1e6), son: null, tutulan: [] };
  const At = sayi(y, 'throat_sizing.throat_area_effective_m2'), K0 = sayi(y, 'grain_design.Kn_initial');
  if (o.A && At && K0) { const K = o.A.map(v => v == null ? null : v / 1e4 / At); if (Math.abs(K[0] - K0) <= .002 * K0) o.Kn = K; }
  const b = c.burnout_end;                /* solidCurveWithBurnout: tükenişte eğri sıfıra iner */
  if (b && say(b.time_s)) o.son = { t: b.time_s, F: say(b.thrust_n) ? b.thrust_n : null, p: say(b.pressure_bar) ? b.pressure_bar : null };
  o.tutulan = (Array.isArray(c.regime_boundary_hold) ? c.regime_boundary_hold : []).filter(w => say(w.t_start_s) && say(w.t_end_s));
  o.tb = sayi(y, 'burn_time') || t[t.length - 1];
  return o;
}
/* t anında i. örnek (en yakın değil, o ana kadar gelinen son örnek) */
export const ornek = (E, t) => { let a = 0, b = E.t.length - 1; if (t >= E.t[b]) return b; while (b - a > 1) { const m = (a + b) >> 1; E.t[m] <= t ? a = m : b = m; } return a; };
export const ara = (E, l, t) => { const i = ornek(E, t); if (!l || l[i] == null) return null; if (i >= E.t.length - 1 || l[i + 1] == null) return l[i]; return l[i] + (l[i + 1] - l[i]) * Math.max(0, Math.min(1, (t - E.t[i]) / ((E.t[i + 1] - E.t[i]) || 1))); };

/* ---------- nozul boyunca akış (yarı-1B çözüm; konum nozul girişinden) ---------- */
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
export function rampaRenk(ad, f) { const s = RAMPA[ad]; f = Math.max(0, Math.min(1, f)) * (s.length - 1); const i = Math.min(s.length - 2, Math.floor(f)), k = f - i, a = hex(s[i]), b = hex(s[i + 1]); return [0, 1, 2].map(j => Math.round(a[j] + (b[j] - a[j]) * k)); }
function akis(y) {
  const q = y.nozzle_flow_quasi1d;
  if (!q || q.status !== 'computed') return {};
  const x = dizi(q.x_m), o = {};
  [['T', q.temperature_K, 'ui.sicaklik', 'ui.sicaklikTam', 'K', 0, 'kor'], ['M', q.mach, 'ui.mach', 'ui.machTam', '', 2, 'ay']].forEach(([k, l, ad, tam, birim, d, rampa]) => {
    const v = dizi(l);
    if (!x || !v || v.length !== x.length || v.some(s => s == null)) return;
    const min = Math.min(...v), max = Math.max(...v);
    o[k] = { ad: T(ad), tam: T(tam), birim, d, rampa, x: x.map(s => s * 1000), v, min, max, renk: w => rampaRenk(rampa, (w - min) / ((max - min) || 1)) };
  });
  return o;
}

/* ---------- CAD planı → kesit ölçüleri (mm) ---------- */
/* Portu daire olmayan tane (yıldız, finocyl, yarıklı, vagon) planda dönel parça
   değil, kesiti uzatılmış silindirdir (extrude_section). Zarf profili onda da
   vardır; yalnız dönel parçalar alınınca motor yakıtsız çiziliyordu. */
const cizilir = q => !!q.geometry && /^(revolve|extrude_section)/.test(q.geometry.kind) && Array.isArray(q.geometry.profile_rz_mm);
function govdeKesiti(plan) {
  if (!plan) return null;
  const p = plan.parts.filter(cizilir), nz = p.find(q => q.name === 'nozzle_housing');
  if (!nz) return null;
  const pr = nz.geometry.profile_rz_mm, ic = pr.slice(0, pr.length / 2), kutu = q => { const x = q.geometry.profile_rz_mm.map(k => k[0]), r = q.geometry.profile_rz_mm.map(k => k[1]); return { ad: q.name, rol: q.role, mlz: q.material && q.material.key, prof: q.geometry.profile_rz_mm, x0: Math.min(...x), x1: Math.max(...x), r0: Math.min(...r), r1: Math.max(...r) }; };
  const l = p.map(kutu), taneler = l.filter(q => q.rol === 'propellant'), ib = ic.reduce((a, b) => b[1] < a[1] ? b : a);
  return { parcalar: l, taneler, ic, xg: ic[0][0], xb: ib[0], rb: ib[1], x0: Math.min(...l.map(q => q.x0)), x1: Math.max(...l.map(q => q.x1)), R: Math.max(...l.map(q => q.r1)), re: ic[ic.length - 1][1] };
}

/* ---------- uyarılar (displaySolidWarnings, warningIdentity, localizeWarning) ---------- */
const YAKIT_PARAM = { 'warn.solid.propellant_secondary_inherited': ['propellant', 'source'], 'warn.solid.piecewise_law_active': ['law'], 'warn.solid.burn_rate_above_measured_range': ['propellant'] };
['thermochemistry_nominal_composition', 'thermochemistry_nominal_low_confidence', 'thermochemistry_single_pressure', 'cea_nozzle_unavailable', 'grain_mechanics_fallback', 'burn_rate_off_catalog', 'erosive_k_overridden', 'temp_coeff_overridden', 'propellant_type_unknown'].forEach(k => { YAKIT_PARAM['warn.solid.' + k] = ['propellant']; });
const kod = (onek, v) => /^[a-z0-9_]+$/.test(v) ? T(onek + v, v) : v;
export const malzemeAdi = v => v == null ? '' : kod('solid.mat.', String(v));
export const barutAdi = v => v == null ? '' : kod('solid.prop.', String(v));
export function uyariMetni(w, d = 0) {
  if (w == null) return '';
  if (typeof w === 'string') return w;
  if (Array.isArray(w)) return w.map(x => uyariMetni(x, d + 1)).filter(Boolean).join(' · ');
  if (typeof w !== 'object') return String(w);
  if (!w.code) return w.message || w.text || JSON.stringify(w);
  if (d > 4) return w.code;
  const p = {}, U = window.AnalysisDock && window.AnalysisDock.ui;
  Object.keys(w.params || {}).forEach(k => {
    const v = w.params[k];
    p[k] = v && typeof v === 'object' ? uyariMetni(v, d + 1) : v;
    if (typeof v !== 'string') return;
    if (U && typeof U.durumKoduMetni === 'function') p[k] = U.durumKoduMetni(v);
    if (k === 'material') p[k] = malzemeAdi(v);
    if ((YAKIT_PARAM[w.code] || []).includes(k)) p[k] = barutAdi(v);
  });
  return TF(w.code, p, w.fallback || w.code);
}
export function uyarilar(y) {
  const kimlik = w => typeof w !== 'object' ? 'str:' + w : [w.code, w.severity || w.level, Object.keys(w.params || {}).sort().map(k => k + '=' + w.params[k]).join(',')].join('|');
  const n = y.nozzle_material_analysis || {}, durum = String(n.status || ''), hukum = String(n.verdict || '');
  const beyan = (durum && durum !== 'analyzed') || hukum === 'NOT_EVALUATED' ? [{ code: 'panelwarn.solid.nozzle_thermal_not_evaluated', severity: 'regular', params: { material: String(y.nozzle_material || y.throat_material || (y.motor_geometry || {}).nozzle_material || '?'), status: durum || hukum, reason: String(n.reason || '') } }] : [];
  const gorulen = new Set(), o = [];
  [y.warnings, (y.fixed_nozzle || {}).warnings, y.validation_warnings, y.safety_warnings, n.warnings, beyan].forEach(l => (Array.isArray(l) ? l : []).forEach(w => {
    if (!w) return;
    const id = kimlik(w);
    if (gorulen.has(id)) return;
    gorulen.add(id);
    const ses = typeof w === 'string' ? 'regular' : String(w.level || w.severity || 'regular').toLowerCase();
    o.push({ s: ses === 'critical' || ses === 'error' ? 'kritik' : ses === 'info' ? 'bilgi' : 'uyari', m: uyariMetni(w), kod: (w && w.code) || '' });
  }));
  /* başlık: ilk cümle; o da uzunsa sözcük sınırında kesilir, tam metin açılınca okunur */
  o.forEach(u => {
    const k = /^(.{12,110}?[^\s.]{2}[.:])\s+(?=[A-ZÇĞİÖŞÜa-zçğıöşü0-9])/.exec(u.m);
    if (k && k[1].length < u.m.length) { u.b = k[1].replace(/:$/, ''); u.g = u.m.slice(k[0].length); u.g = u.g.charAt(0).toLocaleUpperCase(window.I18N.lang === 'tr' ? 'tr' : 'en') + u.g.slice(1); }
    else if (u.m.length > 120) { u.b = u.m.slice(0, u.m.lastIndexOf(' ', 104)) + '…'; u.g = u.m; } else { u.b = u.m; u.g = ''; }
  });
  const sira = { kritik: 0, uyari: 1, bilgi: 2 };
  return o.sort((a, b) => sira[a.s] - sira[b.s]);
}

/* ---------- çıkış durumu (jet; ornek_cad_uret.py _cikis ile aynı alanlar) ---------- */
function cikis(y, G) {
  const n = 'nozzle_design.performance.', a = 'acoustic_modes.inputs.', c = { me: sayi(y, n + 'exit_mach'), pe: sayi(y, n + 'exit_pressure'), ve: sayi(y, n + 'exit_velocity'), te: sayi(y, n + 'exit_temperature_k') || 0, gamma: sayi(y, a + 'gamma'), tc: sayi(y, a + 'chamber_temperature'), de: G ? 2 * G.re : null, teta: sayi(y, 'motor_geometry.nozzle_angles.divergent_half_angle_deg') };
  return Object.values(c).every(say) ? c : null;
}

/* Bir hükmün görünüşü: renk hükmün kendisinden; kendi hedefini geri okuyan sayı onay sayılmaz */
export const hukumSinifi = (v, totoloji) => { const d = String(v || '').toUpperCase(); return d === 'FAIL' || d === 'UNSAFE' ? 'kotu' : d === 'MARGINAL' ? 'uyari' : (d === 'PASS' || d === 'SAFE') && !totoloji ? 'iyi' : 'yok'; };

export function modelKur(y, govde, plan) {
  plan = planCokgen(plan);
  const G = govdeKesiti(plan), da = y.design_ambient || {}, ca = 'structural_analysis.case_analysis.', ps = 'safety_analysis.pressure_safety.';
  return {
    y, govde, plan, G, tur: 'kati', E: egriler(y), AKIS: akis(y), UYAR: uyariDuz(uyarilar(y)), cikis: cikis(y, G),
    deniz: da.is_sea_level !== false, ortamBar: say(da.pressure_bar) ? da.pressure_bar : null, irtifa: say(da.altitude_m) ? da.altitude_m : null,
    itki: sayi(y, 'average_thrust'), tepe: sayi(y, 'max_thrust'), impuls: sayi(y, 'total_impulse'), impulsV: sayi(y, 'total_impulse_vacuum'), impulsD: sayi(da, 'total_impulse_sea_level_ns'),
    isp: sayi(y, da.is_sea_level === false ? 'isp_design_ambient' : 'isp_sea_level'), ispD: sayi(y, 'isp_sea_level'), ispV: sayi(y, 'isp_vacuum'), cstar: sayi(y, 'c_star'), yanma: sayi(y, 'burn_time'), pc: sayi(y, 'chamber_pressure'), pTepe: sayi(y, 'throat_sizing.peak_chamber_pressure_bar'), tc: sayi(y, 'chamber_temperature'),
    dt: sayi(y, 'throat_diameter'), de: sayi(y, 'exit_diameter'), eps: sayi(y, 'expansion_ratio'), itici: sayi(y, 'propellant_mass'), kuru: sayi(y, 'design_summary.masses.dry_mass_kg'), toplam: sayi(y, 'design_summary.masses.total_mass_kg'), oran: sayi(y, 'design_summary.masses.mass_fraction'),
    sf: sayi(y, ps + 'safety_factor'), sfHedef: sayi(y, ps + 'design_safety_factor'), sfToto: yol(y, ps + 'vessel_status_is_tautological') === true || yol(y, ca + 'safety_factor_is_tautological') === true, sfGecersiz: yol(y, ps + 'model_validity_limit_exceeded') === true, kap: yol(y, ps + 'vessel_status'),
    kapak: { tip: yol(y, 'structural_analysis.end_cap_analysis.closure_type'), et: sayi(y, 'structural_analysis.end_cap_analysis.closure_thickness_mm') },
    cf: sayi(y, 'detailed_analysis.performance_metrics.average_thrust_coefficient'), cVerim: sayi(y, 'detailed_analysis.performance_metrics.c_star_efficiency_percent'),
    cea: Array.isArray(yol(y, 'cea_comparison.rows')) ? y.cea_comparison.rows : [], varsayilan: Array.isArray(y.defaults_applied) ? y.defaults_applied : []
  };
}

/* CAD planı + yanıt → 3B motor kaydı (motor.js) */
export function motorKaydi(m) {
  if (!m || !m.plan || !m.cikis || !m.G) return null;
  const parcalar = m.plan.parts.filter(cizilir), T0 = m.AKIS.T;
  malzemeyiTanit(parcalar);
  return { tur: 'kati', parcalar, cikis: m.cikis, gaz: T0 ? T0.x.map((x, i) => [m.G.xg + x, T0.v[i]]) : null, kanal: null };
}
/* çözücünün cümlesi: sözlükte varsa çevrilir, yoksa aynen kalır */
export const cumle = v => typeof v === 'string' && v ? String(SRV(v)) : '';
export const birimli = (v, d, b) => v == null ? null : nf(v, d) + (b ? ' ' + b : '');
