/* Barut ve malzeme katalogları: pencere içinde seçilebilir tablo.
   Kayıtlar /api/propellants ve /api/materials'tan (form.js yükler); seçim
   formun kurallarıyla uygulanır, elle değiştirilen alan ezilmez. */
import { $, $$, T, TF, nf, say, pencere, tost } from '../cekirdek.js';
import * as F from './form.js';
import { cumle, barutAdi, malzemeAdi } from './veri.js';

const hucre = (tr, metin, sinif = '') => { const td = document.createElement('td'); td.textContent = metin; if (sinif) td.className = sinif; tr.append(td); return td; };
const sayi = (v, d) => say(v) ? nf(v, d) : '–';
function tablo(basliklar) {
  const k = document.createElement('div'), t = document.createElement('table'), h = document.createElement('thead'), tr = document.createElement('tr'), g = document.createElement('tbody');
  k.className = 'katk'; t.className = 'kat';
  basliklar.forEach(b => { const th = document.createElement('th'); th.scope = 'col'; th.textContent = b; tr.append(th); });
  h.append(tr); t.append(h, g); k.append(t);
  return { k, g };
}
function satirKur(g, secili, sec, ad, anahtar) {
  const tr = document.createElement('tr'); tr.tabIndex = 0; tr.dataset.kayit = anahtar; tr.setAttribute('role', 'button'); tr.setAttribute('aria-pressed', !!secili); tr.setAttribute('aria-label', ad);
  tr.onclick = sec; tr.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); sec(); } };
  g.append(tr); return tr;
}
const kaynak = v => { const d = document.createElement('details'), s = document.createElement('summary'), p = document.createElement('p'); s.textContent = T('ui.kt.kaynak'); p.textContent = cumle(v) || v; d.append(s, p); d.onclick = e => e.stopPropagation(); d.onkeydown = e => e.stopPropagation(); return d; };

export async function barutPenceresi(sema) {
  const l = F.barutlar(), g = document.createElement('div');
  g.className = 'katp';
  if (!l.length) { const p = document.createElement('p'); p.textContent = T('solid.msg.catalogue_endpoint_unavailable_built_in_fallback'); g.append(p); await pencere({ baslik: T('ui.kt.barutKat'), govde: g, dugmeler: [{ ad: T('ui.tamam'), ana: true, deger: 1 }] }); return; }
  const f = sema.katalog.propellant_family_filter, ust = document.createElement('div'); ust.className = 'hap'; ust.setAttribute('role', 'group'); ust.setAttribute('aria-label', T('solid.ui.family'));
  const { k, g: govde } = tablo([T('solid.ui.name'), T('ui.kt.bilesim'), 'ρ, kg/m³', 'n', 'c*, m/s', 'Tc, K', T('ui.kt.dayanak')]);
  let aile = '', kapat = null;
  const ciz = () => {
    govde.replaceChildren(); const simdi = document.getElementById('propellant_type').value;
    l.filter(p => !aile || p.family === aile).forEach(p => {
      const ad = barutAdi(p.key) === p.key ? p.name || p.key : barutAdi(p.key), tr = satirKur(govde, p.key === simdi, () => kapat(p.key), ad, p.key), a = hucre(tr, '', 'ad'), b = document.createElement('b');
      b.textContent = ad; a.append(b); if (p.source) a.append(kaynak(p.source));
      hucre(tr, [p.oxidizer, p.fuel].filter(Boolean).map(v => cumle(v) || v).join(' + '), 'bil'); hucre(tr, sayi(p.density, 0)); hucre(tr, sayi(p.burn_rate_n, 3)); hucre(tr, sayi(p.c_star, 0)); hucre(tr, sayi(p.flame_temperature, 0)); hucre(tr, F.barutDayanagi(p), 'day');
    });
  };
  f.secenekler.forEach(s => { const b = document.createElement('button'); b.type = 'button'; b.textContent = T(s.metin.anahtar, s.metin.metin); b.setAttribute('aria-pressed', s.value === aile); b.onclick = () => { aile = s.value; $$('button', ust).forEach(x => x.setAttribute('aria-pressed', x === b)); ciz(); }; ust.append(b); });
  g.append(ust, k); g.kur = x => { kapat = x; const s = $('tr[aria-pressed=true]', govde); if (s) s.focus(); }; ciz();
  const p = pencere({ baslik: T('ui.kt.barutKat'), govde: g, dugmeler: [{ ad: T('ui.vazgec'), deger: null }] }); $$('dialog.pen').pop().classList.add('genis');
  const sec = await p; if (!sec) return;
  const s = F.barutSec(sec); if (s) tost(TF('ui.kt.barutUygulandi', { ad: F.secMetni('propellant_type'), n: s.uygulanan }) + (s.korunan ? ' ' + TF('ui.kt.korundu', { n: s.korunan }) : ''));
}

export async function malzemePenceresi(sema) {
  const l = F.malzemeler(), g = document.createElement('div'), h = sema.katalog.material_catalog_target; g.className = 'katp';
  if (!l.length) { const p = document.createElement('p'); p.textContent = T('solid.msg.material_catalogue_unavailable_the_selectors_abo'); g.append(p); await pencere({ baslik: T('ui.kt.malzemeKat'), govde: g, dugmeler: [{ ad: T('ui.tamam'), ana: true, deger: 1 }] }); return; }
  let hedef = h.secenekler[0].value, kapat = null; const ust = document.createElement('div'); ust.className = 'hap'; ust.setAttribute('role', 'group'); ust.setAttribute('aria-label', T('ui.kt.hedef'));
  h.secenekler.forEach(s => { const b = document.createElement('button'); b.type = 'button'; b.textContent = T(s.metin.anahtar, s.metin.metin); b.setAttribute('aria-pressed', s.value === hedef); b.onclick = () => { hedef = s.value; $$('button', ust).forEach(x => x.setAttribute('aria-pressed', x === b)); }; ust.append(b); });
  const { k, g: govde } = tablo([T('solid.ui.name'), 'ρ, kg/m³', T('ui.kt.akma') + ', MPa', T('ui.kt.kopma') + ', MPa', 'E, GPa', T('ui.kt.tmax') + ', K']);
  l.forEach(m => { const ad = malzemeAdi(m.key) === m.key ? m.name || m.key : malzemeAdi(m.key), tr = satirKur(govde, false, () => kapat(m), ad, m.key), a = hucre(tr, '', 'ad'), b = document.createElement('b'); b.textContent = ad; a.append(b); if (m.source) a.append(kaynak(m.source)); hucre(tr, sayi(m.density, 0)); hucre(tr, sayi(m.yield_strength / 1e6, 0)); hucre(tr, sayi(m.ultimate_strength / 1e6, 0)); hucre(tr, sayi(m.elastic_modulus / 1e9, 0)); hucre(tr, sayi(m.max_service_temp, 0)); });
  g.append(ust, k); g.kur = x => { kapat = x; };
  const p = pencere({ baslik: T('ui.kt.malzemeKat'), govde: g, dugmeler: [{ ad: T('ui.vazgec'), deger: null }] }); $$('dialog.pen').pop().classList.add('genis');
  const m = await p; if (!m) return; const s = F.malzemeUygula(m, hedef);
  tost(s === 'yok' ? T('solid.msg.material_family_outside_solver_list') : s === 'korundu' ? T('ui.kt.secimKorundu') : TF('ui.kt.malzemeUygulandi', { ad: m.name || m.key }));
}
