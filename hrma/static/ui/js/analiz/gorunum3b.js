/* 3B alan görünümü: alan seçici, renk çubuğu, kesit düzlemi sürgüsü, bakış.
   "3B akış" ve CFD alanının "3B sahnede göster"i aynı görünümü kullanır. */
import { $, T, TF, nf, hap, hapBagla } from '../cekirdek.js';
import { cubuk, okuma } from './alan.js';
import { motorKaydi3b } from './motor3b.js';
export const ALAN = { mach: { c: 0, ad: 'ui.mach', tam: 'ui.az.machTam', b: '', d: 2, rampa: 'hiz' }, pressure: { c: 1, ad: 'ui.az.basinc', tam: 'ui.az.basincTam', b: 'bar', d: 2, rampa: 'sicak' }, temperature: { c: 2, ad: 'ui.sicaklik', tam: 'ui.az.gazSicakligi', b: 'K', d: 0, rampa: 'sicak' } };
const S = { alan: 'mach', kip: 'boyuna', yer: 'nozul' }; /* seçim koşular arasında kalır */
const sinirlar = bloklar => { const a = [Infinity, Infinity, Infinity], b = a.map(v => -v); bloklar.forEach(q => { for (let i = 0; i < q.v.length; i++) { const c = i % 3; if (q.v[i] < a[c]) a[c] = q.v[i]; if (q.v[i] > b[c]) b[c] = q.v[i]; } }); return a.map((v, c) => [v, b[c]]); };
/* o: { motor, bloklar, xBogaz [m], alanDegisti(ad), konumDegisti(kip, mm) } → { birak } ya da null (neden yazıldı) */
export async function gorunum3b(kap, o) {
  let kayit, M; const oldu = { birakildi: false }; kap.birak(() => { oldu.birakildi = true; if (oldu.s) oldu.s.birak(); });
  if (typeof window.THREE === 'undefined') { kap.neden(T('ui.webglYok')); return null; } kap.sahne.innerHTML = `<p class="an-bek"></p>`; kap.sahne.firstChild.textContent = T('ui.az.a3.cadBekle');
  try { M = await import('./sahne3b.js'); if (M.webglYok()) throw new Error(T('ui.webglYok')); kayit = await motorKaydi3b(o.motor); } catch (e) { if (!oldu.birakildi) kap.neden(e.message); return null; } if (oldu.birakildi) return null;
  const L = sinirlar(o.bloklar), A = () => { const a = ALAN[S.alan]; return { c: a.c, tam: T(a.tam), min: L[a.c][0], max: L[a.c][1], rampa: a.rampa }; };
  kap.ust.innerHTML = hap(Object.fromEntries(Object.entries(ALAN).map(([k, a]) => [k, T(a.ad)])), S.alan, T('ui.alanSec')) + cubuk(A(), ALAN[S.alan].d);
  const s = oldu.s = new M.AkisSahnesi(kap.sahne, { kayit, bloklar: o.bloklar, xBogaz: o.xBogaz, ad: T('ui.az.a3.gorselAd'), bosOku: T('ui.az.a3.ipucu'), okuEl: kap.oku, A, satir: (v, n) => okuma([['x', nf(n.x, 1), 'mm'], ['r', nf(n.r, 1), 'mm'], ...Object.values(ALAN).map(a => [T(a.ad), nf(v[a.c], a.d), a.b])]) });
  kap.oku.textContent = T('ui.az.a3.ipucu'); const k = document.createElement('div'); k.className = 'an-3k'; kap.sahne.after(k);
  k.innerHTML = hap({ boyuna: T('ui.az.a3.boyuna'), enine: T('ui.az.a3.enine') }, S.kip, T('ui.az.a3.kesit')) + `<label class="an-sur"><span></span><input class="kaydir" type="range" min="0" max="1000"><b></b></label>` + hap({ nozul: T('ui.az.a3.nozul'), motor: T('ui.butunMotor') }, S.yer, T('ui.az.a3.bakis'));
  const [hk, hy] = k.querySelectorAll('.hap'), g = $('input', k), yaz = mm => { $('.an-sur span', k).textContent = T('ui.az.a3.' + (S.kip === 'enine' ? 'xDuzlem' : 'zDuzlem')); $('.an-sur b', k).textContent = nf(mm, 1) + ' mm'; g.style.setProperty('--o', g.value / 10 + '%'); g.setAttribute('aria-valuetext', nf(mm, 1) + ' mm'); if (o.konumDegisti) o.konumDegisti(S.kip, mm); };
  g.oninput = () => yaz(s.konum(g.value / 1000)); const kip = a => { S.kip = a; s.kipYap(a); g.value = Math.round(1000 * s.oran()); g.setAttribute('aria-label', T('ui.az.a3.' + (a === 'enine' ? 'xDuzlem' : 'zDuzlem'))); yaz(a === 'enine' ? s.xs - s.m.xb : s.d); };
  hapBagla(hk, kip); hapBagla(hy, a => { S.yer = s.yer = a; s.yak = 1; s.ciz(); }); s.yer = S.yer; kip(S.kip);
  hapBagla($('.hap', kap.ust), a => { S.alan = a; $('.an-cub', kap.ust).outerHTML = cubuk(A(), ALAN[a].d); s.boya(); if (o.alanDegisti) o.alanDegisti(a); }); if (o.alanDegisti) o.alanDegisti(S.alan); window.HRMAAnaliz.sahne3b = s; return s;
}
