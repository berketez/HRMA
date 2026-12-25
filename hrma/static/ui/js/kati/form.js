/* Katı motor girdi formu.
   Alanın adı, birimi, aralığı, varsayılanı, seçenekleri ve ipucu /solid
   sayfasının üretilmiş HTML'inden gelir (hrma/ui_kati.py kati_form_semasi).
   Görünürlük, otomatik dolum, katalog ezme ve istek gövdesi kuralları
   solid.html'deki işlevlerin karşılığıdır; her bölümün başında adları yazar.
   Ayrışmayı tests/ui/test_ui_kati_govde.py yakalar: iki sayfanın gönderdiği
   gövde gerçek tarayıcıda bayt bayt karşılaştırılır. */
import { cevrilmis } from './parca.js';
import { $, $$, T, TF, nf, nfs, esc, IK, say } from '../cekirdek.js';
const R_UNIVERSAL = 8314.462618; /* J/(kmol·K); hrma/constants.py R_UNIVERSAL aynası (bekçi: tools/sabit_envanteri.py JS_AYNALARI) */

/* Hangi alan hangi başlıkta: yalnız görünüş kararı. */
export const TASLAK = [
  ['barut', ['propellant_type', 'propellant_name', 'density', 'heat_value', 'thermo_source', 'flame_temp', 'molecular_weight', 'gamma', 'char_velocity']],
  ['hiz', ['burn_rate_preset', 'burn_rate_a', 'burn_rate_n', 'initial_temp', 'erosive_k_source', 'erosive_k', 'erosive_m', 'temp_coeff_source', 'temp_coeff']],
  ['tane', ['grain_type', 'outer_diameter', 'core_diameter', 'grain_length', 'star_points', 'star_radius', 'fin_count', 'fin_width', 'fin_length', 'finned_length_fraction', 'slot_count', 'slot_width', 'slot_depth', 'wagon_hole_count', 'wagon_hole_diameter', 'wagon_pitch_diameter', 'grain_count', 'grain_gap', 'inhibit_front', 'inhibit_rear', 'inhibit_outer', 'grain_support', 'web_thickness']],
  ['nozul', ['chamber_pressure', 'fixed_throat_diameter_mm', 'fixed_expansion_ratio', 'nozzle_material', 'convergent_angle', 'divergent_angle', 'erosion_factor', 'throat_diameter', 'exit_diameter', 'expansion_ratio']],
  ['kasa', ['case_material', 'yield_strength_source', 'yield_strength', 'safety_factor', 'case_thickness', 'chamber_diameter', 'chamber_volume', 'insulation_thickness', 'liner_thickness', 'liner_density', 'closure_type', 'closure_bolt_count', 'closure_bolt_size', 'closure_bolt_class', 'aft_closure_joint']],
  ['verim', ['combustion_efficiency', 'nozzle_efficiency', 'cf_efficiency', 'kinetic_efficiency', 'overall_efficiency', 'discharge_coeff', 'two_phase_loss', 'divergence_loss']],
  ['ortam', ['test_altitude', 'atm_pressure', 'ambient_temp', 'humidity', 'wind_speed', 'igniter_pressure_fraction', 'ignition_delay']],
  ['kutle', ['propellant_mass', 'case_mass', 'nozzle_mass', 'closure_mass', 'insulation_mass', 'liner_mass', 'avionics_mass', 'dry_mass', 'wet_mass']],
  ['olcum', ['pressure_sensor_range', 'load_cell_capacity', 'sampling_freq', 'filter_cutoff', 'data_collection_time', 'calibration_factor', 'uncertainty_level']]
];

let SEMA = null;
let geriYukleme = false;                 // solidProjectRestoring()
const katalogDegerleri = {};             // _catalogValues
let katalogBarutlari = [];               // _propellantRows
let katalogMalzemeleri = [];             // _materialRows
let eskiProjeNotlari = [];               // _solidLegacyNotes
let hizSirasi = 0;                       // _burnRatePresetSeq
let sonSonuc = null;                     // yerinde geri besleme için son yanıt
let sakliBasinc = null;                  // syncAmbientPressureInterlock.kullaniciDegeri
let sakliOda = null;                     // boğaz girilince boşalan oda basıncı kutusunun değeri
let bantGizli = false;                   // katalog ezme bandı kapatıldı

const el = id => document.getElementById(id);
const deger = id => { const e = el(id); return e ? e.value : ''; };
const olay = (id, tur, f) => { const e = el(id); if (e) e.addEventListener(tur, f); };
const degisti = () => document.dispatchEvent(new CustomEvent('ui:form-degisti'));

/* ---------- alan adı, birim, ipucu ---------- */
const kisaAnahtar = id => ['ui.kt.a.' + id, 'ui.a.' + id].find(k => window.I18N.has(k)) || null;
const semaAlani = id => SEMA.alanlar.find(a => a.alan === id);
const tamAd = a => a.etiket ? T(a.etiket.anahtar, a.etiket.metin) : a.alan;
export const alanAdi = id => { const a = SEMA && semaAlani(id), k = kisaAnahtar(id); return k ? T(k) : a ? tamAd(a) : id; };
/* Birimin aynısı parantezsiz; nozul çaplarında eski sayfanın "(auto-filled …)" notu birim değildir. */
const CIKTI_BIRIMI = { throat_diameter: 'mm', exit_diameter: 'mm', expansion_ratio: '' };
export const alanBirimi = id => {
  if (id in CIKTI_BIRIMI) return CIKTI_BIRIMI[id];
  const a = SEMA && semaAlani(id);
  return a && a.birim && a.oge === 'input' ? a.birim.metin.replace(/^\(|\)$/g, '') : '';
};
function ipucu(a) {
  const tam = tamAd(a);
  return [tam !== alanAdi(a.alan) ? tam : '', a.nitelik.placeholder ? T(a.nitelik['data-i18n-placeholder'], a.nitelik.placeholder) : '', a.ipucu ? T(a.ipucu.anahtar, a.ipucu.metin) : ''].filter(Boolean).join('\n\n');
}

/* ---------- kuruluş ---------- */
function denetimKur(a) {
  const e = document.createElement(a.oge);
  e.id = a.alan;
  for (const [n, v] of Object.entries(a.nitelik)) {
    if (n === 'placeholder' || n === 'data-i18n-placeholder') continue;
    if (n === 'checked') { e.defaultChecked = true; e.checked = true; continue; }
    e.setAttribute(n, v);
  }
  if (a.oge === 'select') {
    a.secenekler.forEach(s => {
      const o = document.createElement('option');
      o.value = s.value;
      if (s.metin && s.metin.anahtar) o.dataset.i18n = s.metin.anahtar;
      o.textContent = s.metin ? T(s.metin.anahtar, s.metin.metin) : s.value;
      if (s.selected) { o.defaultSelected = true; o.selected = true; }
      e.append(o);
    });
  } else e.autocomplete = 'off';
  return e;
}
function alanKur(a) {
  const g = document.createElement('div'), l = document.createElement('label'), s = document.createElement('span');
  g.className = 'al form-group';
  g.dataset.al = a.alan;
  if (a.kutu) g.dataset.kutu = a.kutu;
  l.htmlFor = a.alan;
  const k = kisaAnahtar(a.alan) || (a.etiket && a.etiket.anahtar);
  if (k) s.dataset.i18n = k;
  s.textContent = alanAdi(a.alan);
  l.append(s);
  l.title = ipucu(a);
  const e = denetimKur(a);
  if (a.nitelik.type === 'checkbox') { g.classList.add('isaret'); g.append(e, l); return g; }
  const kap = document.createElement('span');
  kap.className = 'k';
  kap.append(e);
  const b = alanBirimi(a.alan);
  if (b) { const i = document.createElement('i'); i.dataset.birim = a.alan; i.textContent = b; kap.append(i); }
  if (a.oge === 'select' || a.nitelik.type === 'text') g.classList.add('tam');
  g.append(l, kap);
  return g;
}

export function formKur(kap, sema, acik = 'tane') {
  SEMA = sema;
  const alan = new Map(sema.alanlar.map(a => [a.alan, a])), gorulen = new Set();
  const gruplar = TASLAK.map(([k, l]) => [k, l.filter(x => alan.has(x))]);
  gruplar.forEach(g => g[1].forEach(x => gorulen.add(x)));
  const kalan = sema.alanlar.map(a => a.alan).filter(x => !gorulen.has(x));
  if (kalan.length) gruplar.push(['diger', kalan]);
  kap.replaceChildren(...gruplar.map(([k, l]) => {
    const d = document.createElement('div'), b = document.createElement('button'), ic = document.createElement('div');
    d.className = 'gr'; b.type = 'button'; b.dataset.gr = k; b.setAttribute('aria-expanded', k === acik);
    b.innerHTML = IK.ac + `<span data-i18n="ui.kt.g.${k}">${esc(T('ui.kt.g.' + k))}</span><em></em>`;
    ic.className = 'ic'; ic.hidden = k !== acik; ic.append(...l.map(x => alanKur(alan.get(x))));
    d.append(b, ic);
    return d;
  }));
  kap.addEventListener('click', e => { const b = e.target.closest('[data-gr]'); if (b) grupAc(b.dataset.gr, b.getAttribute('aria-expanded') !== 'true'); });
  barutDugmesi();
  kurallariBagla();
  kap.addEventListener('input', ozetYaz);
  kap.addEventListener('change', ozetYaz);
  ozetYaz();
}
export function grupAc(k, ac = true) { $$('#form [data-gr]').forEach(x => { const o = x.dataset.gr === k && ac; x.setAttribute('aria-expanded', o); x.nextElementSibling.hidden = !o; }); }
export function alanaGit(id) {
  const e = el(id), g = e && e.closest('.gr');
  if (!g) return;
  grupAc($('[data-gr]', g).dataset.gr);
  e.scrollIntoView({ block: 'center' });
  e.focus({ preventScroll: true });
}
/* Form düğmeleri: iki katalog (pencere katalog.js'te) ve c* hesabı */
function barutDugmesi() {
  const ic = $('[data-gr=barut]').nextElementSibling, b = document.createElement('button');
  b.type = 'button'; b.className = 'dug katb'; b.id = 'barutKatalogu'; b.dataset.i18n = 'ui.kt.katalogAc'; b.textContent = T('ui.kt.katalogAc');
  ic.prepend(b);
  const m = b.cloneNode(true);
  m.id = 'malzemeKatalogu'; m.dataset.i18n = 'ui.kt.malzemeAc'; m.textContent = T('ui.kt.malzemeAc');
  $('[data-gr=kasa]').nextElementSibling.prepend(m);
  const c = b.cloneNode(true);
  c.id = 'cHesapla'; c.dataset.i18n = 'ui.kt.cHesapla'; c.textContent = T('ui.kt.cHesapla');
  el('char_velocity').closest('.al').after(c);
}

/* ---------- grup özetleri ---------- */
const sayiAl = id => { const v = String(deger(id)).trim(); return v !== '' && isFinite(+v) ? +v : null; };
export const secMetni = id => { const e = el(id), o = e && e.selectedOptions && e.selectedOptions[0]; return o ? o.textContent.trim() : ''; };
const kisalt = t => t.split(' (')[0].split(' - ')[0];
/* Sayı kutuda kesilemez: değer + birim dar kutuya sığmıyorsa geniş kutu */
const sigdir = () => $$('#form .al input[type=number]').forEach(e => { const b = alanBirimi(e.id).length; const g = e.value.length * 7.9 + 17 + (b ? b * 7.3 + 7 : 0); e.closest('.al').classList.toggle('gen', g <= 126 && (b > 5 || g > 96)); /* 128 px'e de sığmayan sayı (a = 0.0007876 ve uzun birimi) tam satır alır */ if (g > 126) e.closest('.al').classList.add('tam'); });
export function ozetYaz() {
  /* dar panelde sığmayan seçenek üç noktayla biter, tam adı ipucunda durur */
  $$('#form .al select').forEach(e => { e.title = e.selectedOptions[0] ? e.selectedOptions[0].textContent.trim() : ''; });
  const bos = v => v == null ? '' : v, n = sayiAl;
  const v = {
    barut: kisalt(secMetni('propellant_type')), hiz: n('burn_rate_n') != null ? 'n ' + nfs(n('burn_rate_n')) : '',
    tane: kisalt(secMetni('grain_type')), nozul: n('chamber_pressure') != null ? nfs(n('chamber_pressure')) + ' bar' : n('fixed_throat_diameter_mm') != null ? 'Ø ' + nfs(n('fixed_throat_diameter_mm')) + ' mm' : '',
    kasa: kisalt(secMetni('case_material')), verim: n('combustion_efficiency') != null ? 'ηc ' + nfs(n('combustion_efficiency')) : '',
    ortam: n('test_altitude') ? nfs(n('test_altitude')) + ' m' : n('atm_pressure') != null ? nfs(n('atm_pressure')) + ' kPa' : '',
    kutle: n('wet_mass') != null ? nf(n('wet_mass'), 2) + ' kg' : '', olcum: ''
  };
  $$('#form [data-gr]').forEach(b => { const e = $('em', b); e.textContent = bos(v[b.dataset.gr]); e.title = e.textContent; });
  sigdir();
}

/* ---------- alanın altındaki satır (metin olarak basılır) ---------- */
export function not(id, metin, tur = 'durum') {
  const g = el(id) && el(id).closest('.al');
  if (!g) return;
  let n = $(`small[data-${tur}]`, g);
  if (!metin) { if (n) n.remove(); return; }
  if (!n) { n = document.createElement('small'); n.setAttribute('data-' + tur, ''); g.append(n); }
  n.textContent = metin;
}

/* ---------- görünürlük (updateGrainPreview, syncBatesOnlyFields) ---------- */
const TIP_KUTUSU = { star: 'star_config', finocyl: 'finocyl_config', slotted: 'slotted_config', wagon_wheel: 'wagon_config' };
const YALNIZ_BATES = ['grain_count', 'grain_gap', 'inhibit_front', 'inhibit_rear', 'inhibit_outer'];
const batesMi = () => deger('grain_type') === 'bates';
export function gorunurluk() {
  const kutu = TIP_KUTUSU[deger('grain_type')] || null, bates = batesMi();
  $$('#form [data-kutu]').forEach(g => { g.style.display = g.dataset.kutu === kutu ? '' : 'none'; });
  /* uçtan yanan tanede delik yoktur: çekirdek çapı sonucu değiştirmez, alan kapanır */
  { const uctan = deger('grain_type') === 'end_burner', c = el('core_diameter'); c.disabled = uctan; c.closest('.al').classList.toggle('kapali', uctan); not('core_diameter', uctan ? T('ui.kt.deliksiz') : '', 'durum'); }
  YALNIZ_BATES.forEach(id => { el(id).disabled = !bates; el(id).closest('.al').classList.toggle('kapali', !bates); });
  not('grain_type', bates ? '' : T('solid.msg.bates_only_note'), 'durum');
}

/* ---------- barut kaydı (solidPropellantRecord, syncPropellantBasis) ---------- */
const ESLEME = [                         // PROPELLANT_FIELD_MAP
  { id: 'propellant_name', alan: 'name' }, { id: 'density', alan: 'density', d: 1 }, { id: 'flame_temp', alan: 'flame_temperature', d: 1 },
  { id: 'molecular_weight', alan: 'molecular_weight', d: 3 }, { id: 'gamma', alan: 'gamma', d: 4 }, { id: 'char_velocity', alan: 'c_star', d: 1 },
  { id: 'burn_rate_a', alan: 'burn_rate_a', d: 7 }, { id: 'burn_rate_n', alan: 'burn_rate_n', d: 4 }
];
const TERMO = ['flame_temp', 'molecular_weight', 'gamma', 'char_velocity'];
const KATALOGDAN = [...ESLEME.map(f => f.id), 'case_material', 'nozzle_material'];   // catalogManagedIds()
export const barutKaydi = k => (SEMA.kayit.barut.options || []).find(o => o.key === k) || null;
const katalogDegeri = (f, ham) => (typeof ham === 'number' && f.d !== undefined) ? Number(ham.toFixed(f.d)) : ham;
const bosMu = v => v === null || v === undefined || v === '';
const ezildi = id => { const e = el(id); return !!e && e.dataset.userOverride === 'true'; };
const ezmeyiSil = id => { const e = el(id); if (e) { delete e.dataset.userOverride; e.closest('.al').classList.remove('ezik'); } };
function ez(id) { const e = el(id); e.dataset.userOverride = 'true'; e.closest('.al').classList.add('ezik'); bantGizli = false; bantYaz(); }
export function barutDayanagi(r) {       // propellantBasisText
  if (!r) return '';
  const d = { cea: 'solid.ui.cstar_basis_cea', 'eq3-32': 'solid.ui.cstar_basis_eq3_32', 'measured-two-phase': 'solid.ui.cstar_basis_measured', typical: 'solid.ui.cstar_basis_typical' }[r.c_star_basis];
  return T(r.validated === true ? 'solid.ui.basis_validated' : 'solid.ui.basis_not_validated') + ', ' + (d ? T(d) : r.c_star_basis ? 'c*: ' + r.c_star_basis : T('solid.ui.cstar_basis_none'));
}
function barutNotu() {
  const r = barutKaydi(deger('propellant_type'));
  not('propellant_type', r ? barutDayanagi(r) : T('solid.ui.propellant_not_selected_note'), 'durum');
  not('propellant_name', eskiProjeNotlari.map(f => f()).join(' '), 'not');
}

/* katalog ezme bandı (updateOverrideBanner, resetOverridesToCatalog, dismissOverrideBanner) */
function bantYaz() {
  const n = KATALOGDAN.filter(ezildi).length, ic = $('[data-gr=barut]').nextElementSibling;
  let b = $('#katalogBandi');
  if (!n || bantGizli || !Object.keys(katalogDegerleri).length) { if (b) b.remove(); return; }
  if (!b) {
    b = document.createElement('div'); b.id = 'katalogBandi'; b.className = 'kband'; b.setAttribute('role', 'status');
    b.innerHTML = '<p></p><button type="button" class="dug" data-don></button><button type="button" class="dug" data-koru></button>';
    $('[data-don]', b).onclick = katalogaDon;
    $('[data-koru]', b).onclick = () => { bantGizli = true; bantYaz(); };
    ic.prepend(b);
  }
  $('p', b).textContent = TF('solid.msg.override_banner', { n });
  $('[data-don]', b).textContent = T('solid.ui.reset_to_catalogue_values');
  $('[data-koru]', b).textContent = T('solid.ui.keep_my_edits');
}
function katalogaDon() {
  Object.keys(katalogDegerleri).forEach(id => { const e = el(id); if (!e) return; e.value = katalogDegerleri[id]; ezmeyiSil(id); });
  KATALOGDAN.filter(ezildi).forEach(ezmeyiSil);
  bantYaz(); itkiKutlesi(); malzemeNotu('case_material'); malzemeNotu('nozzle_material'); ozetYaz(); degisti();
}

/* kaydı forma uygula (applyPropellantRecord); ezilen alan ezilmez */
export function barutUygula(r) {
  verimVarsayilani(r.key);
  let uygulanan = 0, korunan = 0;
  ESLEME.forEach(f => {
    if (bosMu(r[f.alan])) return;
    katalogDegerleri[f.id] = katalogDegeri(f, r[f.alan]);
    if (ezildi(f.id)) { korunan++; return; }
    el(f.id).value = katalogDegerleri[f.id];
    uygulanan++;
  });
  el('heat_value').value = '';
  termoKaynagi();
  const p = el('burn_rate_preset'), var_ = [...p.options].some(o => o.value === r.key), elle = ezildi('burn_rate_a') || ezildi('burn_rate_n');
  if (var_ && !elle) { p.value = r.key; hizAyari(); }
  else { p.value = 'custom'; not('burn_rate_preset', elle ? T('solid.msg.preset_custom_user_pair') : TF('solid.msg.preset_custom_catalogue_pair', { name: r.name || r.key }), 'durum'); }
  itkiKutlesi(); bantYaz(); ozetYaz(); degisti();
  return { uygulanan, korunan };
}
/* kaynaklı verim varsayılanı (syncSolidEfficiencyDefaults): alüminyumlu kompozitte boş kutu = tablo nozul verimi + yerleşik iki faz tahmini */
const KAYNAKLI_VERIM = ['apcp', 'htpb_ap_al', 'pban_ap_al'], VERIM_KUTULARI = ['nozzle_efficiency', 'cf_efficiency', 'kinetic_efficiency'];
function verimVarsayilani(k) {
  VERIM_KUTULARI.forEach(id => { const e = el(id); if (e && e.dataset.userTyped !== 'true' && (e.value === '' || e.value === e.defaultValue)) e.value = KAYNAKLI_VERIM.includes(k) ? '' : e.defaultValue; });
}
function barutSecildi() {                // onPropellantTypeChange
  if (geriYukleme) { barutNotu(); return; }
  eskiProjeNotlari = [];
  const k = deger('propellant_type'), r = barutKaydi(k) || katalogBarutlari.find(p => p.key === k);
  if (r) barutUygula(r);
  barutNotu();
}
export function barutSec(k) {            // selectPropellantRow
  const r = katalogBarutlari.find(p => p.key === k);
  if (!r) return null;
  eskiProjeNotlari = [];
  el('propellant_type').value = k;
  const s = barutUygula(r);
  barutNotu();
  return s;
}
export const barutlar = () => katalogBarutlari;
export const malzemeler = () => katalogMalzemeleri;

/* ---------- yanma hızı ön ayarı (applyBurnRatePreset, applyPresetThermochemistry) ---------- */
function termoUygula(k) {
  const r = barutKaydi(k) || katalogBarutlari.find(p => p.key === k);
  if (!r) return false;
  ESLEME.forEach(f => {
    if (f.id === 'burn_rate_a' || f.id === 'burn_rate_n' || bosMu(r[f.alan])) return;
    katalogDegerleri[f.id] = katalogDegeri(f, r[f.alan]);
    if (!ezildi(f.id)) el(f.id).value = katalogDegerleri[f.id];
  });
  return true;
}
async function hizAyari() {
  const p = el('burn_rate_preset'), sira = ++hizSirasi;
  if (p.value === 'custom') { not('burn_rate_preset', ''); return; }
  const geri = geriYukleme, bar = parseFloat(deger('chamber_pressure')) || 40;
  try {
    const c = await fetch('/api/burn-rate/resolve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ propellant: p.value, pressure_bar: bar }) }), d = await c.json();
    if (sira !== hizSirasi) return;
    if (d.status !== 'success') throw new Error(d.error || 'resolve failed');
    el('burn_rate_a').value = Number(d.a.toPrecision(4));
    el('burn_rate_n').value = Number(d.n.toPrecision(4));
    const kayitli = geri ? !!barutKaydi(p.value) : termoUygula(p.value);
    if (!geri && kayitli) {
      if (deger('propellant_type') !== p.value && barutKaydi(p.value)) { el('propellant_type').value = p.value; el('heat_value').value = ''; }
      termoKaynagi(); barutNotu();
    }
    if (!kayitli) not('burn_rate_preset', T('solid.msg.preset_could_not_be_resolved') + p.value, 'not');
    else {
      not('burn_rate_preset', d.in_range ? '' : T('solid.msg.preset_out_of_range'), 'not');
      not('burn_rate_preset', TF('ui.kt.hizNotu', { r: nf(d.r_mmps, 2), p: nf(bar, 1), a: nf(d.regime.p_min_mpa * 10, 1), b: nf(d.regime.p_max_mpa * 10, 1) }));
    }
  } catch (e) { not('burn_rate_preset', T('solid.msg.preset_could_not_be_resolved') + e.message, 'not'); }
  ozetYaz(); degisti();
}

/* ---------- değer kaynakları ---------- */
const kullaniciTermo = () => deger('thermo_source') === 'user';
function termoKaynagi() {                // syncSolidThermoSource
  const kul = kullaniciTermo(), r = barutKaydi(deger('propellant_type'));
  TERMO.forEach(id => {
    const e = el(id), ham = r ? r[ESLEME.find(f => f.id === id).alan] : null;
    e.readOnly = !kul;
    if (!kul && r && typeof ham === 'number' && isFinite(ham)) e.value = String(ham);
  });
  not('thermo_source', T(kul ? 'ui.kt.termoSenin' : 'ui.kt.termoKatalog'));
  sigdir();
}
function katsayiKaynagi(id) {            // syncSolidCoeffSource
  const kul = deger(id + '_source') === 'user';
  el(id).readOnly = !kul;
}
export const malzemeKaydi = (alan, v) => (((SEMA.kayit.malzeme[alan] || {}).options) || []).find(o => o.value === v) || null;
function akmaKaynagi() {                 // syncSolidYieldSource
  const mlz = deger('yield_strength_source') !== 'user', e = el('yield_strength'), o = malzemeKaydi('case_material', deger('case_material'));
  e.readOnly = mlz;
  if (mlz && o && typeof o.yield_strength_mpa === 'number') e.value = String(Math.round(o.yield_strength_mpa * 10) / 10);
}
function malzemeNotu(alan) {             // syncSolidMaterial
  const o = malzemeKaydi(alan, deger(alan));
  if (!o) { not(alan, ''); return; }
  const s = [];
  if (alan === 'case_material') {
    if (say(o.yield_strength_mpa)) s.push(TF('ui.kt.mAkma', { v: nf(o.yield_strength_mpa) }));
    if (say(o.density_kg_m3)) s.push(nf(o.density_kg_m3) + ' kg/m³');
    s.push(say(o.max_service_temp_k) ? TF('ui.kt.mSicak', { v: nf(o.max_service_temp_k) }) : T('solid.mat.no_temp_record'));
    if (o.generic_allowable) s.push(T('solid.mat.generic_allowable_note'));
    akmaKaynagi();
  } else {
    s.push(say(o.allowable_temperature_k) ? TF('ui.kt.mSicak', { v: nf(o.allowable_temperature_k) }) : T('solid.mat.no_temp_record_nozzle'));
    s.push(T(o.erosion_band === 'published' ? 'solid.mat.erosion_published' : 'solid.mat.erosion_none'));
  }
  not(alan, s.join(', '));
  const n = $('small[data-durum]', el(alan).closest('.al'));
  /* kayıt kaynağı İngilizcedir: Türkçe ipucuna basılmaz (tamamı malzeme kataloğu penceresinde), alan adları okunur yazılır */
  const k = cevrilmis(o.source); if (n && k) n.title = `${T('solid.mat.prop_source')} ${k.replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, q => q.replace(/_/g, ' '))}`; else if (n) n.removeAttribute('title');
}
export function malzemeUygula(r, hedef) { // applyMaterialRecord
  const alan = hedef === 'nozzle' ? 'nozzle_material' : 'case_material';
  const e = (((SEMA.kayit.malzeme[alan] || {}).options) || []).find(o => o.material_key === r.key);
  if (!e) return 'yok';
  katalogDegerleri[alan] = e.value;
  if (ezildi(alan)) { bantYaz(); return 'korundu'; }
  el(alan).value = e.value;
  malzemeNotu(alan); bantYaz(); ozetYaz(); degisti();
  return 'uygulandi';
}

/* irtifa ile ortam basıncı kilidi (syncAmbientPressureInterlock, solidAmbientFields) */
const irtifa = () => { const v = parseFloat(deger('test_altitude')); return isFinite(v) && v > 0 ? v : null; };
function basincKilidi() {
  const p = el('atm_pressure'), kilitli = irtifa() !== null;
  if (kilitli && !p.disabled) { sakliBasinc = p.value; p.value = ''; } else if (!kilitli && p.disabled && typeof sakliBasinc === 'string') p.value = sakliBasinc;
  p.disabled = kilitli;
  not('atm_pressure', kilitli ? T('solid.ui.atm_from_altitude') : '');
}

/* Boğaz çapı ile oda basıncı: tane verilmişken biri ötekini belirler. Boğaz
   girilince basınç kutusu boşalır ve kapanır (istekte gitmez), silinince
   kullanıcının değeri geri gelir. Serbest kalan büyüklük altında yazar. */
function luleKilidi() {
  const p = el('chamber_pressure'), dolu = id => String(deger(id)).trim() !== '', kilitli = dolu('fixed_throat_diameter_mm');
  if (kilitli && !p.disabled) { sakliOda = p.value; p.value = ''; } else if (!kilitli && p.disabled && typeof sakliOda === 'string') p.value = sakliOda;
  p.disabled = kilitli;
  not('chamber_pressure', kilitli ? T('ui.kt.odaSerbest') : '');
  not('fixed_throat_diameter_mm', kilitli ? T('ui.kt.bogazVerildi') : '');
  not('fixed_expansion_ratio', dolu('fixed_expansion_ratio') ? T('ui.kt.oranVerildi') : '');
}

/* ---------- türetilen kutular ---------- */
function itkiKutlesi() {                 // calculatePropellantMass: yalnız kapalı formu olan kesitler
  const f = id => parseFloat(deger(id)), ro = f('density'), Ro = (f('outer_diameter') || 100) / 2000, Ri = (f('core_diameter') || 30) / 2000, L = (f('grain_length') || 500) / 1000, tip = deger('grain_type'), disk = Math.PI * Ro * Ro;
  let V = null;
  if (tip === 'bates') V = Math.PI * (Ro * Ro - Ri * Ri) * L;
  else if (tip === 'end_burner') V = disk * L;
  else if (tip === 'star') {
    const n = Math.round(f('star_points') || 6), Do = 2 * Ro, Di = 2 * Ri, d = Math.min((f('star_radius') || 15) / 1000, .8 * Math.max((Do - Di) / 2, .002));
    V = Math.max(disk - n * Ri * (Ri + d) * Math.sin(Math.PI / n), 0) * L;
  } else if (tip === 'wagon_wheel') { const r = 2 * Ri / 2 / 2; V = Math.max(disk - 7 * Math.PI * r * r, 0) * L; }
  el('propellant_mass').value = V === null || !isFinite(V) || V <= 0 || !(isFinite(ro) && ro > 0) ? '' : (V * ro).toFixed(3);
  toplamKutle();
}
function toplamKutle() {                 // updateTotalMasses
  const al = id => { const e = el(id), t = parseFloat(e.dataset.cozucuDegeri); return isFinite(t) && e.value === e.dataset.cozucuMetni ? t : parseFloat(e.value) || 0; };
  const p = al('propellant_mass'), kuru = al('case_mass') + al('nozzle_mass') + al('insulation_mass') + al('liner_mass') + al('closure_mass');
  el('dry_mass').value = kuru.toFixed(3);
  el('wet_mass').value = (kuru + p).toFixed(3);
}
function webYaz(y) {                     // updateWebThickness
  let w = ((y || {}).grain_design || {}).web_thickness_mm;
  if (!say(w)) { const o = parseFloat(deger('outer_diameter')), c = parseFloat(deger('core_diameter')); if (!isFinite(o) || !isFinite(c)) return; w = (o - c) / 2; }
  if (isFinite(w) && w > 0) el('web_thickness').value = w.toFixed(1);
}
function cozucuYazdi(id, v) { const e = el(id); e.value = v.toFixed(3); e.dataset.cozucuDegeri = String(v); e.dataset.cozucuMetni = e.value; }

/* ---------- hesaptan sonra çıktı alanları (applyNozzleFeedback, applyMassFeedback, applyInertBreakdown, applySolidCoeffFeedback, updateDivergenceLoss) ---------- */
export const ATIL = [['case_mass', ['case_kg']], ['nozzle_mass', ['nozzle_kg']], ['insulation_mass', ['insulation_kg']], ['liner_mass', ['liner_kg']], ['closure_mass', ['closure_kg', 'joint_kg', 'igniter_misc_kg']]];
/* joint_kg (flanş, tutucu, cıvata) yalnız çizilen motordan tartılan yanıtta vardır; 3.0.x yanıtında yoktur. */
export const atilToplam = (d, l) => { let t = 0; for (const k of l) { if (!say((d || {})[k])) { if (k === 'joint_kg') continue; return null; } t += d[k]; } return t; };
export function geriBesle(y) {
  sonSonuc = y;
  [['throat_diameter', y.throat_diameter], ['exit_diameter', y.exit_diameter], ['expansion_ratio', y.expansion_ratio]].forEach(([id, v]) => { if (say(v)) el(id).value = v.toFixed(2); });
  if (say(y.propellant_mass) && y.propellant_mass > 0) cozucuYazdi('propellant_mass', y.propellant_mass);
  toplamKutle();
  const d = ((y.design_summary || {}).masses || {}).inert_breakdown;
  if (d) { ATIL.forEach(([id, l]) => { if (ezildi(id)) return; const v = atilToplam(d, l); if (v !== null && v > 0) cozucuYazdi(id, v); }); toplamKutle(); }
  webYaz(y);
  const k = ((((y.detailed_analysis || {}).grain_regression_analysis || {}).erosive_burning_effects) || {}).erosive_coefficient_k, s = ((y.environmental_analysis || {}).temperature_effects || {}).sigma_p_per_k;
  [['erosive_k', k], ['temp_coeff', s]].forEach(([id, v]) => { if (deger(id + '_source') !== 'user') el(id).value = say(v) ? String(v) : ''; });
  const kayip = (y.efficiency_analysis || {}).divergence_losses;
  el('divergence_loss').value = say(kayip) ? (kayip / 100).toFixed(4) : '';
  beyanlariYaz(y);
  ozetYaz();
}

/* Çözücünün beyanları: varsayılan, kırpılan, kullanılan değer (applySolidDeclarationBadges, applySolidThermoFeedback, renderSolverAmbientNote) */
function beyanlariYaz(y) {
  $$('#form small[data-beyan]').forEach(n => n.remove());
  const g = y.grain_design || {}, vars = Array.isArray(g.assumed_defaults) ? g.assumed_defaults : [], kirp = Array.isArray(g.clipped_inputs) ? g.clipped_inputs : [];
  kirp.filter(id => !vars.includes(id)).forEach(id => not(id, T('solid.msg.clipped_input'), 'beyan'));
  vars.forEach(id => not(id, T(kirp.includes(id) ? 'solid.msg.assumed_default_limited' : 'solid.msg.assumed_default'), 'beyan'));
  const t = y.thermochemistry || {}, a = y.design_ambient || {};
  [['flame_temp', t.chamber_temperature_K, 1, ' K'], ['molecular_weight', t.molecular_weight, 3, ' g/mol'], ['gamma', t.gamma_chamber, 4, ''], ['char_velocity', t.c_star_theoretical_m_s, 1, ' m/s']].forEach(([id, v, d, b]) => { if (say(v)) not(id, TF('ui.kt.kullanilan', { v: nf(v, d) + b }), 'beyan'); });
  ((y.fixed_nozzle || {}).freed || []).forEach(f => { const id = { chamber_pressure: 'chamber_pressure', exit_pressure: 'fixed_expansion_ratio' }[f.quantity]; if (id && say(f.value)) not(id, TF(f.quantity === 'exit_pressure' ? 'ui.kt.cikisBasinci' : 'ui.kt.kullanilan', { v: nf(f.value, f.quantity === 'exit_pressure' ? 3 : 2) + ' bar' }), 'beyan'); });
  if (irtifa() !== null && say(a.pressure_kpa)) not('atm_pressure', TF('ui.kt.kullanilan', { v: nf(a.pressure_kpa, 2) + ' kPa' }), 'beyan');
}

/* ---------- olay bağları ---------- */
const BOSALAN = { finocyl: ['fin_width', 'fin_length'], slotted: ['slot_width', 'slot_depth'] };   // GEOMETRIYE_BAGLI_KUTULAR
function kurallariBagla() {
  malzemeNotu('case_material'); malzemeNotu('nozzle_material'); akmaKaynagi(); katsayiKaynagi('erosive_k'); katsayiKaynagi('temp_coeff'); termoKaynagi(); barutNotu();
  const ilk = barutKaydi(deger('propellant_type'));
  if (ilk) ESLEME.forEach(f => { if (!bosMu(ilk[f.alan]) && katalogDegerleri[f.id] === undefined) katalogDegerleri[f.id] = katalogDegeri(f, ilk[f.alan]); });
  VERIM_KUTULARI.forEach(id => olay(id, 'input', e => { if (e.isTrusted) el(id).dataset.userTyped = 'true'; }));
  if (!geriYukleme) verimVarsayilani(deger('propellant_type'));
  olay('propellant_type', 'change', barutSecildi);
  olay('thermo_source', 'change', termoKaynagi);
  ['erosive_k', 'temp_coeff'].forEach(id => olay(id + '_source', 'change', () => katsayiKaynagi(id)));
  olay('case_material', 'change', () => malzemeNotu('case_material'));
  olay('nozzle_material', 'change', () => malzemeNotu('nozzle_material'));
  olay('yield_strength_source', 'change', akmaKaynagi);
  olay('burn_rate_preset', 'change', hizAyari);
  const p = el('burn_rate_preset');
  if (ilk && p.value === 'custom' && [...p.options].some(o => o.value === ilk.key)) { p.value = ilk.key; hizAyari(); }
  olay('chamber_pressure', 'change', () => { if (p.value !== 'custom') hizAyari(); });
  ['burn_rate_a', 'burn_rate_n'].forEach(id => olay(id, 'input', () => { if (p.value !== 'custom') { p.value = 'custom'; not('burn_rate_preset', ''); not('burn_rate_preset', '', 'not'); } }));
  Object.values(BOSALAN).flat().forEach(id => olay(id, 'input', e => { if (e.isTrusted) el(id).dataset.userTyped = 'true'; }));
  olay('grain_type', 'change', e => {
    if (e.isTrusted) (BOSALAN[deger('grain_type')] || []).forEach(id => { if (el(id).dataset.userTyped !== 'true') el(id).value = ''; });
    gorunurluk();
  });
  ['density', 'outer_diameter', 'core_diameter', 'grain_length', 'grain_count'].forEach(id => olay(id, 'input', itkiKutlesi));
  ['outer_diameter', 'core_diameter'].forEach(id => olay(id, 'input', () => webYaz()));
  ['case_mass', 'nozzle_mass', 'insulation_mass', 'avionics_mass', 'closure_mass'].forEach(id => olay(id, 'input', toplamKutle));
  ['case_mass', 'nozzle_mass', 'insulation_mass', 'closure_mass'].forEach(id => olay(id, 'input', e => { if (e.isTrusted) el(id).dataset.userOverride = 'true'; }));
  olay('test_altitude', 'input', basincKilidi); olay('test_altitude', 'change', basincKilidi);
  ['fixed_throat_diameter_mm', 'fixed_expansion_ratio'].forEach(id => ['input', 'change'].forEach(t => olay(id, t, luleKilidi)));
  luleKilidi(); basincKilidi(); gorunurluk(); itkiKutlesi(); webYaz();
  KATALOGDAN.forEach(id => olay(id, el(id).tagName === 'SELECT' ? 'change' : 'input', () => { if (!geriYukleme) ez(id); }));
  if (window.HRMAPropellants) window.HRMAPropellants.load().then(k => { katalogBarutlari = k ? window.HRMAPropellants.list(null) : []; });
  if (window.HRMAMaterials) window.HRMAMaterials.load().then(k => { katalogMalzemeleri = k ? window.HRMAMaterials.list(['structural', 'shell']) : []; });
}
/* c* = √(γRT/M) / (γ·(2/(γ+1))^((γ+1)/(2(γ−1)))) — Sutton & Biblarz 9. baskı; eski sayfanın "Hesapla" düğmesi (calculateCharVelocity) */
export function cYildizHesapla() {
  const t = parseFloat(deger('flame_temp')), g = parseFloat(deger('gamma')), M = parseFloat(deger('molecular_weight'));
  if (!(t > 0 && g > 1 && M > 0)) return;
  el('char_velocity').value = (Math.sqrt(g * R_UNIVERSAL * t / M) / (g * Math.pow(2 / (g + 1), (g + 1) / (2 * (g - 1))))).toFixed(1);
  if (!kullaniciTermo()) { el('thermo_source').value = 'user'; termoKaynagi(); }
  degisti();
}

/* ---------- istek gövdesi (collectAllParameters; anahtar sırası dahil) ---------- */
const N = id => { const h = String(deger(id) == null ? '' : deger(id)).trim(); if (h === '') return undefined; const v = parseFloat(h); return Number.isFinite(v) ? v : undefined; };   // solOptNum
const katsayi = id => { if (deger(id + '_source') !== 'user') return {}; const v = N(id); return v === undefined ? {} : { [id]: v, [id + '_override']: true }; };
const akma = () => { const k = deger('yield_strength_source') === 'user' ? 'user' : 'material'; if (k === 'material') akmaKaynagi(); const o = { yield_strength_source: k }, v = N('yield_strength'); if (k === 'user' && v !== undefined) o.yield_strength = v; return o; };
const termo = () => { const o = {}; if (kullaniciTermo()) TERMO.forEach(id => { const v = N(id); if (v !== undefined) o[id] = v; }); return o; };
const ortam = () => { const h = irtifa(); if (h !== null) return { test_altitude: h }; const v = parseFloat(deger('atm_pressure')); return { atm_pressure: isFinite(v) ? v : 101.325 }; };
export function govde() {
  const V = deger, bates = batesMi(), isaretli = id => bates ? el(id).checked : undefined, civata = parseInt(V('closure_bolt_count'), 10);
  return {
    propellant_name: V('propellant_name'), propellant_type: V('propellant_type') || '', density: N('density'), heat_value: N('heat_value'), ...termo(), ...katsayi('erosive_k'), ...katsayi('temp_coeff'), erosive_m: N('erosive_m'),
    grain_count: bates ? N('grain_count') : undefined, web_thickness: N('web_thickness'), grain_type: V('grain_type'), outer_diameter: N('outer_diameter'), core_diameter: N('core_diameter'), grain_length: N('grain_length'), grain_gap: bates ? N('grain_gap') : undefined, insulation_thickness: N('insulation_thickness'),
    star_points: N('star_points'), star_radius: N('star_radius'), fin_count: N('fin_count'), fin_width: N('fin_width'), fin_length: N('fin_length'), finned_length_fraction: N('finned_length_fraction'),
    wagon_hole_count: N('wagon_hole_count'), wagon_hole_diameter: N('wagon_hole_diameter'), wagon_pitch_diameter: N('wagon_pitch_diameter'), slot_count: N('slot_count'), slot_width: N('slot_width'), slot_depth: N('slot_depth'),
    inhibit_front: isaretli('inhibit_front'), inhibit_rear: isaretli('inhibit_rear'), inhibit_outer: isaretli('inhibit_outer'), grain_support: V('grain_support'),
    chamber_diameter: N('chamber_diameter'), chamber_volume: N('chamber_volume'), case_material: V('case_material'), ...akma(), safety_factor: N('safety_factor'), liner_thickness: N('liner_thickness'), liner_density: N('liner_density'), initial_temp: N('initial_temp'), case_thickness: N('case_thickness'),
    closure_bolt_count: isNaN(civata) || civata < 1 ? null : civata, closure_bolt_size: V('closure_bolt_size'), closure_bolt_class: V('closure_bolt_class'), closure_type: V('closure_type') || undefined, aft_closure_joint: V('aft_closure_joint') || undefined,
    throat_diameter: N('throat_diameter'), exit_diameter: N('exit_diameter'), expansion_ratio: N('expansion_ratio'), convergent_angle: N('convergent_angle'), divergent_angle: N('divergent_angle'), nozzle_efficiency: N('nozzle_efficiency'), erosion_factor: N('erosion_factor'), nozzle_material: V('nozzle_material'), chamber_pressure: N('chamber_pressure'), fixed_throat_diameter_mm: N('fixed_throat_diameter_mm'), fixed_expansion_ratio: N('fixed_expansion_ratio'),
    burn_rate_a: N('burn_rate_a'), burn_rate_n: N('burn_rate_n'), burn_rate_preset: V('burn_rate_preset') || 'custom',
    combustion_efficiency: N('combustion_efficiency'), cf_efficiency: N('cf_efficiency'), overall_efficiency: N('overall_efficiency'), discharge_coeff: N('discharge_coeff'), kinetic_efficiency: N('kinetic_efficiency'), divergence_loss: N('divergence_loss'), two_phase_loss: N('two_phase_loss'),
    ignition_delay: N('ignition_delay'), igniter_pressure_fraction: N('igniter_pressure_fraction'), ...ortam(), ambient_temp: N('ambient_temp'), humidity: N('humidity'), wind_speed: N('wind_speed'),
    propellant_mass: N('propellant_mass'), case_mass: N('case_mass'), nozzle_mass: N('nozzle_mass'), insulation_mass: N('insulation_mass'), avionics_mass: N('avionics_mass'), closure_mass: N('closure_mass'), liner_mass: N('liner_mass'), dry_mass: N('dry_mass'), wet_mass: N('wet_mass'),
    pressure_sensor_range: N('pressure_sensor_range'), sampling_freq: N('sampling_freq'), load_cell_capacity: N('load_cell_capacity'), calibration_factor: N('calibration_factor'), data_collection_time: N('data_collection_time'), filter_cutoff: N('filter_cutoff'), uncertainty_level: N('uncertainty_level')
  };
}

/* ---------- proje alanları (project_bar.js serializeFields / restoreFields) ---------- */
const OGE = 'input[id],select[id]', KOK = () => $('.sol') || document;
const kutuMu = e => e.type === 'checkbox', hedefMetin = v => v === null || v === undefined ? '' : String(v);
export function alanlariOku() {
  const o = {};
  $$(OGE, KOK()).forEach(e => {
    if (kutuMu(e)) o[e.id] = !!e.checked;
    else if (e.type === 'number') { const h = String(e.value), n = parseFloat(h); o[e.id] = h.trim() === '' ? '' : isFinite(n) ? n : h; }
    else o[e.id] = String(e.value);
  });
  return o;
}
export function alanlariYaz(kayit) {
  const yay = e => { e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); };
  const oge = id => { const e = el(id); return e && e.matches(OGE) && KOK().contains(e) ? e : null; };
  const ayni = (e, v) => kutuMu(e) ? e.checked === !!v : e.value === hedefMetin(v);
  const yaz = (e, v, olayli) => { if (kutuMu(e)) e.checked = !!v; else e.value = hedefMetin(v); if (olayli) yay(e); };
  geriYukleme = true;
  try {
    $$('select[id]', KOK()).forEach(e => { if (Object.prototype.hasOwnProperty.call(kayit, e.id)) return; const h = [...e.options].find(o => o.defaultSelected) || e.options[0]; if (!h || e.value === h.value) return; e.value = h.value; yay(e); });
    const sec = id => { const e = oge(id); return !!e && e.tagName === 'SELECT'; }; let ids = Object.keys(kayit); ids = ids.filter(sec).concat(ids.filter(i => !sec(i)));
    ids.forEach(id => { const e = oge(id); if (e) yaz(e, kayit[id], true); });
    for (let t = 0; t < 3; t++) { let n = 0; ids.forEach(id => { const e = oge(id); if (e && !ayni(e, kayit[id])) { yaz(e, kayit[id], true); n++; } }); if (!n) break; }
    ids.forEach(id => { const e = oge(id); if (e && !ayni(e, kayit[id])) yaz(e, kayit[id], false); });
    Object.values(BOSALAN).flat().forEach(id => { delete el(id).dataset.userTyped; });
    eskiProjeyiGecir(kayit);
  } finally { geriYukleme = false; }
  ozetYaz();
}
/* v3.0.5 öncesi dosyada kip/kimlik alanı yoktur (migrateLegacySolidProject): karar dosyanın taşıdığı değerden verilir */
function eskiProjeyiGecir(k) {
  const var_ = a => Object.prototype.hasOwnProperty.call(k, a), notlar = [];
  if (!var_('propellant_type')) {
    const ps = String(k.burn_rate_preset || '').trim().toLowerCase(), on = ps && ps !== 'custom' && barutKaydi(ps) ? ps : '', ad = String(k.propellant_name || '').trim().toLowerCase();
    let a = ''; (SEMA.kayit.barut.options || []).forEach(o => { if (ad && String(o.name || '').trim().toLowerCase() === ad) a = o.key; });
    let sec = '';
    if (on && a && on !== a) notlar.push(() => TF('solid.msg.legacy_identity_conflict', { a: on, b: a }));
    else if (on || a) { sec = on || a; notlar.push(() => TF('solid.msg.legacy_identity_from_file', { k: sec, f: T(on ? 'solid.msg.legacy_field_burn_rate_preset' : 'solid.msg.legacy_field_propellant_name') })); }
    else notlar.push(() => TF('solid.msg.legacy_identity_unknown', {}));
    el('propellant_type').value = sec;
  }
  if (!var_('thermo_source')) {
    const r = barutKaydi(deger('propellant_type')), kayittan = id => { const f = ESLEME.find(q => q.id === id), h = r ? r[f.alan] : null, v = Number(k[id]); return typeof h === 'number' && isFinite(h) && isFinite(v) && (v === h || v === Number(h.toFixed(f.d))); };
    const farkli = TERMO.filter(id => var_(id) && String(k[id]).trim() !== '' && !kayittan(id));
    el('thermo_source').value = farkli.length ? 'user' : 'catalogue';
    if (farkli.length) notlar.push(() => TF('solid.msg.legacy_thermo_user', { f: farkli.map(alanAdi).join(', ') }));
  }
  if (!var_('yield_strength_source') && var_('yield_strength') && String(k.yield_strength).trim() !== '') {
    const o = malzemeKaydi('case_material', deger('case_material')), v = Number(k.yield_strength), h = o && o.yield_strength_mpa;
    if (!(typeof h === 'number' && isFinite(v) && Math.abs(v - h) <= 1e-9 * Math.abs(h))) { el('yield_strength_source').value = 'user'; el('yield_strength').value = String(k.yield_strength); notlar.push(() => TF('solid.msg.legacy_yield_user', { v: String(k.yield_strength) })); }
    akmaKaynagi();
  }
  eskiProjeNotlari = notlar;
  termoKaynagi(); barutNotu();
}

/* ---------- Geri al: değer + işaretler birlikte döner ---------- */
const IM = ['userOverride', 'userTyped', 'cozucuDegeri', 'cozucuMetni'];
export const anlik = () => ({ basinc: sakliBasinc, oda: sakliOda, alan: $$(OGE, KOK()).map(e => ({ id: e.id, v: kutuMu(e) ? e.checked : e.value, kapali: e.disabled, im: IM.map(n => e.dataset[n]) })) });
export function anligaDon({ alan: a, basinc, oda }) {
  hizSirasi++;                           // yoldaki ön ayar yanıtı formu ezmesin
  a.forEach(({ id, v, im }) => { const e = el(id); if (!e) return; if (kutuMu(e)) e.checked = v; else e.value = v; IM.forEach((n, i) => { if (im[i] == null) delete e.dataset[n]; else e.dataset[n] = im[i]; }); });
  /* irtifa kilidi: kutunun kapalı hâli ve sakladığı basınç da fotoğraftan döner */
  sakliOda = oda; el('chamber_pressure').disabled = a.find(x => x.id === 'chamber_pressure').kapali;
  sakliBasinc = basinc; el('atm_pressure').disabled = a.find(x => x.id === 'atm_pressure').kapali;
  KATALOGDAN.forEach(id => el(id).closest('.al').classList.toggle('ezik', ezildi(id)));
  durumlariTazele(); ozetYaz(); degisti();
}
function durumlariTazele() {
  gorunurluk(); luleKilidi(); basincKilidi(); termoKaynagi(); katsayiKaynagi('erosive_k'); katsayiKaynagi('temp_coeff'); malzemeNotu('case_material'); malzemeNotu('nozzle_material'); barutNotu(); bantYaz();
  not('burn_rate_preset', '', 'not');
}
/* data-i18n taşıyan metinleri I18N.apply çevirir; ipucu, not ve özetler burada yenilenir */
export function dilDegisti() {
  SEMA.alanlar.forEach(a => { const l = $(`#form label[for="${a.alan}"]`); if (l) l.title = ipucu(a); });
  not('burn_rate_preset', '');
  durumlariTazele();
  if (sonSonuc) beyanlariYaz(sonSonuc);
  ozetYaz();
}
