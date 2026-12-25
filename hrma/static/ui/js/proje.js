/* Proje deposu: mevcut /api/projects uçları (hrma/utils/projects_api.py) ve
   proje listesi/adlandırma pencereleri. */
import { T, TF, SRV, say, nf, pencere, tost } from './cekirdek.js';
import './binlik.js';   /* "25.000" yazılınca kutunun altında nasıl okunduğu söylenir */
export const YOL = { hybrid: '/yeni/hibrit', solid: '/yeni/kati', liquid: '/yeni/sivi' };
export const TURAD = t => ({ hybrid: T('ui.hibrit'), solid: T('ui.kati'), liquid: T('ui.sivi') })[t] || '–';
export const adresi = (tur, ad) => YOL[tur] + '?project=' + encodeURIComponent(ad);

/* açılmayan dosyanın nedeni ekranın dilinde ve düz sözle; sunucunun ayrıntısı ipucunda kalır */
const bozukNeden = (tur, metin) => tur && window.I18N.has('ui.pn.' + tur) ? T('ui.pn.' + tur) : SRV(metin || '');
async function iste(u, s) { const r = await fetch(u, s); let d = null; try { d = await r.json(); } catch (e) { d = null; } if (!r.ok || !d) { const h = new Error(bozukNeden(d && d.reason_kind, (d && (d.error || d.message)) || 'HTTP ' + r.status)); h.status = r.status; throw h; } return d; }
export async function liste() { const d = await iste('/api/projects'); if (!Array.isArray(d.projects)) throw new Error('HTTP 200'); return d.projects; }
export const yukle = ad => iste('/api/projects/load/' + encodeURIComponent(ad));
export const kaydet = (ad, payload, uzerine) => iste('/api/projects/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: ad, payload, overwrite: !!uzerine }) });

/* Liste satırının itki ve Isp'si: kayıttaki özet; taban adı kayıttan ya da motor türünden (project_bar.js summaryMini kuralı) */
export function ozet(p) {
  const o = p.results_summary || {}, tb = { sea_level: T('ui.denizSeviyesi'), design_point: T('ui.tasarimNoktasi'), design_ambient: o.isp_ambient_mode === 'vacuum' ? T('ui.vakum') : T('ui.tasarimOrtami') }, taban = tb[o.isp_basis] || tb[{ solid: 'sea_level', liquid: 'sea_level', hybrid: 'design_point' }[p.motor_type]] || '';
  const F = say(o.thrust_N) ? [o.thrust_N, p.motor_type === 'liquid' ? taban : ''] : say(o.peak_thrust_N) ? [o.peak_thrust_N, T('ui.tepe')] : null, s = document.documentElement.dataset.surum;
  const surum = (F || say(o.isp_s)) && o.computed_with_version !== s ? (o.computed_with_version ? TF('proj.summaryOldVersion', { version: o.computed_with_version }, 'computed with v{version}') : T('proj.summaryVersionUnknown', 'computed with an older version')) : '';
  return { itki: F ? nf(F[0] / 1000, 1) : null, itkiNot: F ? F[1] : '', isp: say(o.isp_s) ? nf(o.isp_s, 1) : null, ispNot: taban, surum };
}

/* Bütün projeler penceresi */
export async function projeAcPenceresi() {
  let l; try { l = await liste(); } catch (e) { tost(TF('ui.projeOkunamadi', { neden: e.message })); return; }
  const g = document.createElement('div'); g.className = 'pliste';
  if (!l.length) { const p = document.createElement('p'); p.textContent = T('ui.projeYok'); g.append(p); }
  let kapat; g.kur = k => { kapat = k; };
  l.forEach(p => { const b = document.createElement('button'); b.type = 'button'; const a = document.createElement('b'), s = document.createElement('span'); a.textContent = p.name; const o = ozet(p); s.textContent = p.corrupt ? TF('ui.projeBozuk', { neden: bozukNeden(p.reason_kind, p.reason) }) : [TURAD(p.motor_type), o.itki ? o.itki + ' kN' : '', o.isp ? 'Isp ' + o.isp + ' s' : '', p.updated_at ? String(p.updated_at).slice(0, 16).replace('T', ' ') : ''].filter(Boolean).join(', '); if (p.corrupt) b.title = p.reason || ''; b.append(a, s); b.disabled = !!p.corrupt || !YOL[p.motor_type]; b.onclick = () => kapat(p); g.append(b); });
  return pencere({ baslik: T('ui.projeAc'), govde: g, dugmeler: [{ ad: T('ui.vazgec'), deger: null }] });
}
/* ad kuralı: project_bar.js validName (sunucu ayrıca denetler) */
const AYRIK = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
export const adGecerli = a => /^[A-Za-z0-9çğıöşüÇĞİÖŞÜ _.\-]{1,80}$/.test(a) && a[0] !== '.' && !/[. ]$/.test(a) && !AYRIK.test(a);
export function adSor(ilk) {
  const g = document.createElement('div'); g.className = 'padi'; const l = document.createElement('label'), i = document.createElement('input'), u = document.createElement('small'); l.textContent = T('ui.projeAdi'); l.htmlFor = 'projeAdi'; i.id = 'projeAdi'; i.maxLength = 80; i.value = ilk || ''; u.hidden = true; u.textContent = T('ui.adGecersiz'); g.append(l, i, u); g.kur = () => { i.focus(); i.select(); };
  return pencere({ baslik: T('ui.farkliKaydet').replace('…', ''), govde: g, dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.kaydet'), ana: true, deger: () => { const v = i.value.trim(); if (!adGecerli(v)) { u.hidden = false; i.setAttribute('aria-invalid', 'true'); i.focus(); return undefined; } return v; } }] });
}
/* üç motor türünden biri */
export function turSor(baslik, metin) { return pencere({ baslik, metin, dugmeler: [{ ad: T('ui.vazgec'), deger: null }, ...['hybrid', 'solid', 'liquid'].map(t => ({ ad: TURAD(t), deger: t }))] }); }
