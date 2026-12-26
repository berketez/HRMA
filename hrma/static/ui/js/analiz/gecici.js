/* Geçici rejim (/api/stability-jobs): ateşleme ve kapanış, kısma sınırları,
   yeniden ateşleme. Motor yanıtında bulunmayan ölçüler formdan gelir; boş
   alan varsayılanla doldurulmaz. Örnek değerler ayrı düğmeyle yazılır ve
   sonuçta örnek olduğu söylenir. */
import { $, T, TF, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { okuma } from './alan.js';
import { kosu, girdiAdi, uyarilar, modelde, bolum, cetvel, notYaz, yuzde as yz } from './kararlilik.js';
const PARCA = { liquid: ['transient', 'throttle', 'restart'], hybrid: ['transient', 'throttle'], solid: ['transient'] }, MS = 1e-3, CM3 = 1e-6;
/* [uç adı, birim, ekran → uç çarpanı, örnek, küme, isteğe bağlı] */
const BAS = [['line_length_m', 'm', 1, 1], ['line_wall_mm', 'mm', 1, 1.5], ['ignition_delay_s', 'ms', MS, 1], ['burn_time_s', 'ms', MS, 2], ['oxidizer_dome_volume_m3', 'cm³', CM3, 100], ['fuel_dome_volume_m3', 'cm³', CM3, 100], ['oxidizer_valve_start_s', 'ms', MS, 0], ['fuel_valve_start_s', 'ms', MS, 0], ['valve_opening_s', 'ms', MS, 100], ['valve_closing_s', 'ms', MS, 100], ['duration_s', 's', 1, 3]];
const POMPA = [['rotor_inertia_kg_m2', 'kg·m²', 1, .01], ['shutoff_power_fraction', '', 1, .4], ['shutoff_head_ratio', '', 1, 1.25], ['starter_flow_ratio', '', 1, .6], ['starter_duration_s', 's', 1, .5], ['generator_valve_start_s', 's', 1, .3], ['generator_valve_end_s', 's', 1, .5], ['generator_injector_fraction', '', 1, .13, '', 1]];
const EK = [['limit_pressure_bar', 'bar', 1, null, '', 1]];
const HIBRIT = [['line_length_m', 'm', 1, 1], ['line_diameter_mm', 'mm', 1, 16], ['line_wall_mm', 'mm', 1, 1], ['line_drop_bar', 'bar', 1, 1], ['valve_drop_bar', 'bar', 1, 1], ['oxidizer_dome_volume_m3', 'cm³', CM3, 20], ['fuel_heating_delay_s', 'ms', MS, 300], ['oxidizer_valve_start_s', 'ms', MS, 350], ['valve_opening_s', 'ms', MS, 100], ['valve_closing_s', 'ms', MS, 50], ['burn_time_s', 'ms', MS, 3], ['duration_s', 's', 1, 1.2]];
const KATI = [['ignition_lag_s', 'ms', MS, 20], ['flame_spread_s', 'ms', MS, 30], ['igniter_flow_kg_s', 'kg/s', 1, .1], ['igniter_duration_s', 'ms', MS, 60], ['igniter_temperature_k', 'K', 1, 2000]];
const HKISMA = [['minimum_drop_ratio', '', 1, .15, '', 1], ['minimum_oxidizer_flux_kg_m2_s', 'kg/(m²·s)', 1, null, '', 1], ['mixture_ratio_min', '', 1, null, 'mixture_ratio', 1], ['mixture_ratio_max', '', 1, null, 'mixture_ratio', 1]];
const KISMA = [['combustion_delay_s', 'ms', MS, null, '', 1], ['minimum_drop_ratio', '', 1, .15, '', 1], ['coolant_limit_temperature_k', 'K', 1, 589, '', 1], ['pump_head_h0', '', 1, 1.1, 'pump_curve', 1], ['pump_head_h1', '', 1, .15, 'pump_curve', 1], ['pump_head_h2', '', 1, -.25, 'pump_curve', 1]];
const YENIDEN = [['igniter_units', '', 1, 6, 'igniter', 1], ['usable_propellant_kg', 'kg', 1, 1500, 'propellant', 1], ['burn_duration_s', 's', 1, null, '', 1],
  ...[['gas_molar_mass', 'g/mol', 1, 4.0026], ['tank_gas_temperature_k', 'K', 1, 250], ['bottle_volume_m3', 'L', MS, 20], ['bottle_pressure_bar', 'bar', 1, 300], ['bottle_minimum_pressure_bar', 'bar', 1, 20], ['bottle_temperature_k', 'K', 1, 290], ['polytropic_exponent', '', 1, 1.3]].map(a => [...a, 'pressurant', 1]),
  ...[['settling_thrust_n', 'N', 1, 100], ['vehicle_mass_kg', 'kg', 1, 2000], ['liquid_travel_m', 'm', 1, 1.5], ['settling_isp_s', 's', 1, 220], ['settling_multiple', '', 1, 5], ['settling_propellant_kg', 'kg', 1, 6]].map(a => [...a, 'settling', 1]),
  ...[['chill_metal_mass_kg', 'kg', 1, 9], ['chill_specific_heat_j_kg_k', 'J/(kg·K)', 1, 400], ['chill_metal_temperature_k', 'K', 1, 290]].map(a => [...a, 'chilldown', 1]),
  ...[['hot_mass_kg', 'kg', 1, 11], ['hot_specific_heat_j_kg_k', 'J/(kg·K)', 1, 400], ['hot_temperature_k', 'K', 1, 600], ['node_mass_kg', 'kg', 1, 9], ['node_specific_heat_j_kg_k', 'J/(kg·K)', 1, 400], ['node_temperature_k', 'K', 1, 105], ['conductance_w_k', 'W/K', 1, 1.5], ['node_loss_w_k', 'W/K', 1, .3], ['coast_s', 'min', 60, 30]].map(a => [...a, 'soak', 1])];
const pompali = k => !!((k.sonuc.detailed_feed_system || {}).turbopump_required), EKLI = { liquid: k => [...BAS, ...(pompali(k) ? POMPA : [])], hybrid: () => HIBRIT, solid: () => KATI };
const listesi = (k, p) => p === 'throttle' ? k.tur === 'hybrid' ? HKISMA : KISMA : [...EKLI[k.tur](k), ...EK, ...(p === 'restart' ? YENIDEN : [])], hepsi = k => k.tur === 'liquid' ? [...listesi(k, 'restart'), ...KISMA] : [...listesi(k, 'transient'), ...(k.tur === 'hybrid' ? HKISMA : [])];
/* boş kalırsa motor sonucundan alınan girdiler (hibrit yanıtında oda sınır basıncı yok) */
const motordan = (k, a) => ['combustion_delay_s', 'burn_duration_s'].includes(a) || a === 'limit_pressure_bar' && k.tur !== 'hybrid';
/* örnek değer: motorun yayımladığı sayı varsa odur (tanka yüklenen itici), yoksa listedeki */
const ornegi = (k, a, o) => { const m = a === 'usable_propellant_kg' ? ((k.sonuc.propellant_tanks || {}).system_summary || {}).total_propellant_mass : null; return say(m) ? +m.toPrecision(4) : o; };
/* katı formundaki ateşleme gecikmesi (ms) aynı büyüklüktür: kendiliğinden yazılı gelir */
const formdan = (k, a) => a === 'ignition_lag_s' && say(+(k.govde || {}).ignition_delay) && k.govde.ignition_delay !== '' ? String(k.govde.ignition_delay) : '';
let gorus = 'start';
/* girilen sayı gereksiz sıfırsız yazılır */
const kisa = v => { const q = +v.toPrecision(6), o = String(q).split('.')[1]; return nf(q, o ? Math.min(o.length, 5) : 0); };
const bar = v => v / 1e5, ms = v => say(v) ? nf(v * 1e3, v < .01 ? 1 : 0) : null;

export default {
  id: 'gecici', uc: () => '/api/stability-jobs', bolum: 'parca', etiket: () => T('ui.az.kr.etiket'),
  uygun: () => null,
  alanlar: k => [{ id: 'parca', ad: T('ui.az.gr.hesap'), ana: true, deger: 'transient', sec: PARCA[k.tur].map(p => [p, T('ui.az.gr.p.' + p)]) }, ...hepsi(k).map(([a, b, , o, g, ist]) => ({ id: a, ad: (g ? T('ui.az.gr.kume.' + g) + ': ' : '') + girdiAdi(a), birim: b, deger: formdan(k, a), yer: motordan(k, a) ? T('ui.az.gr.motordan') : '', ipucu: ist ? T('ui.az.gr.istege') : '' }))],
  sakla: (v, k) => { const a = new Set(listesi(k, v.parca).map(q => q[0])); return Object.assign(Object.fromEntries(hepsi(k).map(q => [q[0], !a.has(q[0])])), { parca: PARCA[k.tur].length < 2 }); },
  basla: (v, k) => [T('ui.az.gr.basla.' + v.parca + (k.tur === 'liquid' ? '' : '.' + k.tur))],
  /* örnek değer düğmesi: yalnız bu hesabın boş alanlarına yazar, hesabı başlatmaz */
  bosEk(kap, k, v) {
    const b = document.createElement('button'), n = document.createElement('p'); b.className = 'dug'; b.type = 'button'; b.dataset.krOrnek = ''; b.textContent = T('ui.az.gr.ornekYaz'); n.textContent = T('ui.az.gr.ornekNot'); kap.append(b, n);
    b.onclick = () => { listesi(k, v.parca).forEach(([a, , , o]) => { if (o == null || String(v[a] || '').trim() !== '') return; v[a] = String(ornegi(k, a, o)); const e = document.getElementById('anf_gecici_' + a); if (e) e.value = v[a]; }); const y = $('.an-yan', kap.closest('.an-bol')); if (y) y.open = true; n.textContent = T('ui.az.gr.ornekYazildi'); };
  },
  async kos(k, v, h) {
    const L = listesi(k, v.parca), g = {}; L.forEach(([a, , c]) => { if (say(v[a])) g[a] = v[a] * c; });
    const eksik = L.filter(q => !q[5] && !say(v[q[0]])); if (eksik.length) throw new Error(TF('ui.az.kr.ret.missing_inputs', { l: eksik.map(q => girdiAdi(q[0])).join(', ') }));
    gorus = 'start'; const y = await kosu(v.parca, k, g, h); y.ornek = L.filter(([a, , , o]) => o != null && ornegi(k, a, o) === o && v[a] === o).length; y.girilen = Object.keys(g).length; return y;
  },
  yok: y => y.status === 'ok' ? null : { metin: T('ui.az.gr.degerlendirilmedi'), satir: [T('ui.az.gr.yok.' + (y.reason || y.analysis))] },
  hukum(y) {
    if (y.analysis === 'throttle') return { ton: [y.sea_level, y.vacuum].some(b => (b.limits || []).some(q => q.violated_at_full_thrust)) ? 'uyari' : 'bilgi', metin: TF('ui.az.gr.h.kisma', { d: enAz(y.sea_level), v: enAz(y.vacuum) }) };
    if (y.analysis === 'restart') { const b = y.restart_budget, kilit = (b.vapor_lock || []).some(q => q.vapor_lock); return { ton: kilit ? 'uyari' : 'bilgi', metin: TF(kilit ? 'ui.az.gr.h.yenidenKilit' : 'ui.az.gr.h.yeniden', { n: nf(b.ignitions), k: T('ui.az.gr.kume.' + b.limiting) }) }; }
    if (!y.start_complete) return { ton: 'uyari', metin: TF('ui.az.gr.h.eksik', { p: nf(bar(y.start_transient.final_pressure_pa), 1), d: nf(bar(y.design_pressure_pa), 1) }) };
    const s = y.start_transient.hard_start, tek = s.verdict === 'ok' && !say(s.peak_bound_bar), p = { t: nf(s.peak_pressure_bar, 1), u: say(s.peak_bound_bar) ? nf(s.peak_bound_bar, 1) : '–', l: say(s.limit_pressure_bar) ? nf(s.limit_pressure_bar, 1) : '–' }; return { ton: { ok: 'iyi', marginal: 'uyari', hard_start: 'kotu' }[s.verdict] || 'bilgi', metin: TF('ui.az.gr.h.' + (tek ? 'okTek' : s.verdict || 'yok'), p) };
  },
  alt: y => [T('ui.az.gr.alt.' + y.analysis + (y.motor_type === 'liquid' ? '' : '.' + y.motor_type)), y.ornek ? TF('ui.az.gr.ornekVar', { n: nf(y.ornek), t: nf(y.girilen) }) : ''].filter(Boolean).join(' '),
  ozet: y => y.analysis === 'throttle' ? enAz(y.vacuum) : y.analysis === 'restart' ? nf(y.restart_budget.ignitions) + '×' : nf(y.start_transient.hard_start.peak_pressure_bar, 1) + ' bar',
  sayilar(y) {
    if (y.analysis === 'throttle') return [['sea_level', 'deniz'], ['vacuum', 'vakum']].map(([a, b]) => ({ ad: T('ui.az.gr.n.enAz.' + b), v: enAz(y[a]), alt: y[a].limiting ? TF('ui.az.gr.n.belirleyen', { k: T('ui.az.gr.s.' + y[a].limiting) }) : T('ui.az.gr.n.sinirYok') })).concat(y.motor_type === 'hybrid' ? yari(y) : [{ ad: T('ui.az.gr.n.gecikme'), v: say(y.combustion_delay_s) ? nf(y.combustion_delay_s * 1e3, 2) : null, b: 'ms', alt: T('ui.az.gr.n.gecikme.' + y.combustion_delay_source) }]);
    if (y.analysis === 'restart') { const b = y.restart_budget, s = b.soak_back || {}; return [{ ad: T('ui.az.gr.n.atesleme'), v: nf(b.ignitions), alt: TF('ui.az.gr.n.belirleyen', { k: T('ui.az.gr.kume.' + b.limiting) }) }, { ad: T('ui.az.gr.n.tuketim'), v: nf(b.per_restart_total_kg, 1), b: 'kg', alt: TF('ui.az.gr.n.tuketimAlt', { p: nf(100 * b.overhead_fraction, 1) }) }, { ad: T('ui.az.gr.n.dugum'), v: say(s.node_at_restart_k) ? nf(s.node_at_restart_k) : null, yok: T('ui.az.kr.degerlendirilmedi'), b: 'K', alt: say(s.node_peak_k) ? TF('ui.az.gr.n.dugumAlt', { t: nf(s.node_peak_k) }) : '' }]; }
    const s = y.start_transient, h = s.hard_start, k = y.shutdown_transient, t = (k && k.tail_off) || {}; return [{ ad: T('ui.az.gr.n.y90'), v: say(s.time_to_90_percent_s) ? nf(s.time_to_90_percent_s, 3) : null, yok: T('ui.az.gr.n.ulasmadi'), b: 's', alt: say(s.ignition_time_s) ? TF('ui.az.gr.n.y90Alt', { t: ms(s.ignition_time_s) }) : '' }, { ad: T('ui.az.gr.n.tepe'), v: nf(h.peak_pressure_bar, 1), b: 'bar', alt: say(h.peak_bound_bar) ? TF('ui.az.gr.n.tepeAlt', { u: nf(h.peak_bound_bar, 1) }) : '' }, { ad: T('ui.az.gr.n.sinir'), v: say(y.limit_pressure_pa) ? nf(bar(y.limit_pressure_pa), 1) : null, b: 'bar', alt: T('ui.az.gr.n.sinir.' + y.limit_pressure_source) }, k && { ad: T('ui.az.gr.n.kuyruk'), v: say(t.cutoff_impulse_n_s) ? nf(t.cutoff_impulse_n_s) : null, b: 'N·s', alt: say(t.time_to_10_percent_s) ? TF('ui.az.gr.n.kuyrukAlt', { t: ms(t.time_to_10_percent_s) }) : T('ui.az.gr.n.kuyrukYok') }].filter(Boolean);
  },
  ciz(kap, y) {
    ({ transient: basincCiz, throttle: kismaCiz, restart: yenidenCiz })[y.analysis](kap, y);
    const u = uyarilar([...(y.warnings || []), ...(y.start_transient ? [...y.start_transient.warnings, ...((y.shutdown_transient || {}).warnings || [])] : []), ...(y.restart_budget ? y.restart_budget.warnings : []), ...(y.sea_level ? [...y.sea_level.warnings, ...y.vacuum.warnings] : [])]); if (u.length) { const s = bolum(kap.kok, T('ui.az.ay.uyari')); [...new Set(u)].forEach(m => notYaz(s, m)); }
  },
  ayrinti(y, ek) {
    ek.metinler(T('ui.az.kr.a.dogrulama'), [T('ui.az.gr.dogrulama.' + y.analysis + (y.motor_type === 'liquid' ? '' : '.' + y.motor_type))]);
    if (y.start_transient && y.motor_type !== 'solid') { const s = y.start_transient, d = s.priming_time_s || {}, g = s.reverse_flow_s || {}, iki = y.motor_type === 'liquid', m = o => ['ox_injector', ...(iki ? ['fuel_injector'] : [])].map(a => ms(o[a]) == null ? '–' : ms(o[a])); ek.tablo(T('ui.az.gr.a.enjektor'), ['', T('ui.az.gr.a.oks'), ...(iki ? [T('ui.az.gr.a.yak')] : [])], [[T('ui.az.gr.a.dolma'), ...m(d)], [T('ui.az.gr.a.geri'), ...m(g)]]); }
    if (y.losses && y.losses.status === 'ok') ek.tablo(T('ui.az.gr.a.kalem'), [T('ui.az.gr.a.kalemAd'), 'kg'], Object.entries(y.restart_budget.per_restart_kg).map(([a, v]) => [T('ui.az.gr.kalem.' + a, a), nf(v, 2)]));
    if (y.sea_level) ek.tablo(T('ui.az.gr.a.noktalar'), [T('ui.az.gr.a.debi'), T('ui.az.gr.a.pc'), T('ui.az.gr.a.itki'), T(y.motor_type === 'hybrid' ? 'ui.az.gr.a.of' : 'ui.az.gr.a.dusuk')], y.vacuum.points.map(p => [yz(p.flow_fraction), nf(p.chamber_pressure_bar, 1), yz(p.thrust_fraction), y.motor_type === 'hybrid' ? nf(p.mixture_ratio, 2) : p.low_frequency_stable == null ? '–' : T(p.low_frequency_stable ? 'ui.az.gr.kararli' : 'ui.az.gr.kararsiz')]));
    ek.tablo(T('ui.az.gr.a.girdiler'), [T('ui.az.kr.c.buyukluk'), T('ui.az.kr.c.deger')], [...hepsi({ tur: y.motor_type, sonuc: { detailed_feed_system: { turbopump_required: true } } })].filter(q => say(y.inputs[q[0]])).map(([a, b, c]) => [girdiAdi(a), `${kisa(y.inputs[a] / c)}${b ? ' ' + b : ''}`]));
    ek.metinler(T('ui.az.ay.modelde'), modelde(y.not_modelled));
  }
};
/* hibritte kısma karışım oranını kaydırır: yarı oksitleyici debisindeki değer, yanıtın kendi noktası */
const yari = y => { const p = (y.vacuum.points || []).find(q => Math.abs(q.flow_fraction - .5) < 1e-6), a = (y.vacuum.points || [])[0]; return p ? [{ ad: T('ui.az.gr.n.yari'), v: nf(p.mixture_ratio, 2), alt: TF('ui.az.gr.n.yariAlt', { v: nf(a.mixture_ratio, 2) }) }] : []; };
const enAz = b => b.status !== 'ok' ? '–' : say(b.minimum_thrust_fraction) ? yz(b.minimum_thrust_fraction) : T('ui.az.gr.altSinirYok');

/* ---------- basınç–zaman ---------- */
function basincCiz(kap, y) {
  if (y.shutdown_transient) kap.ust.innerHTML = hap({ start: T('ui.az.gr.ates'), shutdown: T('ui.az.gr.kapanis') }, gorus, T('ui.az.gr.kayit')); kap.sahne.classList.add('an-uz');
  const ciz = () => {
    const b = y[gorus + '_transient'], el = document.createElement('div'), p = b.chamber_pressure_pa.map(bar), s = bar(y.limit_pressure_pa), tepe = Math.max(...p), i0 = p.indexOf(tepe), goster = gorus === 'start' && say(y.limit_pressure_pa); kap.sahne.replaceChildren(el);
    grafik(el, { x: b.t_s, y: p, xl: T('ui.az.gr.e.zaman'), yl: T('ui.az.gr.e.basinc'), renk: '#ffa63d', h: 330, okuEl: kap.oku, ekY: goster ? [s, 0] : [0], yatay: goster ? [{ y: s, ad: TF('ui.az.gr.e.sinir', { p: nf(s, 1) }) }] : [], ref: [gorus === 'start' ? say(b.ignition_time_s) ? { x: b.ignition_time_s, ad: T('ui.az.gr.e.tutusma') } : null : { x: b.shutdown_signal_s, ad: T('ui.az.gr.e.kapat') }].filter(Boolean), isaret: gorus === 'start' && b.overshoot_fraction > .005 ? [{ x: b.t_s[i0], y: tepe, tip: 'yildiz', ad: `${nf(tepe, 1)} bar`, yer: i0 > .8 * p.length ? [-12, -10, 'end'] : [12, -10, 'start'] }] : [], oku: i => okuma([['t', nf(b.t_s[i], 3), 's'], ['Pc', nf(p[i], 1), 'bar'], ['F', nf(b.thrust_n[i] / 1e3, 2), 'kN']]) });
    kap.altBaslik(T(y.motor_type === 'liquid' ? 'ui.az.gr.itkiAna' : 'ui.az.gr.itkiZaman')); grafik(kap.graf(), { x: b.t_s, y: b.thrust_n.map(v => v / 1e3), xl: T('ui.az.gr.e.zaman'), yl: T('ui.az.gr.e.itki'), renk: '#4fdcf0', h: 180, okuEl: kap.oku2, ekY: [0], oku: i => okuma([['t', nf(b.t_s[i], 3), 's'], ['F', nf(b.thrust_n[i] / 1e3, 2), 'kN']]) });
    kap.not(T((gorus === 'start' ? 'ui.az.gr.sinirNot' : 'ui.az.gr.kapanisNot') + ({ hybrid: gorus === 'start' ? '' : '.hybrid', solid: '.solid' }[y.motor_type] || '')));
  };
  if (y.shutdown_transient) hapBagla($('.hap', kap.ust), k => { gorus = k; ciz(); }); ciz();
}

/* ---------- kısma: her sınırın izin verdiği itki aralığı ---------- */
function kismaCiz(kap, y) {
  const SINIR = y.vacuum.limits.map(q => q.name), al = (b, a) => (b.limits || []).find(q => q.name === a) || {}, ciz = () => {
    const W = kap.sahne.clientWidth; if (!W) return; const dar = W < 620, sol = dar ? 0 : 230, X = v => sol + v * (W - sol - 60), S = dar ? 66 : 50, H = SINIR.length * S + 34; let s = '';
    [0, .2, .4, .6, .8, 1].forEach(v => { s += `<path d="M${X(v).toFixed(1)} 8V${H - 26}" stroke="rgba(222,238,244,.1)"/><text x="${X(v).toFixed(1)}" y="${H - 8}" text-anchor="${v ? 'middle' : 'start'}">${yz(v)}</text>`; });
    SINIR.forEach((a, i) => { const y0 = i * S + (dar ? 34 : 16); s += `<text x="0" y="${dar ? y0 - 12 : y0 + 13}">${esc(T('ui.az.gr.s.' + a))}</text>`; [['sea_level', '#4fdcf0'], ['vacuum', '#b9a7ff']].forEach(([k, r], j) => { const q = al(y[k], a), h = y0 + j * 15; if (q.status !== 'ok') { if (!j) s += `<text x="${X(0) + (dar ? 0 : 4)}" y="${h + 13}" opacity=".7">${esc(T('ui.az.gr.sinirGirdiYok'))}</text>`; return; } const f = q.violated_at_full_thrust ? 1 : q.thrust_fraction || 0; s += `<path d="M${X(f).toFixed(1)} ${h}H${X(1).toFixed(1)}" stroke="${r}" stroke-width="7" stroke-linecap="butt"/><text class="b" x="${(X(1) + 8).toFixed(1)}" y="${h + 5}">${f ? yz(f) : T('ui.az.gr.yokKisa')}</text>`; }); });
    kap.sahne.style.height = H + 'px'; kap.sahne.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T('ui.az.gr.kismaAd'))}">${s}</svg>`;
  };
  kap.sahne.classList.add('an-uz'); const ro = new ResizeObserver(ciz); ro.observe(kap.sahne); kap.birak(() => ro.disconnect()); ciz(); kap.ust.innerHTML = `<span class="gosterge"><i style="width:16px;height:5px;background:#4fdcf0"></i>${esc(T('ui.az.gr.deniz'))}</span><span class="gosterge"><i style="width:16px;height:5px;background:#b9a7ff"></i>${esc(T('ui.az.gr.vakum'))}</span>`; kap.not(T('ui.az.gr.kismaNot'));
  const L = (y.low_frequency_limits || {}).cases, s = bolum(kap.kok, T('ui.az.gr.dusukFrekans')); if (L) cetvel(s, [T('ui.az.gr.model'), T('ui.az.gr.a.debi'), T('ui.az.gr.a.itki')], ['isothermal_chamber', 'adiabatic_chamber', 'experiment_band_low', 'experiment_band_high'].map(a => [T('ui.az.gr.v.' + a), yz(L[a].flow_fraction), yz(L[a].thrust_fraction)])); notYaz(s, T(L ? 'ui.az.gr.dusukNot' : y.motor_type === 'hybrid' ? 'ui.az.gr.dusukHibrit' : 'ui.az.gr.dusukYok'));
  const c = y.motor_result_check || [], fark = c.filter(q => q.motor_result && q.isothermal_stable != null && (q.motor_result === 'stable') !== q.isothermal_stable); if (c.length) notYaz(s, fark.length ? TF('ui.az.gr.kiyasFark', { n: fark.length, t: c.length }) : TF('ui.az.gr.kiyasAyni', { t: c.length }));
}

/* ---------- yeniden ateşleme: ısı geri yürümesi ve kaynaklar ---------- */
function yenidenCiz(kap, y) {
  const b = y.restart_budget, s = b.soak_back || {}, kay = b.vapor_lock || [], K = Object.entries(b.resources || {}).sort((p, q) => p[1] - q[1]);
  if (Array.isArray(s.t_s)) { kap.sahne.classList.add('an-uz'); const el = document.createElement('div'); kap.sahne.append(el); /* ekran, bekleme ve tepe anının çevresini gösterir; kaydın durağan kuyruğu çizilmez */
    const uc = Math.max(3 * (y.inputs.coast_s || 0), 2.5 * (s.node_peak_time_s || 0)), n = Math.max(12, s.t_s.findIndex(v => v > uc) + 1 || s.t_s.length), x = s.t_s.slice(0, n).map(v => v / 60), T1 = s.node_temperature_k.slice(0, n), sic = kay.map(q => ({ y: q.boiling_temperature_k, ad: TF('ui.az.gr.e.kaynama', { a: T('ui.az.gr.akis.' + q.fluid, q.fluid.toUpperCase()), t: nf(q.boiling_temperature_k) }) })); grafik(el, { x, y: T1, xl: T('ui.az.gr.e.bekleme'), yl: T('ui.az.gr.e.dugum'), renk: '#ffa63d', h: 330, okuEl: kap.oku, ekY: sic.length ? [...sic.map(q => q.y), Math.min(...sic.map(q => q.y), ...T1) - .25 * (Math.max(...T1) - Math.min(...T1))] : [], yatay: sic, ref: say(y.inputs.coast_s) ? [{ x: y.inputs.coast_s / 60, ad: T('ui.az.gr.e.yeniden') }] : [], oku: i => okuma([['t', nf(x[i], 1), T('ui.az.gr.dk')], ['T', nf(T1[i]), 'K']]) }); kap.not(T(kay.some(q => q.vapor_lock) ? 'ui.az.gr.kilitVar' : 'ui.az.gr.kilitYok')); } else kap.neden(T('ui.az.gr.soakYok'));
  const k = bolum(kap.kok, T('ui.az.gr.kaynaklar')); cetvel(k, [T('ui.az.gr.kaynak'), T('ui.az.gr.yeter')], K.map(([a, v]) => [T('ui.az.gr.kume.' + a), nf(v, 1)])); notYaz(k, T('ui.az.gr.kaynakNot'));
}
