/* Tane kesiti ve yanma cephesi.
   Kesit, yanıtın grain_design ölçülerinden çözücünün kendi tanımıyla kurulur
   (solid_rocket_engine.py _star_port_polygon, _cached_slot_quads,
   _cached_wagon_polygon). Cephe Huygens ilkesidir: port kesitinin w kadar
   dik ötelenmesi, yani "porta uzaklık ≤ w" bölgesi. w(t) ekranda ÜRETİLMEZ:
   yayımlanan port alanından (thrust_curve.port_area) geri çözülür; uçtan
   yananda yayımlanan debinin integralinden. Veri yoksa cephe çizilmez. */
import { say } from '../cekirdek.js';

const cokgenUzaklik = (P, x, y) => {
  let d = 1e9, ic = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const [ax, ay] = P[j], [bx, by] = P[i], ux = bx - ax, uy = by - ay, t = Math.max(0, Math.min(1, ((x - ax) * ux + (y - ay) * uy) / (ux * ux + uy * uy)));
    d = Math.min(d, Math.hypot(x - ax - t * ux, y - ay - t * uy));
    if ((ay > y) !== (by > y) && x < (bx - ax) * (y - ay) / (by - ay) + ax) ic = !ic;
  }
  return ic ? 0 : d;
};
const yuvalar = (n, en, uc) => Array.from({ length: n }, (_, k) => { const a = 2 * Math.PI * k / n, c = Math.cos(a), s = Math.sin(a), h = en / 2; return [[-h * s, h * c], [uc * c - h * s, uc * s + h * c], [uc * c + h * s, uc * s - h * c], [h * s, -h * c]]; });

/* d(x, y): başlangıç portuna uzaklık [mm]; port içinde 0 */
function kesit(g) {
  const Ro = g.outer_diameter_mm / 2, Ri = g.inner_diameter_mm / 2, daire = (x, y) => Math.max(0, Math.hypot(x, y) - Ri);
  if (!say(Ro) || !say(Ri)) return null;
  const o = { tip: g.grain_type, Ro, Ri, d: daire, daire: false };
  if (g.grain_type === 'bates') return Object.assign(o, { daire: true, disYanar: g.web_basis === 'two_sided' });
  if (g.grain_type === 'end_burner') return Object.assign(o, { d: null });
  if (g.grain_type === 'star') {
    if (!say(g.star_points) || !say(g.point_depth)) return null;
    const n = g.star_points, P = Array.from({ length: 2 * n }, (_, i) => { const a = Math.PI * i / n, r = i % 2 ? Ri : Ri + g.point_depth; return [r * Math.cos(a), r * Math.sin(a)]; });
    return Object.assign(o, { n, d: (x, y) => cokgenUzaklik(P, x, y) });
  }
  const yuva = (n, en, de) => { const Q = yuvalar(n, en, Ri + de); return (x, y) => { let d = daire(x, y); for (const q of Q) { if (!d) break; d = Math.min(d, cokgenUzaklik(q, x, y)); } return d; }; };
  if (g.grain_type === 'finocyl') return say(g.fin_count) && say(g.fin_width_mm) && say(g.fin_depth_mm) ? Object.assign(o, { d: yuva(g.fin_count, g.fin_width_mm, g.fin_depth_mm), duz: daire, daire: true }) : null;
  if (g.grain_type === 'slotted') return say(g.slot_count) && say(g.slot_width_mm) && say(g.slot_depth_mm) ? Object.assign(o, { n: g.slot_count, d: yuva(g.slot_count, g.slot_width_mm, g.slot_depth_mm) }) : null;
  if (g.grain_type === 'wagon_wheel') {
    const w = g.wagon_wheel || {};
    if (![w.hole_count, w.hole_diameter_mm, w.pitch_diameter_mm].every(say)) return null;
    const r = w.hole_diameter_mm / 2, M = [[0, 0], ...Array.from({ length: w.hole_count }, (_, k) => { const a = 2 * Math.PI * k / w.hole_count; return [w.pitch_diameter_mm / 2 * Math.cos(a), w.pitch_diameter_mm / 2 * Math.sin(a)]; })];
    return Object.assign(o, { n: w.hole_count, d: (x, y) => Math.max(0, Math.min(...M.map(q => Math.hypot(x - q[0], y - q[1]))) - r) });
  }
  return null;
}

/* w ↔ port alanı: kesit n katlı ve aynalıdır, bir dilimin (0 … π/n) eş alanlı
   örnekleri yeter. Sıralı uzaklıkların A/πRo² kesri, alanı A olan portun w'sidir. */
const NR = 480, NA = 200;
function uzakliklar(k) {
  const s = new Float32Array(NR * NA);
  for (let i = 0; i < NR; i++) { const r = k.Ro * Math.sqrt((i + .5) / NR); for (let j = 0; j < NA; j++) { const a = (j + .5) / NA * Math.PI / k.n; s[i * NA + j] = k.d(r * Math.cos(a), r * Math.sin(a)); } }
  return s.sort();
}
const N = 260;                            // uzaklık alanı ızgarası (kenar başına düğüm)
export class Tane {
  /* y: hesap yanıtı, E: veri.js zaman eğrileri */
  constructor(y, E) {
    const g = y.grain_design || {}, k = kesit(g);
    this.g = g; this.k = k; this.E = E; this.w = null; this.uclar = false;
    if (!k) return;
    this.Ro = k.Ro;
    const c = String(g.inhibitor_config || '');
    this.on = g.grain_type === 'bates' && !/front_face/.test(c); this.arka = g.grain_type === 'bates' && !/rear_face/.test(c);
    if (k.d) {
      /* ızgara tanenin dışına taşar; kenar düğümleri porttan uzak sayılır ki eş düzey eğrileri dışarıda kapansın (çizimde kasa çemberi kırpar) */
      const b = this.b = 1.12 * k.Ro, h = this.h = 2 * b / (N - 1), a = this.alan = new Float32Array(N * N);
      for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) { const x = -b + i * h, y0 = -b + j * h, v = k.d(x, y0); a[j * N + i] = i && j && i < N - 1 && j < N - 1 ? v : 1e6; }
      this.sirali = k.daire ? null : uzakliklar(k);
    }
    this.w = this.ilerleme();
  }
  /* w(t) [mm]; yayımlanan seriden, yoksa null */
  ilerleme() {
    const { E, k, g } = this;
    if (!E) return null;
    if (g.grain_type === 'end_burner') {
      const m = E.mdot, L = g.web_burnout_mm;
      if (!m || !say(L) || m.some(v => v == null)) return null;
      const t = [0]; for (let i = 1; i < m.length; i++) t.push(t[i - 1] + (m[i] + m[i - 1]) / 2 * (E.t[i] - E.t[i - 1]));
      return t.map(v => L * v / t[t.length - 1]);
    }
    if (!E.port || E.port.some(v => v == null)) return null;
    if (k.daire) return E.port.map(A => Math.max(0, Math.sqrt(A / Math.PI) - k.Ri));
    const s = this.sirali, hucre = Math.PI * k.Ro * k.Ro / s.length;
    return E.port.map(A => { const q = Math.min(s.length - 1, Math.max(0, A / hucre - .5)), i = Math.min(s.length - 2, Math.floor(q)); return s[i] + (s[i + 1] - s[i]) * (q - i); });
  }
  wAni(t) { const { E, w } = this; if (!w) return null; let a = 0, b = w.length - 1; if (t >= E.t[b]) return w[b]; while (b - a > 1) { const m = (a + b) >> 1; E.t[m] <= t ? a = m : b = m; } return w[a] + (w[b] - w[a]) * Math.max(0, Math.min(1, (t - E.t[a]) / ((E.t[b] - E.t[a]) || 1))); }
  /* cephe çizgisi: uzaklık = w eş düzey eğrisi, SVG yolu (yürüyen kareler) */
  cephe(w, S, cx, cy) {
    const { alan, h, k, b: kn } = this;
    if (k.daire && k.d && this.g.grain_type === 'bates') { const r = (k.Ri + w) * S; return `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0Z`; }
    if (!alan) return '';
    const W = Math.max(w, 1e-3), uc = new Map(), X = i => cx + (-kn + i * h) * S, Y = j => cy - (-kn + j * h) * S, kes = (a, b) => (W - a) / (b - a), par = [];
    for (let j = 0; j < N - 1; j++) for (let i = 0; i < N - 1; i++) {
      const a = alan[j * N + i], b = alan[j * N + i + 1], c = alan[(j + 1) * N + i + 1], d = alan[(j + 1) * N + i], m = (a <= W ? 1 : 0) | (b <= W ? 2 : 0) | (c <= W ? 4 : 0) | (d <= W ? 8 : 0);
      if (!m || m === 15) continue;
      const e = [() => [X(i + kes(a, b)), Y(j), `h${i},${j}`], () => [X(i + 1), Y(j + kes(b, c)), `v${i + 1},${j}`], () => [X(i + kes(d, c)), Y(j + 1), `h${i},${j + 1}`], () => [X(i), Y(j + kes(a, d)), `v${i},${j}`]];
      ({ 1: [[3, 0]], 2: [[0, 1]], 3: [[3, 1]], 4: [[1, 2]], 5: [[3, 2], [1, 0]], 6: [[0, 2]], 7: [[3, 2]], 8: [[2, 3]], 9: [[2, 0]], 10: [[0, 3], [2, 1]], 11: [[2, 1]], 12: [[1, 3]], 13: [[1, 0]], 14: [[0, 3]] })[m].forEach(([p, q]) => { const s = { p: e[p](), q: e[q]() }; par.push(s); uc.set(s.p[2], s); });
    }
    let yol = '';
    const gez = new Set();
    for (const s of par) {
      if (gez.has(s)) continue;
      const bas = s;
      let q = s;
      yol += `M${s.p[0].toFixed(1)} ${s.p[1].toFixed(1)}`;
      while (q && !gez.has(q)) { gez.add(q); yol += `L${q.q[0].toFixed(1)} ${q.q[1].toFixed(1)}`; q = uc.get(q.q[2]); }
      if (q === bas) yol += 'Z';
    }
    return yol;
  }
  /* boyuna kesit düzlemi (x = 0, dikey): barutun kaldığı y aralıkları [mm] */
  araliklar(w, duz = false) {
    const { k } = this, n = 700, o = []; let b = null;
    if (!k.d) return [[-k.Ro, k.Ro]];
    const d = duz && k.duz ? k.duz : k.d;
    for (let i = 0; i <= n; i++) { const y = -k.Ro + 2 * k.Ro * i / n, dolu = d(0, y) > w && !(k.disYanar && k.Ro - Math.abs(y) < w); if (dolu && b == null) b = y; if ((!dolu || i === n) && b != null) { if (y - b > .2) o.push([b, y]); b = null; } }
    return o;
  }
}
