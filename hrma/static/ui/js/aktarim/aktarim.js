/* "Dışa aktar" menüsü: üç motor ekranının ortak bileşeni.

   Ekrandan okuduğu dört şey, üç ekranın zaten yayımladığıdır:
     <html data-ekran>            motor türü (hibrit | kati | sivi)
     window.currentResults        son hesabın yanıtı
     #ekran.bayat                 girdiler son hesaptan sonra değişti
     #hesapla[disabled]           hesap sürüyor
   Kanca: cekirdek.js sonunda tek satır, import('./aktarim/aktarim.js').
   Biçemini (aktarim.css) ve sözlüğünü (i18n_ui_aktarim.js) kendisi getirir. */
import { $, $$, T, TF, esc, nf, IK, tost, hap, hapBagla } from '../cekirdek.js';
import { ISTEK } from './govde.js';
import { dosyaIste, neden } from './is.js';
import { raporGrafigiGerekli, raporGrafikleri, sonucGrafikleri } from './grafik.js';
import { alanKapisi } from './excel.js';
import { cadAl } from './cadal.js';

const E = document.getElementById('ekran'), TUR = document.documentElement.dataset.ekran;
const RAPOR = { hibrit: ['summary', 'technical'], kati: ['summary', 'technical', 'complete'], sivi: ['summary', 'technical', 'complete'] };
/* kesit ve montaj çizimi yoksa CAD satırlarının ortak nedeni */
const geoYok = y => TUR === 'hibrit' || y.motor_geometry ? '' : (TUR === 'sivi' && alanKapisi(y, 'motor_geometry')) || T('ui.ak.geoYok');
const engAlani = a => T({ burn_time: 'ui.k.yanma', propellant_mass: 'ui.ak.iticiKutle', total_impulse: 'ui.ak.toplamImpuls', thrust_curve: 'ui.ak.itkiEgrisi' }[a] || '', String(a).replace(/_/g, ' '));
function engYok(y) { const h = y.openrocket && y.openrocket.eng_error; if (!h) return ''; const a = Array.isArray(h.missing_fields) ? h.missing_fields : []; return a.length ? TF('ui.ak.engEksik', { liste: a.map(engAlani).join(', ') }) : T('ui.ak.engUretilmedi'); }
function engNotu(y) { const z = y.openrocket && y.openrocket.eng_envelope_warning; if (!z) return ''; const k = 'ui.ak.zarf.' + z.error; return window.I18N.has(k) ? T(k) : TF('ui.ak.zarfBilinmez', { kod: String(z.error || '?') }); }
const tankYok = y => { const t = y.propellant_tanks; return !t || typeof t !== 'object' ? T('ui.ak.tankYok') : t.status === 'not_modelled' ? T('ui.ak.tankSure') : ''; };

/* satır: [ad, neden hazır değil (yanıttan), kalıcı not] */
const SATIR = {
  pdf: {}, excel: {}, grafik: { yok: y => sonucGrafikleri(y).length ? '' : T('ui.ak.grafikYok') },
  step: { yok: geoYok }, stl: { yok: geoYok }, dxf: { yok: geoYok }, cizim: { yok: geoYok }, tank: { yok: tankYok },
  eng: { yok: engYok, not: engNotu }, paket: { yok: geoYok }
};
const GRUP = [['rapor', ['pdf', 'excel', 'grafik']], ['openrocket', ['eng', 'ork']], ['cad', ['step', 'stl', 'dxf', 'cizim', ...(TUR === 'sivi' ? ['tank'] : []), 'paket']]];

const UZUN = 210;                          /* bundan uzun gerekçe kısa gösterilir, "Tamamı" ile açılır */
const D = { rapor: 'summary', grafik: 'motor', is: {}, sonuc: undefined, acik: false };
const Y = () => { const y = window.currentResults; return y && typeof y === 'object' ? y : null; };
export function kilit() { const h = $('#hesapla'); return h && h.disabled ? 'suruyor' : !Y() ? 'yok' : E.classList.contains('bayat') ? 'bayat' : ''; }
const boyut = b => b < 1024 ? b + ' B' : b < 1048576 ? nf(b / 1024) + ' KB' : nf(b / 1048576, 1) + ' MB';
const satirAdi = k => T(`ui.ak.${k}`), aciklama = k => k === 'pdf' ? T('ui.ak.pdf.' + D.rapor + (TUR === 'hibrit' && D.rapor === 'technical' ? 'H' : '')) : k === 'excel' || k === 'stl' ? T(`ui.ak.${k}N.${TUR}`) : T(`ui.ak.${k}N`);
/* figür adı: sözlükte yoksa figürün kendi başlığı */
const cevir = m => window.I18N.lang !== 'en' && window.I18N.chartText ? window.I18N.chartText(m) : m;
function grafikAdi([k, v]) { if (window.I18N.has('ui.ak.gr.' + k)) return T('ui.ak.gr.' + k); const t = (JSON.parse(v).layout || {}).title; return cevir((t && t.text) || (typeof t === 'string' ? t : '') || k.replace(/_/g, ' ')); }
/* figür sunucudan İngilizce gelir; ekranın dilinde yazılır (sayılar aynen kalır) */
function grafikMetni(v) {
  if (window.I18N.lang === 'en') return v; const f = JSON.parse(v), L = f.layout || {}, b = o => { if (!o) return; if (typeof o.title === 'string') o.title = cevir(o.title); else if (o.title && o.title.text) o.title.text = cevir(o.title.text); };
  b(L); Object.keys(L).forEach(k => { if (/^[xyz]axis/.test(k)) b(L[k]); if (/^scene/.test(k)) ['xaxis', 'yaxis', 'zaxis'].forEach(a => b(L[k][a])); }); (L.annotations || []).forEach(a => { if (typeof a.text === 'string') a.text = cevir(a.text); });
  f.data.forEach(i => { if (typeof i.name === 'string') i.name = cevir(i.name); b(i); b(i.colorbar); }); return JSON.stringify(f);
}

/* ---------- iskelet ---------- */
const satirHtml = k => `<li class="aks" data-ak="${k}"><div class="aky"><b>${esc(satirAdi(k))}</b><p>${esc(aciklama(k))}</p>${k === 'pdf' ? hap(Object.fromEntries(RAPOR[TUR].map(r => [r, T('ui.ak.tur.' + r)])), D.rapor, T('ui.ak.pdf')) : k === 'grafik' ? `<select aria-label="${esc(T('ui.ak.grafikSec'))}"></select>` : ''}<div class="akd" role="status"></div></div><button class="dug" type="button">${esc(T(k === 'ork' ? 'ui.ak.eskide' : 'ui.ak.indir'))}<span class="gizli"> ${esc(satirAdi(k))}</span></button></li>`;
const menuHtml = () => `<summary><span>${esc(T('ui.ak.dugme'))}</span><em></em>${IK.asagi}</summary><div class="akp" role="group" aria-label="${esc(T('ui.ak.dugme'))}"><div class="akh" id="akh" role="status"></div><div class="aki">${GRUP.map(([g, l]) => `<section class="akg-${g}"><h2>${esc(T('ui.ak.g.' + g))}</h2><ul>${l.map(satirHtml).join('')}</ul></section>`).join('')}</div><div class="aks akal"><div class="aky"><b>${esc(T('ui.cadAl'))}</b><p>${esc(T('ui.ak.cadN'))}</p></div><button class="dug" type="button" data-cadal>${esc(T('ui.ak.dosyaSec'))}</button></div></div>`;

let menu = null;
function kurMenu() {
  const u = $('.ust', E), p = u && $('.menu', u); if (!p || $('.akm', u)) return;
  menu = document.createElement('details'); menu.className = 'menu akm'; menu.innerHTML = menuHtml(); p.after(menu);
  const k = $('.akp', menu); k.addEventListener('click', e => { e.stopPropagation(); const b = e.target.closest('button'); if (!b) return; if (b.dataset.cadal !== undefined) { menu.open = false; cadAl(TUR); } else if (b.dataset.hes !== undefined) $('#hesapla').click(); else if (b.dataset.kes) kes(b.dataset.kes); else if (b.dataset.tam !== undefined) { b.previousElementSibling.className = ''; b.remove(); } else if (b.classList.contains('dug') && b.closest('.aks')) iste(b.closest('.aks').dataset.ak); });
  hapBagla($('[data-ak=pdf] .hap', k), r => { D.rapor = r; $('[data-ak=pdf] p', k).textContent = aciklama('pdf'); sil('pdf'); });
  $('[data-ak=grafik] select', k).addEventListener('change', e => { D.grafik = e.target.value; sil('grafik'); });
  k.addEventListener('keydown', e => { if (!['ArrowDown', 'ArrowUp'].includes(e.key) || e.target.tagName === 'SELECT') return; const l = $$('button:not([disabled]),select:not([disabled])', k), i = l.indexOf(document.activeElement), n = l[(i + (e.key === 'ArrowDown' ? 1 : -1) + l.length) % l.length]; if (n) { e.preventDefault(); n.focus(); } });
  menu.addEventListener('toggle', () => { D.acik = menu.open; if (menu.open) { $$('.menu[open]').forEach(m => { if (m !== menu) m.open = false; }); yaz(); yerles(); } }); if (D.acik) menu.open = true; yaz();
}
/* panel pencerenin sağından taşmasın */
function yerles() { const p = $('.akp', menu); p.style.setProperty('--kay', '0px'); const t = p.getBoundingClientRect().right + 12 - document.documentElement.clientWidth; if (t > 0) p.style.setProperty('--kay', -t + 'px'); }

/* ---------- durum ---------- */
function yaz() {
  if (!menu) return; const y = Y(), kl = kilit();
  if (y !== D.sonuc) { D.sonuc = y; Object.keys(D.is).forEach(k => { if (D.is[k].bitti) delete D.is[k]; }); secenekler(y); }
  const h = $('.akh', menu); if (h.dataset.k !== kl || !h.firstChild) {
    h.dataset.k = kl; h.innerHTML = kl === 'suruyor' ? IK.bilgi : kl ? IK.uyari : IK.tamam; const s = document.createElement('span'); s.textContent = T('ui.ak.durum.' + (kl || 'hazir')); h.append(s);
    if (kl === 'yok' || kl === 'bayat') { const b = document.createElement('button'); b.type = 'button'; b.className = 'dug'; b.dataset.hes = ''; b.textContent = T('ui.hesapla'); h.append(b); }
  }
  $$('.aks[data-ak]', menu).forEach(s => { const k = s.dataset.ak; if (k === 'ork') { durumYaz(s, '', T('ui.ak.orkYok')); return; } const S = SATIR[k], yok = y && S.yok ? S.yok(y) : '', i = D.is[k], b = $('.dug', s); b.disabled = !!kl || !!yok || (!!i && !i.bitti); b.setAttribute('aria-describedby', 'akh'); const c = $('select', s); if (c) c.disabled = !!kl || !!yok; satirDurumu(s, k, y, yok, i); });
  sureYaz();
}
function durumYaz(s, sinif, metin, ek) {
  const d = $('.akd', s), imza = sinif + '|' + metin + '|' + (ek || ''); if (d.dataset.i === imza) return; d.dataset.i = imza; d.className = 'akd ' + sinif; d.innerHTML = { indi: IK.tamam, hata: IK.uyari, yok: IK.bilgi, not: IK.bilgi }[sinif] || ''; if (!metin) { d.textContent = ''; return; }
  const m = document.createElement('span'); m.textContent = metin; d.append(m); if (ek) { const b = document.createElement('button'); b.type = 'button'; b.dataset.kes = s.dataset.ak; b.textContent = T('ui.vazgec'); d.append(b); }
  else if (sinif === 'hata' && metin.length > UZUN) { const b = document.createElement('button'); b.type = 'button'; b.dataset.tam = ''; b.textContent = T('ui.ak.tamami'); m.className = 'kisa'; d.append(b); }
}
function satirDurumu(s, k, y, yok, i) {
  if (i && !i.bitti) return durumYaz(s, 'surer', i.durum === 'sira' ? T('ui.ak.sirada') : `${T(i.durum === 'grafik' ? 'ui.ak.ciziliyor' : 'ui.ak.hazirlaniyor')} ${nf(Math.floor((Date.now() - i.t0) / 1000))} s`, 1);
  if (yok) return durumYaz(s, 'yok', yok);
  if (i && i.hata) return durumYaz(s, 'hata', i.hata);
  if (i && i.ad && !i.eski && kilit()) return durumYaz(s, '', '');      /* indirilen dosya artık ekrandaki girdilere ait değil */
  if (i && i.ad && i.eksik) return durumYaz(s, 'hata', i.eksik);
  if (i && i.ad) return durumYaz(s, 'indi', `${i.ad}, ${boyut(i.boyut)}${i.eski ? '. ' + T('ui.ak.eskiSonuc') : ''}`);
  const n = y && SATIR[k].not ? SATIR[k].not(y) : ''; durumYaz(s, n ? 'not' : '', n);
}
function secenekler(y) { const s = $('[data-ak=grafik] select', menu), l = y ? sonucGrafikleri(y) : []; s.replaceChildren(...l.map(g => { const o = document.createElement('option'); o.value = g[0]; o.textContent = grafikAdi(g); return o; })); if (l.length && !l.some(g => g[0] === D.grafik)) D.grafik = l[0][0]; s.value = D.grafik; s.hidden = !l.length; }
/* menü kapalıyken süren iş üst çubukta görünür */
function sureYaz() { const e = $('summary em', menu), k = Object.keys(D.is).find(a => !D.is[a].bitti && D.is[a].durum !== 'sira'); e.textContent = k ? `${satirAdi(k)} ${nf(Math.floor((Date.now() - D.is[k].t0) / 1000))} s` : ''; }
const sil = k => { if (D.is[k] && D.is[k].bitti) delete D.is[k]; yaz(); };
function kes(k) { const i = D.is[k]; if (i && !i.bitti) { i.kes.abort(); i.bitti = true; delete D.is[k]; yaz(); } }

/* paket indi ama içinde üretilemeyen parça var: hangisi, neden */
const PARCA = { 'STL solids': 'stl', 'DXF manufacturing profile': 'dxf', 'Technical drawing PDF': 'cizim', 'STEP solids (build123d)': 'step' };
function paketNotu(l) { if (l === null) return T('ui.ak.manifestYok'); return l && l.length ? TF('ui.ak.paketEksik', { liste: l.map(([p, n]) => `${PARCA[p] ? satirAdi(PARCA[p]) : p.startsWith('OpenRocket') ? satirAdi('eng') : p} (${neden(n)})`).join('; ') }) : ''; }

/* ---------- iş: bir seferde tek dosya, sıradakiler bekler ---------- */
let kuyruk = Promise.resolve(), saat = 0;
function iste(k) {
  if (k === 'ork') { location.href = '/yeni/ucus#ork'; return; }
  if (kilit() || (D.is[k] && !D.is[k].bitti)) return;
  const y = Y(), i = D.is[k] = { durum: 'sira', kes: new AbortController(), t0: Date.now(), y, rapor: D.rapor, grafik: D.grafik };
  saat = saat || setInterval(() => { if (!Object.values(D.is).some(a => !a.bitti)) { clearInterval(saat); saat = 0; } yaz(); }, 250);
  yaz(); kuyruk = kuyruk.then(() => yurut(k, i));
}
async function yurut(k, i) {
  if (i.bitti) return;
  try {
    /* ekran bayat hükmünü girdiden 60 ms sonra verir; kilit istekten hemen önce yeniden okunur */
    await new Promise(t => setTimeout(t, 90)); const kl = kilit(); if (kl || Y() !== i.y) throw new Error(T('ui.ak.durum.' + (kl || 'bayat')));
    i.t0 = Date.now(); const o = { rapor: i.rapor }, s = i.kes.signal;
    if (k === 'pdf' && raporGrafigiGerekli(TUR, i.rapor)) { i.durum = 'grafik'; yaz(); try { o.grafikler = await raporGrafikleri(TUR, i.y, s); } catch (e) { throw s.aborted ? e : new Error(TF('ui.ak.grafikHata', { neden: e.message })); } }
    if (k === 'grafik') { const g = sonucGrafikleri(i.y).find(a => a[0] === i.grafik); o.grafik = grafikMetni(g[1]); o.baslik = grafikAdi(g); }
    if (s.aborted) return; i.durum = 'istek'; yaz(); const r = await dosyaIste(ISTEK[k](TUR, i.y, o), s); i.ad = r.ad; i.boyut = r.boyut; if (k === 'paket') i.eksik = paketNotu(r.eksik); i.eski = Y() !== i.y || kilit() === 'bayat';
  } catch (e) { if (i.kes.signal.aborted) return; i.hata = String(e.message || e); } finally { i.bitti = true; yaz(); }
  if (!menu.open) tost(i.hata ? TF('ui.ak.tostHata', { ad: satirAdi(k), neden: i.hata }) : i.eksik ? `${i.ad}. ${i.eksik}` : TF('ui.ak.tostIndi', { ad: i.ad }), i.hata || i.eksik ? 9000 : 4200);
}

/* ---------- kuruluş ---------- */
const getir = (tag, o) => new Promise(b => { const e = document.createElement(tag); Object.assign(e, o); e.onload = e.onerror = b; document.head.append(e); });
if (E && RAPOR[TUR]) {
  await Promise.all([getir('link', { rel: 'stylesheet', href: '/static/ui/css/aktarim.css' }), getir('script', { src: '/static/ui/i18n/i18n_ui_aktarim.js' })]);
  kurMenu();
  /* üst çubuk dil değişince yeniden kurulur; bayat sınıfı ve hesap düğmesi izlenir */
  new MutationObserver(l => { if (l.some(q => q.type === 'childList' && q.target === E)) kurMenu(); yaz(); }).observe(E, { childList: true, attributes: true, attributeFilter: ['class'] });
  const h = $('#hesapla'); if (h) new MutationObserver(yaz).observe(h, { attributes: true, attributeFilter: ['disabled'] });
  addEventListener('resize', () => { if (menu && menu.open) yerles(); });
  /* açılıştaki "CAD'den al": tür seçilince bu ekran menüsü açık gelir (dosya penceresini tarayıcı ancak tıklamayla açar) */
  if (menu && new URLSearchParams(location.search).has('cadal')) { menu.open = true; $('[data-cadal]', menu).focus(); }
}
