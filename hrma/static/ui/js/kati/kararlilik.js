/* Yanma kararlılığı ve akustik: katı ve sıvının ortak bölümü.
   Katı: acoustic_modes + combustion_stability. Sıvı: combustion_analysis.
   stability_analysis. Çözücünün "eşik, hüküm değil" dediği sayı hüküm gibi
   gösterilmez; hesaplanmayan kip nedeniyle yazar. Kendi sözlüğünü getirir. */
import { T, TF, nf, say, esc } from '../cekirdek.js';
import { oge, yol, sayi, nesne, baslik, liste, izgara, tablo, altBaslik, not, cevrilmis } from './parca.js';

const SOZLUK = {
  en: {
    'ui.kr.bas': 'Lowest acoustic mode {f} Hz', 'ui.kr.altKati': 'Cavity at ignition; the gas cavity grows as the grain burns, so the frequencies move.', 'ui.kr.altSivi': 'Rigid-wall chamber filled with gas at chamber conditions.', 'ui.kr.tayf': 'Acoustic modes', 'ui.kr.tayfAd': 'Frequency (Hz)',
    'ui.kr.kip': 'Mode', 'ui.kr.tur': 'Type', 'ui.kr.frekans': 'Frequency, Hz', 'ui.kr.bolge': 'Range', 'ui.kr.esik': 'Response needed to sustain it', 'ui.kr.sonum': 'Nozzle damping, 1/s', 'ui.kr.t.longitudinal': 'longitudinal', 'ui.kr.t.tangential': 'tangential', 'ui.kr.t.radial': 'radial', 'ui.kr.t.combined': 'combined', 'ui.kr.t.tangential_longitudinal': 'combined', 'ui.kr.t.radial_longitudinal': 'combined', 'ui.kr.t.mixed': 'combined',
    'ui.kr.b.chug_range': 'chug', 'ui.kr.b.buzz_range': 'buzz', 'ui.kr.b.screech_range': 'screech', 'ui.kr.esikNot': 'The combustion response is measured, not calculated. The column gives the response the propellant would need to keep the mode alive; it is a threshold, not a verdict.',
    'ui.kr.toplu': 'Bulk (L*) mode', 'ui.kr.kararli': 'stable', 'ui.kr.kararsiz': 'unstable', 'ui.kr.sinirda': 'marginal', 'ui.kr.topluIyi': 'Bulk (L*) mode stable', 'ui.kr.topluKotu': 'Bulk (L*) mode unstable', 'ui.kr.ustel': 'Burn-rate exponent n', 'ui.kr.olcut': 'Criterion', 'ui.kr.olcutN': 'n < 1', 'ui.kr.buyume': 'Growth rate', 'ui.kr.sabit': 'Chamber time constant', 'ui.kr.hukum': 'Verdict',
    'ui.kr.oda': 'Gas cavity', 'ui.kr.boy': 'Length', 'ui.kr.esCap': 'Equivalent diameter', 'ui.kr.hacim': 'Free volume', 'ui.kr.ses': 'Speed of sound', 'ui.kr.mach': 'Mean flow Mach number', 'ui.kr.enine': 'Lowest transverse mode', 'ui.kr.lyildiz': 'L*',
    'ui.kr.tepki': 'Propellant response', 'ui.kr.tepkiYok': 'not evaluated: no published measurement for this propellant', 'ui.kr.qshod': 'QSHOD response band', 'ui.kr.modelYok': 'Not modelled ({n})', 'ui.kr.ma.damping_devices': 'Baffle and acoustic cavity effectiveness', 'ui.kr.ma.detailed_flame_dynamics': 'Detailed flame dynamics', 'ui.kr.ma.pogo': 'POGO (coupling through the vehicle structure)', 'ui.kr.ma.three_dimensional_acoustics': 'Three-dimensional acoustics with mean flow', 'ui.kr.ma.vortex_shedding': 'Vortex shedding', 'ui.kr.ma.combustion_response': 'Combustion response to pressure waves', 'ui.kr.ma.damping': 'Acoustic damping', 'ui.kr.ma.mean_flow_and_gradients': 'Mean flow and temperature gradients',
    'ui.kr.chug': 'Chug loop (feed system)', 'ui.kr.chugIyi': 'Feed-coupled chug: stable', 'ui.kr.chugKotu': 'Feed-coupled chug: unstable', 'ui.kr.chugOrta': 'Feed-coupled chug: marginal', 'ui.kr.chugYok': 'Feed-coupled chug not evaluated', 'ui.kr.oran': 'Injector ΔP / Pc', 'ui.kr.oranKural': 'rule: at least {v}', 'ui.kr.tau': 'Atomization delay τ', 'ui.kr.notrTau': 'Delay that would make it unstable', 'ui.kr.chugF': 'Loop frequency', 'ui.kr.duyar': 'The verdict changes with the delay: with {t} ms the same loop is {h}.', 'ui.kr.birinci': 'First longitudinal', 'ui.kr.birTeget': 'First tangential', 'ui.kr.yuksek': 'High-frequency combustion response: not modelled in this result.', 'ui.kr.konu': 'Modelled mechanism only; this is not a full stability assessment.'
  },
  tr: {
    'ui.kr.bas': 'En düşük akustik kip {f} Hz', 'ui.kr.altKati': 'Ateşleme anındaki boşluk; tane yandıkça gaz boşluğu büyür, frekanslar kayar.', 'ui.kr.altSivi': 'Oda koşullarındaki gazla dolu, rijit cidarlı oda.', 'ui.kr.tayf': 'Akustik kipler', 'ui.kr.tayfAd': 'Frekans (Hz)',
    'ui.kr.kip': 'Kip', 'ui.kr.tur': 'Tür', 'ui.kr.frekans': 'Frekans, Hz', 'ui.kr.bolge': 'Bölge', 'ui.kr.esik': 'Sürmesi için gereken tepki', 'ui.kr.sonum': 'Nozul sönümü, 1/s', 'ui.kr.t.longitudinal': 'boyuna', 'ui.kr.t.tangential': 'teğetsel', 'ui.kr.t.radial': 'ışınsal', 'ui.kr.t.combined': 'karışık', 'ui.kr.t.tangential_longitudinal': 'karışık', 'ui.kr.t.radial_longitudinal': 'karışık', 'ui.kr.t.mixed': 'karışık',
    'ui.kr.b.chug_range': 'chug', 'ui.kr.b.buzz_range': 'buzz', 'ui.kr.b.screech_range': 'screech', 'ui.kr.esikNot': 'Yanmanın basınç dalgasına tepkisi hesaplanmaz, ölçülür. Sütun, kipin sürmesi için barutun vermesi gereken tepkiyi yazar; bir eşiktir, hüküm değildir.',
    'ui.kr.toplu': 'Toplu (L*) kip', 'ui.kr.kararli': 'kararlı', 'ui.kr.kararsiz': 'kararsız', 'ui.kr.sinirda': 'sınırda', 'ui.kr.topluIyi': 'Toplu (L*) kip kararlı', 'ui.kr.topluKotu': 'Toplu (L*) kip kararsız', 'ui.kr.ustel': 'Yanma hızı üssü n', 'ui.kr.olcut': 'Ölçüt', 'ui.kr.olcutN': 'n < 1', 'ui.kr.buyume': 'Büyüme hızı', 'ui.kr.sabit': 'Oda zaman sabiti', 'ui.kr.hukum': 'Hüküm',
    'ui.kr.oda': 'Gaz boşluğu', 'ui.kr.boy': 'Boy', 'ui.kr.esCap': 'Eşdeğer çap', 'ui.kr.hacim': 'Serbest hacim', 'ui.kr.ses': 'Ses hızı', 'ui.kr.mach': 'Ortalama akış Mach sayısı', 'ui.kr.enine': 'En düşük enine kip', 'ui.kr.lyildiz': 'L*',
    'ui.kr.tepki': 'Barutun tepkisi', 'ui.kr.tepkiYok': 'değerlendirilmedi: bu barut için yayımlanmış ölçüm yok', 'ui.kr.qshod': 'QSHOD tepki bandı', 'ui.kr.modelYok': 'Modellenmeyenler ({n})', 'ui.kr.ma.damping_devices': 'Bölme ve akustik boşlukların etkisi', 'ui.kr.ma.detailed_flame_dynamics': 'Ayrıntılı alev dinamiği', 'ui.kr.ma.pogo': 'POGO (araç gövdesi üzerinden bağlaşım)', 'ui.kr.ma.three_dimensional_acoustics': 'Ortalama akışlı üç boyutlu akustik', 'ui.kr.ma.vortex_shedding': 'Girdap kopması', 'ui.kr.ma.combustion_response': 'Yanmanın basınç dalgasına tepkisi', 'ui.kr.ma.damping': 'Akustik sönüm', 'ui.kr.ma.mean_flow_and_gradients': 'Ortalama akış ve sıcaklık değişimi',
    'ui.kr.chug': 'Chug çevrimi (besleme sistemi)', 'ui.kr.chugIyi': 'Besleme bağlaşımlı chug: kararlı', 'ui.kr.chugKotu': 'Besleme bağlaşımlı chug: kararsız', 'ui.kr.chugOrta': 'Besleme bağlaşımlı chug: sınırda', 'ui.kr.chugYok': 'Besleme bağlaşımlı chug değerlendirilmedi', 'ui.kr.oran': 'Enjektör ΔP / Pc', 'ui.kr.oranKural': 'kural: en az {v}', 'ui.kr.tau': 'Damlalaşma gecikmesi τ', 'ui.kr.notrTau': 'Kararsız yapacak gecikme', 'ui.kr.chugF': 'Çevrim frekansı', 'ui.kr.duyar': 'Hüküm gecikmeye bağlı: gecikme {t} ms alınırsa aynı çevrim {h}.', 'ui.kr.birinci': 'Birinci boyuna', 'ui.kr.birTeget': 'Birinci teğetsel', 'ui.kr.yuksek': 'Yüksek frekanslı yanma tepkisi: bu sonuçta modellenmedi.', 'ui.kr.konu': 'Yalnız modellenen mekanizma; tam bir kararlılık değerlendirmesi değildir.'
  }
};
if (window.I18N) window.I18N.register(SOZLUK, 'kati/kararlilik.js');

const SA = y => yol(y, 'combustion_analysis.stability_analysis');
export const akustik = y => y && y.acoustic_modes && Array.isArray(y.acoustic_modes.modes) ? y.acoustic_modes : (SA(y) || {}).acoustic_modes || null;
export const kararlilikVar = y => { const a = akustik(y); return !!(a && Array.isArray(a.modes) && a.modes.length) || nesne(y && y.combustion_stability); };
const VR = v => ({ stable: ['iyi', 'ui.kr.kararli'], unstable: ['kotu', 'ui.kr.kararsiz'], marginal: ['uyari', 'ui.kr.sinirda'] })[v];
export const kipTuru = k => T('ui.kr.t.' + k, String(k || '').replace(/_/g, ' ')), kipBolgesi = k => T('ui.kr.b.' + k, String(k || '').replace(/_range$/, '').replace(/_/g, ' '));

/* frekans çizgisi: her kip bir çubuk; tür renkle, ad çubuğun üstünde */
const RENK = { longitudinal: '#4fdcf0', tangential: '#ffa63d', radial: '#b9a7ff' };
export function tayf(kap, modlar) {
  const el = oge('div', 'graf'), l = modlar.filter(m => say(m.frequency_hz)); if (!l.length) return; kap.append(el);
  const ciz = () => {
    const W = el.clientWidth, H = 118; if (!W) return; const son = Math.max(...l.map(m => m.frequency_hz)) * 1.05, X = f => 10 + f / son * (W - 20), a = Math.pow(10, Math.floor(Math.log10(son / 5))), ad = [1, 2, 5, 10].map(k => k * a).find(k => son / k <= (W < 520 ? 5 : 9)); let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(T('ui.kr.tayf'))}"><path d="M10 82H${W - 10}" stroke="rgba(222,238,244,.35)"/>`; let onceki = -99;
    for (let f = 0; f <= son; f += ad) s += `<path d="M${X(f).toFixed(1)} 82v5" stroke="rgba(222,238,244,.35)"/><text x="${X(f).toFixed(1)}" y="101" text-anchor="${f ? 'middle' : 'start'}">${nf(f)}</text>`;
    [...l].sort((p, q) => p.frequency_hz - q.frequency_hz).forEach(m => { const x = X(m.frequency_hz), yaz = x - onceki > 26; if (yaz) onceki = x; s += `<path d="M${x.toFixed(1)} 82V30" stroke="${RENK[m.type] || '#c2c5c9'}" stroke-width="2.5" stroke-linecap="round"/>${yaz ? `<text class="im" x="${x.toFixed(1)}" y="21" text-anchor="middle">${esc(m.label)}</text>` : ''}`; });
    el.innerHTML = s + `<text class="ad" x="${W - 10}" y="${H - 2}" text-anchor="end">${esc(T('ui.kr.tayfAd'))}</text></svg>`;
  };
  new ResizeObserver(ciz).observe(el); ciz();
}
const modelYok = (kap, o) => { const l = Object.keys(o || {}); if (!l.length) return; const d = oge('details', 'dayk'); d.append(oge('summary', '', TF('ui.kr.modelYok', { n: l.length }))); const u = oge('ul', 'pyok'); l.forEach(k => { const c = cevrilmis(o[k]); u.append(oge('li', '', T('ui.kr.ma.' + k, k.replace(/_/g, ' ')) + (c && window.I18N.lang === 'en' ? ': ' + c : ''))); }); d.append(u); kap.append(d); };
const enineAdi = (l) => l ? `${l.label}, ${nf(l.frequency_hz)} Hz` : null;

export function kararlilikKur(kap, y, o = {}) { return y.combustion_stability || y.acoustic_modes ? katiKur(kap, y) : siviKur(kap, y, o); }

function katiKur(kap, y) {
  const a = akustik(y) || {}, c = y.combustion_stability || {}, bk = c.bulk_mode || {}, t = c.chamber_time_constant || {}, e = c.acoustic_response_threshold || {}, q = c.qshod_response_band || {}, l = Array.isArray(a.modes) ? a.modes : [], v = VR(bk.verdict), es = new Map((Array.isArray(e.modes) ? e.modes : []).map(m => [m.label, m]));
  baslik(kap, v ? T(bk.verdict === 'stable' ? 'ui.kr.topluIyi' : 'ui.kr.topluKotu') : l.length ? TF('ui.kr.bas', { f: nf(l[0].frequency_hz) }) : T('ui.kt.b.kararlilik'), T('ui.kr.konu') + ' ' + T('ui.kr.altKati'), v ? v[0] : null);
  altBaslik(kap, T('ui.kr.tayf')); tayf(kap, l);
  const g = izgara(kap), eq = a.equivalent_cavity || {}, en = yol(a, 'mode_pool.lowest_transverse_mode');
  liste(g, T('ui.kr.toplu'), [[T('ui.kr.hukum'), v ? T(v[1]) : null, bk.verdict_basis, v && v[0]], [T('ui.kr.ustel'), say(bk.burn_rate_exponent) ? nf(bk.burn_rate_exponent, 3) : null, bk.criterion_basis], [T('ui.kr.olcut'), bk.criterion ? T('ui.kr.olcutN') : null], [T('ui.kr.buyume'), say(bk.growth_rate_1_s) ? nf(bk.growth_rate_1_s, 1) + ' 1/s' : null, bk.growth_rate_basis], [T('ui.kr.sabit'), say(t.tau_c_s) ? nf(t.tau_c_s * 1000, 2) + ' ms' : null, t.tau_c_basis], [T('ui.kr.lyildiz'), say(t.l_star_m) ? nf(t.l_star_m, 2) + ' m' : null]]);
  liste(g, T('ui.kr.oda'), [[T('ui.kr.boy'), say(eq.length_m) ? nf(eq.length_m * 1000, 0) + ' mm' : null], [T('ui.kr.esCap'), say(eq.diameter_m) ? nf(eq.diameter_m * 1000, 1) + ' mm' : null, eq.basis], [T('ui.kr.hacim'), say(eq.free_gas_volume_m3) ? nf(eq.free_gas_volume_m3 * 1000, 3) + ' L' : null], [T('ui.kr.ses'), say(a.sound_speed_m_s) ? nf(a.sound_speed_m_s, 1) + ' m/s' : null, a.sound_speed_basis], [T('ui.kr.mach'), say(e.mean_flow_mach_M_N) ? nf(e.mean_flow_mach_M_N, 3) : null, e.mach_basis], [T('ui.kr.enine'), enineAdi(en)]]);
  liste(g, T('ui.kr.tepki'), [[T('ui.kr.qshod'), q.status === 'NOT_EVALUATED' ? T('ui.kr.tepkiYok') : null], [T('ui.kr.sonum'), sayi(e, 'damping.total_damping_1_s') == null ? null : nf(e.damping.total_damping_1_s, 1), yol(e, 'damping.nozzle_term.basis')]]);
  if (l.length) tablo(kap, [T('ui.kr.kip'), T('ui.kr.tur'), T('ui.kr.bolge'), T('ui.kr.frekans'), T('ui.kr.esik')], l.map(m => { const s = es.get(m.label); return [m.label, kipTuru(m.type), kipBolgesi(m.band), nf(m.frequency_hz), s && say(s.critical_response_real) ? nf(s.critical_response_real, 2) : null]; }), { metin: [0, 1, 2] });
  if (es.size) not(kap, T('ui.kr.esikNot'));
  modelYok(kap, Object.assign({}, a.not_modelled, c.not_modelled));
}

function siviKur(kap, y, o) {
  const s = SA(y) || {}, a = s.acoustic_modes || {}, l = Array.isArray(a.modes) ? a.modes : [], c = s.chug_loop || {}, v = VR(c.verdict), ts = c.tau_choice_sensitivity || {}, ck = ts.candidates || {}, diger = ts.verdict_is_tau_sensitive ? Object.values(ck).find(k => k && k.verdict !== c.verdict) : null, kural = yol(a, 'stability_report.chug') || {};
  baslik(kap, v ? T({ iyi: 'ui.kr.chugIyi', kotu: 'ui.kr.chugKotu', uyari: 'ui.kr.chugOrta' }[v[0]]) : T('ui.kr.chugYok'), T('ui.kr.konu') + (o.yuksek ? '' : ' ' + T('ui.kr.yuksek')), v ? (diger && v[0] === 'iyi' ? 'uyari' : v[0]) : 'yok');
  if (diger) kap.append(oge('p', 'mcn', TF('ui.kr.duyar', { t: nf(diger.tau_s * 1000, 2), h: T((VR(diger.verdict) || [0, 'ui.kr.sinirda'])[1]) })));
  const g = izgara(kap), en = yol(a, 'mode_pool.lowest_transverse_mode'), i = a.inputs || {};
  liste(g, T('ui.kr.chug'), [[T('ui.kr.hukum'), v ? T(v[1]) : null, c.verdict_basis, v && v[0]], [T('ui.kr.oran'), say(s.injector_dp_over_pc) ? nf(s.injector_dp_over_pc, 2) + (say(kural.recommended_min_ratio) ? ', ' + TF('ui.kr.oranKural', { v: nf(kural.recommended_min_ratio, 2) }) : '') : null], [T('ui.kr.chugF'), say(c.frequency_hz) ? nf(c.frequency_hz, 1) + ' Hz' : null], [T('ui.kr.buyume'), say(c.growth_rate_1_s) ? nf(c.growth_rate_1_s, 1) + ' 1/s' : null], [T('ui.kr.tau'), say(c.tau_s) ? nf(c.tau_s * 1000, 2) + ' ms' : null, c.tau_source], [T('ui.kr.notrTau'), say(c.neutral_delay_s) ? nf(c.neutral_delay_s * 1000, 2) + ' ms' : null], [T('ui.kr.sabit'), say(c.tau_c_s) ? nf(c.tau_c_s * 1000, 2) + ' ms' : null]]);
  liste(g, T('ui.kr.oda'), [[T('ui.kr.boy'), say(i.chamber_length) ? nf(i.chamber_length * 1000, 1) + ' mm' : null], [T('ui.d.icCap'), say(i.chamber_diameter) ? nf(i.chamber_diameter * 1000, 1) + ' mm' : null], [T('ui.kr.ses'), say(a.sound_speed_m_s) ? nf(a.sound_speed_m_s, 1) + ' m/s' : null], [T('ui.kr.mach'), say(a.mean_flow_mach_M_N) ? nf(a.mean_flow_mach_M_N, 3) : null], [T('ui.kr.birinci'), say(s.first_longitudinal_hz) ? nf(s.first_longitudinal_hz) + ' Hz' : null], [T('ui.kr.enine'), enineAdi(en)]]);
  if (l.length) { altBaslik(kap, T('ui.kr.tayf')); not(kap, T('ui.kr.altSivi')); tayf(kap, l); tablo(kap, [T('ui.kr.kip'), T('ui.kr.tur'), T('ui.kr.bolge'), T('ui.kr.frekans')], l.map(m => [m.label, kipTuru(m.type), kipBolgesi(m.band), nf(m.frequency_hz)]), { metin: [0, 1, 2] }); }
  modelYok(kap, a.not_modelled);
}
