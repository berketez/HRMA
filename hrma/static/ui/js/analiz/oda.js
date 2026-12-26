/* Oda içi akış: enjektör yüzünden boğaza (hrma/api_oda.py, arka plan işi).
   Karışım verimi tek sayı değildir: iki uç yan yana verilir. Duvar ısısı
   yayımlanmaz (TUM deneyinde tutmadı). Yakınsamayan alan örtülü çizilir ve
   sayısı yazılmaz. */
import { $, $$, T, TF, nf, say, esc, pct, dil, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { Izgara, okuma, DURAK } from './alan.js';
import { retMetni } from './kosu.js';
import { isYurut, bagla } from './is.js';
import { motorSozlugu } from './kaynak.js';
import { ustel } from './bicim.js';

const UC = '/api/chamber-flow-jobs', MM = 1e3;
/* Karışım rampası: turuncu yakıt, mavi oksitleyici, açık renk motorun kendi oranı */
const KARISIM = [[0, '#6b2f04'], [.18, '#b85f12'], [.36, '#eba55c'], [.5, '#fbf3e4'], [.64, '#9cc3e2'], [.82, '#3f82ba'], [1, '#12406f']];
const AKIM = { fuel: '#eba55c', film: '#eba55c', oxidizer: '#5f9fd4' };
/* alan: [yanıttaki ad, rampa, birim, ondalık, değer → 0…1 (uçlar a, b), 0…1 → değer] */
const dogru = [(v, a, b) => (v - a) / ((b - a) || 1), (q, a, b) => a + q * (b - a)], kok = [(v, a, b) => Math.sqrt(Math.max(0, v) / (b || 1)), (q, a, b) => q * q * b];
const ALAN = { of: ['of_ratio', KARISIM, '', 2], denge: ['temperature_eq_k', DURAK.sicak, 'K', 0, ...dogru], akis: ['temperature_flow_k', DURAK.sicak, 'K', 0, ...dogru], hiz: ['velocity_m_s', DURAK.hiz, 'm/s', 0, ...kok] };
let secili = 'of', sayac = 0;

/* çekirdek var mı: bilinmiyorsa koşu yine istenir, uç kendi nedenini yazar */
let YET = null; fetch(UC + '/capabilities', { signal: AbortSignal.timeout(6000) }).then(r => r.ok ? r.json() : null).then(y => { YET = y; }).catch(() => {});
const yuz = (v, d = 1) => TF('ui.az.od.yuzde', { v: nf(100 * v, d) }), hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const boyaTablosu = r => Array.from({ length: 256 }, (_, n) => { const f = n / 255; let i = 1; while (i < r.length - 1 && r[i][0] < f) i++; const a = r[i - 1], b = r[i], k = (f - a[0]) / (b[0] - a[0]), p = hex(a[1]), q = hex(b[1]); return [0, 1, 2].map(j => p[j] + (q[j] - p[j]) * k); });
const adimlar = (a, b, n) => { const h = (b - a) / n, p = 10 ** Math.floor(Math.log10(h)), m = h / p, s = (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p, o = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + s * 1e-6; v += s) o.push(+v.toFixed(9)); return o; };
const tamam = y => y.status === 'ok', sivi = y => y.motor_type === 'liquid';

/* ---------- alan ---------- */
class Alan {
  constructor(y) {
    const f = y.field, z = f.z_nodes_m, R = f.r_nodes_m, ni = z.length - 1, nj = R[0].length - 1; Object.assign(this, { y, f, z, ni, nj, zu: z[ni], R: Math.max(...R.map(s => s[nj])), o0: y.notes.of_design });
    this.duvar = R.map((s, i) => [z[i], s[nj]]); this.eta = R[0].slice(0, nj).map((v, j) => (v + R[0][j + 1]) / 2 / R[0][nj]);
    const w = z.slice(0, ni).map((_, i) => (R[i][nj] + R[i + 1][nj]) / 2); this.iz = new Izgara({ z: w.map((_, i) => Array(nj).fill((z[i] + z[i + 1]) / 2)), r: w.map(q => this.eta.map(e => e * q)), duvar: w });
  }
  Rz(q) { const D = this.duvar; if (q < D[0][0] || q > this.zu) return null; let i = 0; while (i < this.ni - 1 && D[i + 1][0] < q) i++; const [a, b] = [D[i], D[i + 1]]; return a[1] + (b[1] - a[1]) * (q - a[0]) / (b[0] - a[0]); }
  /* O/F'nin ucu sonsuzdur (saf oksitleyici, yanıtta boş): renk O/F ÷ (O/F + motorun oranı) ile verilir */
  birim(k) { if (k === 'of') return v => v == null ? 1 : v / (v + this.o0); const [a, b] = this.uclar(k), f = ALAN[k][4]; return v => v == null ? null : f(v, a, b); }
  uclar(k) { if (k === 'of') return [0, null]; let a = Infinity, b = -Infinity; this.f[ALAN[k][0]].forEach(s => s.forEach(v => { if (v == null) return; if (v < a) a = v; if (v > b) b = v; })); return k === 'hiz' ? [0, b] : [a, b]; }
}
class OdaSahnesi {
  /* o: { ortu: '' | metin, okuEl } */
  constructor(kap, a, o) {
    Object.assign(this, { kap, a, o }); kap.classList.add('an-sahne', 'ya-sahne'); kap.innerHTML = `<canvas role="img" aria-label="${esc(T('ui.az.od.gorselAd'))}"></canvas><svg aria-hidden="true"></svg>`; [this.c, this.s] = kap.children;
    let w = 0, h = 0; this.ro = new ResizeObserver(() => { if (kap.clientWidth === w && kap.clientHeight === h) return; w = kap.clientWidth; h = kap.clientHeight; this.ciz(); }); this.ro.observe(kap);
    kap.onpointermove = e => { if (!this.D) return; const k = kap.getBoundingClientRect(); this.imle(e.clientX - k.left, e.clientY - k.top); }; kap.onpointerleave = () => this.imle(null);
  }
  birak() { this.ro.disconnect(); }
  imle(x, y) {
    const D = this.D, im = $('.an-im', this.s), A = this.a; if (!D || !im) return; const z = x == null ? null : (x - D.p.l) / D.kx, r = (D.p.t + D.h - y) / D.ky, R = z == null ? null : A.Rz(z);
    if (R == null || r < 0 || r > R) { im.innerHTML = ''; this.o.okuEl.textContent = T('ui.az.imlecIpucu'); return; }
    const q = A.iz.oku(z, r), X = D.X(q.z).toFixed(1), Y = D.Y(q.r).toFixed(1); im.innerHTML = `<circle cx="${X}" cy="${Y}" r="4.5" fill="none" stroke="#000" stroke-width="3.5"/><circle cx="${X}" cy="${Y}" r="4.5" fill="none" stroke="#fff" stroke-width="1.6"/>`;
    this.o.okuEl.innerHTML = okuma([[T('ui.az.od.yuzden'), nf(q.z * MM, 1), 'mm'], [T('ui.az.od.yaricap'), nf(q.r * MM, 1), 'mm'], ...Object.entries(ALAN).map(([k, [ad, , br, d]]) => { const v = A.f[ad][q.i][q.j]; return [T('ui.az.od.k.' + k), v == null ? T(k === 'of' ? 'ui.az.od.safOks' : 'ui.az.od.tabloDisi') : nf(v, d), v == null ? '' : br]; })]);
  }
  ciz() {
    const W = this.kap.clientWidth, H = this.kap.clientHeight, A = this.a, o = this.o; if (!W || !H) return; const dar = W < 560, p = { l: 58, r: 14, t: 34, b: 46 }, w = W - p.l - p.r, h = H - p.t - p.b, dpr = Math.min(2, devicePixelRatio || 1), kx = w / A.zu, ky = h / A.R, D = this.D = { p, w, h, kx, ky, X: z => p.l + z * kx, Y: r => p.t + h - r * ky };
    this.c.width = W * dpr; this.c.height = H * dpr; const c = this.c.getContext('2d'), t = document.createElement('canvas'); t.width = Math.round(w * dpr); t.height = Math.round(h * dpr); this.boya(t); c.globalAlpha = o.ortu ? .5 : 1; c.drawImage(t, p.l * dpr, p.t * dpr, w * dpr, h * dpr); c.globalAlpha = 1;
    this.s.setAttribute('viewBox', `0 0 ${W} ${H}`); const L = [], id = 'od' + (++sayac), yaz = (x, y, m, s = 'middle', k = '') => L.push(`<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${s}"${k ? ` class="${k}"` : ''}>${esc(m)}</text>`), ciz = (d, s) => L.push(`<path d="${d}" ${s}/>`), parca = l => l.map(q => `M${D.X(q[0][0]).toFixed(1)} ${D.Y(q[0][1]).toFixed(1)}L${D.X(q[1][0]).toFixed(1)} ${D.Y(q[1][1]).toFixed(1)}`).join('');
    L.push(`<defs><clipPath id="${id}"><rect x="${p.l}" y="${p.t}" width="${w}" height="${h}"/></clipPath><pattern id="${id}t" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V9" stroke="rgba(0,0,0,.62)" stroke-width="5"/></pattern></defs>`);
    if (o.ortu) L.push(`<rect x="${p.l}" y="${p.t}" width="${w}" height="${h}" fill="url(#${id}t)"/>`);
    else { /* akım çizgileri ve geri akışın sınırı: çözülen debiden ve eksenel hızdan */
      L.push(`<g clip-path="url(#${id})">`); const S = A.f.stream_share; [.1, .2, .3, .4, .5, .6, .7, .8, .9].forEach(v => ciz(parca(A.iz.egri(S, v)), 'class="od-akim" fill="none" stroke="rgba(0,0,0,.42)" stroke-width="1"'));
      const g = A.iz.egri(A.f.velocity_z_m_s, 0); if (g.length) { ciz(parca(g), 'fill="none" stroke="#000" stroke-width="4" opacity=".6"'); ciz(parca(g), 'class="od-geri" fill="none" stroke="#fff" stroke-width="1.8" stroke-dasharray="none"'); } L.push('</g>'); this.geri = g;
    }
    const G = A.y.geometry, zb = G.throat_z_m; ciz(A.duvar.map(([z, r], i) => (i ? 'L' : 'M') + D.X(z).toFixed(1) + ' ' + D.Y(r).toFixed(1)).join(''), 'fill="none" stroke="#dfe3e6" stroke-width="2.6" stroke-linejoin="round"'); ciz(`M${p.l} ${p.t + h}H${p.l + w}`, 'stroke="rgba(222,238,244,.7)" stroke-dasharray="14 4 3 4"'); ciz(`M${p.l} ${p.t}V${p.t + h}`, 'stroke="rgba(222,238,244,.4)"');
    if (G.zones_m.grain) { const [a, b] = G.zones_m.grain, r = A.Rz((a + b) / 2); ciz(`M${D.X(a).toFixed(1)} ${(D.Y(r) - 4).toFixed(1)}H${D.X(b).toFixed(1)}`, `stroke="${AKIM.fuel}" stroke-width="4"`); if (D.Y(r) - 12 > p.t) yaz(D.X((a + b) / 2), D.Y(r) - 12, T('ui.az.od.yakitYuzeyi'), 'middle', 'im'); }
    A.y.rings.forEach(q => { const y1 = D.Y((q.r_mm + q.width_mm / 2) / MM), y0 = D.Y((q.r_mm - q.width_mm / 2) / MM); L.push(`<rect class="od-halka" x="${p.l - 5}" y="${y1.toFixed(1)}" width="5" height="${Math.max(2, y0 - y1).toFixed(1)}" fill="${AKIM[q.stream] || '#ccc'}"/>`); });
    ciz(`M${D.X(zb).toFixed(1)} ${p.t}V${(p.t + h).toFixed(1)}`, 'stroke="#aeb0b5" stroke-width="1.5" stroke-dasharray="6 4"'); yaz(D.X(zb) - 7, p.t + 14, T('ui.p.bogaz'), 'end', 'im');
    if (!o.ortu && this.geri.length) { /* adı, eğrinin orta kesitinin altında; yüzün ilk birkaç pikselindeki geri akış adsız kalır */ const n = this.geri.map(q => q[0]).filter(q => q[0] * kx > 24).sort((a, b) => a[0] - b[0]); if (n.length) { const m = n[n.length >> 1], x = D.X(m[0]), sag = x > p.l + w - 70; yaz(sag ? p.l + w - 6 : x, D.Y(Math.min(...n.filter(q => Math.abs(q[0] - m[0]) * kx < 40).map(q => q[1]))) + 20, T('ui.az.od.geriAkis'), sag ? 'end' : 'middle', 'im'); } }
    adimlar(0, A.zu * MM, dar ? 4 : 8).forEach(v => { const x = D.X(v / MM); ciz(`M${x.toFixed(1)} ${p.t + h}v5`, 'stroke="rgba(222,238,244,.4)"'); yaz(x, p.t + h + 20, nf(v)); }); adimlar(0, A.R * MM, 4).forEach(v => { const y = D.Y(v / MM); ciz(`M${p.l - 6} ${y.toFixed(1)}h-4`, 'stroke="rgba(222,238,244,.4)"'); yaz(p.l - 13, y + 4, nf(v), 'end'); });
    yaz(p.l + w, H - 6, T('ui.az.od.zEksen'), 'end'); yaz(4, p.t - 14, T('ui.az.od.rEksen'), 'start'); if (!dar) yaz(p.l, H - 6, TF('ui.az.od.olcek', { k: nf(ky / kx, 1) }), 'start');
    L.push('<g class="an-im"></g>'); this.s.innerHTML = L.join('');
    let n = $('.ya-ortu', this.kap); if (o.ortu && !n) { n = document.createElement('p'); n.className = 'ya-ortu'; this.kap.append(n); } if (n) { n.textContent = o.ortu; n.style.left = (p.l + w / 2) + 'px'; n.style.top = (p.t + h / 2) + 'px'; n.style.maxWidth = Math.max(160, w - 40) + 'px'; } this.imle(null);
  }
  /* Renk hücre merkezleri arasında doğrusal; değeri olmayan yer (CEA tablosunun dışı) gri kalır */
  boya(t) {
    const A = this.a, W = t.width, H = t.height, c = t.getContext('2d'), g = c.createImageData(W, H), px = g.data, B = A.birim(secili), v = A.f[ALAN[secili][0]].map(s => s.map(B)), zc = A.iz.zc, E = A.eta, n = A.ni, m = A.nj, U = boyaTablosu(ALAN[secili][1]); let i = 0;
    for (let x = 0; x < W; x++) {
      const z = (x + .5) / W * A.zu, R = A.Rz(z); while (i < n - 2 && zc[i + 1] < z) i++; const f = Math.max(0, Math.min(1, (z - zc[i]) / (zc[i + 1] - zc[i]))), a = v[i], b = v[i + 1]; let j = m - 2;
      for (let y = 0; y < H; y++) { const e = (H - y - .5) / H * A.R / R; if (e > 1) continue; while (j > 0 && E[j] > e) j--; const q = Math.max(0, Math.min(1, (e - E[j]) / (E[j + 1] - E[j]))); let s; const k = [a[j], b[j], a[j + 1], b[j + 1]]; if (k.includes(null)) s = k[(f > .5 ? 1 : 0) + (q > .5 ? 2 : 0)]; else s = (k[0] * (1 - f) + k[1] * f) * (1 - q) + (k[2] * (1 - f) + k[3] * f) * q; const l = s == null ? [52, 55, 60] : U[Math.max(0, Math.min(255, Math.round(s * 255)))], o = (y * W + x) * 4; px[o] = l[0]; px[o + 1] = l[1]; px[o + 2] = l[2]; px[o + 3] = 255; }
    } c.putImageData(g, 0, 0);
  }
}
/* renk çubuğu: üç yazı, orta yazı çubuğun ortasındaki değer */
function cubuk(e, A) {
  const [, r, br, d, , geri] = ALAN[secili], [a, b] = A.uclar(secili), yz = secili === 'of' ? [T('ui.az.od.c.yakit'), TF('ui.az.od.c.oran', { v: nf(A.o0, 2) }), T('ui.az.od.c.oks')] : [nf(a, d), nf(geri(.5, a, b), d), nf(b, d)];
  e.innerHTML = `<span></span><i style="background:linear-gradient(90deg,${r.map(([k, q]) => `${q} ${(100 * k).toFixed(1)}%`).join(',')})"></i><span class="s">${yz.map(q => `<span>${esc(q)}</span>`).join('')}</span>`; e.firstChild.textContent = T('ui.az.od.t.' + secili) + (br ? ', ' + br : '');
}

/* ---------- tablo ve notlar ---------- */
const tablo = (el, bas, l) => { el.innerHTML = '<table class="ceat"><thead><tr></tr></thead><tbody></tbody></table>'; bas.forEach(m => { const h = document.createElement('th'); h.textContent = m; $('thead tr', el).append(h); }); l.forEach(s => { const r = document.createElement('tr'); if (s.dis) r.className = 'dis'; (s.h || s).forEach(m => { const d = document.createElement('td'); d.textContent = m; r.append(d); }); $('tbody', el).append(r); }); };
const notlar = l => { const s = document.createElement('dl'); s.className = 'ya-not'; l.forEach(([b, m]) => { const t = document.createElement('dt'), d = document.createElement('dd'); t.textContent = b; d.textContent = m; s.append(t, d); }); return s; };
const uclar = y => { const c = y.mixing_cases || {}; return c.element ? [c.separate, c.element] : c.separate ? [c.separate] : []; };
const uzak = v => v == null ? T('ui.az.od.erisilmez') : nf(v, v < 10 ? 1 : 0) + ' mm';
function ucTablosu(el, y) {
  const c = uclar(y), sat = (ad, f) => [T('ui.az.od.u.' + ad), ...c.map(f)]; tablo(el, [T('ui.az.od.u.olcu'), T(sivi(y) ? 'ui.az.od.u.ayri' : 'ui.az.od.u.ayriHibrit'), ...(c.length > 1 ? [TF('ui.az.od.u.eleman', { v: yuz(c[1].element_mixing) })] : [])],
    [sat('eta', q => say(q.throat_mixing_efficiency) ? yuz(q.throat_mixing_efficiency) : '–'), sat('boy', q => !film(y) && q.element_mixing >= y.summary.mixing_target ? T('ui.az.od.giriste') : uzak(q.mixing_length_mm)), sat('cyildiz', q => say(q.mixing_c_star_efficiency) ? yuz(q.mixing_c_star_efficiency) : '–'), ...(c.length < 2 && say(M(y).eta_c_star) ? [[T('ui.az.od.u.motorC'), yuz(M(y).eta_c_star)]] : [])]);
  $$('th, td', el).forEach(e => { e.style.whiteSpace = 'normal'; }); /* uzun sütun adı iki satıra iner, tablo taşmaz */
}
const M = y => motorSozlugu(y.motor) || {};
/* Yüzdeki basınç motorunkinden neden farklı: iki hesabın c*'ı ayrı (yanıttan ve motor sonucundan) */
const basincNeden = y => { const a = y.notes.flow_c_star_m_s, b = M(y).c_star, e = M(y).eta_c_star; return tamam(y) && say(a) && say(b) ? ' ' + TF(film(y) ? 'ui.az.od.n.basincFilm' : say(e) && e < 1 ? 'ui.az.od.n.basincVerim' : 'ui.az.od.n.basincC', { a: nf(a), b: nf(b), e: say(e) ? yuz(e, 0) : '' }) : ''; };
/* Film halkası varsa: nasıl girdi, basınca etkisi (motorun boğaz debisi filmi saymaz) */
const film = y => (y.rings || []).find(q => q.stream === 'film'), toplam = y => y.rings.reduce((a, q) => a + q.mdot_kg_s, 0);
const OLCUT = { residual: 1, mass_balance: 1, mixture_change: 1, mixture_balance: 1 };
const dogrulama = (y, a) => { const v = y.validation, p = v.end_pressure_measured_bar; return TF('ui.az.od.n.' + a, { b: yuz(v.pressure_profile_error), h: nf(v.end_pressure_bar, 2), o: nf(p, 2), f: yuz(v.end_pressure_bar / p - 1), k: nf(v.end_pressure_mixing_limited_bar, 2), g: yuz(1 - v.end_pressure_mixing_limited_bar / p), q: nf(v.wall_heat_ratio, 1) }); };

/* ---------- koşu ---------- */
const red = (y, kod) => y.error === 'stale_result' ? T('ui.az.od.bayat.' + y.code, y.message) : window.I18N.has('ui.az.od.ret.' + y.error) ? T('ui.az.od.ret.' + y.error) : y.reasons ? y.reasons[dil() === 'tr' ? 'tr' : 'en'] : retMetni(y, kod);
export default {
  id: 'oda', uc: () => UC, etiket: () => T('ui.az.od.etiket'),
  uygun(k) { if (k.tur === 'solid') return T('ui.az.od.kati'); if (YET && !YET.available) return T('ui.az.od.ret.native_core_missing'); return k.tur === 'hybrid' && (motorSozlugu(k) || {}).port_count > 1 ? T('ui.az.od.cokPort') : null; },
  alanlar: k => [{ id: 'level', ad: T('ui.az.od.f.duzey'), ipucu: T('ui.az.od.f.duzeyI'), ana: true, sec: ['coarse', 'medium', 'fine'].map(d => [d, T('ui.az.od.d.' + d)]), deger: 'coarse' }, ...(k.tur === 'hybrid' ? [{ id: 'time_point', ad: T('ui.az.od.f.an'), ana: true, sec: ['start', 'end'].map(d => [d, T('ui.az.od.an.' + d)]), deger: 'start' }] : []), { id: 'schmidt', ad: T('ui.az.od.f.schmidt'), ipucu: T('ui.az.od.f.schmidtI'), deger: '0.7' }],
  basla: (v, k) => [T('ui.az.od.basla.' + k.tur), T('ui.az.od.basla.sure')],
  govde: (k, v) => Object.assign({ results: k.sonuc, level: v.level, schmidt: v.schmidt }, k.tur === 'hybrid' ? { time_point: v.time_point } : {}),
  async kos(k, v, h) { const r = await isYurut(UC, JSON.stringify(this.govde(k, v)), h); if (!r.ok) throw new Error(red(r.y, r.kod)); return Object.assign(r.y, { motor: k }); },
  hukum(y) {
    if (!tamam(y)) { const s = y.convergence.criteria.filter(c => !c.met && OLCUT[c.id]).map(c => T('ui.az.od.o.' + c.id)); return { ton: 'uyari', metin: y.convergence.stopped_by_time ? TF('ui.az.od.sureBitti', { s: nf(y.convergence.time_budget_s) }) : s.length ? TF('ui.az.od.yakinsamadi', { ad: s.join(', ') }) : T('ui.az.od.oturmadi') }; }
    const c = uclar(y), a = c[0], boy = a.mixing_length_mm; if (c.length > 1) return { ton: 'bilgi', metin: TF(boy == null ? 'ui.az.od.h.iki' : 'ui.az.od.h.ikiKarisir', { a: yuz(a.throat_mixing_efficiency, 0), b: yuz(c[1].throat_mixing_efficiency, 0), z: nf(boy) }) };
    return { ton: 'bilgi', metin: TF(boy == null ? (sivi(y) ? 'ui.az.od.h.tekSivi' : 'ui.az.od.h.hibrit') : 'ui.az.od.h.hibritKarisir', { z: nf(boy) }) };
  },
  alt: y => TF('ui.az.od.alt.' + (sivi(y) ? 'sivi' : y.inputs.time_point), { i: y.convergence.cells ? y.convergence.cells[0] : '–', j: y.convergence.cells ? y.convergence.cells[1] : '–' }),
  ozet: y => { if (!tamam(y)) return '!'; const c = uclar(y).map(q => 100 * q.throat_mixing_efficiency); return TF('ui.az.od.yuzde', { v: c.length > 1 ? `${nf(c[0])}–${nf(c[1])}` : nf(c[0]) }); },
  sayilar(y) {
    const s = y.summary, c = y.convergence, yok = T('ui.az.od.sayiYok'), l = [];
    l.push({ ad: T('ui.az.od.s.yuzGazi'), v: s && say(s.face_gas_temperature_k) ? nf(s.face_gas_temperature_k) : null, b: 'K', yok: s ? T('ui.az.od.s.yuzKapali') : yok, alt: s && say(s.face_gas_temperature_k) ? TF('ui.az.od.s.yuzAlt', { t: nf(s.face_gas_temperature_max_k), p: yuz(s.face_open_area_share, 0) }) : '' });
    l.push({ ad: T('ui.az.od.s.geri'), v: s ? yuz(s.recirculation_volume_share) : null, yok, alt: s ? s.recirculation_end_mm == null ? T('ui.az.od.s.geriYok') : TF('ui.az.od.s.geriAlt', { z: nf(s.recirculation_end_mm, s.recirculation_end_mm < 10 ? 1 : 0) }) : '' });
    l.push({ ad: T('ui.az.od.s.basinc'), v: s ? nf(s.face_pressure_bar, 1) : null, b: 'bar', yok, alt: s ? TF('ui.az.od.s.basincAlt', { p: nf(s.design_pressure_bar, 1), f: pct(100 * (s.face_pressure_bar / s.design_pressure_bar - 1), 1) }) : '' });
    l.push({ ad: T('ui.az.od.s.adim'), v: say(c.iterations) ? nf(c.iterations) : null, yok, alt: say(c.seconds) ? TF('ui.az.od.s.sure', { s: nf(c.seconds) }) : '' }); return l;
  },
  ciz(kap, y) {
    const engel = bagla(y.source_identity, y.motor); if (engel) { kap.neden(engel); return; } this.alt2(kap, y); if (!y.field) { kap.neden(T('ui.az.alanYok')); return; }
    const A = new Alan(y), S = new OdaSahnesi(kap.sahne, A, { ortu: tamam(y) ? '' : T('ui.az.od.ortu'), okuEl: kap.oku }); kap.birak(() => S.birak());
    kap.ust.innerHTML = hap(Object.fromEntries(Object.keys(ALAN).filter(k => A.f[ALAN[k][0]]).map(k => [k, T('ui.az.od.k.' + k)])), secili, T('ui.alanSec')) + '<div class="cubuk an-cub"></div>'; const e = $('.an-cub', kap.ust), not = () => kap.not(tamam(y) ? T('ui.az.od.sahneNot.' + secili) + ' ' + T('ui.az.od.sahneNot.ortak') : ''); cubuk(e, A); not(); hapBagla($('.hap', kap.ust), k => { secili = k; cubuk(e, A); not(); S.ciz(); });
  },
  /* iki uç + istasyon grafiği, halkalar + yakınsama, notlar */
  alt2(kap, y) {
    const ay = $('.an-ay', kap.kok), blok = (b1, b2) => { const s = document.createElement('section'); s.className = 'an-kiy ya-kiy'; s.innerHTML = '<div><h3></h3><div class="an-tk"></div></div><div><header><h3></h3><div class="oku"></div></header><div class="an-tk"></div></div>'; const h = $$('h3', s); h[0].textContent = b1; h[1].textContent = b2; ay.before(s); return s; };
    if (tamam(y)) {
      const s = blok(T(sivi(y) ? 'ui.az.od.u.bas' : 'ui.az.od.u.basTek'), T('ui.az.od.g.bas')), k = s.children, c = uclar(y), st = y.stations, X = st.z.map(v => v * MM), yz = e => e.map(v => v == null ? null : 100 * v), a = yz(c[0].efficiency), b = c[1] && yz(c[1].efficiency), n = document.createElement('p'); s.dataset.uc = ''; ucTablosu($('.an-tk', k[0]), y); n.className = 'an-not'; n.textContent = T(c.length > 1 ? 'ui.az.od.u.not' : sivi(y) ? 'ui.az.od.u.elemanYok' : 'ui.az.od.u.hibritNot'); k[0].append(n);
      const g = k[1].lastChild; g.className = ''; grafik(g, { x: X, y: a, cizgi2: b ? { y: b, renk: '#eef3f5', ad: '' } : null, ekY: [0, 100], yatay: [{ y: 100 * y.summary.mixing_target, ad: '' }], ref: [{ x: y.geometry.throat_z_m * MM, ad: T('ui.p.bogaz') }], xl: T('ui.az.od.zEksen'), yl: T('ui.az.od.g.y'), renk: '#ffa63d', h: 230, okuEl: $('.oku', k[1]), oku: i => okuma([['', nf(X[i], 1), 'mm'], [T('ui.az.od.g.ayri'), nf(a[i], 1), '%'], ...(b ? [[T('ui.az.od.g.eleman'), nf(b[i], 1), '%']] : [])]) });
      const e = document.createElement('p'); e.className = 'an-not'; e.textContent = TF(b ? 'ui.az.od.g.notIki' : 'ui.az.od.g.notTek', { v: yuz(y.summary.mixing_target, 0) }); k[1].append(e);
    }
    const s = blok(T('ui.az.od.r.bas'), T('ui.az.od.o.bas')), k = s.children, D = y.convergence.criteria; tablo($('.an-tk', k[0]), ['akim', 'yaricap', 'delik', 'debi', 'hiz'].map(q => T('ui.az.od.r.' + q)), [...y.rings].sort((a, b) => a.r_mm - b.r_mm).map(q => [T('ui.az.od.akim.' + q.stream), nf(q.r_mm, 1), nf(q.orifices), nf(q.mdot_kg_s, 3), nf(q.v_axial_m_s, 1)]));
    tablo($('.an-tk', k[1]), ['ad', 'deger', 'sinir'].map(q => T('ui.az.od.o.' + q)), D.map(q => ({ h: [T('ui.az.od.o.' + q.id), say(q.value) ? ustel(Math.abs(q.value)) : '–', '≤ ' + ustel(q.limit)], dis: !q.met })));
    ay.before(notlar([[T('ui.az.od.nb.ne'), T('ui.az.od.n.ne.' + (sivi(y) ? 'sivi' : 'hibrit'))], ...(film(y) ? [[T('ui.az.od.nb.film'), TF('ui.az.od.n.film', { n: nf(film(y).orifices), m: nf(film(y).mdot_kg_s, 3), p: yuz(film(y).mdot_kg_s / (toplam(y) - film(y).mdot_kg_s)) })]] : []), [T('ui.az.od.nb.duvar'), dogrulama(y, 'duvar')], [T('ui.az.od.nb.basinc'), dogrulama(y, 'basinc') + basincNeden(y)], [T('ui.az.od.nb.sicaklik'), T('ui.az.od.n.sicaklik')], [T('ui.az.od.nb.motor'), T('ui.az.od.n.motor')]]));
  },
  ayrinti(y, ek) {
    const U = window.AnalysisDock.ui, i = dil() === 'tr' ? 0 : 1; ek.metinler(T('ui.az.ay.modelde'), Object.entries(y.not_modelled || {}).filter(([k]) => k !== 'film' || film(y)).map(([, q]) => q[i])); ek.metinler(T('ui.az.od.ay.uyari'), (y.warnings || []).map(w => U.warnText(w)));
    const t = y.equilibrium_table; if (t) ek.metinler(T('ui.az.od.ay.tablo'), [TF('ui.az.od.ay.tabloM', { ad: String(t.propellants).toUpperCase(), p: nf(t.pressure_bar, 1), a: nf(t.valid_of[0], 2), b: nf(t.valid_of[1], 1), n: nf(t.nodes) })]);
    const n = y.notes || {}; ek.metinler(T('ui.az.od.ay.secim'), [say(n.heat_zone_length_m) ? TF('ui.az.od.ay.isi', { v: nf(n.heat_zone_length_m * MM, 1) }) : '', TF('ui.az.od.ay.schmidt', { v: nf(y.inputs.schmidt, 2) }), say(n.fuel_surface_temperature_k) ? TF('ui.az.od.ay.yuzey', { v: nf(n.fuel_surface_temperature_k) }) : '']);
  }
};
