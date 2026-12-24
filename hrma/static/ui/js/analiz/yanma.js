/* Yanma: hibrit portta ya da TUM deney kamarasında gerçek kimyalı akış
   (hrma/api_yanma.py, arka plan işi). Etiket hiçbir hâlde kalkmaz: port "Ön
   çalışma", yakınsamış TUM elemanı kayıtlı hüküm sınırlı sağlandıysa "TUM
   deneyiyle sınırlı doğrulandı". Yakıt gerileme hızı gösterilmez (karar 22 Ara 2026 21:55); motorun
   gerilemesi deney yasasından gelir ve yasa adıyla yazılır. Yakınsamayan ve
   ara alan örtüsüz çizilmez. Kayıtlı örnek ayrı açılır, motorun sonucuna
   yazılmaz. */
import { $, $$, T, TF, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { Izgara, okuma } from './alan.js';
import { logGrafik } from './loggraf.js';
import { Durduruldu, gonder, retMetni } from './kosu.js';
import { kimlik, bagla } from './is.js';
import { motorSozlugu } from './kaynak.js';
import { ustel } from './bicim.js';

const UC = '/api/combustion-jobs', BAR = 1e5, MM = 1e3, MW = 1e6;
const BOGAZ_MM = 300; /* TUM kamarasında enjektör yüzünden boğaza (deney dosyası, yuz_bogaz_uzakligi_mm) */
const YOKLAMA_MS = 500, ARA_MS = 2500, KOPMA = 5;
/* Bilimsel renk rampaları (matplotlib/seaborn inferno, viridis, cividis, mako;
   parlaklığı tekdüze artar). Alev rengi taklidi değildir. */
const RAMPA = {
  inferno: ['#0a0722', '#260c51', '#490b6a', '#69166e', '#88226a', '#a82e5f', '#c63d4d', '#df5337', '#f1711f', '#fa9407', '#fbba1f', '#f4e156', '#fcffa4'],
  viridis: ['#440154', '#481f70', '#443983', '#3b528b', '#31688e', '#287c8e', '#21918c', '#20a486', '#35b779', '#5ec962', '#90d743', '#c8e020', '#fde725'],
  cividis: ['#00224e', '#003170', '#2a3f6d', '#434e6c', '#575d6d', '#6a6c71', '#7d7c78', '#918b78', '#a59c74', '#bcae6c', '#d2c060', '#e9d34e', '#fee838'],
  mako: ['#201322', '#312142', '#3c3162', '#414285', '#3b589a', '#3670a0', '#3486a5', '#359baa', '#3cb2ad', '#52c7ad', '#82d8b0', '#b7e6c5', '#def5e5']
};
const ALAN = { temperature_k: ['sicaklik', 'inferno', 'K', 0], fuel: ['yakit', 'viridis', '', 3], oxidizer: ['oks', 'cividis', '', 3], products: ['urun', 'mako', '', 3] };
const FORMUL = { C2H4: 'C₂H₄', N2O: 'N₂O', CH4: 'CH₄', O2: 'O₂', H2O: 'H₂O', CO2: 'CO₂' };
let secili = 'temperature_k', yakin = true, sayac = 0;

/* çekirdek var mı, örnek kurulu mu: sayfa açılırken bir kez sorulur */
const YET = await fetch(UC + '/capabilities', { signal: AbortSignal.timeout(4000) }).then(r => r.ok ? r.json() : null).catch(() => null);
const yuzde = (v, d = 2) => TF('ui.az.y.yuzde', { v: nf(v, d) });
const isaretli = (v, d = 2) => (v > 0 ? '+' : v < 0 ? '−' : '') + yuzde(Math.abs(100 * v), d);
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const renk = (ad, f) => { const r = RAMPA[ad], x = Math.max(0, Math.min(1, f)) * (r.length - 1), i = Math.min(r.length - 2, Math.floor(x)), a = hex(r[i]), b = hex(r[i + 1]); return [0, 1, 2].map(k => a[k] + (b[k] - a[k]) * (x - i)); };

/* ---------- motordan gövde ---------- */
function port(k) {
  const m = motorSozlugu(k) || {}, d = (k.sonuc && k.sonuc.data_sources) || {};
  return { fuel: m.fuel_type || (d.fuel && d.fuel.key), oxidizer: (d.oxidizer && d.oxidizer.key) || (k.sonuc.injector && k.sonuc.injector.oxidizer_type), port_count: m.port_count, chamber_pressure_pa: say(m.chamber_pressure) ? m.chamber_pressure * BAR : null, port_diameter_m: m.port_diameter_initial, grain_length_m: m.grain_length, oxidizer_mass_flow_kg_s: m.mdot_ox };
}
function yasa(k) { const r = (((k.sonuc && k.sonuc.data_sources) || {}).fuel || {}).regression; return r && say(r.a_si) && say(r.n) ? { law: r.law, a_si: r.a_si, n: r.n, citation: r.citation || (r.equals_catalogue ? r.catalogue_citation : null), origin: r.origin, katalog: r.catalogue_citation } : null; }
/* portun neden koşulamadığı; '' = koşulur */
function portEngeli(k) {
  if (k.tur !== 'hybrid') return T('ui.az.y.portYok.' + k.tur); const p = port(k), y = YET || {};
  if (y.fuels && !y.fuels.includes(String(p.fuel).toLowerCase())) return TF('ui.az.y.yakitYok', { ad: String(p.fuel || '–').toUpperCase() });
  if (y.oxidizers && !y.oxidizers.includes(String(p.oxidizer).toLowerCase())) return TF('ui.az.y.oksYok', { ad: String(p.oxidizer || '–').toUpperCase() });
  if (p.port_count !== 1) return T('ui.az.y.cokPort'); if (!['chamber_pressure_pa', 'port_diameter_m', 'grain_length_m', 'oxidizer_mass_flow_kg_s'].every(a => say(p[a]))) return T('ui.az.y.girdiYok');
  return kimlik(k) ? '' : T('ui.az.kim.motorYok');
}
/* deney odası sonucu çizilirken sıradaki motor: hibritte neden püskürtme değil, port düzenidir */
let sonMotor = null;
const odaNotu = () => sonMotor && sonMotor.tur === 'hybrid' ? [T('ui.az.y.kamaraKisa'), portEngeli(sonMotor)].filter(Boolean).join(' ') : T('ui.az.y.kamaraNot');
const vakalar = k => portEngeli(sonMotor = k) ? ['reference_element'] : ['hybrid_port', 'reference_element'];

/* ---------- sahne ---------- */
/* Alan belgesi (hrma-reactive-field/1) → Izgara. Düğümler: r = R(z)·η */
function ayristir(b) {
  if (!b || b.schema !== 'hrma-reactive-field/1') throw new Error(T('ui.az.alanYok'));
  const z = b.z_nodes_m, R = b.wall_radius_nodes_m, e = b.eta_nodes, ni = z.length - 1, nj = e.length - 1, orta = (a, i) => (a[i] + a[i + 1]) / 2;
  if (!['temperature_k', 'fuel', 'oxidizer', 'products', 'mixture_fraction'].every(a => Array.isArray(b[a]) && b[a].length === ni && b[a].every(s => s.length === nj && s.every(say)))) throw new Error(T('ui.az.alanYok'));
  const zc = [], rc = [], w = []; for (let i = 0; i < ni; i++) { const q = orta(R, i); w.push(q); zc.push(Array(nj).fill(orta(z, i))); rc.push(e.slice(0, nj).map((_, j) => q * orta(e, j))); }
  const iz = new Izgara({ z: zc, r: rc, duvar: w }), Rz = q => { if (q < z[0] || q > z[ni]) return null; let i = 0; while (i < ni - 1 && z[i + 1] < q) i++; return R[i] + (R[i + 1] - R[i]) * (q - z[i]) / (z[i + 1] - z[i]); };
  return { b, iz, z0: z[0], z1: z[ni], R: Math.max(...R), Rz, konturu: R.map((r, i) => [z[i], r]), alev: iz.egri(b.mixture_fraction, b.stoichiometric_mixture_fraction) };
}
const adimlar = (a, b, n) => { const h = (b - a) / n, p = 10 ** Math.floor(Math.log10(h)), m = h / p, s = (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p, o = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + s * 1e-6; v += s) o.push(+v.toFixed(9)); return o; };
class YanmaSahnesi {
  /* o: { ortu: '' | metin, port, okuEl, ad } */
  constructor(kap, a, o) {
    Object.assign(this, { kap, a, o }); kap.classList.add('an-sahne', 'ya-sahne'); kap.innerHTML = `<canvas role="img" aria-label="${esc(o.ad)}"></canvas><svg aria-hidden="true"></svg>`; [this.c, this.s] = kap.children;
    let w = 0, h = 0; this.ro = new ResizeObserver(() => { if (kap.clientWidth === w && kap.clientHeight === h) return; w = kap.clientWidth; h = kap.clientHeight; this.ciz(); }); this.ro.observe(kap);
    kap.onpointermove = e => { if (!this.D) return; const k = kap.getBoundingClientRect(); this.imle(e.clientX - k.left, e.clientY - k.top); }; kap.onpointerleave = () => this.imle(null);
  }
  birak() { this.ro.disconnect(); }
  veri(a, o) { this.a = a; Object.assign(this.o, o); this.ciz(); }
  olcek() { const v = this.a.b[secili]; let a = Infinity, b = -Infinity; v.forEach(s => s.forEach(q => { if (q < a) a = q; if (q > b) b = q; })); return secili === 'temperature_k' ? [a, b] : [0, b || 1]; }
  imle(x, y) {
    const D = this.D, im = $('.an-im', this.s), ok = this.o.okuEl; if (!D || !im) return; const z = x == null ? null : D.dz(x), r = D.dr(y), R = z == null ? null : this.a.Rz(z);
    if (R == null || r < D.r0 || r > R) { im.innerHTML = ''; ok.textContent = T('ui.az.imlecIpucu'); return; }
    const q = this.a.iz.oku(z, r), b = this.a.b, X = D.X(q.z).toFixed(1), Y = D.Y(q.r).toFixed(1); im.innerHTML = `<circle cx="${X}" cy="${Y}" r="4.5" fill="none" stroke="#000" stroke-width="3.5"/><circle cx="${X}" cy="${Y}" r="4.5" fill="none" stroke="#fff" stroke-width="1.6"/>`;
    ok.innerHTML = okuma([['z', nf(q.z * MM, 1), 'mm'], [T('ui.az.y.duvardan'), nf((this.a.iz.duvar[q.i] - q.r) * MM, 2), 'mm'], ...Object.entries(ALAN).map(([a, [ad, , br, d]]) => [T('ui.az.y.k.' + ad), nf(b[a][q.i][q.j], d), br])]);
  }
  ciz() {
    const W = this.kap.clientWidth, H = this.kap.clientHeight, A = this.a, o = this.o; if (!W || !H) return;
    const dar = W < 560, p = { l: 58, r: 14, t: 34, b: 46 }, w = W - p.l - p.r, h = H - p.t - p.b, dpr = Math.min(2, devicePixelRatio || 1), yk = o.port && yakin, r1 = A.R, r0 = yk ? r1 - Math.min(r1, this.pencere()) : 0;
    const kx = w / (A.z1 - A.z0), ky = h / (r1 - r0), D = this.D = { X: z => p.l + (z - A.z0) * kx, Y: r => p.t + (r1 - r) * ky, dz: x => A.z0 + (x - p.l) / kx, dr: y => r1 - (y - p.t) / ky, r0, r1, kx, ky, p, w, h };
    /* Alan, çizim dikdörtgeni boyunda ayrı tuvale boyanır; renk hücre merkezleri arasında doğrusal */
    this.c.width = W * dpr; this.c.height = H * dpr; const c = this.c.getContext('2d'), t = document.createElement('canvas'), pw = Math.round(w), ph = Math.round(h); t.width = pw * dpr; t.height = ph * dpr; const [a, b] = this.olcek(), ad = ALAN[secili][1];
    this.boya(t.getContext('2d'), { pw, ph, dpr, r0, r1, a, b, ad }); c.save(); c.globalAlpha = o.ortu ? .5 : 1; c.drawImage(t, p.l * dpr, p.t * dpr, w * dpr, h * dpr); c.restore();
    this.s.setAttribute('viewBox', `0 0 ${W} ${H}`); const L = [], yaz = (x, y, m, s = 'middle', k = '') => L.push(`<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${s}"${k ? ` class="${k}"` : ''}>${esc(m)}</text>`), ciz = (d, s) => L.push(`<path d="${d}" ${s}/>`);
    const duv = A.konturu.map(([z, r], i) => (i ? 'L' : 'M') + D.X(z).toFixed(1) + ' ' + D.Y(r).toFixed(1)).join(''), id = 'ya' + (++sayac);
    L.push(`<defs><clipPath id="${id}"><rect x="${p.l}" y="${p.t}" width="${w}" height="${h}"/></clipPath><pattern id="${id}t" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V9" stroke="rgba(0,0,0,.62)" stroke-width="5"/></pattern></defs>`);
    if (o.ortu) L.push(`<rect x="${p.l}" y="${p.t}" width="${w}" height="${h}" fill="url(#${id}t)"/>`);
    if (A.alev.length && !o.ortu) { const d = A.alev.map(q => `M${D.X(q[0][0]).toFixed(1)} ${D.Y(q[0][1]).toFixed(1)}L${D.X(q[1][0]).toFixed(1)} ${D.Y(q[1][1]).toFixed(1)}`).join(''); L.push(`<g clip-path="url(#${id})">`); ciz(d, 'stroke="#000" stroke-width="4.4" stroke-linecap="round" fill="none" opacity=".6"'); ciz(d, 'class="ya-alev" stroke="#fff" stroke-width="1.8" stroke-linecap="round" fill="none"'); L.push('</g>'); }
    ciz(duv, 'fill="none" stroke="#dfe3e6" stroke-width="2.6" stroke-linejoin="round"'); ciz(`M${p.l} ${p.t}V${p.t + h}H${p.l + w}`, 'fill="none" stroke="rgba(222,238,244,.4)"');
    if (!yk) ciz(`M${p.l} ${p.t + h}H${p.l + w}`, 'stroke="rgba(222,238,244,.7)" stroke-dasharray="14 4 3 4"');
    adimlar(A.z0 * MM, A.z1 * MM, dar ? 4 : 8).forEach(v => { const x = D.X(v / MM); ciz(`M${x.toFixed(1)} ${p.t + h}v5`, 'stroke="rgba(222,238,244,.4)"'); yaz(x, p.t + h + 20, nf(v)); });
    const ust = yk ? 0 : 0, alt = yk ? (r1 - r0) * MM : r1 * MM, yt = adimlar(ust, alt, 4), sn = yt.length > 1 && yt[1] - yt[0] < 1 ? 1 : 0; yt.forEach(v => { const y = yk ? D.Y(r1 - v / MM) : D.Y(v / MM); if (y > p.t + h + 1 || y < p.t - 1) return; ciz(`M${p.l} ${y.toFixed(1)}h-5`, 'stroke="rgba(222,238,244,.4)"'); yaz(p.l - 10, y + 4, nf(v, sn), 'end'); });
    yaz(p.l + w, H - 6, T('ui.az.y.zEksen'), 'end'); yaz(4, p.t - 14, T(yk ? 'ui.az.y.duvardanEksen' : 'ui.az.y.yaricapEksen'), 'start'); if (!dar) yaz(p.l + w, p.t - 14, T(o.port ? 'ui.az.y.yakitYuzeyi' : 'ui.az.y.kamaraDuvari'), 'end'); yaz(p.l, H - 6, TF('ui.az.y.olcek', { k: nf(ky / kx, ky / kx < 10 ? 1 : 0) }), 'start');
    if (A.alev.length && !o.ortu) { /* alevin adı: çizginin ortasına yakın, altında */ const m = A.alev.map(q => q[0]).filter(q => q[1] >= r0).sort((q, u) => Math.abs(q[0] - (A.z0 + .62 * (A.z1 - A.z0))) - Math.abs(u[0] - (A.z0 + .62 * (A.z1 - A.z0))))[0]; if (m) { const y = D.Y(m[1]); yaz(D.X(m[0]), y + (y + 24 > p.t + h ? -12 : 21), T('ui.az.y.alev'), 'middle', 'im'); } }
    L.push('<g class="an-im"></g>'); this.s.innerHTML = L.join('');
    let n = $('.ya-ortu', this.kap); if (o.ortu) { if (!n) { n = document.createElement('p'); n.className = 'ya-ortu'; this.kap.append(n); } n.textContent = o.ortu; n.style.left = (p.l + w / 2) + 'px'; n.style.top = (p.t + h / 2) + 'px'; n.style.maxWidth = Math.max(160, w - 40) + 'px'; } else if (n) n.remove();
    this.imle(null);
  }
  /* Yakın görünümün derinliği: alevin en uzak noktasının iki katı, en az 6 mm */
  pencere() { const A = this.a, d = A.alev.map(q => A.Rz(q[0][0]) - q[0][1]).filter(say); return Math.min(A.R, Math.max(.006, d.length ? 2 * Math.max(...d) : .015)); }
  boya(c, { pw, ph, dpr, r0, r1, a, b, ad }) {
    const A = this.a, W = pw * dpr, H = ph * dpr, g = c.createImageData(W, H), px = g.data, v = A.b[secili], zc = A.iz.zc, E = A.iz.eta[0], n = zc.length, m = E.length, LUT = Array.from({ length: 256 }, (_, q) => renk(ad, q / 255)); let i = 0;
    for (let x = 0; x < W; x++) {
      const z = A.z0 + (x + .5) / W * (A.z1 - A.z0), R = A.Rz(z); while (i < n - 2 && zc[i + 1] < z) i++; const f = Math.max(0, Math.min(1, (z - zc[i]) / (zc[i + 1] - zc[i]))), d0 = v[i], d1 = v[i + 1]; let j = m - 2;
      for (let y = 0; y < H; y++) { const e = (r1 - (y + .5) / H * (r1 - r0)) / R; if (e > 1) continue; while (j > 0 && E[j] > e) j--; const q = Math.max(0, Math.min(1, (e - E[j]) / (E[j + 1] - E[j]))), p = d0[j] * (1 - f) + d1[j] * f, u = d0[j + 1] * (1 - f) + d1[j + 1] * f, l = LUT[Math.max(0, Math.min(255, Math.round((p + (u - p) * q - a) / ((b - a) || 1) * 255)))], k = (y * W + x) * 4; px[k] = l[0]; px[k + 1] = l[1]; px[k + 2] = l[2]; px[k + 3] = 255; }
    } c.putImageData(g, 0, 0);
  }
}
const tur = b => { const s = b.species, f = a => FORMUL[a] || a; return { temperature_k: '', fuel: f(s.fuel), oxidizer: f(s.oxidizer), products: s.products.map(f).join(' + ') }; };
/* denetimler + renk çubuğu + sahne; dönen nesneyle yeni alan verilebilir */
function alanKur(ust, sahne, okuEl, alan, { ortu, birak }) {
  let a = ayristir(alan); const prt = alan.case === 'hybrid_port', S = new YanmaSahnesi(sahne, a, { ortu, port: prt, okuEl, ad: T('ui.az.y.gorselAd') }), F = tur(alan);
  ust.innerHTML = hap(Object.fromEntries(Object.entries(ALAN).map(([k, [ad]]) => [k, T('ui.az.y.k.' + ad)])), secili, T('ui.alanSec')) + (prt ? hap({ yakin: T('ui.az.y.yakin'), tam: T('ui.az.y.tam') }, yakin ? 'yakin' : 'tam', T('ui.az.y.gorunum')) : '') + '<div class="cubuk an-cub"></div>';
  const cub = () => { const [ad, rp, br, d] = ALAN[secili], [x, y] = S.olcek(), e = $('.an-cub', ust); e.innerHTML = `<span></span><i style="background:linear-gradient(90deg,${RAMPA[rp].join(',')})"></i><span class="s"><span>${nf(x, d && 2)}</span><span>${nf((x + y) / 2, d && 2)}</span><span>${nf(y, d && 2)}</span></span>`; e.firstChild.textContent = T('ui.az.y.t.' + ad) + (F[secili] ? ` (${F[secili]})` : '') + (br ? ', ' + br : ''); };
  const [h1, h2] = $$('.hap', ust); hapBagla(h1, k => { secili = k; cub(); S.ciz(); }); if (h2) hapBagla(h2, k => { yakin = k === 'yakin'; S.ciz(); }); cub(); birak(() => S.birak());
  return { yaz(yeni, o) { a = ayristir(yeni); S.veri(a, { ortu: o }); cub(); } };
}

/* ---------- kapanış satırları ---------- */
const OLCU = ['mass', 'element', 'energy', 'wall_heat_drift', 'wall_balance'];
const olcuAdi = (k, s) => TF('ui.az.y.o.' + k, { e: (s && s.element) || 'C' });
function kapanis(c) { return OLCU.filter(k => c && c[k]).map(k => { const s = c[k], fark = k === 'wall_heat_drift' || k === 'wall_balance'; return { ad: olcuAdi(k, s), v: say(s.value) ? (fark ? yuzde(100 * s.value) : isaretli(s.value)) : '–', s: '≤ ' + yuzde(100 * s.limit, 0), tuttu: s.met }; }); }
const satirlar = (tb, l) => { tb.replaceChildren(...l.map(s => { const r = document.createElement('tr'); if (s.tuttu === false) r.className = 'dis'; [s.ad, s.v, s.s].forEach(m => { const d = document.createElement('td'); d.textContent = m; r.append(d); }); return r; })); };

/* doğrulama ve gerileme satırları */
function dogrulama(v, prt) {
  if (!v || v.status === 'not_evaluated') return T('ui.az.y.tum.yok'); const o = { m: v.criteria_met, n: v.criteria_total, a: v.heat_ratio ? nf(v.heat_ratio[0], 1) : '–', b: v.heat_ratio ? nf(v.heat_ratio[1], 1) : '–', ag: (v.grid || []).join(' × ') };
  return TF('ui.az.y.tum.' + v.status, o) + ' ' + T(prt ? 'ui.az.y.tum.port' : 'ui.az.y.tum.eleman');
}
function gerileme(l) { if (!l) return T('ui.az.y.ger.neden') + ' ' + T('ui.az.y.ger.yasaYok'); const k = l.citation ? l.citation : T(l.origin === 'request' ? 'ui.az.y.ger.girilen' : 'ui.az.y.ger.kaynaksiz'); return T('ui.az.y.ger.neden') + ' ' + TF('ui.az.y.ger.yasa', { a: ustel2(l.a_si), n: nf(l.n, 3), k }) + (!l.citation && l.katalog ? ' ' + TF('ui.az.y.ger.katalog', { k: l.katalog }) : ''); }
const ustel2 = v => { const [a, b] = v.toExponential(3).split('e'); return `${nf(+a, 3)}·10${String(+b).replace('-', '⁻').replace(/\d/g, d => '⁰¹²³⁴⁵⁶⁷⁸⁹'[d])}`; };
function notlar(l) { const s = document.createElement('dl'); s.className = 'ya-not'; l.forEach(([b, m]) => { const t = document.createElement('dt'), d = document.createElement('dd'); t.textContent = b; d.textContent = m; s.append(t, d); }); return s; }

/* ---------- koşu ---------- */
const al = async (yol, sinyal) => { const r = await fetch(yol, { signal: sinyal }), y = await r.json(); return { r, y }; };
const red = (y, kod) => { const k = 'ui.az.y.ret.' + (y.error || (y.refused && y.refused.code)); return window.I18N.has(k) ? T(k) : y.refused ? (y.refused.reasons ? y.refused.reasons[window.I18N.lang === 'tr' ? 'tr' : 'en'] : y.refused.message) : retMetni(y, kod); };
async function isKos(k, govde, h) {
  const prt = govde.case === 'hybrid_port', b = await gonder(UC, null, h.sinyal, { sinir: 0, metin: JSON.stringify({ request: govde, source_identity: prt ? kimlik(k) : null }) }); if (b.kod !== 202) throw new Error(red(b.y, b.kod));
  const a = b.y, kes = () => fetch(a.cancel_url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }); h.is(a.cancel_url); h.iptal(kes); h.sinyal.addEventListener('abort', () => { kes().catch(() => {}); }, { once: true });
  let kopuk = 0, durum, sonAdim = -1, sonAra = 0;
  for (;;) {
    await new Promise(t => setTimeout(t, YOKLAMA_MS)); if (h.sinyal.aborted) throw new Durduruldu();
    try { const { r, y } = await al(a.poll_url, h.sinyal); if (r.status === 404) throw new Error(T('ui.az.is.kayip')); durum = y; kopuk = 0; } catch (e) { if (h.sinyal.aborted) throw new Durduruldu(); if (!(e instanceof TypeError) || ++kopuk >= KOPMA) throw e instanceof TypeError ? new Error(TF('ui.baglantiYok', { neden: e.message })) : e; continue; }
    const p = durum.progress; if (p) { const d = p.detail || {}; h.ilerle(0, 0, say(p.done) ? TF('ui.az.y.is.' + p.stage, { n: nf(p.done), k: ustel(d.residual), m: isaretli(d.mass), o: isaretli(d.element), e: d.element_name || 'C' }) : T('ui.az.y.is.' + p.stage, p.stage));
      if (durum.state === 'running' && say(d.snapshot_step) && d.snapshot_step !== sonAdim && performance.now() - sonAra > ARA_MS) { sonAra = performance.now(); try { const { r, y } = await al(a.field_url, h.sinyal); if (r.ok && !y.final) { sonAdim = y.step; h.ara({ alan: y, detay: d, adim: p.done }); } } catch (e) { if (h.sinyal.aborted) throw new Durduruldu(); } } }
    if (durum.state !== 'running') break;
  }
  if (durum.state === 'cancelled') throw new Durduruldu(T('ui.az.is.durduruldu')); if (durum.state !== 'done') throw new Error(T('ui.az.is.bitis.' + durum.state, durum.message || durum.state));
  h.adim(T('ui.az.is.field')); const { r, y } = await al(a.result_url, h.sinyal); if (!r.ok) throw new Error(red(y, r.status)); if (y.status === 'failed') throw new Error(TF('ui.az.y.iraksadi', { m: y.failure.message }));
  const f = await al(a.field_url, h.sinyal); if (f.r.ok && f.y.final) y.alan = f.y; return Object.assign(y, { motor: k });
}

/* ---------- olgunluk etiketi ---------- */
/* Görünen şeyin etiketi: kayıtlı örnek ya da sonuç kendi alanını (maturity)
   taşır; henüz sonuç yokken seçili vakanın kayıtlı hükmüne bakılır. */
function olgunluk() {
  const d = window.HRMAAnaliz ? window.HRMAAnaliz.durum('yanma') : null, y = d && (d.ornek ? d.ornekY : d.hal === 'tamam' ? d.y : null); if (y) return y.maturity;
  const o = d && d.ornek ? ornek : null, c = o || (d && d.v && d.v.case), v = c && YET && YET.cases && YET.cases[c] && YET.cases[c].validation; return v && v.applies_to_case && v.status === 'limited' ? 'limited_validation' : 'preliminary';
}
const damga = () => T(olgunluk() === 'limited_validation' ? 'ui.az.y.on.tum' : 'ui.az.y.on');
let ornek = null; /* son sorulan örnek vakası */

/* ---------- ekran ---------- */
const prt = y => y.case === 'hybrid_port', yakinsadi = y => y.status === 'converged';
export default {
  id: 'yanma', uc: () => UC, etiket: damga,
  uygun(k) { if (k.tur === 'solid') return T('ui.az.y.portYok.solid'); return YET && !YET.available ? T('ui.az.y.cekirdekYok') : null; },
  alanlar(k) {
    const v = vakalar(k), l = c => Object.entries(((YET || {}).cases || {})[c] ? YET.cases[c].levels : { coarse: 0, fine: 0 }).map(([d]) => [d, T('ui.az.y.d.' + d)]);
    return [{ id: 'case', ad: T('ui.az.y.f.vaka'), ana: true, sec: v.map(c => [c, T('ui.az.y.v.' + c)]), deger: v[0] }, { id: 'level', ad: T('ui.az.y.f.duzey'), ipucu: T('ui.az.y.f.duzeyI'), ana: true, sec: l(v[0]), deger: 'coarse' }, ...(v[0] === 'hybrid_port' ? [{ id: 'oxidizer_inlet_temperature_k', ad: T('ui.az.y.f.giris'), ipucu: T('ui.az.y.f.girisI'), birim: 'K', deger: '700' }] : []), { id: 'turbulent_prandtl', ad: T('ui.az.y.f.prandtl'), ipucu: T('ui.az.y.f.prandtlI'), deger: '0.9' }];
  },
  /* portun neden seçilemediği (sıvı motor, HTPB dışı yakıt …) koşudan önce yazılır */
  basla: (v, k) => [portEngeli(k) || T('ui.az.y.baslaPort'), T('ui.az.basla.yanma')],
  sakla: v => { const e = $('.an-huk .ya-etk'); if (e) e.textContent = damga(); return { oxidizer_inlet_temperature_k: v.case !== 'hybrid_port', turbulent_prandtl: v.case === 'hybrid_port' }; },
  govde(k, v) { if (v.case !== 'hybrid_port') return { case: v.case, level: v.level, turbulent_prandtl: v.turbulent_prandtl }; const l = yasa(k); return Object.assign({ case: v.case, level: v.level }, port(k), { oxidizer_inlet_temperature_k: v.oxidizer_inlet_temperature_k, regression_law: l && { law: l.law, a_si: l.a_si, n: l.n, citation: l.citation, origin: l.origin } }); },
  kos(k, v, h) { return isKos(k, this.govde(k, v), h); },
  hukum(y) { if (!yakinsadi(y)) { const s = OLCU.filter(a => y.closure[a] && !y.closure[a].met).map(a => T('ui.az.y.ks.' + a)); return { ton: 'uyari', metin: s.length ? TF('ui.az.y.yakinsamadi', { ad: s.join(', ') }) : T('ui.az.y.erken') }; } const f = y.flame && y.flame.wall_distance_m; return { ton: 'bilgi', metin: prt(y) ? f ? TF('ui.az.y.hukumPort', { d: nf(f.middle * MM, 1) }) : T('ui.az.y.alevYok') : f ? this.alevYeri(y.flame.z_m) : T('ui.az.y.alevYok') }; },
  /* alev çizgisinin iki ucu: enjektör yüzünde mi başlıyor, boğazı geçiyor mu */
  alevYeri(z) { const a = z[0] * MM, b = z.slice(-1)[0] * MM; return TF('ui.az.y.hukumEleman', { a: a < 2 ? T('ui.az.y.bas0') : TF('ui.az.y.bas1', { z: nf(a) }), b: TF(b >= BOGAZ_MM ? 'ui.az.y.son1' : 'ui.az.y.son0', { z: nf(b) }) }); },
  alt: y => TF(prt(y) ? 'ui.az.y.altPort' : 'ui.az.y.altEleman', { i: y.grid.axial, j: y.grid.radial, p: nf(y.inputs.chamber_pressure_pa / BAR, 0), g: nf(y.inputs.oxidizer_flux_kg_m2_s) }),
  ozet: y => yakinsadi(y) ? nf(y.temperature.peak_k) + ' K' : '!',
  sayilar(y) {
    const t = y.temperature, w = y.wall, f = y.flame && y.flame.wall_distance_m, yok = T('ui.az.y.sayiYok'), l = [{ ad: T('ui.az.y.s.tepe'), v: t ? nf(t.peak_k) : null, b: 'K', yok, alt: t ? TF('ui.az.y.s.denge', { t: nf(t.equilibrium_peak_k), f: isaretli(t.peak_k / t.equilibrium_peak_k - 1, 1) }) : '' }, { ad: T('ui.az.y.s.isi'), v: w ? nf(w.mean_heat_flux_w_m2 / MW, 2) : null, b: 'MW/m²', yok, alt: w ? w.experiment ? TF('ui.az.y.s.deney', { k: nf(w.experiment.mean_ratio, 2) }) : T('ui.az.y.s.portBoyu') : '' }];
    if (prt(y)) l.push({ ad: T('ui.az.y.s.alev'), v: f ? nf(f.middle * MM, 1) : null, b: 'mm', yok, alt: f ? TF('ui.az.y.s.alevAlt', { a: nf(f.first * MM, 1), b: nf(f.largest * MM, 1) }) : '' }); l.push({ ad: T('ui.az.y.s.adim'), v: nf(y.steps), alt: TF('ui.az.y.s.sure', { h: nf(y.grid.cells), s: sure(y.timing_s.total) }) }); return l;
  },
  ciz(kap, y) {
    const engel = prt(y) ? bagla(y.source_identity, y.motor) : ''; this.tablo(kap, y, engel); if (engel) { kap.neden(engel); return; } if (!y.alan) { kap.neden(T('ui.az.alanYok')); return; }
    alanKur(kap.ust, kap.sahne, kap.oku, y.alan, { ortu: yakinsadi(y) ? '' : T('ui.az.y.ortu'), birak: kap.birak }); if (!prt(y)) kap.not(odaNotu());
  },
  /* kapanış ve başvuru tablosu, duvar ısısı grafiği, doğrulama ve gerileme satırları */
  tablo(kap, y, engel) {
    const s = document.createElement('section'), p = prt(y), t = y.temperature, m = y.mechanism, M = motorSozlugu(y.motor) || {}; s.className = 'an-kiy ya-kiy'; s.innerHTML = '<div><h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div></div><div class="ya-isi" hidden><header><h3></h3><div class="oku"></div></header><div></div></div>'; $('h3', s).textContent = T('ui.az.y.tabloBas');
    ['ui.az.y.th.olcu', 'ui.az.y.th.deger', 'ui.az.y.th.sinir'].forEach(k => { const h = document.createElement('th'); h.textContent = T(k); $('thead tr', s).append(h); });
    const l = kapanis(y.closure); if (t) { l.push({ ad: T('ui.az.y.o.tepe'), v: nf(t.peak_k) + ' K', s: TF('ui.az.y.o.dengeS', { t: nf(t.equilibrium_peak_k) }) }); if (p && say(M.chamber_temperature)) l.push({ ad: T('ui.az.y.o.cea'), v: nf(M.chamber_temperature) + ' K', s: T('ui.az.y.o.ceaS') }); } satirlar($('tbody', s), l);
    const n = notlar([[T('ui.az.y.n.tum'), dogrulama(y.validation, p)], ...(p ? [[T('ui.az.y.n.ger'), gerileme(yasa(y.motor))]] : []), [T('ui.az.y.n.kimya'), TF('ui.az.y.kimya.' + (p ? 'port' : 'eleman'), { s: m.species_count, r: m.reaction_count })]]); $('.an-ay', kap.kok).before(s, n);
    const w = y.wall, g = $('.ya-isi', s), h = $('h3', g), ok = $('.oku', g); if (engel) return;
    if (!w) { /* yakınsamadı: sayı yerine en kötü dengenin koşu boyunca gidişi */ const c = this.gecmis(y, 'element'); if (c.x.length < 2) return; g.hidden = false; h.textContent = T('ui.az.y.g.oge'); logGrafik(g.lastChild, Object.assign(c.o, { h: 236, okuEl: ok })); return; }
    const X = w.z_m.map(v => v * MM), Y = w.heat_flux_w_m2.map(v => v / MW), e = w.experiment, oku = i => okuma([['z', nf(X[i], 1), 'mm'], [T('ui.az.y.cozum'), nf(Y[i], 2), 'MW/m²']]); g.hidden = false; h.textContent = T('ui.az.y.isiBas');
    if (e) logGrafik(g.lastChild, { x: X, y: Y, iki: { x: e.z_m.map(v => v * MM), y: e.heat_flux_w_m2.map(v => v / MW), ad: T('ui.az.y.deney') }, ad: T('ui.az.a3.iki'), xl: T('ui.az.y.zEksen'), yl: T('ui.az.y.isiEksenLog'), renk: '#ffa63d', h: 236, okuEl: ok, oku });
    else grafik(g.lastChild, { x: X, y: Y, xl: T('ui.az.y.zEksen'), yl: T('ui.az.y.isiEksen'), renk: '#ffa63d', h: 236, okuEl: ok, ekY: [0], oku });
  },
  /* koşu geçmişinden bir dengenin mutlak değeri, sınır çizgisiyle */
  gecmis(y, a) { const H = y.history || [], c = q => (y.history_columns || []).indexOf(q), x = H.map(q => q[c('step')]), v = H.map(q => Math.abs(q[c(a)])), s = y.closure && y.closure[a]; return { x, v, o: { x, y: v, xl: T('ui.az.y.s.adim'), yl: T(a === 'residual' ? 'ui.az.y.g.kalinti' : 'ui.az.y.g.acik'), esik: s ? { y: s.limit, a: x[0], ad: T('ui.az.y.g.sinir') } : null, oku: i => okuma([[T('ui.az.y.s.adim'), nf(x[i])], ['', s ? yuzde(100 * v[i]) : ustel(v[i])]]) } }; },
  ayrinti(y, ek) {
    if ((y.history || []).length > 1) [['mass', 'ui.az.y.g.kutle'], ...(y.wall ? [['element', 'ui.az.y.g.oge']] : []), ['residual', 'ui.az.cfd.kalinti']].forEach(([a, b]) => ek.cizim(T(b), (g, ok) => logGrafik(g, Object.assign(this.gecmis(y, a).o, { h: 190, okuEl: ok }))));
    ek.metinler(T('ui.az.ay.varsayim'), y.assumptions.map(a => T('ui.az.y.vs.' + a, a))); ek.metinler(T('ui.az.ay.modelde'), y.not_modelled.map(a => T('ui.az.y.md.' + a, a))); if (y.start) ek.metinler(T('ui.az.y.basBas'), [TF('ui.az.y.bas.' + y.start.kind, { k: y.start.record || '' })]); ek.metinler(T('ui.az.y.mekBas'), [T('ui.az.y.mek.' + y.mechanism.name, y.mechanism.name), ...(y.mechanism.sources || []).map(s => T('ui.az.y.kay.' + s.id, s.text))]);
  },
  /* koşarken: ara alan + kapanışların o anki değeri (sınıra göre) */
  araKur(g, birak) {
    const k = document.createElement('div'); k.className = 'ya-ara'; k.innerHTML = '<div class="an-gor"><div class="an-ust"></div><div></div><div class="oku an-oku"></div></div><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table>'; ['ui.az.y.th.olcu', 'ui.az.y.th.simdi', 'ui.az.y.th.sinirK'].forEach(q => { const h = document.createElement('th'); h.textContent = T(q); $('thead tr', k).append(h); }); let S = null;
    return q => { if (!k.isConnected) { g.classList.add('ya-kosu'); g.append(k); } const o = TF('ui.az.y.araOrtu', { n: nf(q.alan.step) }); if (S) S.yaz(q.alan, o); else S = alanKur($('.an-ust', k), $('.an-gor', k).children[1], $('.an-oku', k), q.alan, { ortu: o, birak }); const d = q.detay, L = { mass: .01, element: .01, energy: .02 };
      satirlar($('tbody', k), Object.keys(L).filter(a => say(d[a])).map(a => ({ ad: olcuAdi(a, { element: d.element_name }), v: isaretli(d[a]), s: '≤ ' + yuzde(100 * L[a], 0), tuttu: Math.abs(d[a]) <= L[a] }))); };
  },
  /* kayıtlı örnek: ayrı istek, ayrı görünüm; motorun sonucuna yazılmaz */
  ornekVar(k) { const c = k.tur === 'hybrid' ? 'hybrid_port' : 'reference_element', y = YET && YET.cases && YET.cases[c]; return ornek = y && y.sample ? c : null; },
  async ornekAl(c) { const { r, y } = await al(UC + '/samples/' + c); if (!r.ok || y.sample !== true) throw new Error(retMetni(y, r.status)); return y; },
  ornekCiz(g, y, birak) {
    const s = document.createElement('div'), p = prt(y); s.className = 'ya-ornek'; s.innerHTML = '<p class="ya-bant"></p><div class="an-gor"><div class="an-ust"></div><div></div><div class="oku an-oku"></div></div><section class="an-kiy ya-kiy"><div><h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div></div><div></div></section>'; g.replaceChildren(s); $('.ya-bant', s).textContent = T('ui.az.y.ornekBant.' + (p ? 'port' : 'eleman'));
    alanKur($('.an-ust', s), $('.an-gor', s).children[1], $('.an-oku', s), y.field, { ortu: yakinsadi(y) ? '' : T('ui.az.y.ortuKisa'), birak }); $('h3', s).textContent = T('ui.az.y.ornekTablo'); ['ui.az.y.th.olcu', 'ui.az.y.th.deger', 'ui.az.y.th.sinir'].forEach(q => { const h = document.createElement('th'); h.textContent = T(q); $('thead tr', s).append(h); });
    satirlar($('tbody', s), [...kapanis(y.closure), { ad: T('ui.az.y.o.tepe'), v: nf(y.peak_k) + ' K', s: '' }]); const i = y.inputs, v = $('.ya-kiy', s).lastChild; v.append(notlar([[T('ui.az.y.n.vaka'), TF('ui.az.y.ornekVaka.' + (p ? 'port' : 'eleman'), { p: nf(i.chamber_pressure_pa / BAR), g: nf(i.oxidizer_flux_kg_m2_s), d: nf(i.port_diameter_m * MM, 1), l: nf(i.grain_length_m * MM), i: y.grid.axial, j: y.grid.radial, n: nf(y.steps) })], [T('ui.az.y.n.tum'), dogrulama(y.validation, p)], ...(p ? [[T('ui.az.y.n.ger'), T('ui.az.y.ger.neden')]] : []), [T('ui.az.y.n.kimya'), TF('ui.az.y.kimya.' + (p ? 'port' : 'eleman'), { s: y.mechanism.species_count, r: y.mechanism.reaction_count })]]));
  }
};
const sure = s => s < 90 ? nf(s) + ' s' : `${Math.floor(s / 60)} ${T('ui.az.y.dk')} ${nf(Math.round(s % 60))} s`;
