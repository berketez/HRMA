/* Analiz ekranındaki motorun 3B kaydı: CAD planı sunucudan, kayıt motorun kendi
   ekranının işlevinden (sivi_veri.js, hibrit/veri.js, kati/veri.js). */
import { T, TF, SRV } from '../cekirdek.js';
const MODUL = { liquid: '../sivi_veri.js', hybrid: '../hibrit/veri.js', solid: '../kati/veri.js' };
const BELLEK = new WeakMap();
async function kur(k) {
  const hib = k.tur === 'hybrid', ham = hib ? k.sonuc.motor || k.sonuc : k.sonuc, sonuc = hib ? Object.assign({ fuel_type: (k.govde || {}).fuel_type }, ham) : ham; let d, r;
  /* motor-plani yalnız dönel parçaları verir; çok portlu yakıt bloğu dönel değildir, hibrit kendi ekranının planını kullanır */
  try { r = await fetch(hib ? '/api/ui/cad-plan' : '/api/ui/analiz/motor-plani', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: k.tur, results: sonuc }) }); d = await r.json(); } catch (e) { throw new Error(TF('ui.cadYok', { neden: e.message })); }
  if (!r.ok || d.status !== 'ok') throw new Error(TF('ui.cadYok', { neden: SRV(d.message || d.status || 'HTTP ' + r.status) }));
  const V = await import(MODUL[k.tur]), eski = window.HibritKural; let m;
  /* hibrit modeli uyarı metinlerini form kural betiğinden okur; o betik bu sayfada yok ve uyarılar burada gösterilmez */
  if (k.tur === 'hybrid' && !eski) window.HibritKural = { metin: () => '', kritik: () => false, bilgi: () => false, uyarilar: () => [] };
  try { m = V.modelKur(k.tur === 'hybrid' && !k.sonuc.motor ? { motor: k.sonuc } : k.sonuc, k.govde || {}, d); } finally { if (!eski) delete window.HibritKural; }
  const kayit = V.motorKaydi(m); if (!kayit) throw new Error(T('ui.az.a3.motorKaydi'));
  if (m.K && m.K.tane && m.K.tane.duzen) kayit.tane = m.K.tane; /* çok portlu blok dönel değildir: sahne portYaz ile kurar */
  return kayit;
}
export const motorKaydi3b = k => { if (!BELLEK.has(k)) { const p = kur(k); BELLEK.set(k, p); p.catch(() => BELLEK.delete(k)); } return BELLEK.get(k); };
