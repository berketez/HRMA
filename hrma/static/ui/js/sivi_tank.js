/* Sıvı formunda kullanıcının çizdiği tank. Dosya eski Çalkantı sekmesinin ucuna
   (/api/slosh-analysis/tank-geometry) gider; kabul edilen profil gizli
   #tank_geometries kutusunda durur ve /calculate_liquid gövdesine çalkantı
   isteğinin tank_geometrileri biçimiyle girer: {oksitleyici|yakit: {profil_rz_m,
   dosya_adi, sha256, sebep}}. Kutu boşken gövdeye hiçbir şey eklenmez. */
import { $, T, TF, nf, say } from './cekirdek.js';

const UC = '/api/slosh-analysis/tank-geometry', AD = 'tank_geometries', TANK = ['oksitleyici', 'yakit'], BIRIM = ['m', 'mm', 'in'];
{ const u = new URL('../css/sivi_ek.css', import.meta.url).href; if (!document.querySelector(`link[href="${u}"]`)) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = u; document.head.append(l); } }
const oge = (ad, sinif, anahtar) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (anahtar) { e.dataset.i18n = anahtar; e.textContent = T(anahtar); } return e; };
const kutu = () => document.getElementById(AD);

/* gövdeye giren nesne; okunamayan kayıt (elle bozulmuş proje) gönderilmez ve adıyla söylenir */
export function tankDegeri() {
  const h = kutu() ? kutu().value.trim() : ''; if (!h) return undefined;
  try { const v = JSON.parse(h); return v && typeof v === 'object' && Object.keys(v).length ? v : undefined; } catch (e) { return undefined; }
}
/* Ret cümlesi: içe aktarıcının metin anahtarı çalkantı sekmesinin sözlüğündedir
   (tank_geometry.X → panel.calkanti.geo.X); anahtar yoksa sunucunun kendi cümlesi. */
export function geoRet(g, kod) {
  const k = String((g && g.mesaj_anahtari) || '').replace(/^tank_geometry\./, 'panel.calkanti.geo.'), p = {};
  Object.entries((g && g.mesaj_parametreleri) || {}).forEach(([a, v]) => { p[a] = a === 'uc' && window.I18N.has('panel.calkanti.geo.uc.' + v) ? T('panel.calkanti.geo.uc.' + v) : say(v) ? (Number.isInteger(v) ? String(v) : nf(v, 4)) : Array.isArray(v) ? v.map(x => Array.isArray(x) ? x.join('–') : x).join(', ') : String(v == null ? '' : v); });
  if (window.I18N.has(k)) return TF(k, p);
  if (kod === 413) return T('panel.calkanti.retBoyut');
  return (g && g.message) || 'HTTP ' + kod;
}
const durum = (m, tur = '') => { const s = $('[data-tank-durum]'); if (!s) return; s.textContent = m; s.dataset.tankDurum = tur; };
function yaz(v) { const e = kutu(); e.value = v && Object.keys(v).length ? JSON.stringify(v) : ''; e.dispatchEvent(new Event('change', { bubbles: true })); document.dispatchEvent(new CustomEvent('ui:form-yazildi')); tankCiz(); }

/* kullanılan tanklar: ölçü profilin kendisinden (en büyük yarıçap × 2, uçtan uca boy) */
export function tankCiz() {
  const l = $('[data-tank-liste]'); if (!l) return; const v = tankDegeri(); l.replaceChildren();
  if (!v) { if (kutu().value.trim()) durum(T('ui.tk.okunamadi'), 'ret'); return; }
  TANK.filter(t => v[t]).forEach(t => {
    const g = v[t], P = Array.isArray(g.profil_rz_m) ? g.profil_rz_m : [], z = P.map(p => p[1]), s = oge('div', 'tk-s'), a = oge('b'), d = oge('span'), b = oge('button', 'tk-k', 'ui.tk.kaldir'); s.dataset.tank = t;
    a.textContent = T('panel.calkanti.tank.' + t); d.textContent = [g.dosya_adi, P.length ? TF('ui.tk.olcu', { d: nf(2e3 * Math.max(...P.map(p => p[0])), 0), h: nf(1e3 * (Math.max(...z) - Math.min(...z)), 0) }) : ''].filter(Boolean).join(', ');
    b.type = 'button'; b.setAttribute('aria-label', TF('ui.tk.kaldirAd', { ad: a.textContent })); b.onclick = () => { const n = tankDegeri() || {}; delete n[t]; yaz(n); durum(T('ui.tk.kaldirildi')); };
    s.append(a, b, d); l.append(s);
  });
}
async function yukle(dosya, tank, birim, yon) {
  const f = new FormData(); f.append('file', dosya); f.append('birim', birim); if (yon) f.append('ust_yon', yon); durum(T('panel.calkanti.geoOkunuyor'));
  let r, j = null; try { r = await fetch(UC, { method: 'POST', body: f }); } catch (e) { durum(TF('ui.baglantiYok', { neden: e.message }), 'ret'); return; }
  try { j = await r.json(); } catch (e) { j = null; }
  if (!r.ok || !j || j.status !== 'success') { durum(TF('panel.calkanti.geoReddedildi', { reason: geoRet(j, r.status) }), 'ret'); return; }
  const g = j.geometri, k = g.kunye || {}, beyan = (g.sebep || []).map(c => window.I18N.has('panel.calkanti.kod.' + c) ? T('panel.calkanti.kod.' + c) : c);
  yaz({ ...(tankDegeri() || {}), [tank]: { profil_rz_m: g.profil_rz_m, dosya_adi: k.dosya_adi, sha256: k.sha256, sebep: g.sebep || [] } });
  durum([TF('ui.tk.kabul', { ad: T('panel.calkanti.tank.' + tank), v: nf(1e3 * g.geometri.V_ic_m3, 1) }), ...beyan].join(' '), 'tamam');
}
export function tankKur(a) {
  const g = oge('div', 'al tam form-group tk'), l = document.createElement('label'), s = oge('span', '', a.etiket.anahtar), t = document.createElement('textarea'); g.dataset.al = a.alan; l.htmlFor = AD; l.append(s); l.title = T(a.ipucu.anahtar); t.id = AD; t.hidden = true; t.addEventListener('change', tankCiz);
  const sec = (anahtar, secenek) => { const q = oge('label', 'tk-a'), k = oge('span', 'k'), e = document.createElement('select'); secenek.forEach(([v, an, yazi]) => { const o = document.createElement('option'); o.value = v; if (an) { o.dataset.i18n = an; o.textContent = T(an); } else o.textContent = yazi; e.append(o); }); k.append(e); q.append(oge('span', '', anahtar), k); return [q, e]; };
  const [q1, tank] = sec('ui.tk.hangi', TANK.map(v => [v, 'panel.calkanti.tank.' + v])), [q2, birim] = sec('ui.tk.birim', [['', 'ui.tk.sec'], ...BIRIM.map(v => [v, null, v])]);
  const q3 = oge('label', 'tk-a'), k3 = oge('span', 'k'), yon = document.createElement('input'); yon.type = 'text'; yon.autocomplete = 'off'; yon.placeholder = 'x, y, z'; yon.dataset.tankYon = ''; k3.append(yon); q3.append(oge('span', '', 'ui.tk.yon'), k3); q3.title = T('panel.calkanti.help.geo_up'); q2.title = T('panel.calkanti.help.geo_unit'); tank.dataset.tankHangi = ''; birim.dataset.tankBirim = '';
  const d = document.createElement('input'), b = oge('button', 'dug tk-d', 'ui.tk.dosya'); d.type = 'file'; d.hidden = true; d.accept = '.csv,.xyz,.ply,.stl,.step,.stp'; d.dataset.tankDosya = ''; b.type = 'button'; b.onclick = () => { if (!birim.value) { durum(T('ui.tk.birimYok'), 'ret'); birim.focus(); return; } d.click(); };
  d.onchange = async () => { const f = d.files[0]; if (!f) return; if (!birim.value) { d.value = ''; durum(T('ui.tk.birimYok'), 'ret'); return; } b.disabled = true; try { await yukle(f, tank.value, birim.value, yon.value.trim()); } finally { b.disabled = false; d.value = ''; } };
  const li = oge('div', 'tk-l'), du = oge('small'); li.dataset.tankListe = ''; du.dataset.tankDurum = ''; du.setAttribute('role', 'status'); const iki = oge('div', 'tk-i'); iki.append(q2, q3); g.append(l, t, li, q1, iki, d, b, du); return g;
}
