/* 22 Aralık'ta yazılan, yanıta bağlamada girecek blokların gösterimi.
   Kural: blok yanıtta yoksa hiçbir şey yazılmaz; 'not_evaluated' ise nedeni
   yazılır. Alan adları modüllerin kendi dönüşüdür (hrma/analysis/
   engine_transient, engine_restart, throttling; hrma/stability/n_tau;
   hrma/engines/electric_pump_cycle, expander_bleed_cycle, multi_chamber;
   hrma/analysis/turbopump_design; gimbal ve hatlar: cad_feed_system). */
import { T, TF, nf, say, esc } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { oge, kat, yol, nesne, liste, izgara, tablo, altBaslik, baslik, not, hukum, cubuklar, grafikKutusu, ikili, okuma, cevrilmis } from './parca.js';
import { kipTuru } from './kararlilik.js';
import SOZLUK from './sivi_sozluk.js';
if (window.I18N) window.I18N.register(SOZLUK, 'kati/sivi_sozluk.js');

const B = k => T('ui.sb.' + k), n = (v, d = 0, u = '') => say(v) ? nf(v, d) + (u ? ' ' + u : '') : null, ad = (on, k) => { const a = 'ui.sb.' + on + k; return window.I18N.has(a) ? T(a) : String(k == null ? '' : k).replace(/_/g, ' '); };
/* blok ya yanıtın kökünde ya da ayrıntılı besleme sisteminde durur */
const blok = (y, k) => { const b = y && (nesne(y[k]) ? y[k] : yol(y, 'detailed_feed_system.' + k)); return nesne(b) ? b : null; };
const yok = b => b.status === 'not_evaluated' || b.status === 'refused';
const neden = (kap, b) => { const e = (b.missing || []).map(k => ad('g.', k)).join(', '); not(kap, (e ? TF('ui.sb.eksikGirdi', { l: e }) : B('hesaplanmadi')) + (cevrilmis(b.reason) ? ' ' + cevrilmis(b.reason) : '')); };
/* uzun zaman dizisi ekran çözünürlüğüne iner: her aralığın ilk, en küçük ve en büyük noktası kalır (tepe kaybolmaz) */
export function seyrelt(x, y, en = 700) {
  if (x.length <= en) return [x, y]; const s = Math.ceil(x.length / (en / 3)), i = new Set([0, x.length - 1]);
  for (let a = 0; a < x.length; a += s) { let k = a, b = a; for (let j = a; j < Math.min(x.length, a + s); j++) { if (y[j] < y[k]) k = j; if (y[j] > y[b]) b = j; } i.add(a).add(k).add(b); }
  const l = [...i].sort((p, q) => p - q); return [l.map(q => x[q]), l.map(q => y[q])];
}

/* ---------- çevrim ekleri: elektrikli pompa, açık genleştirici, çok oda ---------- */
export function cevrimEk(kap, c, y) {
  const e = c.electric_drive, p = c.battery, f = c.feed_system_mass, r = c.regen_jacket, s = c.bleed, x = c.turbine_exhaust, mk = y.multi_chamber || c.multi_chamber;
  if (nesne(e) || nesne(p) || nesne(f)) {
    altBaslik(kap, B('elektrik')); const g = izgara(kap);
    if (nesne(e)) liste(g, B('suruccu'), yok(e) ? [[B('durum'), B('hesaplanmadi')]] : [[B('bataryaGuc'), n(kat(e.battery_power_W, 1e-3), 1, 'kW')], [B('verimE'), n(kat(e.overall_efficiency, 100), 1, '%')], [B('isiKayip'), n(kat(e.heat_loss_W, 1e-3), 2, 'kW')]]);
    if (nesne(p)) liste(g, B('batarya'), yok(p) ? [[B('durum'), B('hesaplanmadi')]] : [[B('kutleK'), n(p.mass_kg, 1, 'kg')], [B('belirleyen'), p.limited_by ? ad('bat.', p.limited_by) : null], [B('gucK'), n(p.power_limited_mass_kg, 1, 'kg')], [B('enerjiK'), n(p.energy_limited_mass_kg, 1, 'kg')], [B('enerji'), n(kat(p.energy_delivered_j, 1 / 3.6e6), 2, 'kWh')], [B('yanmaS'), n(p.duration_s, 0, 's')], [B('atilan'), p.jettison ? n(p.jettisoned_mass_kg, 1, 'kg') : null], [B('sonKutle'), p.jettison ? n(p.mass_at_burnout_kg, 1, 'kg') : null]]);
    if (nesne(f) && !yok(f)) liste(g, B('besKutle'), [['pompalar', f.pumps_kg], ['motorlar', f.motors_kg], ['surucu', f.inverters_kg], ['batarya', f.battery_kg], ['toplam', f.total_kg]].map(([a, v]) => [B(a), n(v, 1, 'kg')]));
  }
  if (nesne(r) || nesne(s) || nesne(x)) {
    altBaslik(kap, B('acikGenlestirici')); const g = izgara(kap);
    if (nesne(r)) liste(g, B('ceket'), [[B('sogDebi'), n(r.coolant_flow_kg_s, 3, 'kg/s')], [B('isiGerek'), n(r.heat_required_kw, 0, 'kW')], [B('isiVar'), n(r.heat_available_kw, 0, 'kW')], [B('girisT'), n(r.inlet_temperature_k, 0, 'K')], [B('cikisT'), n(r.exit_temperature_k, 0, 'K')], [B('kolDusum'), n(r.branch_pressure_drop_bar, 1, 'bar')]]);
    if (nesne(s)) liste(g, B('sizdirma'), [[B('debi1'), n(s.mdot_kg_s, 3, 'kg/s')], [B('toplamPay'), say(s.fraction_of_total) ? n(kat(s.fraction_of_total, 100), 2, '%') : null], [B('yakPay'), say(s.fraction_of_fuel) ? n(kat(s.fraction_of_fuel, 100), 1, '%') : null]]);
    if (nesne(x)) liste(g, B('egzoz'), [[B('basincY'), n(x.pressure_bar, 2, 'bar')], [B('sicaklikY'), n(x.temperature_k, 0, 'K')], ['Isp', n(x.isp_s, 1, 's')], [B('motorOF'), n(c.engine_mr, 3)]]);
  }
  if (nesne(mk) && !yok(mk)) {
    const o = mk.per_chamber || {}, co = (c.multi_chamber || {}).per_chamber || {}; altBaslik(kap, TF('ui.sb.cokOda', { n: nf(mk.n_chambers) })); not(kap, B('odaNot')); const g = izgara(kap);
    liste(g, B('odaBasina'), [[B('debi1'), n(o.mass_flow_kg_s, 3, 'kg/s')], ['O/F', n(co.mr, 2)], [B('itki'), n(kat(o.thrust_n, 1e-3), 1, 'kN')], [B('bogazCap'), n(o.throat_diameter_mm, 1, 'mm')], [B('cikisCap'), n(o.exit_diameter_mm, 1, 'mm')]]);
    liste(g, B('butunMotor'), [[B('oda1'), n(mk.n_chambers)], [B('debi1'), n(y.total_mass_flow, 3, 'kg/s')], [B('itki'), n(kat(y.thrust, 1e-3), 1, 'kN')], [B('cember'), n(mk.minimum_pitch_circle_diameter_mm, 0, 'mm')]]);
  }
}

/* ---------- turbopompa: indüser, çark, salyangoz ---------- */
export const turboVar = y => { const t = blok(y, 'turbopump_design'); return !!t && ['oxidizer_pump', 'fuel_pump'].some(k => nesne(t[k])); };
export function turboEk(kap, y) {
  const t = blok(y, 'turbopump_design'); if (!t) return; const P = [['oxidizer_pump', 'oksPompa'], ['fuel_pump', 'yakPompa']].filter(a => nesne(t[a[0]])), v = (k, p) => { const q = yol(t[k], p); return say(q) ? q : null; };
  altBaslik(kap, B('carkTasarim'));
  tablo(kap, ['', ...P.map(a => B(a[1]))], [['ind.cap', 'inducer.inlet.tip_diameter_m', 1, 'mm', 1000], ['ind.kanat', 'inducer.blade_count', 0, ''], ['ind.boy', 'inducer.axial_length_m', 1, 'mm', 1000], ['ind.aci', 'inducer.inlet.blade_angle_tip_deg', 1, '°'], ['ind.pay', 'inducer.cavitation.npsh_margin_ratio', 2, ''], ['cark.cap', 'impeller.exit.diameter_m', 1, 'mm', 1000], ['cark.gen', 'impeller.exit.width_m', 2, 'mm', 1000], ['cark.kanat', 'impeller.blade.count_used', 0, ''], ['cark.aci', 'impeller.blade.angle_exit_deg', 1, '°'], ['cark.kal', 'impeller.blade.thickness_m', 2, 'mm', 1000], ['cark.kayma', 'impeller.slip.wiesner', 3, ''], ['sal.bogaz', 'volute.throat_equivalent_diameter_m', 1, 'mm', 1000], ['sal.hiz', 'volute.throat_velocity_m_s', 1, 'm/s'], ['sal.cap', 'volute.outer_diameter_m', 1, 'mm', 1000]].map(([a, p, d, u, c]) => [B(a) + (u ? ', ' + u : ''), ...P.map(([k]) => { const q = v(k, p); return n(q == null ? null : q * (c || 1), d); })]).filter(r => r.slice(1).some(q => q != null)));
  const r = blok(y, 'rotor_design') || t.rotor_design; if (nesne(r) && !yok(r)) { const g = izgara(kap); liste(g, B('rotor'), [[B('donenK'), n(yol(r, 'mass.total_kg') == null ? r.rotating_mass_kg : yol(r, 'mass.total_kg'), 3, 'kg')], [B('kritik'), n(yol(r, 'critical_speeds.first_rpm') == null ? r.first_critical_speed_rpm : yol(r, 'critical_speeds.first_rpm'), 0, 'rpm')]]); }
}

/* ---------- besleme hatları ve gimbal (CAD planının denetimi) ---------- */
export function beslemeEk(kap, y) {
  const g = blok(y, 'gimbal_hardware'), l = g && Array.isArray(g.load_cases) ? g.load_cases : []; if (!g) return; altBaslik(kap, B('gimbal')); if (yok(g)) return neden(kap, g);
  if (l.length) tablo(kap, [B('durum'), B('gimAci') + ', °', B('yanKuvvet') + ', N', B('eyleyici') + ', N', B('mafsal') + ', N', B('civata') + ', N', B('strok') + ', mm'], l.map(c => [ad('yuk.', c.name), n(c.gimbal_angle_deg, 1), n(c.side_N), n(c.actuator_force_N), n(c.pivot_reaction_N), n(c.max_bolt_tension_N), say(c.stroke_full_travel_m) ? n(kat(c.stroke_full_travel_m, 1000), 1) : null]));
}

/* ---------- yüksek frekanslı kararsızlık ---------- */
const ADI = ['high_frequency_stability', 'high_frequency'];
export const yf = y => ADI.map(k => blok(y, k) || yol(y, 'combustion_analysis.stability_analysis.' + k) || yol(y, 'combustion_stability.' + k)).find(nesne) || null;
export function yuksekFrekans(kap, y) {
  const b = yf(y); if (!b) return; altBaslik(kap, B('yuksek')); const l = [...(b.modes || [])].sort((p, q) => (q.driven_share || 0) - (p.driven_share || 0)), c = b.correlation || {};
  /* yanma tepkisi ölçülmemişse büyüme hızı yok, kip frekansları yine de yayımlanır */
  if (!yok(b)) not(kap, B('yuksekNot')); else if (l.length) not(kap, B('tepkiYok')); else neden(kap, b);
  if (!l.length) return; bantlar(kap, l);
  tablo(kap, [T('ui.kr.kip'), T('ui.kr.tur'), B('silindirF'), B('konturF'), B('buyumeN'), B('buyumeG'), B('surulen')], l.map(m => [m.label, kipTuru(m.azimuthal_m ? (m.axial_j ? 'combined' : 'tangential') : m.radial_nodes ? 'radial' : 'longitudinal'), n(m.cylinder_frequency_hz), n(m.contour_frequency_hz), aralik(m.growth_rate_nominal_min_1_s, m.growth_rate_nominal_max_1_s), aralik(m.growth_rate_min_1_s, m.growth_rate_max_1_s), say(m.driven_share) ? n(kat(m.driven_share, 100), 0, '%') : null]), { metin: [0, 1] });
  if (say(c.n)) liste(izgara(kap), B('gecikme'), [['n', n(c.n, 2)], ['τ', say(c.tau_s) ? n(kat(c.tau_s, 1e6), 1, 'µs') : null], [B('sacilim'), say(c.relative_spread_wide) ? '±' + n(kat(c.relative_spread_wide, 100), 0, '%') : null]]);
}
const aralik = (a, b) => say(a) && say(b) ? `${nf(a)} … ${nf(b)}` : null;
function bantlar(kap, l) { /* büyüme hızı bandı: sıfırın sağı büyür */
  const v = l.filter(m => say(m.growth_rate_min_1_s) && say(m.growth_rate_max_1_s)); if (!v.length) return; const el = oge('div', 'graf'); kap.append(el);
  const ciz = () => { const W = el.clientWidth; if (!W) return; const a = Math.min(0, ...v.map(m => m.growth_rate_min_1_s)), b = Math.max(0, ...v.map(m => m.growth_rate_max_1_s)), sol = 56, X = q => sol + (q - a) / (b - a) * (W - sol - 14), H = v.length * 28 + 44, son = v.length * 28 + 8; let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(B('yuksek'))}">`; v.forEach((m, i) => { const y = 18 + i * 28; s += `<text class="im" x="0" y="${y + 5}">${esc(m.label)}</text><path d="M${X(m.growth_rate_min_1_s).toFixed(1)} ${y}H${X(m.growth_rate_max_1_s).toFixed(1)}" stroke="#7d8187" stroke-width="6" stroke-linecap="round"/>${say(m.growth_rate_nominal_min_1_s) ? `<path d="M${X(m.growth_rate_nominal_min_1_s).toFixed(1)} ${y}H${X(m.growth_rate_nominal_max_1_s).toFixed(1)}" stroke="#ffa63d" stroke-width="8" stroke-linecap="round"/>` : ''}`; });
    el.innerHTML = s + `<path d="M${X(0).toFixed(1)} 4V${son}" stroke="rgba(222,238,244,.55)" stroke-dasharray="5 4"/><text x="${X(0).toFixed(1)}" y="${son + 16}" text-anchor="middle">0</text><text class="ad" x="${(X(0) - 12).toFixed(1)}" y="${son + 32}" text-anchor="end">${esc(B('soner'))}</text><text class="ad" x="${(X(0) + 12).toFixed(1)}" y="${son + 32}" text-anchor="start">${esc(B('buyur'))}</text></svg>`; };
  new ResizeObserver(ciz).observe(el); ciz();
}

/* ---------- geçici rejim: başlatma, kapatma, kısma zarfı, yeniden ateşleme ---------- */
const GEC = ['start_transient', 'shutdown_transient', 'throttle_envelope', 'restart_budget'];
export const geciciVar = y => GEC.some(k => blok(y, k));
export function gecici(kap, y) {
  const s = blok(y, 'start_transient'), k = blok(y, 'shutdown_transient'), z = blok(y, 'throttle_envelope'), r = blok(y, 'restart_budget'), h = (s && s.hard_start) || {}, sert = h.verdict && h.verdict !== 'ok';
  baslik(kap, h.verdict ? B(sert ? 'sertBas' : 'yumusakBas') : B('b.gecici'), s && !yok(s) ? [say(s.time_to_90_percent_s) ? TF('ui.sb.yuzde90', { v: nf(s.time_to_90_percent_s, 3) }) : '', s.overshoot_fraction > 5e-4 ? TF('ui.sb.asma', { v: nf(100 * s.overshoot_fraction, 1) }) : ''].filter(Boolean).join(' ') : '', h.verdict ? sert ? 'kotu' : 'iyi' : null);
  const g = ikili(kap); egri(g, s, 'baslatma'); egri(g, k, 'kapatma'); if (!g.firstChild) g.remove();
  [[s, 'baslatma'], [k, 'kapatma']].forEach(([b, a]) => { if (b && yok(b)) { altBaslik(kap, B(a)); neden(kap, b); } });
  const q = izgara(kap), t = (k && k.tail_off) || {};
  if (s && !yok(s)) liste(q, B('baslatma'), [[B('tutusma'), n(kat(s.ignition_time_s, 1e3), 0, 'ms')], [B('y90'), n(s.time_to_90_percent_s, 3, 's')], [B('tepeB'), n(kat(s.peak_pressure_pa, 1e-5), 1, 'bar')], [B('sabitHacim'), n(h.charge_pressure_bar, 1, 'bar')], [B('sinirB'), n(h.limit_pressure_bar, 1, 'bar')]]);
  if (k && !yok(k)) liste(q, B('kapatma'), [[B('y10'), n(kat(t.time_to_10_percent_s, 1e3), 0, 'ms')], [B('kuyruk'), n(t.cutoff_impulse_n_s, 0, 'N·s')]]);
  if (r && !yok(r)) { liste(q, B('yeniden'), [[B('atesleme'), n(r.ignitions)], [B('belirleyen'), r.limiting ? ad('kay.', r.limiting) : null], [B('tekrarIt'), n(r.per_restart_total_kg, 1, 'kg')], [B('ekPay'), say(r.overhead_fraction) ? n(kat(r.overhead_fraction, 100), 2, '%') : null]]); altBaslik(kap, B('kaynaklar')); cubuklar(kap, Object.entries(r.resources || {}).map(([a, v]) => [ad('kay.', a), v, null, a === r.limiting ? '#ffa63d' : null]), { d: 1, birim: B('atesleme1') }); } else if (r) { altBaslik(kap, B('yeniden')); neden(kap, r); }
  if (z) kismaZarfi(kap, z);
}
function egri(g, b, a) { if (!b || yok(b) || !Array.isArray(b.t_s) || !Array.isArray(b.chamber_pressure_pa)) return; const q = grafikKutusu(g, B(a)), [x, p] = seyrelt(b.t_s, b.chamber_pressure_pa.map(v => v / 1e5)); grafik(q.gr, { x, y: p, xl: B('zamanEks'), yl: B('odaEks'), renk: '#ffa63d', h: 260, okuEl: q.oku, oku: i => okuma([['t', nf(x[i], 3), 's'], ['', nf(p[i], 1), 'bar']]) }); }
function kismaZarfi(kap, z) {
  altBaslik(kap, B('enDusuk')); const l = z.limits ? [['', z]] : [['deniz', z.sea_level], ['vakum', z.vacuum]].filter(a => nesne(a[1])); if (!l.length) return neden(kap, z);
  const adlar = [...new Set(l.flatMap(a => (a[1].limits || []).map(q => q.name)))];
  tablo(kap, [B('sinir'), ...l.map(a => a[0] ? B(a[0]) : B('itkiYuzde'))], [...adlar.map(q => [ad('sn.', q), ...l.map(([, b]) => { const s = b.limits.find(v => v.name === q) || {}; return s.status !== 'ok' ? B('hesaplanmadi') : s.thrust_fraction ? n(kat(s.thrust_fraction, 100), 0, '%') : B('sinirlamaz'); })]), [B('enDusukI'), ...l.map(([, b]) => say(b.minimum_thrust_fraction) ? n(kat(b.minimum_thrust_fraction, 100), 0, '%') + (b.limiting ? ', ' + ad('sn.', b.limiting) : '') : null)]]);
}
