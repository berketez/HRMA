/* "CAD'den al": STEP dosyasından ölçü okuyup forma yazar.
   Uç: POST /api/import/step (hrma/importers/step_api.py). Alan eşlemesi ve
   yazılan değerler eski sayfanınkiyle aynıdır (static/js/step_import_ui.js
   PAGE_MAPS, applyToForm; bekçisi tests/ui/test_ui_aktarim.py). Okunamayan
   ölçü boş kalır: tahmin yazılmaz. */
import { $, $$, T, TF, SRV, esc, nf, nfs, say, IK, tost } from '../cekirdek.js';

/* ret: alana yine yazılır (eski sayfa gibi), ama kullanıcı değerin nereye
   gitmediğini bilir. Ölçüldü (22 Ara 2026): /calculate_solid gövdesinde
   throat/exit_diameter, /calculate_liquid gövdesinde throat_diameter değişince
   sonuç aynı kalıyor; boğazı çözücü itki ve basınçtan kendisi boyutlandırıyor. */
const ESLE = {
  hibrit: { alan: { chamber_diameter_mm: 'chamber_diameter_input', chamber_length_mm: 'chamber_length_override', wall_thickness_mm: 'wall_thickness' }, oran: 'expansion_ratio' },
  /* katı formunda oda boyu alanı yoktur; tane boyu başka büyüklüktür, oraya yazılmaz */
  kati: { alan: { throat_diameter_mm: 'throat_diameter', exit_diameter_mm: 'exit_diameter', chamber_diameter_mm: 'chamber_diameter', wall_thickness_mm: 'case_thickness' }, oran: null, turev: ['throat_diameter', 'exit_diameter', 'expansion_ratio'], ret: { chamber_length_mm: 'ui.ak.ret.tane', throat_diameter_mm: 'ui.ak.ret.nozul', exit_diameter_mm: 'ui.ak.ret.nozul' } },
  sivi: { alan: { throat_diameter_mm: 'throat_diameter', chamber_diameter_mm: 'chamber_diameter', wall_thickness_mm: 'chamber_wall_thickness' }, oran: 'nozzle_expansion_ratio', ret: { throat_diameter_mm: 'ui.ak.ret.bogaz' } }
};
const OLCU = ['throat_diameter_mm', 'exit_diameter_mm', 'chamber_diameter_mm', 'chamber_length_mm', 'wall_thickness_mm'], CAPLAR = ['throat_diameter_mm', 'exit_diameter_mm'];
const alanAdi = id => { const l = document.querySelector(`label[for="${id}"]`), e = l && (l.querySelector('.kad') || l); return e ? e.textContent.replace(/\s+/g, ' ').trim() : id; };
/* step_import.py uyarı ve hata cümleleri → sözlük; tanınmayan cümle olduğu gibi yazılır */
const CUMLE = [
  [/^assembly: (\d+) solids, index (\d+) analyzed \(part name/, 'montajAd', m => ({ n: m[1], i: +m[2] + 1 })], [/^assembly: (\d+) solids, index (\d+) analyzed \(no part name/, 'montajBuyuk', m => ({ n: m[1], i: +m[2] + 1 })],
  [/^the analyzed solid is NOT identified/, 'odaDegil'], [/^confidence downgraded to low/, 'guvenDusuk'], [/^no distinct throat/, 'bogazYok'], [/^no inner surfaces/, 'icYok'], [/^no cylindrical or conical faces/, 'silindirYok'],
  [/^length unit could not be resolved/, 'birimYok'], [/^STEP file declares/, ''], [/^solid deviates from axisymmetry .*ratio ([\d.]+)/, 'eksenDisi', m => ({ o: nf(m[1] * 100) })], [/^large fraction of surface area \(([\d.]+)\)/, 'serbest', m => ({ o: nf(m[1] * 100) })],
  [/^(\d+) candidate surface/, 'sinifsiz', m => ({ n: m[1] })], [/^not a STEP file/, 'stepDegil'], [/^STEP file could not be parsed/, 'cozulemedi'], [/^no solid bodies/, 'katiYok'], [/^uploaded file is empty/, 'bosDosya'], [/^file too large.*?(\d+) MB/, 'buyuk', m => ({ n: m[1] })], [/^unsupported file extension/, 'uzanti']
];
function cumle(w) { const k = CUMLE.find(c => c[0].test(w)); return !k ? String(SRV(w)) : k[1] ? TF('ui.ak.u.' + k[1], k[2] ? k[2](k[0].exec(w)) : {}) : ''; }
/* HRMA'nın kendi STEP'inde parça adı bütün künyeyi taşır: listede yalnız ilk parçası */
const katiAdi = (n, i) => String(n || '').split(/__|_-_|;/)[0].replace(/_/g, ' ').trim().slice(0, 60) || TF('ui.ak.katiNo', { n: i + 1 });
const dugum = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };

export function cadAl(tur) {
  const g = document.createElement('input'); g.type = 'file'; g.accept = '.step,.stp'; g.hidden = true; g.id = 'akDosya';
  g.addEventListener('change', () => { const f = g.files && g.files[0]; if (f) pencereAc(tur, f); g.remove(); }); g.addEventListener('cancel', () => g.remove()); document.body.append(g); g.click();
}

function pencereAc(tur, dosya) {
  const d = dugum('dialog', 'pen akcad'), bas = dugum('h2', '', T('ui.ak.cadBas')), ku = dugum('p', 'kunye2', dosya.name), ic = dugum('div'), alt = dugum('div', 'pend'), vaz = dugum('button', 'dug', T('ui.vazgec')), yaz = dugum('button', 'dug ana', T('ui.ak.formaYaz')); d.setAttribute('aria-label', T('ui.ak.cadBas')); vaz.type = yaz.type = 'button'; yaz.hidden = true;
  alt.append(vaz, yaz); d.append(bas, ku, ic, alt); document.body.append(d); const kes = new AbortController(); vaz.onclick = () => d.close(); d.addEventListener('close', () => { kes.abort(); d.remove(); }); d.showModal();
  const oku = async sira => {
    yaz.hidden = true; const b = dugum('p', 'bekle'); b.setAttribute('role', 'status'); ic.replaceChildren(b); const t0 = Date.now(), y = () => { b.textContent = `${T('ui.ak.okunuyor')} ${nf(Math.floor((Date.now() - t0) / 1000))} s`; }; y(); const saat = setInterval(y, 250);
    let neden = ''; try {
      const f = new FormData(); f.append('file', dosya, dosya.name); if (sira != null) f.append('solid_index', String(sira)); const r = await fetch('/api/import/step', { method: 'POST', body: f, signal: kes.signal }); let v = null; try { v = await r.json(); } catch (e) { v = null; }
      if (kes.signal.aborted) return; if (r.status === 501 || (v && v.error_kind === 'dependency_missing')) neden = T('ui.ak.cadYok'); else if (!r.ok || !v || v.error) neden = cumle((v && v.error) || 'HTTP ' + r.status); else { sonuc(v); return; }
    } catch (e) { if (kes.signal.aborted) return; neden = TF('ui.ak.baglanti', { neden: e.message }); } finally { clearInterval(saat); }
    ic.replaceChildren(uyari(TF('ui.ak.okunamadi', { neden }), 1));
  };
  const sonuc = v => {
    ku.textContent = [v.filename || dosya.name, v.unit ? TF(v.unit === 'mm' ? 'ui.ak.birimMm' : 'ui.ak.birim', { b: v.unit }) : ''].filter(Boolean).join(', ');
    const duz = dugum('div', 'duz'), sol = dugum('div'), sag = dugum('div'); ic.replaceChildren(...(Array.isArray(v.warnings) ? v.warnings : []).map(w => [cumle(String(w)), /part name identifies/.test(w) && !/no part name/.test(w)]).filter(w => w[0]).map(w => uyari(w[0], 0, w[1])), duz); duz.append(sol, sag);
    sol.append(dugum('h3', '', T('ui.ak.kesit'))); const k = dugum('div', 'akkes'); sol.append(k); const vurgu = kesit(k, v.profile_2d || {});
    if (Array.isArray(v.solids) && v.solids.length > 1) { const s = dugum('div', 'kati2'), l = dugum('label', '', T('ui.ak.katiSec')), c = dugum('select'); c.id = 'akKati'; l.htmlFor = 'akKati'; v.solids.forEach(q => { const o = dugum('option', '', `${katiAdi(q.name, q.index)}, ${nf(q.volume_mm3 / 1000, 1)} cm³`); o.value = q.index; o.selected = q.index === v.solid_analyzed_index; c.append(o); }); c.onchange = () => oku(Number(c.value)); s.append(l, c); sol.append(s); }
    if (Array.isArray(v.candidates) && v.candidates.length) sol.append(yuzeyler(v.candidates, vurgu)); else sol.append(dugum('p', 'kunye2', T('ui.ak.yuzeyYok')));
    sag.append(dugum('h3', '', T('ui.ak.olculer'))); const o = dugum('div', 'akol'); sag.append(o); OLCU.forEach(a => o.append(olcuSatiri(tur, a, (v.suggestions || {})[a])));
    const say1 = () => { const n = $$('input', o).filter(e => !e.disabled && parseFloat(e.value) > 0).length; yaz.disabled = !n; }; o.addEventListener('input', say1); say1(); yaz.hidden = false; yaz.onclick = () => { const l = formaYaz(tur, o); if (!l.length) return; d.close(); tost(TF('ui.ak.yazildi', { liste: l.join(', ') }), 8000); };
    const ilk = $('input:not([disabled])', o); if (ilk) ilk.focus();
  };
  oku(null);
}
function uyari(metin, rol, bilgi) { const e = dugum('div', 'uy'); if (rol) e.setAttribute('role', 'alert'); e.innerHTML = bilgi ? IK.bilgi : IK.uyari; e.append(dugum('span', '', metin)); return e; }

/* ölçü → form alanı; alanı olmayan ölçünün nedeni satırda yazar */
function olcuSatiri(tur, a, o) {
  const M = ESLE[tur], hedef = M.alan[a], var_ = hedef && document.getElementById(hedef), oranli = !var_ && M.oran && CAPLAR.includes(a), ret = M.ret && M.ret[a];
  const s = dugum('div'), l = dugum('label', '', T('ui.ak.o.' + a)), k = dugum('span'), g = dugum('input'), b = dugum('i', '', 'mm'); g.type = 'number'; g.step = '0.01'; g.id = 'ak_' + a; g.dataset.olcu = a; l.htmlFor = g.id; g.value = o && say(o.value) ? o.value : ''; g.disabled = !(var_ || oranli); k.append(g, b); if (g.disabled) s.className = 'kapali';
  const guven = o ? T('ui.ak.guven.' + (['high', 'medium', 'low'].includes(o.confidence) ? o.confidence : 'low')) : T('ui.ak.bulunamadi'), ad = var_ ? alanAdi(hedef) : '', yer = ret ? T(ret) : var_ ? (ad.toLocaleLowerCase() === l.textContent.toLocaleLowerCase() ? '' : TF('ui.ak.hedef', { alan: ad })) : oranli ? TF('ui.ak.hedefOran', { alan: alanAdi(M.oran) }) : T('ui.ak.alanYok');
  s.append(l, k, dugum('small', '', [guven, yer].filter(Boolean).join(' '))); return s;
}
export function formaYaz(tur, kap) {
  const M = ESLE[tur], v = {}, l = []; $$('input[data-olcu]', kap).forEach(e => { const x = parseFloat(e.value); if (isFinite(x) && x > 0) v[e.dataset.olcu] = x; });
  const koy = (id, x) => { const e = document.getElementById(id); if (!e) return; e.value = x; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); l.push(alanAdi(id)); };
  Object.keys(v).forEach(a => { if (M.alan[a]) koy(M.alan[a], v[a]); });
  if (M.oran && v.throat_diameter_mm && v.exit_diameter_mm) koy(M.oran, Math.pow(v.exit_diameter_mm / v.throat_diameter_mm, 2).toFixed(2));
  /* katı: genişleme oranını eski sayfa iki çaptan kendi hesaplar (updateExpansionRatio); yeni ekranın formunda o dinleyici yok */
  if (M.turev && (v.throat_diameter_mm || v.exit_diameter_mm)) { const [t, e] = M.turev.map(a => parseFloat((document.getElementById(a) || {}).value)); if (t > 0 && e > 0) koy(M.turev[2], Math.pow(e / t, 2).toFixed(2)); }
  document.dispatchEvent(new CustomEvent('ui:form-degisti')); document.dispatchEvent(new CustomEvent('ui:form-yazildi', { detail: { kaynak: 'step' } })); return l;
}

/* ---------- meridyen kesit: z yatay, r dikey; alt yarı ayna ---------- */
function kesit(k, p) {
  const C = [['outer', '#c9ced3'], ['inner', '#ffa63d']].filter(([a]) => Array.isArray(p[a]) && p[a].length > 1); if (!C.length) { k.style.height = 'auto'; k.append(dugum('p', 'kunye2', T('ui.ak.kesitYok'))); return () => {}; }
  const N = C.flatMap(([a]) => p[a]), z0 = Math.min(...N.map(q => q[0])), z1 = Math.max(...N.map(q => q[0])), R = Math.max(...N.map(q => q[1])), W = Math.max(280, k.clientWidth || 520), H = 250, s = Math.min((W - 40) / (z1 - z0 || 1), (H - 60) / (2 * R || 1)), x = z => (W - (z1 - z0) * s) / 2 + (z - z0) * s, cy = (H - 26) / 2, y = (r, q) => cy + q * r * s;
  const yol = (l, q) => l.map((n, i) => (i ? 'L' : 'M') + x(n[0]).toFixed(1) + ' ' + y(n[1], q).toFixed(1)).join('');
  k.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T('ui.ak.kesit'))}"><rect class="v" y="4" height="${H - 34}" width="0" fill="rgba(69,226,245,.11)"/>${C.map(([a, r]) => [-1, 1].map(q => `<path d="${yol(p[a], q)}" fill="none" stroke="${r}" stroke-width="1.7" stroke-linejoin="round"/>`).join('')).join('')}<path d="M${x(z0) - 12} ${cy}H${x(z1) + 12}" stroke="rgba(222,238,244,.4)" stroke-dasharray="14 4 3 4"/><text x="${x(z0)}" y="${H - 6}">${esc(TF('ui.ak.boyCap', { l: nf(z1 - z0, 1), d: nf(2 * R, 1) }))}</text></svg>`;
  const v = $('.v', k); return (a, b) => { if (!say(a) || !say(b)) { v.setAttribute('width', 0); return; } v.setAttribute('x', x(Math.min(a, b))); v.setAttribute('width', Math.max(2, Math.abs(b - a) * s)); };
}
const YUZEY = { cylinder: 'ui.ak.y.silindir', cone: 'ui.ak.y.koni', torus: 'ui.ak.y.halka', sphere: 'ui.ak.y.kure' }, TARAF = { inner: 'ui.ak.y.ic', outer: 'ui.ak.y.dis' };
function yuzeyler(l, vurgu) {
  const d = dugum('details', 'akyz'), t = dugum('table'), h = dugum('tr'), th = dugum('thead'), tb = dugum('tbody'); d.append(dugum('summary', '', TF('ui.ak.yuzeyler', { n: l.length }))); ['ui.ak.y.yuzey', 'ui.ak.y.cap', 'ui.ak.y.eksen'].forEach(a => h.append(dugum('th', '', T(a)))); th.append(h); t.append(th, tb); d.append(t);
  l.forEach(c => { const r = dugum('tr'), n = v => say(v) ? nf(v, 1) : '–', tur = [TARAF[c.surface] ? T(TARAF[c.surface]) : '', YUZEY[c.kind] ? T(YUZEY[c.kind]) : String(c.kind || '–')].filter(Boolean).join(' '); r.append(dugum('td', '', tur), dugum('td', '', n(c.d1_mm) + (say(c.d2_mm) && c.d2_mm !== c.d1_mm ? ' → ' + n(c.d2_mm) : '')), dugum('td', '', `${n(c.z0_mm)} – ${n(c.z1_mm)}`)); r.tabIndex = 0; const a = () => vurgu(c.z0_mm, c.z1_mm), k = () => vurgu(); r.onmouseenter = r.onfocus = a; r.onmouseleave = r.onblur = k; tb.append(r); });
  return d;
}
