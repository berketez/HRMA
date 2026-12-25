/* Formüller (/yeni/formuller): eski /formulas sayfasının düğümleri, motor türü
   süzgeci ve arama. Metin i18n_formulas.js sözlüğünden (data-i18n) gelir. */
import { hap, hapBagla } from '../cekirdek.js';
import { $, $$, T, TF, E, oge, cerceve, klavye, agac, etkin, dugum, dizgi, sozlukFormulleri, yalin, sozcukler, uyar, boya, dokunus, sabitle, bekle, gecikmeli, basSatir, yazdir } from './ortak.js';

const B = JSON.parse($('#belgeVerisi').textContent), TUR = ['hibrit', 'kati', 'sivi'];
let tur = new URLSearchParams(location.search).get('tur'), q = '', C, SABIT, KAYIT = [];
if (!TUR.includes(tur)) tur = 'tum';

function sayfa() {
  C = cerceve({ ara: T('bl.formulAra') }); SABIT = sabitle(C.ana); C.ara.value = q;
  C.suz.innerHTML = hap({ tum: T('bl.tumu'), hibrit: T('ui.hibrit'), kati: T('ui.kati'), sivi: T('ui.sivi') }, tur, T('bl.motorTuru'));
  hapBagla(C.suz.firstChild, k => { tur = k; const u = new URL(location.href); if (k === 'tum') u.searchParams.delete('tur'); else u.searchParams.set('tur', k); history.replaceState(null, '', u); suz(true); });
  C.ara.addEventListener('input', gecikmeli(() => { q = C.ara.value; suz(true); }));
  const [h1, alt] = B.baslik.map(dugum), g = oge('div', 'bgovde fgovde'); g.append(basSatir(h1, alt, [yazdir()]));
  if (B.not) { const n = oge('div', 'info onnot'), a = oge('a', '', T('bl.bolum14')); a.href = '#nasa-standards'; n.append(dugum(B.not), a); g.append(n); }
  KAYIT = [];
  B.bolumler.forEach(b => {
    const s = oge('section', 'fb'); s.id = b.kimlik; s.append(dugum(b.baslik)); const gi = oge('div', 'fgiris'); gi.append(...b.giris.map(dugum)); s.append(gi);
    b.alt.forEach(a => { const m = oge('article', 'fo'); m.id = a.kimlik; m.dataset.tur = a.tur.join(' '); const h = dugum(a.baslik); m.append(h); if (a.tur[0] !== 'ortak') m.append(oge('p', 'ftur', a.tur.map(t => T('ui.' + t)).join(', '))); m.append(...a.govde.map(dugum)); $$('table', m).forEach(t => { const k = oge('div', 'tkap'); k.tabIndex = 0; k.setAttribute('role', 'group'); k.setAttribute('aria-label', T('bl.degiskenler')); t.replaceWith(k); k.append(t); }); s.append(m); KAYIT.push({ b, a, m, s }); });
    g.append(s);
  });
  const bos = oge('p', 'bbos'); bos.hidden = true; const dip = oge('footer', 'bdip'); dip.append(...B.dip.map(dugum)); g.append(bos, dip); C.ana.replaceChildren(g);
  window.I18N.applyTo(g); sozlukFormulleri(g); ondalik(g); KAYIT.forEach(k => { k.yalin = yalin(k.b.baslik && $('h2', k.s).textContent + ' ' + k.m.textContent); });
  C.ana.addEventListener('scroll', izle, { passive: true }); suz(false); document.title = `${T('ui.formuller')} - HRMA`;
}
/* süzgeç + arama: uymayan alt başlık gizlenir, boş bölüm hem gövdeden hem listeden düşer */
function suz(basa) {
  const soz = sozcukler(q); let n = 0; const say = {};
  KAYIT.forEach(k => { const g = (tur === 'tum' || k.a.tur.includes('ortak') || k.a.tur.includes(tur)) && uyar(k.yalin, soz); k.m.hidden = !g; if (g) { n++; (say[k.b.kimlik] = say[k.b.kimlik] || []).push(k); } });
  B.bolumler.forEach(b => { const s = document.getElementById(b.kimlik); s.hidden = !say[b.kimlik]; $('.fgiris', s).hidden = !!soz.length; });
  agac(C.liste, B.bolumler.filter(b => say[b.kimlik]).map(b => ({ kimlik: b.kimlik, no: b.no, ad: adsiz($('h2', document.getElementById(b.kimlik)).textContent), alt: say[b.kimlik].map(k => ({ kimlik: k.a.kimlik, no: k.a.no, ad: adsiz($('h3', k.m).textContent) })) })));
  $$('.info.onnot,.bdip', E).forEach(e => { e.hidden = !!soz.length; }); const bos = $('.bbos', E); bos.hidden = n > 0; bos.textContent = n ? '' : TF('bl.bulunamadi', { q }); C.durum(soz.length || tur !== 'tum' ? TF('bl.formulBasligi', { n, t: KAYIT.length }) : ''); boya(C.ana, soz); if (basa) C.ana.scrollTop = 0; izle();
}
/* Sözlükte olmayan tablo hücreleri (değer aralıkları) da Türkçede virgülle yazılır; eski sayfanın syncDecimals kuralı. */
const ondalik = g => { if (window.I18N.lang === 'tr') $$('td:not([data-i18n])', g).forEach(c => { if (!c.children.length) c.textContent = c.textContent.replace(/(\d)\.(\d)/g, '$1,$2'); }); };
const adsiz = s => s.replace(/^\s*\d+(\.\d+)*\.?\s+/, '');
function izle() { const d = SABIT.al(); if (d) return etkin(C.liste, d.ust, d.alt); const ust = C.ana.getBoundingClientRect().top + 90; let s = null; for (const k of KAYIT) { if (k.m.hidden) continue; if (!s || k.m.getBoundingClientRect().top <= ust) s = k; else break; } if (C.ana.scrollTop < 40) return etkin(C.liste, s && s.b.kimlik); if (s) etkin(C.liste, s.b.kimlik, s.a.kimlik); }
function git(odak) {
  let h; try { h = decodeURIComponent(location.hash.slice(1)); } catch (e) { return; } const e = h && document.getElementById(h); if (!e || !C.ana.contains(e)) return; if (e.hidden || e.closest('[hidden]')) { q = C.ara.value = ''; tur = 'tum'; $$('.bsuz button', E).forEach(b => b.setAttribute('aria-pressed', b.dataset.k === 'tum')); suz(false); }
  e.scrollIntoView({ block: 'start' }); const k = KAYIT.find(x => x.m === e || x.s === e); if (k) SABIT.koy(k.b.kimlik, k.m === e ? k.a.kimlik : null); if (odak) { const b = $('h2,h3', e); b.tabIndex = -1; b.focus({ preventScroll: true }); } izle();
}
export async function kur() {
  sayfa(); klavye(); git(false); addEventListener('hashchange', () => git(true));
  window.I18N.onChange(() => { const y = C.ana.scrollTop; sayfa(); C.ana.scrollTop = y; dizgi(C.ana); });
  /* dizgi yükseklikleri değiştirir; kullanıcı dokunmadıysa hedef yerine oturtulur
     (tarayıcının kendi kaydırma düzeltmesinden sonra) */
  const y = dokunus(); await dizgi(C.ana); await bekle(60); if (!y()) git(false);
}
