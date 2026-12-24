/* Port düzeni: motorun kendi portu ile dört düzen yan yana, aynı ölçekte ve
   aynı anda. Kesitler çözücünün ölçülerinden (tanegeo.js), yanan kalınlık
   zaman serisinden çizilir; ara kare uydurulmaz. */
import { $, T, TF, nf, say, pct } from '../cekirdek.js';
import { formSeridi, tablo, uyariListesi, dugme, oge } from './ek.js';
import { cekirdekler, portSvg } from './tanegeo.js';
import { esnek, RENK } from './cizimler.js';
import { AYAR, alan, bagla, izle, not, olculer, onDolu, portAdi, ret, sayi } from './tane_is.js';
const SON = new WeakMap(), SIRA = ['single_circular', 'circular_ring', 'wagon_wheel', 'double_d'], ad = k => T(k === 'motor' ? 'ui.h.pd.motor' : 'ui.h.tg.s.' + k);
const seri = (x, y, q) => { if (q <= x[0]) return y[0]; for (let i = 1; i < x.length; i++) if (q <= x[i]) return y[i - 1] + (y[i] - y[i - 1]) * (q - x[i - 1]) / (x[i] - x[i - 1]); return y[y.length - 1]; };

/* Motorun kendi portu, aynı çizim diline: tek port merkezde; N port halkada,
   son portlar birbirine ve dış cidara değer (grain_sizing_rule) */
function motorBlogu(p) {
  if (p.layout && p.layout.dimensions) return Object.assign({}, p.layout, { zaman: p.history.time_s.length && p.web_history_mm ? { time_s: p.history.time_s, web_mm: p.web_history_mm } : null });
  const R = p.outer_diameter_mm / 2, d0 = p.port_diameter_initial_mm, d1 = p.port_diameter_final_mm; if (![R, d0, d1].every(say)) return null; const tek = p.port_count === 1;
  return { shape: tek ? 'single_circular' : 'circular_ring', outer_diameter_mm: 2 * R, dimensions: tek ? { port_diameter_mm: d0 } : { count: p.port_count, port_diameter_mm: d0, pitch_radius_mm: R - d1 / 2 - (p.residual_web_mm || 0), center_diameter_mm: 0 }, ports: [{ name: tek ? 'center' : 'outer', count: p.port_count, web_mm: (d1 - d0) / 2 }], zaman: p.history.time_s.length ? { time_s: p.history.time_s, web_mm: { [tek ? 'center' : 'outer']: p.history.port_diameter_mm.map(v => (v - d0) / 2) } } : null };
}

/* ---------- kesit şeridi ---------- */
function kesitler(kap, y) {
  const l = [['motor', motorBlogu(y.motor_port)], ...SIRA.filter(k => y.layouts[k] && y.layouts[k].status === 'ok').map(k => [k, Object.assign({ zaman: y.layouts[k].history }, y.layouts[k].grain_geometry)])].filter(a => a[1] && a[1].zaman), tb = y.inputs.burn_time_s, D = Math.max(...l.map(a => a[1].outer_diameter_mm)); if (!l.length) return;
  const g = oge('div'), r = oge('label', 'sur tgs'), iz = l.map(([k, b]) => ({ k, b, c: cekirdekler(b), son: Object.fromEntries(b.ports.map(p => [p.name, p.web_mm])) })); r.innerHTML = '<div><span></span><b></b></div><input class="kaydir" type="range" min="0" max="100" value="0" id="pdZaman">'; $('span', r).textContent = T('ui.h.pd.zaman'); g.dataset.ad = T('ui.hb.portDuzeni'); kap.append(g, r);
  const c = $('input', r), ciz = w => {
    const t = c.value / 100 * tb, sut = w < 560 ? 2 : iz.length, sat = Math.ceil(iz.length / sut), u = w / sut, h = Math.min(u, 230) + 48, k = Math.min(u - 14, 216) / D;
    return iz.map(({ k: a, b, c: ck, son }, i) => { const R = b.outer_diameter_mm / 2, x = (i % sut + .5) * u, yy = Math.floor(i / sut) * h, cy = yy + (h - 44) / 2 + 2, w0 = Object.fromEntries(Object.entries(b.zaman.web_mm).map(([p, v]) => [p, seri(b.zaman.time_s, v, t)])), id = 'pd' + i;
      return `<defs><clipPath id="${id}"><circle r="${R.toFixed(3)}"/></clipPath></defs><g data-duzen="${a}" transform="translate(${x.toFixed(1)} ${cy.toFixed(1)}) scale(${k.toFixed(4)} ${(-k).toFixed(4)})"><circle r="${R.toFixed(3)}" fill="#a8763b"/><g clip-path="url(#${id})"><g fill="#6b4a24" stroke="#6b4a24">${portSvg(ck, son, '')}</g>${t > 0 ? `<g fill="${RENK.sicak}" stroke="${RENK.sicak}">${portSvg(ck, Object.fromEntries(Object.entries(w0).map(([p, v]) => [p, v + .8 / k])), '')}</g>` : ''}<g fill="#08090b" stroke="#08090b" data-simdi>${portSvg(ck, w0, '')}</g></g><circle r="${R.toFixed(3)}" fill="none" stroke="#c9c8c3" stroke-width="${(1.3 / k).toFixed(3)}"/></g><text class="im" x="${x.toFixed(1)}" y="${(yy + h - 22).toFixed(1)}" text-anchor="middle">${ad(a)}</text><text class="ad" x="${x.toFixed(1)}" y="${(yy + h - 6).toFixed(1)}" text-anchor="middle">Ø${nf(2 * R, 1)} mm</text>`; }).join('') + `<desc>${sat}</desc>`;
  }, boy = () => { const w = g.clientWidth || 800, s = w < 560 ? 2 : iz.length; return Math.ceil(iz.length / s) * (Math.min(w / s, 230) + 48); };
  const yenile = () => { c.style.setProperty('--o', c.value + '%'); $('b', r).textContent = nf(c.value / 100 * tb, 1) + ' s'; if (g._ro) g._ro.disconnect(); esnek(g, boy(), ciz); }; c.oninput = yenile; yenile();
  /* pencere daralınca kesitler iki sütuna iner; yükseklik onunla yenilenir */
  let en = boy(); new ResizeObserver(() => { const q = boy(); if (q !== en) { en = q; yenile(); } }).observe(g);
  const e = oge('p', 'acikla'); [['#08090b', 'ui.h.pd.lejPort'], ['#6b4a24', 'ui.h.tg.yanacak'], ['#a8763b', 'ui.h.tg.kalan']].forEach(([rk, a]) => { const s = oge('span', '', T(a)), i = oge('i'); Object.assign(i.style, { display: 'inline-block', width: '11px', height: '11px', borderRadius: '3px', background: rk, border: '1px solid rgba(222,238,244,.4)', margin: '0 7px -1px 0' }); s.prepend(i); s.style.marginRight = '20px'; e.append(s); }); kap.append(e);
}

/* ---------- tablolar ---------- */
function kiyas(y) {
  const M = y.motor_port, O = M.same_model || {}, K = SIRA.filter(k => y.layouts[k]), b = k => y.layouts[k].grain_geometry, yok = '–', v = (q, d) => say(q) ? nf(q, d) : yok, aki = (g, a) => g.ports.map(p => v(p[a], 0)).filter((q, i, l) => l.indexOf(q) === i).join(' / '), kal = (q, o) => say(q) ? `${nf(q, 2)}${say(o) ? ` (${pct(o * 100, 0).replace('+', '')})` : ''}` : yok;
  const sat = [
    ['ui.h.pd.t.boy', v(M.length_mm, 1), g => v(g.length_mm, 1)], ['ui.h.pd.t.cap', v(M.outer_diameter_mm, 1), g => v(g.outer_diameter_mm, 1)], ['ui.h.tg.ld', v(M.l_over_d, 2), g => v(g.l_over_d, 2)],
    ['ui.h.pd.t.akiBas', v(M.oxidizer_flux_initial_kg_m2_s, 0), g => aki(g, 'oxidizer_flux_initial_kg_m2_s')], ['ui.h.pd.t.akiSon', v(M.oxidizer_flux_final_kg_m2_s, 0), g => aki(g, 'oxidizer_flux_final_kg_m2_s')],
    ['ui.h.pd.t.yuklu', v(M.fuel_mass_loaded_kg, 2), g => v(g.fuel_mass_loaded_kg, 2)], ['ui.h.pd.t.kalan', kal(M.fuel_mass_residual_kg, M.residual_fuel_fraction), g => kal(g.fuel_mass_residual_kg, g.residual_fuel_fraction)], ['ui.h.pd.t.kopan', v(O.status === 'ok' ? O.unsupported_fuel_at_burnout_kg || 0 : null, 2), g => v(g.unsupported_fuel_at_burnout_kg == null ? 0 : g.unsupported_fuel_at_burnout_kg, 2)],
    ['ui.h.pd.t.emniyet', v(O.web_safety_factor, 2), g => { const w = g.web_structural || {}; return w.status === 'ok' ? nf(w.safety_factor, 2) : yok; }],
    ['ui.h.pd.t.of', say(M.of_ratio_initial) ? `${nf(M.of_ratio_initial, 2)} → ${nf(M.of_ratio_final, 2)}` : yok, g => `${nf(g.of_ratio_initial, 2)} → ${nf(g.of_ratio_final, 2)}`], ['ui.h.pd.t.itki', y.c_star_status === 'ok' && O.status === 'ok' ? pct(O.thrust_variation_pct, 1).replace('+', '') : yok, g => y.c_star_status === 'ok' ? pct(g.thrust_variation_pct, 1).replace('+', '') : yok]
  ];
  const t = tablo([T('ui.h.pd.t.buyukluk'), ad('motor'), ...K.map(ad)], sat.map(([a, m, f]) => [T(a), m, ...K.map(k => y.layouts[k].status === 'ok' ? f(b(k)) : yok)])); t.id = 'pdTablo'; return t;
}
/* bölüşüm ve boy boyunca fark: motorun ortalama modelinden ayrıntılı yürüyüş */
function yuruyus(y) {
  const K = SIRA.filter(k => y.layouts[k] && y.layouts[k].status === 'ok' && y.layouts[k].march.status === 'ok'); if (!K.length) return null; const m = k => y.layouts[k].march, ara = (a, b) => `${nf(a, 1)} / ${nf(b, 1)}`, cok = (k, f) => m(k).ports.map(f).join('; ');
  const t = tablo([T('ui.h.pd.t.duzen'), T('ui.h.pd.y.aki'), T('ui.h.pd.y.et'), T('ui.h.pd.y.delik'), T('ui.h.pd.y.kalan')], K.map(k => [ad(k), cok(k, p => `${portAdi(p)} ${nf(p.oxidizer_flux_initial_kg_m2_s, 0)}`), cok(k, p => ara(p.web_burned_front_mm, p.web_burned_aft_mm)), say(m(k).web_burnout_first_s) ? nf(m(k).web_burnout_first_s, 1) + ' s' : T('ui.h.pd.y.delikYok'), nf(m(k).fuel_remaining_kg, 2) + ' kg'])); t.id = 'pdYuruyus'; return t;
}

/* ---------- motora uygula: düzenin ölçüleri forma yazılır, motor yeniden hesaplanır ----------
   Alan adları formun kendi alanlarıdır; proje kaydı ve geri yükleme onlarla olur.
   Motor boyu ateşleme anındaki O/F'den kurar: ortalama O/F ile kurulan tablo uygulanmaz. */
const ALANLAR = { count: 'grain_count', center_port_ratio: 'grain_center_port_ratio', fillet_radius_m: 'grain_fillet_radius_mm' }, el = id => document.getElementById(id);
const yaz = (id, v) => { const e = el(id); if (!e) return; e.value = v; ['input', 'change'].forEach(t => e.dispatchEvent(new Event(t, { bubbles: true }))); };
function uygula(k, y) {
  const o = y.layouts[k].grain_geometry.shape_parameters, n = parseFloat((el('port_count') || {}).value), d = parseFloat((el('initial_port_diameter') || {}).value);
  if (k === 'single_circular' && n > 1) { if (d > 0) yaz('initial_port_diameter', +(d * Math.sqrt(n)).toPrecision(8)); yaz('port_count', 1); }   /* akış alanı aynı kalır */
  yaz('grain_shape', k); Object.entries(o).forEach(([a, v]) => { if (ALANLAR[a]) yaz(ALANLAR[a], a.endsWith('_m') ? +(v * 1000).toPrecision(12) : v); });
  yaz('residual_web_thickness', y.inputs.residual_web_mm == null ? 0 : y.inputs.residual_web_mm); el('hesapla').click();
}
/* tablodaki düzen motorda duran düzenin kendisi mi: şekil, ölçüler, artık et */
const ayni = (k, y, m) => { const g = m.m.grain_design || {}, d = (g.port_layout || {}).request || (m.m.port_count > 1 ? null : { shape: 'single_circular' }), o = y.layouts[k].grain_geometry.shape_parameters, yk = (p, q) => Math.abs((p || 0) - (q || 0)) < 1e-6; return !!d && d.shape === k && yk(g.residual_web_mm, y.inputs.residual_web_mm) && Object.entries(o).every(([a, v]) => a.endsWith('_m') ? yk(d[a.slice(0, -2) + '_mm'], v * 1000) : yk(d[a], v)); };
function uygulaSatiri(y, m, ok) {
  const a = oge('div', 'eson'), okur = el('grain_shape') && /(^| )grain_shape( |$)/.test((el('eskiForm') || { dataset: {} }).dataset.ekOkunan || ''), taban = y.inputs.of_basis === 'initial'; a.id = 'pdUygula'; a.append(oge('span', 'edurum', T('ui.h.pd.uygula')));
  ok.forEach(k => { const o = ayni(k, y, m), b = dugme(o ? TF('ui.h.pd.motorda', { ad: ad(k) }) : ad(k), () => uygula(k, y)); b.dataset.uygula = k; b.disabled = !okur || !taban || o; a.append(b); });
  if (!taban) a.append(oge('span', 'edurum', T('ui.h.pd.uygulaTaban'))); return a;
}

function ciz(c, y, m, B, dosya) {
  c.replaceChildren(); const M = y.motor_port, ok = SIRA.filter(k => y.layouts[k] && y.layouts[k].status === 'ok'), g = k => y.layouts[k].grain_geometry, cok = ok.filter(k => k !== 'single_circular').sort((a, b) => g(a).length_mm - g(b).length_mm), e = cok[0], fr = y.layouts, dis = y.flux_assessment || {};
  if (e) B.hukum('bilgi', TF('ui.h.pd.hukum', { ad: ad(e), l: nf(g(e).length_mm, 0), m: nf(M.length_mm, 0) }), TF('ui.h.pd.hukumAlt', { a: nf(M.outer_diameter_mm, 0), b: nf(g(e).outer_diameter_mm, 0), p: nf(g(e).residual_fuel_fraction * 100, 0), q: nf((M.residual_fuel_fraction || 0) * 100, 0) })); else B.hukum('uyari', T('ui.h.pd.hukumYok'), '');
  const f = oge('figure'); f.id = 'pdKesit'; c.append(f); kesitler(f, y); c.append(kiyas(y));
  const uy = [], om = M.same_model || {}; if (/^fails/.test(om.web_verdict || '')) uy.push({ metin: `${ad('motor')}: ${T('ui.h.tg.w.web_strength_not_shown')}` }); if (ok.some(k => k !== 'single_circular' && g(k).web_structural.status === 'not_evaluated')) uy.push({ metin: TF('ui.h.ad.yok.kaynak', { y: String(y.inputs.fuel).toUpperCase() }) }); SIRA.filter(k => fr[k]).forEach(k => { const d = fr[k]; if (d.status !== 'ok') { uy.push({ metin: `${ad(k)}: ${ret(d)}` }); return; } g(k).warnings.forEach(w => { const a = 'ui.h.tg.w.' + w.code, p = w.params || {}; if (window.I18N.has(a)) uy.push({ metin: `${ad(k)}: ${TF(a, { v: nf(p.mass_kg != null ? p.mass_kg : p.l_over_d, 2), s: nf(p.l_over_d_max, 1) })}` }); }); });
  if (dis.status && dis.status !== 'ok') uy.push({ metin: dis.status === 'extrapolated' ? TF('ui.h.pd.akiDis', { a: nf(dis.band_kg_m2_s[0], 0), b: nf(dis.band_kg_m2_s[1], 0) }) : T('ui.h.pd.akiBant') }); if (y.c_star_status !== 'ok') uy.push({ metin: T('ui.h.pd.cstar') }); const ul = uyariListesi(uy); if (ul) c.append(ul);
  const yt = yuruyus(y); if (yt) c.append(oge('h3', '', T('ui.h.pd.y.bas')), yt, not(T('ui.h.pd.y.not')));
  const kt = ok.filter(k => fr[k].tail.duration_s > 0); if (kt.length) c.append(not(T('ui.h.pd.kuyruk'), kt.map(k => `${ad(k)} ${nf(fr[k].tail.duration_s, 1)} s`).join(', ') + '.'));
  const a = oge('div', 'eson'); a.append(oge('span', 'edurum', T('ui.h.pd.step'))); ok.forEach(k => { const b = dugme(ad(k), () => dosya(k)); b.dataset.step = k; a.append(b); }); c.append(a);
  c.append(uygulaSatiri(y, m, ok));
  c.append(not(T(y.inputs.of_basis === 'initial' ? 'ui.h.pd.not0' : 'ui.h.pd.not1'), T('ui.h.pd.sinir')));
}

export function kur(kap, m, B) {
  onDolu(m);
  const F = formSeridi(['ring', 'slice', 'center', 'fillet', 'web', 'basis'].map(alan), T('ui.h.pd.kos')), c = oge('div', 'esonuc'); izle(F.f); kap.append(F.f, c);
  const I = bagla(m, F, 'ports', () => ({ shapes: Object.fromEntries(SIRA.map(s => [s, olculer(s)])), residual_web_mm: sayi('web'), of_basis: AYAR.basis }), y => SON.set(m.y, y), y => ciz(c, y, m, B, dosya));
  /* STEP, ekrandaki sonucun girdileriyle: sonradan değişen form alanı karışmaz */
  const dosya = k => { const y = SON.get(m.y), o = y.layouts[k].grain_geometry.shape_parameters; I.calis('step', Object.assign({ shape: k, residual_web_mm: y.inputs.residual_web_mm, of_basis: y.inputs.of_basis }, Object.fromEntries(Object.entries(o).map(([a, v]) => a.endsWith('_m') ? [a.slice(0, -2) + '_mm', +(v * 1000).toPrecision(12)] : [a, v]))), async q => { const r = await fetch(q.dosya); if (r.ok) window.triggerBlobDownload(await r.blob(), `${B.motorAdi()}_${q.file_name}`); }); };
  if (SON.has(m.y)) ciz(c, SON.get(m.y), m, B, dosya); else B.hukum('bilgi', T('ui.h.pd.bas'), T('ui.h.pd.alt')); return I.cik;
}
