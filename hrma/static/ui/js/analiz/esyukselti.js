/* İki değişkenli taramanın eş yükseltisi: saf hesap, DOM yok.
   Düğüm değerleri tarama noktalarının YAYIMLANAN sayılarıdır; aradaki değer
   hücre içi iki yönlü doğrusal geçiştir (yeni hesap değil). Köşelerinden biri
   geçersiz hücre çizilmez. İzin sınırı, sınırlanan büyüklüğün (emniyet, tepe
   basıncı) kendi alanından bulunur; emniyetsiz ama hesabı geçerli köşe bu iş
   için kullanılır. */
const dolu = v => typeof v === 'number' && isFinite(v);
/* eksende v'nin hücresi ve hücre içi kesri; ayrık eksende en yakın düğüm */
export function yer(l, v) { const n = l.length, art = l[n - 1] > l[0]; let i = 0; while (i < n - 2 && (art ? l[i + 1] < v : l[i + 1] > v)) i++; return { i, f: Math.max(0, Math.min(1, (v - l[i]) / (l[i + 1] - l[i]))) }; }
export const yakin = (l, v) => l.reduce((b, q, i) => Math.abs(q - v) < Math.abs(l[b] - v) ? i : b, 0);
/* D[i][j]: x ekseni i, y ekseni j. Köşelerden biri boşsa null */
export function ara(D, X, Y, x, y) {
  const a = yer(X, x), b = yer(Y, y), k = [D[a.i][b.i], D[a.i + 1][b.i], D[a.i][b.i + 1], D[a.i + 1][b.i + 1]]; if (!k.every(dolu)) return null;
  return (k[0] * (1 - a.f) + k[1] * a.f) * (1 - b.f) + (k[2] * (1 - a.f) + k[3] * a.f) * b.f;
}
/* sınırlar: [{ D, en, ust }] — ust: değer en çok 'en' olabilir; yoksa en az */
export const icinde = (S, X, Y, x, y) => S.every(s => { const v = ara(s.D, X, Y, x, y); return v != null && (s.ust ? v <= s.en : v >= s.en); });
const sik = (l, n) => { const o = []; for (let i = 0; i < l.length - 1; i++) for (let k = 0; k < n; k++) o.push(l[i] + (l[i + 1] - l[i]) * k / n); o.push(l[l.length - 1]); return o; };
/* düzey eğrisi: hücreler n'e bölünür, yürüyen kareler; parça uçları kenarda
   doğrusal bulunur, sınır dışındaki parça atılır. Dönüş: [[ [x,y], [x,y] ], …] */
export function duzey(D, X, Y, v, { S = [], n = 4 } = {}) {
  const x = sik(X, n), y = sik(Y, n), Z = x.map(a => y.map(b => ara(D, X, Y, a, b))), P = [], ekle = q => { if (!S.length || icinde(S, X, Y, (q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2)) P.push(q); };
  for (let i = 0; i < x.length - 1; i++) for (let j = 0; j < y.length - 1; j++) {
    const k = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]], d = k.map(([a, b]) => Z[a][b]); if (!d.every(dolu)) continue;
    const u = []; for (let q = 0; q < 4; q++) { const r = (q + 1) % 4; if ((d[q] < v) === (d[r] < v)) continue; const t = (v - d[q]) / (d[r] - d[q]), a = k[q], b = k[r]; u.push([x[a[0]] + (x[b[0]] - x[a[0]]) * t, y[a[1]] + (y[b[1]] - y[a[1]]) * t]); }
    if (u.length === 2) ekle(u);
    else if (u.length === 4) { const orta = (d[0] + d[1] + d[2] + d[3]) / 4 < v; ((orta === d[0] < v) ? [[u[0], u[1]], [u[2], u[3]]] : [[u[3], u[0]], [u[1], u[2]]]).forEach(ekle); }
  }
  return P;
}
/* parçaları uç uca ekler (yazı ve düzgün çizgi için) */
export function zincir(P) {
  const an = p => p[0].toPrecision(10) + ',' + p[1].toPrecision(10), uc = new Map(), kul = new Set(), Z = []; P.forEach((s, i) => s.forEach(p => { const a = an(p); if (!uc.has(a)) uc.set(a, []); uc.get(a).push(i); }));
  P.forEach((s, i) => { if (kul.has(i)) return; kul.add(i); const l = [s[0], s[1]]; for (const bas of [false, true]) for (;;) { const u = bas ? l[0] : l[l.length - 1], q = (uc.get(an(u)) || []).find(k => !kul.has(k)); if (q === undefined) break; kul.add(q); const [a, b] = P[q], y = an(a) === an(u) ? b : a; bas ? l.unshift(y) : l.push(y); } Z.push(l); });
  return Z;
}
/* okunur düzeyler: 1-2-5 adımı, en çok n */
export function duzeyler(a, b, n = 7) { if (!(b > a)) return []; const r = (b - a) / n, p = Math.pow(10, Math.floor(Math.log10(r))), s = [1, 2, 5, 10].map(k => k * p).find(k => k >= r), o = []; for (let v = Math.ceil(a / s) * s; v < b; v += s) if (v > a) o.push(+v.toPrecision(12)); return o; }
