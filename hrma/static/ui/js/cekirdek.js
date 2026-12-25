/* Yeni arayüzün ortak parçaları: seçici kısayolları, çeviri köprüsü, sayı
   biçimi, simgeler, üst çubuk, bildirim. Metinler static/ui/i18n sözlüğünden
   (I18N.register) gelir; sayı ayırıcısı I18N'in etkin dilidir. */
export const $ = (s, k = document) => k.querySelector(s), $$ = (s, k = document) => [...k.querySelectorAll(s)], RAD = Math.PI / 180;
export const sakin = matchMedia('(prefers-reduced-motion: reduce)');
export const dil = () => (window.I18N && window.I18N.lang) || 'en';
export const T = (k, yedek) => window.I18N ? window.I18N.t(k, yedek) : (yedek || k);
export const TF = (k, p, yedek) => window.I18N ? window.I18N.tf(k, p, yedek) : (yedek || k);
export const SRV = v => (window.I18N && typeof window.I18N.serverText === 'function') ? window.I18N.serverText(v) : v;
/* malzeme kaydının İngilizce adı → ekran dili: önce sunucu metni sözlüğü, sonra ısıl işlem sözcüğü */
export const malzemeTr = v => { const s = v ? String(SRV(String(v))) : v; return s === v && s && window.I18N.lang === 'tr' ? s.replace(/\baged\)/, 'yaşlandırılmış)').replace(/\bannealed\)/, 'tavlanmış)') : s === v || !s ? s : s.replace('(tavlı)', '(tavlanmış)'); };
/* uyarı kaydının malzeme adı da ekranın dilinde geçer */
export const uyariTr = w => {
  if (!w || typeof w !== 'object' || !w.params) return w; const p = Object.assign({}, w.params); if (typeof p.material === 'string') p.material = malzemeTr(p.material);
  /* [alt, üst] ikilisi bir aralıktır, liste değil: "5.1 · 18.7" yerine "5.1 to 18.7" */
  Object.entries(p).forEach(([k, v]) => { if (/_(band|range)(_|$)/.test(k) && Array.isArray(v) && v.length === 2 && v.every(say)) p[k] = v.map(q => String(q).replace('-', '−').replace('.', dil() === 'tr' ? ',' : '.')).join(dil() === 'tr' ? ' … ' : ' to '); });
  return Object.assign({}, w, { params: p });
};
/* Çözücünün cümlesindeki alan adı (proof_pressure_bar) ve modül yolu kullanıcıya sözcükle yazılır: birim eki ve yol düşer, Türkçede bilinen adın karşılığı gelir. */
const ALAN_TR = { proof_pressure: 'deneme basıncı', required_burst_pressure: 'gereken patlama basıncı', head_thickness_used: 'kullanılan kapak kalınlığı', head_thickness_used_type: 'kapak kaydı', closure_type: 'kapak tipi', closure_thickness: 'kapak kalınlığı', flat_head_thickness: 'düz kapak kalınlığı', dished_head_thickness: 'bombeli kapak kalınlığı', test_altitude_isa: 'test irtifası', atm_pressure: 'ortam basıncı', sea_level_default: 'deniz seviyesi', star_fillet: 'yıldız dip yarıçapı', burn_rate_coefficient: 'yanma hızı katsayısı a', burn_rate_exponent: 'yanma hızı üssü n', c_star: 'c*', plate_thickness: 'plaka kalınlığı', not_weighed: 'tartılmayanlar listesi' };
const ALAN_EN = { c_star: 'c*', not_weighed: 'the list of parts not weighed', isp_sea_level: 'sea-level Isp', isp_design_ambient: 'design-ambient Isp', head_thickness_used: 'closure thickness used', head_thickness_used_type: 'the closure record', test_altitude_isa: 'test altitude', sea_level_default: 'sea level' };
export const duz = t => typeof t !== 'string' ? t : t.replace(/ ?\((?:hrma|tools)\.[\w.]+\)/g, '').replace(/ ?\([A-Z]\d[A-Z]\d-\d+\)/g, '').replace(/ (?:Evidence|Kanıt): tools\/[\w./-]+?\.md\.?/g, '').replace(/ and published in meta(?:\['\w+'\])+/g, '').replace(/ölçülüp meta(?:\['\w+'\])+ alanında yayımlanır/g, 'ölçülür').replace(/(?<![\w./\\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/\\(-]|\.\w)/g, k => { if (/^[a-z]_[a-z]+$/.test(k) && k !== 'c_star') return k; const y = k.replace(/_(?:mm|bar|pa|mpa|kg|k|s|n|pct)$/, ''); return (dil() === 'tr' ? ALAN_TR : ALAN_EN)[y] || y.replace(/_/g, ' '); });
export const uyariDuz = l => l.map(u => Object.assign({}, u, { m: duz(u.m), b: duz(u.b), g: duz(u.g) }));
export const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const say = v => typeof v === 'number' && isFinite(v);

/* Sayı: ondalık ayırıcı dile göre; binlik ayırıcı dar boşluktur (SI), beş
   basamaktan başlar. Nokta/virgül binlikte kullanılmaz: "1.234" iki dilde iki
   ayrı sayı okunur (I18N.number ile aynı gerekçe). */
const grup = t => { const [, e, b, k] = /^([−-]?)(\d+)(.*)$/.exec(t) || [0, '', t, '']; return e + (b.length > 4 ? b.replace(/\B(?=(\d{3})+(?!\d))/g, '\u202f') : b) + k; };
/* yuvarlanınca sıfır olan eksi değer "−0,00" yazılmaz */
const yuvar = (v, d) => { const t = v.toFixed(d); return /^-0(\.0*)?$/.test(t) ? t.slice(1) : t; };
export const nf = (v, d = 0) => !say(v) ? '–' : grup(yuvar(v, d).replace('-', '−').replace('.', dil() === 'tr' ? ',' : '.'));
export const nfs = v => typeof v === 'number' ? (say(v) ? grup(String(+v.toPrecision(7)).replace('-', '−').replace('.', dil() === 'tr' ? ',' : '.')) : '–') : v;
export const pct = (v, d = 1) => !say(v) ? '–' : (!+v.toFixed(d) ? '' : v > 0 ? '+' : '−') + (dil() === 'tr' ? '%' + nf(Math.abs(v), d) : nf(Math.abs(v), d) + '%');

/* değer + birim: yüzde dile göre (%97,0 / 97.0%), derece sayıya bitişik */
export const olcu = (v, d = 0, u = '') => !say(v) ? null : u === '%' ? pct(v, d).replace('+', '') : nf(v, d) + (u ? (u === '°' ? '' : ' ') + u : '');

let tz;
export function tost(m, sure = 4200) { let t = $('.tost'); if (!t) { t = document.createElement('div'); t.className = 'tost'; t.setAttribute('role', 'status'); document.body.append(t); } t.textContent = m; t.hidden = false; clearTimeout(tz); tz = setTimeout(() => t.hidden = true, sure); }

/* işaretler: güneş = bu motor, yıldız = kıyas ya da tepe değeri */
export const gunesP = (x, y, r = 5) => { let s = ''; for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4; s += `M${(x + Math.cos(a) * (r + 2)).toFixed(1)} ${(y + Math.sin(a) * (r + 2)).toFixed(1)}L${(x + Math.cos(a) * (r + 4.6)).toFixed(1)} ${(y + Math.sin(a) * (r + 4.6)).toFixed(1)}`; } return `<circle cx="${x}" cy="${y}" r="${r + 1.5}" fill="#08090b"/><circle cx="${x}" cy="${y}" r="${r}" fill="#ffa63d"/><path d="${s}" stroke="#ffa63d" stroke-width="1.5" stroke-linecap="round"/>`; };
export const yildizP = (x, y, r = 9) => { const k = r * .2; return `<path d="M${x} ${y - r}Q${x + k * .6} ${y - k * .6} ${x + r} ${y}Q${x + k * .6} ${y + k * .6} ${x} ${y + r}Q${x - k * .6} ${y + k * .6} ${x - r} ${y}Q${x - k * .6} ${y - k * .6} ${x} ${y - r}Z" fill="#eef3f5" stroke="#08090b" stroke-width="1.5" paint-order="stroke"/>`; };
export const IK = {
  uyari: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.6 15 14H1Z" fill="#dfe95f" stroke="#dfe95f" stroke-width="1.4" stroke-linejoin="round"/><path d="M8 5.8v4M8 12v.1" stroke="#0a0a0a" stroke-width="1.7" stroke-linecap="round"/></svg>',
  bilgi: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.6" fill="none" stroke="#aeb0b5" stroke-width="1.5"/><path d="M8 7.3v3.9M8 4.7v.1" stroke="#aeb0b5" stroke-width="1.7" stroke-linecap="round"/></svg>',
  tamam: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7.2" fill="#7fdda0"/><path d="m4.8 8.3 2.2 2.2 4.2-4.8" fill="none" stroke="#0a0a0a" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  ac: '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m4 2 4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  asagi: '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>'
};

/* HRMA logosu: packaging/icon_1024.png ölçüsünden vektör (çizgili güneş + iki yörünge yayı) */
const LOGO = `<g fill="currentColor"><path d="M2.18 24A21.82 21.82 0 0 1 37.2 6.67M45.82 24A21.82 21.82 0 0 1 14.27 43.47" fill="none" stroke="currentColor" stroke-width="2.58"/><circle cx="37.2" cy="6.67" r="5.42"/><circle cx="14.27" cy="43.47" r="5.42"/><path d="M12.06 23.47A11.96 11.96 0 0 1 35.94 23.47ZM12.06 24.53H35.94A11.96 11.96 0 0 1 35.67 26.58H12.33A11.96 11.96 0 0 1 12.06 24.53ZM12.56 27.47H35.44A11.96 11.96 0 0 1 34.83 29.07H13.17A11.96 11.96 0 0 1 12.56 27.47ZM13.53 29.78H34.47A11.96 11.96 0 0 1 33.68 31.02H14.32A11.96 11.96 0 0 1 13.53 29.78ZM14.81 31.64H33.19A11.96 11.96 0 0 1 32.19 32.71H15.81A11.96 11.96 0 0 1 14.81 31.64ZM16.31 33.16H31.69A11.96 11.96 0 0 1 30.62 33.96H17.38A11.96 11.96 0 0 1 16.31 33.16ZM17.95 34.31H30.05A11.96 11.96 0 0 1 28.63 35.02H19.37A11.96 11.96 0 0 1 17.95 34.31ZM20.06 35.29H27.94A11.96 11.96 0 0 1 24 36H24A11.96 11.96 0 0 1 20.06 35.29Z"/></g>`;
export function armaCiz() {
  $$('.arma svg').forEach(e => { e.innerHTML = LOGO; }); let l = $('link[rel=icon]'); if (!l) { l = document.createElement('link'); l.rel = 'icon'; document.head.append(l); } l.href = 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-12 -12 72 72" color="#eef6ff"><rect x="-12" y="-12" width="72" height="72" rx="17" fill="#081521"/>${LOGO}</svg>`);
  requestAnimationFrame(ustYerles);
}
/* Dar pencerede üst çubuk birden çok satıra iner: altına yerleşen paneller (yapay
   zekâ) gerçek yüksekliği --ust-y'den okur; kayan sekmede etkin olan görünür kalır. */
const ustOlc = new ResizeObserver(l => l.forEach(q => q.target.isConnected && document.documentElement.style.setProperty('--ust-y', Math.round(q.target.getBoundingClientRect().height) + 'px')));
const adIzle = new MutationObserver(l => adIpucu(l[0].target)), adIpucu = k => $$('.menu .pr', k.nodeType === 1 && k.closest('.ust') || document).forEach(e => { if (e.title !== e.textContent) e.title = e.textContent; });   /* kısalan proje adının tamamı ipucunda */
function ustYerles() { const u = $('.ust'); if (!u) return; ustOlc.disconnect(); ustOlc.observe(u); adIzle.disconnect(); adIzle.observe(u, { childList: true, characterData: true, subtree: true }); adIpucu(u); $$('.gor,.sag', u).forEach(k => { const a = $('[aria-current]', k); if (a && k.scrollWidth > k.clientWidth) k.scrollLeft = a.offsetLeft - k.offsetLeft - (k.clientWidth - a.offsetWidth) / 2; }); }
document.addEventListener('click', e => { if (e.target.closest('.ust .gor a')) requestAnimationFrame(ustYerles); });
const arma = () => `<a class="arma" href="/yeni" aria-label="${esc(T('ui.anaSayfa'))}"><svg viewBox="0 0 48 48" aria-hidden="true"></svg><b>HRM<i>A</i></b></a>`;

/* Uygulama bağlantıları. Motor ekranından açılan formüller o motorun türüyle süzülür. */
const FTUR = () => { const e = document.documentElement.dataset.ekran; return /^(hibrit|kati|sivi)$/.test(e) ? '?tur=' + e : ''; };
const BAG = () => `<nav class="sag" aria-label="${esc(T('ui.uygulama'))}"><a href="/yeni/formuller${FTUR()}">${esc(T('ui.formuller'))}</a><a href="/launch-site">${esc(T('ui.saha'))}</a><a href="/yeni/kilavuz">${esc(T('ui.kilavuz'))}</a><a href="/yeni/surum-notlari">${esc(T('ui.surumNotlari'))}</a><a href="/yeni/ayarlar">${esc(T('ui.ayarlar'))}</a></nav>`;
export const ustBar = (orta = '') => `<header class="ust">${arma()}${orta}${BAG()}</header>`;
document.addEventListener('click', e => { const b = e.target.closest('[data-pencere]'); if (b && typeof window[b.dataset.pencere] === 'function') window[b.dataset.pencere](); $$('.menu[open]').forEach(m => { if (!m.contains(e.target) || e.target.closest('.acilir button,.acilir a')) m.open = false; }); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') $$('.menu[open]').forEach(m => { m.open = false; $('summary', m).focus(); }); });

export const hap = (h, sec, ad) => `<div class="hap" role="group" aria-label="${esc(ad)}">${Object.entries(h).map(([k, v]) => `<button data-k="${k}" aria-pressed="${k === sec}">${esc(v)}</button>`).join('')}</div>`;
export const hapBagla = (el, f) => el.addEventListener('click', e => { const b = e.target.closest('button[data-k]'); if (!b) return; $$('button', el).forEach(x => x.setAttribute('aria-pressed', x === b)); f(b.dataset.k); });

/* Pencere: <dialog>; içerik düğümleri textContent ile kurulur. Dönüş: seçilen değer ya da null */
export function pencere({ baslik, metin, govde, dugmeler }) {
  return new Promise(bitti => {
    const d = document.createElement('dialog'); d.className = 'pen'; const f = document.createElement('form'); f.method = 'dialog'; const h = document.createElement('h2'); h.textContent = baslik; f.append(h);
    if (metin) { const p = document.createElement('p'); p.textContent = metin; f.append(p); } if (govde) f.append(govde);
    const a = document.createElement('div'); a.className = 'pend'; let sonuc = null; const kapat = v => { sonuc = v; d.close(); };
    dugmeler.forEach(b => { const x = document.createElement('button'); x.type = b.ana ? 'submit' : 'button'; x.className = 'dug' + (b.ana ? ' ana' : ''); x.textContent = b.ad; x.onclick = e => { e.preventDefault(); if (b.deger === null) return kapat(null); const v = typeof b.deger === 'function' ? b.deger() : b.deger; if (v !== undefined) kapat(v); }; a.append(x); }); f.append(a); d.append(f); document.body.append(d);
    d.kapat = kapat; d.addEventListener('close', () => { d.remove(); bitti(sonuc); }); d.addEventListener('click', e => { if (e.target === d) kapat(null); }); d.showModal(); if (govde && govde.kur) govde.kur(kapat);
  });
}
import('./aktarim/aktarim.js');   /* üst çubuğa "Dışa aktar" menüsünü ekler (aktarim/aktarim.js) */

/* yapay zekâ paneli: üç motor ekranının ortak bileşeni; üst çubuğu olmayan sayfada kendini kurmaz */
import('./ai/ai.js');

/* sayı kutularındaki ondalık ayırıcı ekranın dilindedir (tarayıcınınki değil) */
import './sayi_kutusu.js';
