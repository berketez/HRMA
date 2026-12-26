/* Sonuç bölümlerinin ortak yapı taşları: hüküm başlığı, künye listesi, tek
   eksenli ölçek, tablo, yatay çubuklar. Katı ve sıvı Sonuç ekranları ile blok
   bölümleri (kararlilik.js, tanefea.js, sivi_bolumler.js, bloklar.js) kullanır.
   Yanıttan gelen metin textContent ile basılır. Biçemini kendisi getirir. */
import { T, say, nf, pct, olcu, esc, SRV, IK, duz } from '../cekirdek.js';

['./imalat.css', './parca.css'].forEach(a => { const u = new URL(a, import.meta.url).href; if (![...document.styleSheets].some(q => q.href === u) && !document.querySelector(`link[href="${u}"]`)) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = u; document.head.append(l); } });

const tr = () => window.I18N.lang === 'tr';
export const oge = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
export const yol = (o, y) => y.split('.').reduce((a, k) => (a && typeof a === 'object' && k in a) ? a[k] : null, o);
export const sayi = (o, y) => { const v = yol(o, y); return say(v) ? v : null; };
export const nesne = v => !!v && typeof v === 'object' && !Array.isArray(v);
/* çözücünün cümlesi: sözlükte varsa çevrilir, yoksa aynen kalır */
export const cumle = v => typeof v === 'string' && v ? String(SRV(v)) : '';
/* Türkçe ekranda çevirisi olmayan çözücü cümlesi basılmaz; çağıran kendi dilindeki notu yazar */
export const cevrilmis = v => { const c = cumle(v); return !c || (tr() && c === v) ? '' : c; };
export const b = (v, d, u) => v == null ? null : u === '%' ? pct(v, d).replace('+', '') : nf(v, d) + (u ? ' ' + u : '');
/* birim çevrimi: değer yoksa sonuç da yok (null × 1000 = 0 yazılmaz) */
export const kat = (v, c) => say(v) ? v * c : null;
export const yuz = (v, d = 1) => v == null ? null : pct(v, d).replace('+', '');
export const buyuk = v => v ? v.charAt(0).toLocaleUpperCase(tr() ? 'tr' : 'en') + v.slice(1) : v;
/* eş aralıklı yazı yalnız sayı içindir; sözle başlayan değer metin yazısıyla basılır */
export const sozel = v => typeof v === 'string' && /^[^\d\s±%Ø−-]{2}/.test(v);
/* başarısız hüküm uyarı üçgeniyle karışmasın: ayrı biçim, ayrı renk */
export const KALDI = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="#ff7a6b"/><path d="M5.3 5.3l5.4 5.4M10.7 5.3l-5.4 5.4" stroke="#0a0a0a" stroke-width="1.7" stroke-linecap="round"/></svg>';
const isaret = s => s === 'iyi' ? IK.tamam : s === 'yok' ? IK.bilgi : s === 'kotu' ? KALDI : IK.uyari;

export function baslik(kap, h, p, sinif) {
  const k = oge('header', 'pbas'), d = oge('div'), t = oge('h2', '', h);
  if (sinif) { const i = oge('span', 'hks ' + sinif); i.innerHTML = isaret(sinif); t.prepend(i); }
  d.append(t); if (p) d.append(oge('p', '', p)); k.append(d); kap.append(k); return k;
}
/* l: [ad, değer, dayanak notu?, hüküm?]; değeri olmayan satır yazılmaz */
export function liste(kap, ad, l) {
  const v = l.filter(s => s && s[1] != null && s[1] !== '');
  if (!v.length) return null;
  const s = oge('section', 'imb'), d = oge('dl', 'dl');
  if (ad) s.append(oge('h3', '', ad));
  v.forEach(([a, deger, not, huk]) => {
    const r = oge('div'), dd = oge('dd', sozel(deger) ? 'soz' : '', deger); r.append(oge('dt', '', buyuk(a)), dd);
    if (huk) { const i = oge('span', 'hki'); i.innerHTML = isaret(huk); dd.prepend(i); }
    /* dayanak notu sunucudan İngilizce gelir: Türkçede yalnız çevirisi varsa, alan adları okunur yazılır */
    const c = not ? cumle(not) : ''; if (c && (!tr() || c !== not)) r.title = c.replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, k => k.replace(/_/g, ' '));
    d.append(r);
  });
  s.append(d); kap.append(s); return s;
}
export const ayrinti = (kap, ad, l) => { const m = l.map(cumle).filter(Boolean).map(duz); if (!m.length) return; const d = oge('details', 'dayk'); d.append(oge('summary', '', ad)); m.forEach(x => d.append(oge('p', '', x))); kap.append(d); };
export const izgara = kap => { const g = oge('div', 'img'); kap.append(g); return g; };
export const altBaslik = (kap, m) => { const h = oge('h3', 'pab', m); kap.append(h); return h; };
export const not = (kap, m) => { if (!m) return; const p = oge('p', 'acikla', m); kap.append(p); return p; };

/* Tek eksenli ölçek: değerler ve sınırlar. l: [ad, değer, tür]; tür 'o' ölçülen, 's' sınır */
export function olcek(kap, l, { birim, d = 0, ad }) {
  const v = l.filter(a => say(a[1])).sort((a, q) => a[1] - q[1]), el = oge('div', 'graf olcek');
  kap.append(el);
  if (v.length < 2) { el.remove(); return; }
  const ciz = () => {
    const W = el.clientWidth; if (!W) return;
    const enb = v[v.length - 1][1] * 1.06, X = q => 4 + q / enb * (W - 8), kat = [], yer = [];
    /* sağdan sola yerleşir: alt satıra inen çizgi komşunun adını kesmez */
    for (let i = v.length - 1; i >= 0; i--) { const [a, q] = v[i], gen = Math.max(a.length * 7.1, 74), x = X(q), sag = x + gen > W, s = sag ? x - gen : x; let k = 0; while (k < v.length && kat.some(z => z[2] === k ? s < z[1] + 12 && s + gen > z[0] - 12 : z[2] < k ? x > z[0] - 4 && x < z[1] + 4 : z[3] > s - 4 && z[3] < s + gen + 4)) k++; kat.push([s, s + gen, k, x]); yer[i] = [x, k, sag]; }
    const n = Math.max(...yer.map(q => q[1])) + 1, H = 26 + n * 42;
    let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(ad)}"><path d="M4 14H${W - 4}" stroke="rgba(222,238,244,.35)"/>`, yazi = ''; /* yazılar çizgilerin üstünde: komşu sınırın çizgisi adı kesmesin */
    yer.forEach(([x, k, sag], i) => { const [a, q, t] = v[i], ty = 14 + 28 + k * 42, an = sag ? 'end' : 'start', tx = x + (sag ? -7 : 7); s += `<path d="M${x.toFixed(1)} 14V${ty + 12}" stroke="${t === 's' ? '#aeb0b5' : '#ffa63d'}" stroke-width="1.5"${t === 's' ? ' stroke-dasharray="5 4"' : ''}/><circle cx="${x.toFixed(1)}" cy="14" r="${t === 's' ? 4 : 6}" fill="${t === 's' ? '#aeb0b5' : '#ffa63d'}" stroke="#08090b" stroke-width="2"/>`; yazi += `<text class="im" x="${tx.toFixed(1)}" y="${ty}" text-anchor="${an}">${nf(q, d)} ${birim}</text><text class="ad" x="${tx.toFixed(1)}" y="${ty + 16}" text-anchor="${an}">${esc(a)}</text>`; });
    el.innerHTML = s + yazi + '</svg>';
  };
  new ResizeObserver(ciz).observe(el); ciz();
}

/* tablo: başlıklar ve metin hücreleri; metin: söz sütunlarının sırası (sola yaslı, metin yazısı) */
export function tablo(kap, bas, satirlar, { metin = [0], ad } = {}) {
  const k = oge('div', 'ptk'), t = oge('table', 'ceat ptab'), th = oge('thead'), r = oge('tr'), g = oge('tbody'); if (ad) t.setAttribute('aria-label', ad);
  bas.forEach((x, i) => r.append(oge('th', metin.includes(i) ? 'met' : '', x))); th.append(r);
  satirlar.forEach(s => { const q = oge('tr'); s.forEach((x, i) => { const d = oge('td', metin.includes(i) ? 'met' : ''); if (x instanceof Node) d.append(x); else { d.textContent = x == null ? '–' : x; if (sozel(x)) d.classList.add('soz'); } q.append(d); }); g.append(q); });
  t.append(th, g); k.append(t); kap.append(k); return t;
}
export const hukum = (m, s) => { const e = oge('span', 'hkm'), i = oge('span', 'hki'); i.innerHTML = isaret(s); e.append(i, m); return e; };

/* Yatay çubuklar: l: [ad, değer, metin?, renk?]; taban 0, ölçek en büyük değer (ya da enb) */
export function cubuklar(kap, l, { birim = '', d = 1, enb, taban = 0 } = {}) {
  const v = l.filter(a => say(a[1])); if (!v.length) return null;
  const k = oge('div', 'pck'), m = enb == null ? Math.max(...v.map(a => a[1])) : enb;
  v.forEach(([ad, q, yazi, renk]) => { const r = oge('div', 'pcr'), c = oge('span', 'cz'), i = oge('i'); i.style.width = Math.max(0, Math.min(100, (q - taban) / ((m - taban) || 1) * 100)) + '%'; if (renk) i.style.background = renk; c.append(i); r.append(oge('span', 'a', ad), c, oge('b', '', yazi == null ? olcu(q, d, birim) : yazi)); k.append(r); });
  kap.append(k); return k;
}
/* başlıklı grafik kutusu: { gr, oku } düğümleri döner */
export function grafikKutusu(kap, ad, alt) { const f = oge('figure', 'pgr'), h = oge('header'), o = oge('div', 'oku'), e = oge('div'); h.append(oge('h3', '', ad), o); f.append(h, e); if (alt) f.append(oge('figcaption', '', alt)); kap.append(f); return { gr: e, oku: o, kutu: f }; }
export const ikili = kap => { const g = oge('div', 'ikili dort'); kap.append(g); return g; };
export const okuma = l => l.filter(a => a && a[1] != null).map(([a, v, u]) => `${a ? `<span>${esc(a)}</span> ` : ''}${esc(v)}${u ? ` <span>${esc(u)}</span>` : ''}`).join('  ');
