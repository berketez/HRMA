/* Uçuş yanıtlarının okunur modeli: zaman serileri, olaylar, hüküm. Bütün
   sayılar yanıttandır; yanıtta olmayan seri null kalır ve nedeni yazılır. */
import { T, TF, nf, say } from '../cekirdek.js';
export const G_0 = 9.80665; /* m/s²; hrma/constants.py G_0 aynası (bekçi: tools/sabit_envanteri.py JS_AYNALARI) */
export const ALFA_SINIRI = 15; /* sixdof_panel.js ALPHA_LINEAR_LIMIT_DEG */
export const GECERSIZ = ['BAGLASIK_KOSU_DOGRUSAL_SINIRI_ASTI', 'BAGLASIK_KOSU_KARARSIZ_PENCERE'];

/* ---------- zaman serileri ---------- */
/* 6-DOF: ateşlemeden tepeye */
export function tamSeri(y) {
  const s = y.series, d = y.flight_state || null, k = kesikAn(y), n = s.time.length, kes = a => !Array.isArray(a) || a.length !== n ? null : k == null ? a : a.map((v, i) => s.time[i] < k ? v : null);
  /* hücum açısı yalnız çözücünün hüküm penceresinde anlamlıdır (alpha_window:
     ray çıkışı, sonra hız ve dinamik basınç, tepe anı); dışındaki örnek gösterilmez */
  const w = y.alpha_window || {}, vm = Math.max(...s.speed.filter(say)), son = y.summary.apogee_time, alfa = kes(s.alpha_deg), ap = alfa && alfa.map((v, i) => v == null || (say(w.min_time_s) && s.time[i] < w.min_time_s) || (!(s.time[i] <= w.peak_dynamic_pressure_time_s) && ((say(w.speed_fraction) && s.speed[i] <= w.speed_fraction * vm) || (say(w.dynamic_pressure_floor_pa) && Array.isArray(s.dynamic_pressure_pa) && s.dynamic_pressure_pa[i] <= w.dynamic_pressure_floor_pa))) || (say(son) && s.time[i] >= son) ? null : v);
  return { model: 'tam', t: s.time, h: kes(s.altitude), v: kes(s.speed), mach: kes(s.mach), a: kes(d && d.kinematic_acceleration_m_s2), n: kes(d && d.load_factor_g), alfa: ap, marj: kes(d && d.static_margin_cal), q: kes(s.dynamic_pressure_pa), kuzey: kes(s.north), dogu: kes(s.east), durus: kes(d && d.attitude_quaternion), hiz3: kes(d && d.velocity_enu_m_s), xcg: kes(d && d.x_cg_m), xcp: kes(d && d.x_cp_m), kutle: kes(d && d.mass_kg), kesik: k };
}
/* Yörünge: ateşlemeden inişe; düzlemsel nokta kütle, açı yok */
export function hizliSeri(y) {
  const td = y.trajectory_data, r = td.trajectory, e = ((td.performance || {}).trajectory_metrics || {}).launch_site_elevation_m || 0;
  return { model: 'hizli', t: r.time, h: r.altitude.map(v => v - e), v: r.velocity_magnitude, mach: null, a: r.acceleration, n: r.sensed_acceleration ? r.sensed_acceleration.map(v => v / G_0) : null, alfa: null, marj: null, q: null, kuzey: r.position_x, dogu: null, durus: null, hiz3: r.velocity_x.map((v, i) => [0, v, r.velocity_z[i]]), atis: say((td.flight_model || {}).launch_angle_deg) ? td.flight_model.launch_angle_deg * Math.PI / 180 : null, kesik: null };
}
/* Bağlaşık koşunun geçersiz başladığı an (HUKUM_SOZLESMESI yayım kuralı) */
export function kesikAn(y) { const b = y.calkanti && y.calkanti.yayim; if (!b || !GECERSIZ.includes(b.neden_kodu)) return null; return say(b.t_gecersiz_bas_s) ? b.t_gecersiz_bas_s : y.series.time[0]; }
export const enYakin = (t, x) => { let a = 0, b = t.length - 1; while (b - a > 1) { const o = (a + b) >> 1; if (t[o] <= x) a = o; else b = o; } return x - t[a] <= t[b] - x ? a : b; };

/* ---------- olaylar ---------- */
/* { id, t, h, model, not }; t yoksa neden */
export function olaylar(tam, hizli) {
  const o = [], S = tam && tam.summary, k = tam ? kesikAn(tam) : null, ek = (id, t, h, model, not) => { if (say(t) && (model !== 'tam' || k == null || t < k)) o.push({ id, t, h: say(h) ? h : null, model, not }); };
  if (S) {
    const s = tam.series, at = t => s.altitude[enYakin(s.time, t)]; ek('ray', S.rail_exit_time_s, say(S.rail_exit_altitude_m) ? S.rail_exit_altitude_m : say(S.rail_exit_time_s) ? at(S.rail_exit_time_s) : null, 'tam', say(S.rail_exit_speed_m_s) ? nf(S.rail_exit_speed_m_s, 1) + ' m/s' : '');
    const q = s.dynamic_pressure_pa; if (Array.isArray(q) && q.length) { let i = 0; q.forEach((v, j) => { if (v > q[i]) i = j; }); if (q[i] > 0) ek('q', s.time[i], s.altitude[i], 'tam', nf(q[i] / 1000, 1) + ' kPa'); }
    const tb = S.flight_verdict && S.flight_verdict.burn_time_s; if (say(tb) && tb <= s.time[s.time.length - 1]) ek('sonme', tb, at(tb), 'tam', ''); ek('tepe', S.apogee == null ? null : S.apogee_time, S.apogee, 'tam', '');
  }
  if (hizli) {
    const td = hizli.trajectory_data, r = td.recovery || {}, m = (td.performance || {}).trajectory_metrics || {}, f = (td.performance || {}).phase_breakdown || {}, e = m.launch_site_elevation_m || 0, tr = td.trajectory, at = t => tr.altitude[enYakin(tr.time, t)] - e;
    if (!o.some(x => x.id === 'sonme') && say(f.powered_flight_time)) ek('sonme', f.powered_flight_time, at(f.powered_flight_time), 'hizli', ''); if (!S && say(f.apogee_time)) ek('tepe', f.apogee_time, m.max_altitude_above_launch_site_m, 'hizli', '');
    if (r.deployed && say(r.deploy_time_s)) ek('parasut', r.deploy_time_s, at(r.deploy_time_s), 'hizli', ''); if ((td.flight_status || {}).landed && say(m.total_flight_time)) ek('inis', m.total_flight_time, 0, 'hizli', say(r.landing_velocity_m_s) ? nf(r.landing_velocity_m_s, 1) + ' m/s' : say(m.landing_velocity) ? nf(m.landing_velocity, 1) + ' m/s' : '');
  }
  return o.sort((a, b) => a.t - b.t);
}
/* bir modelin kendi zaman çizgisindeki aynı olayları (düzlemselde sönme ve tepe) */
export function hizliOlaylar(hizli) { return olaylar(null, hizli); }

/* ---------- iniş ---------- */
export function inis(h) {
  if (!h) return { v: null, neden: T('ui.uc.inisYok.hesap') }; const td = h.trajectory_data, r = td.recovery || {}, m = (td.performance || {}).trajectory_metrics || {}, v = say(r.landing_velocity_m_s) ? r.landing_velocity_m_s : null;
  if (v != null && r.deployed) return { v, varsayilan: Object.entries(r.assumed || {}).filter(([, d]) => d).map(([a]) => a), alan: r.parachute_area_m2, cd: r.parachute_cd, gecikme: r.parachute_deploy_delay_s }; if (v != null) return { v, balistik: true };
  return { v: null, neden: r.deployed === false || r.status === 'not_evaluated' || !say(m.landing_velocity) ? T('ui.uc.inisYok.parasut') : T('ui.uc.inisYok.hesap') };
}

/* ---------- tepe ---------- */
export const km = v => !say(v) ? '–' : v >= 1000 ? nf(v / 1000, 2) + ' km' : nf(v, 0) + ' m';
export function tepe(U) {
  const S = U.tam && U.tam.summary; return S ? { a: say(S.apogee) ? S.apogee : null } : null;
}
/* Mach 2'yi geçen uçuşta sürükleme eğrisinin dayanağı, kıyasları ve neredeyse
   sabit katsayıyla çözülen ikinci tepe (sunucunun supersonic_drag kaydı) */
export const sabitTepe = y => { const v = y && y.supersonic_drag && y.supersonic_drag.constant_cd_apogee_m; return say(v) ? v : null; };
export function machUstu(U) {
  const b = (U.tam && U.tam.supersonic_drag) || ((U.hizli || {}).trajectory_data || {}).supersonic_drag;
  if (!b || !say(b.cd_spread_fraction)) return null;
  const c = sabitTepe(U.tam);
  return { kisa: c == null ? T('ui.uc.machUstuKisaTek') : TF('ui.uc.machUstuKisa', { b: km(c) }), uzun: TF('ui.uc.machUstu', { m: nf(b.max_mach, 1), s: nf(b.cd_spread_fraction * 100) }) };
}
/* Tepe yerden ölçülür; fırlatma yeri yüksekteyse deniz seviyesinden olan da
   yazılır (sunucunun apogee_msl_m alanı). Yer 0 m ise ikisi aynı sayıdır. */
const yerM = y => { const e = y && y.summary && y.summary.launch_site_elevation_m; return say(e) && e > 0 ? e : 0; };
export function tepeDeniz(U) { const e = yerM(U.tam), p = e && tepe(U); return p && p.a != null && say(U.tam.summary.apogee_msl_m) ? km(U.tam.summary.apogee_msl_m) : null; }
export const bantMetni = p => !p || p.a == null ? null : p.b == null || km(p.a) === km(p.b) ? km(p.a) : (() => { const [x, y] = [p.a, p.b].sort((q, w) => q - w); return y < 1000 ? `${nf(x)}–${nf(y)} m` : `${nf(x / 1000, 2)}–${nf(y / 1000, 2)} km`; })();

/* İki uçuşun tepesi ayrıldıysa nedeni yazılır. Düzlemsel uçuş aracı nokta kütle
   sayar, burnun dönmesini hesaplamaz; eğik atışta tepesi yüksek kalır. Aynı
   sıfırdan (fırlatma yeri üstü) kıyaslanır. */
const TEPE_FARKI = .1;
export function tepeFarki(U) {
  const a = U.tam && U.tam.summary && U.tam.summary.apogee, d = (((U.hizli || {}).trajectory_data || {}).performance || {}).trajectory_metrics, b = d && d.max_altitude_above_launch_site_m;
  return say(a) && say(b) && a > 0 && Math.abs(b / a - 1) > TEPE_FARKI ? { a, b } : null;
}

/* Kalkışta nozul akışı ayrıksa söylenir (sunucunun nozzle_separation bloğu);
   yapıştığı yükseklik çözülen uçuştan okunur. */
export function ayrilma(U) {
  const a = (U.tam && U.tam.nozzle_separation) || ((U.hizli || {}).trajectory_data || {}).nozzle_separation; if (!a || !a.separated_at_liftoff) return '';
  return say(a.attached_from_altitude_m) ? TF('ui.uc.ayrikYapisir', { h: km(a.attached_from_altitude_m) }) : T('ui.uc.ayrikSonaDek');
}

/* ---------- 3.1.0 (G1): uçan aracın kütlesi ---------- */
/* gövde kütlesi girilmediyse etiket irtifanın yanında durur */
export const yalnizMotor = y => !!(y && y.vehicle_mass && y.vehicle_mass.status === 'engine_only');
/* sıvıda motor kütlesinin yayımlanan aralığında tepe bandı (sunucudan) */
export const kutleBandi = y => { const b = y && y.apogee_band; return b && b.status === 'ok' ? { a: b.low_m, b: b.high_m, m: b.engine_dry_mass_range_kg } : null; };

/* ---------- hüküm ---------- */
/* önerilen perdeler aralığı kapatıyor ve henüz takılmadı */
export const perdeKapatir = y => { const S = y && y.calkanti && y.calkanti.slosh_stability, b = S && S.bafl_onerisi; return !!b && b.pencere_kapaniyor === true && !(S.tanklar || []).some(t => t.perdeler && t.perdeler.halka_sayisi > 0) && ((b.nominal && b.nominal.tanklar) || []).some(t => t.oneri && t.oneri.halka_sayisi > 0); };
const enKotuMarj = S => [S.static_margin_full, S.static_margin_empty].filter(say).sort((a, b) => a - b);
/* Dönüş { ton, bas, neden[], care[] }. Sıra ve eşikler eski 6-DOF panelinin
   hüküm rozetiyle aynıdır (sixdof_panel.js render); burada eşik yoktur,
   sunucunun kararı okunur. */
export function hukum(U) {
  const y = U.tam, S = y && y.summary, h = { ton: 'bilgi', bas: '', neden: [], care: [] }; if (!S) return h; const F = S.flight_verdict || {}, m = enKotuMarj(S), p = tepe(U), tp = bantMetni(p), dz = tepeDeniz(U), i = inis(U.hizli), in_ = i.v == null ? '' : TF('ui.uc.h.inis', { v: nf(i.v, 1) }), yalniz = yalnizMotor(y), ek = [tp ? TF(dz ? 'ui.uc.h.tepeYer' : 'ui.uc.h.tepe', { h: tp, d: dz }) + (yalniz ? ` (${T('ui.uc.yalnizMotor')})` : '') : '', in_].filter(Boolean).join(', '), bir = b => { h.bas = ek ? b + ', ' + ek : b; };
  const marj = m.length === 2 ? TF('ui.uc.h.marj', { dolu: nf(S.static_margin_full, 2), bos: nf(S.static_margin_empty, 2) }) : ''; const yy = y.calkanti && y.calkanti.yayim, gk = yy && GECERSIZ.includes(yy.neden_kodu) ? yy.neden_kodu : null;
  if (gk) { h.ton = 'kotu'; h.bas = T('ui.uc.h.calkanti'); const r = y.calkanti.rijit_karsilastirma, t = say(yy.t_gecersiz_bas_s) ? nf(yy.t_gecersiz_bas_s, 1) : null; h.neden.push(TF(gk === GECERSIZ[1] ? 'ui.uc.h.calkPencere' : 'ui.uc.h.calkSinir', { t: t || '–' })); if (r && say(r.apogee)) h.neden.push(TF('ui.uc.h.calkRijit', { h: km(r.apogee) })); h.care.push(T(perdeKapatir(y) ? 'ui.uc.c.perde' : 'ui.uc.c.perdeYetmez')); return h; }
  if (F.flight === 'no_liftoff') { h.ton = 'kotu'; h.bas = T('ui.uc.h.kalkmadi'); h.neden.push(TF('ui.uc.h.kalkmadiN', { tw: nf(S.thrust_to_weight_at_ignition, 2) })); h.care.push(T('ui.uc.c.itki')); return h; }
  if (F.flight === 'ground_impact_under_power' || F.flight === 'ground_impact_before_apogee') { h.ton = 'kotu'; h.bas = T('ui.uc.h.carpti'); h.neden.push(TF('ui.uc.h.carptiN', { t: nf(F.t_end_s, 1), v: nf(F.speed_at_end_m_s) })); if (marj) h.neden.push(marj); h.care.push(...marjCare(m)); return h; }
  if (F.flight === 'tumble') { h.ton = 'kotu'; h.bas = T('ui.uc.h.takla'); h.neden.push(T('ui.uc.h.taklaN')); if (marj) h.neden.push(marj); h.care.push(...marjCare(m)); return h; }
  if (S.stable === true) { h.ton = 'iyi'; const u = m[1]; bir(T('ui.uc.h.kararli')); h.neden.push(marj); if (u > 3) { h.ton = 'uyari'; h.neden.push(T('ui.uc.h.fazla')); h.care.push(T('ui.uc.c.fazla')); } if (say(S.max_alpha_deg)) h.neden.push(TF('ui.uc.h.alfa', { a: nf(S.max_alpha_deg, 1) })); return h; }
  if (S.stable === false) {
    h.ton = 'kotu'; bir(T('ui.uc.h.kararsiz')); if (F.stability === 'alpha_above_linear_limit') { h.neden.push(TF('ui.uc.h.alfaSinir', { a: nf(S.max_alpha_deg, 1), s: nf((y.alpha_window || {}).linear_limit_deg) })); if (say(S.rail_exit_speed_m_s)) h.neden.push(TF('ui.uc.h.ray', { v: nf(S.rail_exit_speed_m_s, 1), a: nf(S.rail_exit_alpha_deg, 1) })); if (marj) h.neden.push(marj); h.care.push(m[0] > 1 ? T('ui.uc.c.ray') : T('ui.uc.c.marj')); }
    else { if (marj) h.neden.push(marj); h.neden.push(m.length && m[0] < 0 ? T('ui.uc.h.eksi') : T('ui.uc.h.az')); h.care.push(...marjCare(m)); } if (S.apogee == null) h.neden.push(T('ui.uc.h.tepeYok')); return h;
  }
  h.ton = 'uyari'; bir(T('ui.uc.h.yok')); const b = (y.stability_basis || {}).stability_verdict_withheld_because; h.neden.push(S.aero_model_out_of_band ? TF('ui.uc.h.bant', { m: nf(S.max_mach, 1), s: nf(S.aero_mach_limit) }) : Array.isArray(b) ? T('ui.uc.h.geo') : T('ui.uc.nedenYok')); if (marj) h.neden.push(marj); return h;
}
const marjCare = m => m.length && m[0] > 1 ? [T('ui.uc.c.ray')] : [T('ui.uc.c.marj')];
