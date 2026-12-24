/* Hibrit motor girdi formu.
   Alan düğümleri /hybrid sayfasının kendisinden gelir (hrma/ui_hibrit.py
   form_html) ve burada yalnız gruplara taşınıp yeniden biçimlenir: kimlik,
   nitelik, seçenek ve olay bağları aynı kalır. Kurallar da eski sayfanın
   kendi işlevleridir (form_kurallari.js); burada ikinci kopyası yoktur. */
import { $, $$, T, TF, nf, nfs, say, esc, IK, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { otomatikKutu } from '../sayi_kutusu.js';

/* Grup → alanlar. Dizi içindeki nesne: eski sayfanın iki kipli sekmesi
   (kapsayıcının kimliği ve "active" sınıfı istek gövdesini belirler). */
export const TASLAK = [
  ['itici', ['oxidizer_type', 'fuel_type', 'of_ratio', 'oxidizer_phase', 'oxidizer_temp', 'oxidizer_density', 'oxidizer_viscosity', 'fuel_density', 'regression_a', 'regression_n']],
  ['tasarim', [{ ad: 'tasarim', sec: 'switchDesignTab', kap: { thrust_time: 'thrust_time_design', total_impulse: 'total_impulse_design' } }, 'thrust', 'burn_time', 'total_impulse', 'thrust_impulse', 'burn_time_impulse', 'chamber_pressure', 'combustion_efficiency']],
  ['ortam', [{ ad: 'ortam', sec: 'switchEnvironmentTab', kap: { single: 'single_env', profile: 'profile_env' } }, 'single_altitude', 'single_pressure', 'alt_start', 'alt_end', 'alt_points']],
  ['besleme', ['tank_pressure_source', 'tank_pressure', 'max_tank_temperature_k', 'tank_head_type', 'feed_line_length_m', 'feed_line_inner_diameter_mm', 'feed_line_wall_thickness_mm', 'valve_closure_time_ms']],
  ['enjektor', ['injector_type', 'dynamic_params', 'discharge_coefficient', 'pressure_drop_percent', 'n_holes_override', 'hole_pattern', 'injector_material']],
  ['tane', ['mass_flux_chamber', 'initial_port_diameter', 'port_count', 'residual_web_thickness']],
  ['oda', ['l_star', 'chamber_diameter_input', 'chamber_length_override', 'chamber_material', 'wall_thickness', 'safety_factor', 'closure_bolt_count', 'ignition_window_s', 'cooling_channels', 'ambient_temp']],
  ['nozul', ['expansion_ratio', 'nozzle_type', 'nozzle_material', 'combustion_type', 'contraction_ratio']],
  ['arac', ['calculate_trajectory', 'airframe_mass', 'payload_mass', 'final_mass', 'initial_mass', 'reference_area', 'drag_coefficient', 'launch_altitude', 'launch_angle', 'wind_speed', 'wind_direction', 'parachute_area', 'parachute_cd', 'parachute_deploy_delay', 'traj_alt_start', 'traj_alt_end', 'traj_points']],
  ['kimlik', ['motor_name', 'motor_description']]
];
/* Eski sayfada olmayan yeni girdiler (karar: KARARLAR.md, 22 Ara). Çözücünün
   okuduğu ad sunucudan gelir (hrma/ui_hibrit.py EK_ALANLAR, data-ek-okunan);
   okunmayan alan isteğe girmez ve altında bunu söyler. */
const SEKIL = { single_circular: [], circular_ring: ['grain_count', 'grain_center_port_ratio'], wagon_wheel: ['grain_count', 'grain_center_port_ratio', 'grain_fillet_radius_mm'], double_d: ['grain_fillet_radius_mm'], star: ['grain_points', 'grain_valley_ratio', 'grain_fillet_radius_mm'] };
export const EK_ALAN = [
  ['tane', [['grain_shape', '', Object.keys(SEKIL)], ['grain_count', ''], ['grain_center_port_ratio', ''], ['grain_points', ''], ['grain_valley_ratio', ''], ['grain_fillet_radius_mm', 'mm']]]
];
const okunan = () => { const e = document.getElementById('eskiForm'); return ((e && e.dataset.ekOkunan) || '').split(' ').filter(Boolean); };
const el = id => document.getElementById(id);
const degisti = () => document.dispatchEvent(new CustomEvent('ui:form-degisti'));

/* ---------- ad ve birim: eski etiketin kendisinden ---------- */
const BIRIM = /[,\s(](N⋅s|N·s|kg\/m³|kg\/m²⋅s|Pa·s|m\/s|mm²|m²|m2|mm|kg|bar|K|N|s|m|%|derece|degrees|deg)\)\s*$/;
const KISA = { derece: '°', degrees: '°', deg: '°', m2: 'm²', 'N⋅s': 'N·s', 'kg/m²⋅s': 'kg/m²s' };
const etiketi = g => { const l = $('label', g); return l && (l.querySelector('[data-i18n]:not(.unit):not(.tooltip-text)') || $('span', l)); };
function adBirim(g) {
  const id = g.dataset.al, e = etiketi(g), tam = e ? e.textContent.replace(/\s+/g, ' ').trim() : id, u = $('.unit', $('label', g) || g);
  let b = '', m = BIRIM.exec(tam); if (m) b = m[1]; else if (u) { m = /^\s*\(?(%|mm|m|K)\)?\s*$/.exec(u.textContent); if (m) b = m[1]; }
  const kisa = window.I18N.has('ui.ha.' + id) ? T('ui.ha.' + id) : tam.replace(/\s*\(([^)]*)\)\s*$/, (t, ic) => BIRIM.test(' ' + ic + ')') ? '' : t);
  return { ad: kisa, tam, birim: KISA[b] || b };
}
export const alanAdi = id => { const g = el(id) && el(id).closest('.al'); return g ? adBirim(g).ad : id; };
export const alanBirimi = id => { const g = el(id) && el(id).closest('.al'); return g ? adBirim(g).birim : ''; };

/* ---------- bir form-group düğümünü satıra çevir ---------- */
function satir(g) {
  const e = $('input,select,textarea', g); if (!e || !e.id) return null; if (g.dataset.al) return g;
  g.dataset.al = e.id; g.className = 'al form-group'; g.removeAttribute('style'); e.removeAttribute('style');
  let l = $('label', g); if (!l) { l = document.createElement('label'); g.prepend(l); } l.htmlFor = e.id; l.removeAttribute('style');
  if (l.dataset.i18n) { const q = document.createElement('span'); q.dataset.i18n = l.dataset.i18n; q.append(...l.childNodes); l.removeAttribute('data-i18n'); l.append(q); }
  const ad = document.createElement('span'); ad.className = 'kad'; l.append(ad);
  if (e.type === 'checkbox') { g.classList.add('onay'); g.prepend(l); l.prepend(e); }
  else { const k = document.createElement('span'); k.className = 'k'; const i = document.createElement('i'); k.append(e, i); l.after(k); if (e.tagName !== 'INPUT' || e.type === 'text') g.classList.add('tam'); }
  metinYaz(g); return g;
}
/* görünen metinler: kısa ad, birim, ipucu (tam ad + eski sayfanın ipucu ve yardım satırı) */
function metinYaz(g) {
  const { ad, tam, birim } = adBirim(g), l = $('label', g), ip = $('.tooltip-text', g), yar = $$('.help-text[data-i18n]:not([id])', g).map(x => x.textContent.trim());
  $('.kad', l).textContent = ad; l.title = [tam !== ad ? tam : '', ip ? ip.textContent.replace(/\s+/g, ' ').trim() : '', ...yar].filter(Boolean).join('\n\n');
  const i = $('.k i', g); if (i) i.textContent = birim;
  const e = $('input', g); if (e && /^\d+(\.\d+)?$/.test(e.placeholder)) e.placeholder = nfs(+e.placeholder); else if (e && e.placeholder && e.type !== 'text') { const b = /auto|otomatik|varsay|default|sized|boyut|çöz|solve|empty|boş/i.test(e.placeholder); if (e.placeholder.length > 12) { e.dataset.yer = e.placeholder; e.title = e.placeholder; } if (b || e.dataset.yer) e.placeholder = T('ui.h.otomatik'); }
}

/* Oksitleyici özellikleri art arda istenince yanıtlar karışık sırada dönebilir ve eski sıcaklığın
   yoğunluğu alanda kalır (eski sayfada ölçüldü). İstekler bu ekranda sırayla gider: son istek son yazar. */
(() => { const f = window.fetch.bind(window); let son = Promise.resolve(); window.fetch = (u, s) => { if (typeof u !== 'string' || !u.includes('/api/oxidizer-properties')) return f(u, s); const y = son.then(() => f(u, s)); son = y.catch(() => {}); return y; }; })();

export function formKur(kap, acik = 'tasarim') {
  const eski = el('eskiForm'), gorulen = new Set();
  kap.replaceChildren(...TASLAK.map(([k, l]) => {
    const d = document.createElement('div'); d.className = 'gr'; const b = document.createElement('button'); b.type = 'button'; b.dataset.gr = k; b.setAttribute('aria-expanded', k === acik);
    b.innerHTML = IK.ac + `<span data-i18n="ui.hg.${k}">${esc(T('ui.hg.' + k))}</span><em></em>`; const c = document.createElement('div'); c.className = 'ic'; c.hidden = k !== acik;
    /* uçuş alanları eski sayfadaki kapta durur: kutu kapanınca hesaba girmeyen alanlar gizlenir (toggleTrajectoryParams) */
    const tp = k === 'arac' ? $('#trajectory_params', eski) : null; if (tp) { const g = $$('.form-group', tp); tp.replaceChildren(...g); }
    let kapsar = null; l.forEach(a => {
      if (typeof a === 'object') { kapsar = kipKur(a, c, eski); return; }
      if (a === 'dynamic_params') { const q = el(a) || $('#' + a, eski); q.classList.add('dizi'); c.append(q); gorulen.add(a); return; }
      const e = $('#' + a, eski) || $('#' + a, c), g = e && e.closest('.form-group'); if (!g) return; const ku = kapsar && Object.values(kapsar).find(x => x.contains(g)); satir(g); if (!ku) (tp && a !== 'calculate_trajectory' ? tp : c).append(g); gorulen.add(a);
    }); if (tp) c.append(tp); d.append(b, c); return d;
  }));
  /* eski sayfaya sonradan eklenen, burada adı olmayan alan gizlenmez */
  const kalan = $$('.form-group', eski).map(satir).filter(Boolean); if (kalan.length) { const d = document.createElement('div'); d.className = 'gr'; d.innerHTML = `<button type="button" data-gr="diger" aria-expanded="false">${IK.ac}<span data-i18n="ui.g.diger">${esc(T('ui.g.diger'))}</span><em></em></button><div class="ic" hidden></div>`; $('.ic', d).append(...kalan); kap.append(d); }
  /* veri kaynağı satırları ve port zarfı beyanı alanlarının altında okunur */
  [['oxidizer_data_source', 'itici'], ['fuel_data_source', 'itici'], ['grainEnvelopeDecl', 'tane'], ['designConfigSuggestionNote', 'oda']].forEach(([id, k]) => { const e = $('#' + id, eski); if (!e) return; const c = $(`[data-gr=${k}]`, kap).nextElementSibling; e.classList.add('kunyes'); if (id === 'grainEnvelopeDecl') { c.append(e); return; } let d = $('details.kunyed', c); if (!d) { d = document.createElement('details'); d.className = 'mozel kunyed'; const s = document.createElement('summary'), a = k === 'itici' ? 'ui.h.veriKaynagi' : 'ui.h.gonderimKurali'; s.dataset.i18n = a; s.textContent = T(a); d.append(s); c.append(d); } d.append(e); });
  $$('.hrma-mat-props', kap).forEach(e => { const d = document.createElement('details'), s = document.createElement('summary'); d.className = 'mozel'; s.dataset.i18n = 'ui.h.ozellikler'; s.textContent = T('ui.h.ozellikler'); e.before(d); d.append(s, e); });
  /* eski sayfa bazı notları girdinin hemen yanına ekler; değer kutusunun içinden satırın altına alınır */
  new MutationObserver(() => $$('.al .k>:not(input):not(select):not(textarea):not(i)', kap).forEach(n => n.closest('.al').append(n))).observe(kap, { childList: true, subtree: true });
  /* en iyi O/F: eski sayfanın düğmesi ve ucu; sonuç satırı ve alan özeti birlikte yenilenir */
  const eb = $('[onclick^=findOptimumOF]', kap), es = $('#optimum_of_result', kap); if (eb && es) { eb.dataset.i18n = 'ui.h.enIyiBul'; eb.type = 'button'; const g = eb.closest('.al'); [eb, es].forEach(n => g.append(n)); new MutationObserver(() => { ozetYaz(); degisti(); }).observe(es, { childList: true }); }
  ekKur(kap); kunyeDuz(kap); ofEgrisi(kap); irtifaOnizleme(kap);
  const dp = el('dynamic_params'), dizi = () => { $$('.form-group', dp).forEach(satir); sigdir(); }; new MutationObserver(dizi).observe(dp, { childList: true, subtree: true }); dizi();
  kap.addEventListener('click', e => { const b = e.target.closest('[data-gr]'); if (b) grupAc(b.dataset.gr, b.getAttribute('aria-expanded') !== 'true', kap); });
  kap.addEventListener('input', ozetYaz); kap.addEventListener('change', ozetYaz); ozetYaz();
}
/* malzeme künyesi arayüz dilindedir, yayın adları özgündür (I18N.serverText).
   Karşılığı olmayan künye kapalı bölümde özgün kalır, dili işaretlenir.
   İngilizce metindeki HRMA modül adları okunur adla yazılır. */
const KUNYE = [[/prior heat_transfer_analysis table/g, 'HRMA wall heat transfer table'], [/prior safety_analysis constants/g, 'the earlier HRMA safety constants'], [/thermal_protection\.py RADIATION_EXTENSION_MATERIALS/g, 'the HRMA table of radiation-cooled extensions']];
const kunyeDuz = kap => $$('.hrma-mat-props', kap).forEach(k => { const f = () => { const w = document.createTreeWalker(k, NodeFilter.SHOW_TEXT), l = []; while (w.nextNode()) l.push(w.currentNode); l.forEach(n => { const t = KUNYE.reduce((a, [r, v]) => a.replace(r, v), n.data); if (t !== n.data) n.data = t; }); $$('details', k).forEach(d => { const n = d.lastChild; if (n && n.nodeType === 3) { const s = document.createElement('span'); s.lang = 'en'; s.textContent = n.data; n.replaceWith(s); } }); }; f(); new MutationObserver(f).observe(k, { childList: true, subtree: true }); });
/* yeni girdiler: eski satır düzeninde, kendi gruplarının altında */
function ekKur(kap) {
  const ok = okunan(); EK_ALAN.forEach(([k, l]) => {
    const c = $(`[data-gr=${k}]`, kap).nextElementSibling, kaynak = [...c.children].findIndex(e => e.matches('.kunyes,.kunyed')), once = kaynak < 0 ? null : c.children[kaynak], koy = e => c.insertBefore(e, once), kor = l.map(a => a[0]).filter(a => !ok.includes(a));
    l.forEach(([id, birim, sec]) => { const g = document.createElement('div'); g.className = 'al form-group ekal' + (sec ? ' tam' : ''); g.dataset.ek = id; g.innerHTML = `<label for="${id}"><span class="kad" data-i18n="ui.ha.${id}">${esc(T('ui.ha.' + id))}</span></label><span class="k">${sec ? `<select id="${id}">${sec.map(v => `<option value="${v}" data-i18n="ui.h.tg.s.${v}">${esc(T('ui.h.tg.s.' + v))}</option>`).join('')}</select>` : `<input type="number" id="${id}" step="any" min="0" placeholder="">`}<i>${esc(birim)}</i></span>`; koy(g); });
    if (kor.length) { const n = document.createElement('p'); n.className = 'eknot'; n.dataset.kor = kor.join(' '); koy(n); } });
  ekNot();
  sekilGorun(); el('grain_shape').addEventListener('change', sekilGorun); }
/* okunmayan alanların adı koddan gelir: çözücü alanı okumaya başlayınca not kendiliğinden kısalır */
const ekNot = () => $$('.eknot').forEach(n => { const k = n.dataset.kor.split(' '), sekil = k.includes('grain_shape'), ek = k.find(a => window.I18N.has('ui.h.ekNot.' + a)); n.textContent = [TF('ui.h.ekNot', { ad: (sekil ? ['grain_shape'] : k).map(a => T('ui.ha.' + a)).join(', ') }), ek ? T('ui.h.ekNot.' + ek) : ''].filter(Boolean).join(' '); });
export function sekilGorun() { const v = el('grain_shape').value, a = SEKIL[v] || []; [...new Set(Object.values(SEKIL).flat())].forEach(id => { el(id).closest('.al').hidden = !a.includes(id); }); sigdir(); }
/* çözücünün okuduğu yeni alanlar, yalnız doluysa gövdeye girer: boş form eski sayfanın gövdesiyle bit aynıdır */
function ekGovde(g) { okunan().forEach(id => { const e = el(id); if (!e || e.closest('.al').hidden || String(e.value).trim() === '' || (id === 'grain_shape' && e.value === 'single_circular')) return; g[id] = e.tagName === 'SELECT' ? e.value : parseFloat(e.value); }); return g; }

/* O/F araması: yanıtın bütün noktaları, tasarım O/F'si ve bulunan en iyi (findOptimumOF'un kendi yanıtı) */
export let ofYaniti = null;
function ofEgrisi(kap) {
  const s = $('#optimum_of_result', kap); if (!s) return; const f = document.createElement('figure'), g = document.createElement('div'), o = document.createElement('div'); f.className = 'mini'; f.id = 'ofEgri'; f.hidden = true; o.className = 'oku'; f.append(g, o); s.after(f);
  const ciz = () => { const y = ofYaniti, c = y && y.performance_curve; f.hidden = !(c && Array.isArray(c.of_ratios) && c.of_ratios.length > 1); if (f.hidden) return; const x = c.of_ratios, v = c.isp_values.map(q => say(q) ? q : null), ei = [y.optimum_of_ratio, y.optimum_of, c.optimum_of].find(say); grafik(g, { x, y: v, xl: 'O/F', yl: T('ui.h.ispKur'), h: 178, renk: '#ffa63d', pad: { t: 24, b: 40, l: 44, r: 10 }, okuEl: o, ref: say(ei) ? [{ x: ei, ad: nf(ei, 2) }] : [], oku: i => `O/F ${nf(x[i], 2)}  ${nf(v[i], 1)} <span>s</span>` }); };
  document.addEventListener('hibrit:of-egrisi', e => { ofYaniti = e.detail; ciz(); }); window.I18N.onChange(() => setTimeout(ciz, 0)); ['oxidizer_type', 'fuel_type', 'chamber_pressure'].forEach(i => el(i) && el(i).addEventListener('change', () => { ofYaniti = null; ciz(); })); }
/* irtifa profili önizlemesi: eski sayfanın noktaları ve ISA işlevi (previewAltProfile, altitudeToPressure) */
export function profilNoktalari() { const [a, b, n] = ['alt_start', 'alt_end', 'alt_points'].map(i => parseFloat(el(i).value)), N = Math.trunc(n); if (![a, b, n].every(isFinite) || N < 2 || N > 500) return null; const x = Array.from({ length: N }, (_, i) => a + (b - a) * i / (N - 1)); return { x, y: x.map(v => window.altitudeToPressure(v)) }; }
function irtifaOnizleme(kap) {
  const c = $('#profile_env', kap); if (!c) return; const f = document.createElement('figure'), g = document.createElement('div'), o = document.createElement('div'); f.className = 'mini'; f.id = 'irtifaOn'; o.className = 'oku'; f.append(g, o); c.append(f);
  const ciz = () => { const p = profilNoktalari(); f.hidden = !p || p.x[0] === p.x[p.x.length - 1]; if (!f.hidden) grafik(g, { x: p.x.map(v => v / 1000), y: p.y, xl: T('ui.s.irtifa'), yl: T('ui.h.ortamBar'), h: 168, renk: '#4fdcf0', pad: { t: 24, b: 40, l: 44, r: 10 }, okuEl: o, oku: i => `${nf(p.x[i], 0)} <span>m</span>  ${nf(p.y[i], 4)} <span>bar</span>` }); }; ciz(); ['alt_start', 'alt_end', 'alt_points'].forEach(i => el(i).addEventListener('input', ciz)); document.addEventListener('ui:form-degisti', ciz); window.I18N.onChange(() => setTimeout(ciz, 0)); }
/* iki kipli sekme: eski sayfanın kapsayıcı düğümü aynen taşınır */
function kipKur(a, c, eski) {
  const h = document.createElement('div'); h.className = 'kip'; h.dataset.kip = a.ad; const s = Object.keys(a.kap), etk = () => hap(Object.fromEntries(s.map(k => [k, T(`ui.h.kip.${k}`)])), s.find(k => el(a.kap[k]) && el(a.kap[k]).classList.contains('active')) || s[0], T('ui.h.kip.' + a.ad)); c.append(h);
  const o = {}; s.forEach(k => { o[k] = $('#' + a.kap[k], eski); $$('.form-group', o[k]).filter(g => !$('input,select', g)).forEach(g => g.remove()); $$('[style]', o[k]).forEach(x => { if (!x.closest('.form-group')) x.removeAttribute('style'); }); const st = $('[data-i18n="adv.txt.calculatedTotalImpulse"]', o[k]); if (st) st.dataset.i18n = 'ui.ha.total_impulse'; c.append(o[k]); });
  h.yaz = () => { h.innerHTML = etk(); hapBagla(h.firstChild, k => { window[a.sec](k); h.yaz(); degisti(); }); }; h.yaz(); return o;
}
export function kipYaz() { $$('.kip').forEach(h => h.yaz()); }
export function grupAc(k, ac = true, kap = document) { $$('[data-gr]', kap).forEach(x => { const o = x.dataset.gr === k && ac; x.setAttribute('aria-expanded', o); x.nextElementSibling.hidden = !o; }); sigdir(); }
export function alanaGit(id) { const e = el(id), g = e && e.closest('.gr'); if (!g) return; grupAc($('[data-gr]', g).dataset.gr); e.scrollIntoView({ block: 'center' }); e.focus({ preventScroll: true }); }

/* ---------- grup özetleri ---------- */
const secili = id => { const e = el(id); return e && e.selectedOptions && e.selectedOptions[0] ? e.selectedOptions[0].textContent.trim() : ''; }, deger = id => { const e = el(id); return e && String(e.value).trim() !== '' && isFinite(+e.value) ? +e.value : null; };
/* Sayı kutuda kesilmez: sığmayan değer + birim geniş kutu alır (13 px mono ≈ 7,9 px/karakter) */
function sigdir() { $$('.al .k input').forEach(e => { const b = ($('i', e.parentNode).textContent || '').length; e.closest('.al').classList.toggle('gen', b > 5 || Math.max(e.value.length, e.value ? 0 : e.placeholder.length) * 7.9 + 17 + (b ? b * 7.3 + 7 : 0) > 92); const g = e.closest('.al'), w = g.clientWidth, soz = Math.max(...$('.kad', g).textContent.split(' ').map(x => x.length)) * 7.1; g.classList.toggle('uzun', e.value.length * 7.9 + 17 + (b ? b * 7.3 + 7 : 0) > 132 || w > 0 && soz > w - (g.classList.contains('gen') ? 142 : 106)); }); }
/* 'Azot Protoksit (N2O)' → N2O, 'HTPB (hidroksil …)' → HTPB */
export const kisaAd = s => /^[A-Z0-9]{2,7}(?= |$)/.test(s) ? s.split(' ')[0] : (/\(([^)]+)\)/.exec(s) || [0, s.split(/[ –-]/)[0]])[1];
/* Hesabın okumadığı ön değerler: akı ve port çapında 0 "otomatik" demektir; dokunulmamış cidar kalınlığı gövdeye konmaz, kalınlığı HRMA seçer (form_kurallari tasarimKaynagi) */
const OTO = { mass_flux_chamber: (e, v) => +v === 0, initial_port_diameter: (e, v) => +v === 0, wall_thickness: e => !['user', 'project_file'].includes(e.dataset.hrmaSource) };
export function ozetYaz() {
  sigdir(); for (const id in OTO) otomatikKutu(id, OTO[id], () => T('ui.h.otomatik')); const kisa = kisaAd, e = (id, d, b) => { const v = deger(id); return v == null ? '' : nf(v, v % 1 ? d : 0) + b; }, imp = el('total_impulse_design') && el('total_impulse_design').classList.contains('active');
  const v = { itici: `${kisa(secili('oxidizer_type'))}/${kisa(secili('fuel_type'))}`, tasarim: imp ? e('total_impulse', 0, ' N·s') : e('thrust', 0, ' N'), ortam: el('profile_env') && el('profile_env').classList.contains('active') ? T('ui.h.kip.profile') : e('single_pressure', 3, ' bar'), besleme: secili('tank_pressure_source').split(/[:(]/)[0], enjektor: secili('injector_type').split(' (')[0], tane: deger('initial_port_diameter') ? 'Ø' + e('initial_port_diameter', 2, ' mm') : deger('mass_flux_chamber') ? e('mass_flux_chamber', 0, ' kg/m²s') : T('ui.h.otomatik'), oda: secili('chamber_material').split(' (')[0], nozul: deger('expansion_ratio') ? 'ε ' + e('expansion_ratio', 1, '') : T('ui.h.otomatik'), arac: e('final_mass', 1, ' kg') + (deger('final_mass') != null && !deger('airframe_mass') && !(el('final_mass').dataset.eskiToplam) ? ', ' + T('ui.h.yalnizMotor') : ''), kimlik: (el('motor_name') || {}).value || '' };
  $$('[data-gr]').forEach(b => { const m = $('em', b); m.textContent = v[b.dataset.gr] || ''; m.title = m.textContent; });
}
export function dilDegisti() { kipYaz(); $$('.ekal [data-i18n]').forEach(e => { e.textContent = T(e.dataset.i18n); }); ekNot(); $$('.al[data-al]').forEach(g => { const e = $('input', g); if (e && e.dataset.i18nPlaceholder) { e.placeholder = T(e.dataset.i18nPlaceholder, e.dataset.yer || ''); delete e.dataset.yer; } metinYaz(g); }); ozetYaz(); }

/* ---------- istek gövdesi ve denetim: eski sayfanın işlevleri ---------- */
export const govde = () => ekGovde(window.getFormData());
/* Eski sayfanın iki istemci denetimi (app.js validateInputs, sayfanın validateFormData'sı).
   Bant denetimi yalnız ekranda duran alana bakar; kapalı gruplar o an açılır. */
export function denetle(g) {
  const k = $$('.ic[hidden]'); k.forEach(x => { x.hidden = false; }); try { const h = window.HibritKural.dogrula(g); if (h.length) return h; const s = window.validateFormData(g) || []; return s; } finally { k.forEach(x => { x.hidden = true; }); }
}
export function hataTemizle() { $$('.al.hatali').forEach(g => { g.classList.remove('hatali'); $('input,select,textarea', g).removeAttribute('aria-invalid'); }); $$('.hd-alan-hatali').forEach(e => { e.classList.remove('hd-alan-hatali'); e.removeAttribute('aria-invalid'); }); $$('small[data-ret]').forEach(e => e.remove()); }
export function hataYaz(id, metin) { const e = el(id), g = e && e.closest('.al'); if (!g) return false; g.classList.add('hatali'); e.setAttribute('aria-invalid', 'true'); if (metin) { const n = document.createElement('small'); n.dataset.ret = ''; n.textContent = metin; g.append(n); } return true; }

/* ---------- proje alanları ve "Geri al" ---------- */
const OGE = '.sol input[id],.sol select[id],.sol textarea[id]', KIP = ['thrust_time_design', 'total_impulse_design', 'single_env', 'profile_env'];
export const anlik = () => ({ alan: $$(OGE).map(e => [e.id, e.type === 'checkbox' ? e.checked : e.value, Object.assign({}, e.dataset)]), kip: KIP.map(k => el(k).classList.contains('active')), saha: window.pressureIsSiteSpecific });
export function anligaDon(a) {
  KIP.forEach((k, i) => el(k).classList.toggle('active', a.kip[i])); window.pressureIsSiteSpecific = a.saha; const tip = a.alan.find(x => x[0] === 'injector_type'); if (tip && el('injector_type').value !== tip[1]) { el('injector_type').value = tip[1]; window.updateInjectorParams(); $$('.form-group', el('dynamic_params')).forEach(satir); }
  a.alan.forEach(([id, v, ds]) => { const e = el(id); if (!e) return; if (e.type === 'checkbox') e.checked = v; else e.value = v; for (const k in e.dataset) if (!(k in ds)) delete e.dataset[k]; Object.assign(e.dataset, ds); });
  if (el('secondary_holes')) window.updatePintleHoleFields(); window.applyTankPressureMode(); window.refreshPressureModeLabels(); window.updateCalculatedImpulse(); sekilGorun(); kipYaz(); ozetYaz(); hataTemizle(); degisti();
}
