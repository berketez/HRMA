/* Altı yüzlü blok ağından düzlem kesiti ve duvar yüzeyi. Saf hesap: DOM ve
   WebGL yok, bu yüzden Node'da da sınanır.
   Blok: { n: [ni, nj, nk], xyz: Float32Array, v: Float32Array }; düğüm sırası
   [i][j][k]; xyz ve v düğüm başına üçer sayı (v: Mach, basınç, sıcaklık).
   Hücre altı dörtyüzlüye bölünür (0–6 köşegeni, komşu hücrede de aynı yüz
   köşegeni); kesit üçgeninin köşesi kenar üstündeki doğrusal ara değerdir. */
const K = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]];
const TET = [[0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6], [0, 5, 1, 6]];
/* Düzleme bu kadar yakın düğüm düzlemin üstünde sayılır: iki komşu bloğun ±1e-16
   farklı yazılmış ortak yüzü ne iki kez çizilsin ne de arada kaybolsun. */
const YAKIN = 1e-6, BOY = new WeakMap();
const boy = b => { if (!BOY.has(b)) { let m = 0; b.forEach(q => { for (let i = 0; i < q.xyz.length; i++) { const v = Math.abs(q.xyz[i]); if (v > m) m = v; } }); BOY.set(b, m); } return BOY.get(b); };
/* duzlem: { e: 0|1|2 (x, y, z), d } → { p: Float32Array, v: Float32Array } üçgen çorbası */
export function kesit(bloklar, { e, d }) {
  const eps = YAKIN * boy(bloklar), P = [], V = [], ek = (b, a, c, t) => { for (let q = 0; q < 3; q++) P.push(q === e ? d : b.xyz[a + q] + (b.xyz[c + q] - b.xyz[a + q]) * t); for (let q = 0; q < 3; q++) V.push(b.v[a + q] + (b.v[c + q] - b.v[a + q]) * t); };
  for (const b of bloklar) {
    const [ni, nj, nk] = b.n, I = nj * nk * 3, J = nk * 3, kay = K.map(([i, j, k]) => i * I + j * J + k * 3), s = new Float64Array(8);
    for (let i = 0; i < ni - 1; i++) for (let j = 0; j < nj - 1; j++) for (let k = 0; k < nk - 1; k++) {
      const o = i * I + j * J + k * 3; let art = 0; for (let q = 0; q < 8; q++) { s[q] = b.xyz[o + kay[q] + e] - d; if (Math.abs(s[q]) < eps) s[q] = 0; if (s[q] >= 0) art++; } if (art === 0 || art === 8) continue;
      for (const t of TET) {
        const u = [], w = []; for (const q of t) (s[q] >= 0 ? u : w).push(q); if (!u.length || !w.length) continue;
        const g = (a, c) => ek(b, o + kay[a], o + kay[c], s[a] / (s[a] - s[c]));
        if (u.length === 1) w.forEach(q => g(u[0], q)); else if (w.length === 1) u.forEach(q => g(q, w[0]));
        else { const [a, c] = u, [f, h] = w; g(a, f); g(a, h); g(c, h); g(a, f); g(c, h); g(c, f); }
      }
    }
  }
  return { p: new Float32Array(P), v: new Float32Array(V) };
}
/* duvar (j⁺ yüzü) üçgenleri; sakla(y, z) yanlış dönen yüz çizilmez */
export function duvar(bloklar, sakla = () => true) {
  const P = [], V = [];
  for (const b of bloklar) {
    if (!b.duvar) continue; const [ni, nj, nk] = b.n, at = (i, k) => ((i * nj + nj - 1) * nk + k) * 3;
    for (let i = 0; i < ni - 1; i++) for (let k = 0; k < nk - 1; k++) { const q = [at(i, k), at(i + 1, k), at(i + 1, k + 1), at(i, k + 1)], y = (b.xyz[q[0] + 1] + b.xyz[q[2] + 1]) / 2, z = (b.xyz[q[0] + 2] + b.xyz[q[2] + 2]) / 2; if (!sakla(y, z)) continue; for (const n of [0, 1, 2, 0, 2, 3]) for (let c = 0; c < 3; c++) { P.push(b.xyz[q[n] + c]); V.push(b.v[q[n] + c]); } }
  }
  return { p: new Float32Array(P), v: new Float32Array(V) };
}
/* dilimi eksen çevresinde n kez döndürüp tam çevreye tamamlar (periyodik çözüm) */
export function cevir(bloklar, n) {
  const o = []; for (let q = 0; q < n; q++) { const a = 2 * Math.PI * q / n, c = Math.cos(a), s = Math.sin(a); for (const b of bloklar) { const x = new Float32Array(b.xyz.length); for (let i = 0; i < x.length; i += 3) { const y = b.xyz[i + 1], z = b.xyz[i + 2]; x[i] = b.xyz[i]; x[i + 1] = y * c - z * s; x[i + 2] = y * s + z * c; } o.push(Object.assign({}, b, { xyz: x })); } } return o;
}
/* sunucunun ham alanı (hrma-cfd3d-field/1): [x, y, z, Mach, p, T][i][j][k] float32 → bloklar */
export function coz(tampon, bas) {
  if (!bas || bas.schema !== 'hrma-cfd3d-field/1' || bas.dtype !== 'float32-le' || tampon.byteLength !== bas.values * 4) throw new Error('field');
  const d = new DataView(tampon), ham = new Float32Array(bas.values), le = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1; if (le) ham.set(new Float32Array(tampon)); else for (let i = 0; i < ham.length; i++) ham[i] = d.getFloat32(i * 4, true);
  return bas.blocks.map((b, q) => { const m = b.shape[0] * b.shape[1] * b.shape[2], xyz = new Float32Array(m * 3), v = new Float32Array(m * 3); for (let i = 0; i < m; i++) for (let c = 0; c < 3; c++) { xyz[i * 3 + c] = ham[b.offset + c * m + i]; v[i * 3 + c] = ham[b.offset + (3 + c) * m + i]; } return { n: b.shape, xyz, v, duvar: !bas.wall_blocks || bas.wall_blocks.includes(q) }; });
}
/* 2B eksenel simetrik alan → aynı blok biçimi: hücre merkezi değerleri eksene ve
   duvara taşınır, kesit eksen çevresinde döndürülür (yeni değer üretilmez) */
export function donel({ z, r, duvar: R, d }, nk = 48) {
  const ni = z.length, nj = z[0].length, m = nj + 2, n = [ni, m, nk + 1], xyz = new Float32Array(ni * m * (nk + 1) * 3), v = new Float32Array(xyz.length); let q = 0;
  for (let i = 0; i < ni; i++) for (let j = 0; j < m; j++) { const c = Math.max(0, Math.min(nj - 1, j - 1)), y = j === 0 ? 0 : j === m - 1 ? R[i] : r[i][c]; for (let k = 0; k <= nk; k++, q += 3) { const a = 2 * Math.PI * (k % nk) / nk; xyz[q] = z[i][c]; xyz[q + 1] = y * Math.cos(a); xyz[q + 2] = y * Math.sin(a); v[q] = d.mach[i][c]; v[q + 1] = d.pressure[i][c]; v[q + 2] = d.temperature[i][c]; } }
  return [{ n, xyz, v, duvar: true }];
}
/* düzlemdeki noktanın değeri: içinde olduğu üçgenin köşelerinden */
export function oku(k, e, a, b) {
  const [m, n] = [[1, 2], [0, 2], [0, 1]][e], p = k.p; for (let i = 0; i < p.length; i += 9) {
    const x0 = p[i + m], y0 = p[i + n], x1 = p[i + 3 + m] - x0, y1 = p[i + 3 + n] - y0, x2 = p[i + 6 + m] - x0, y2 = p[i + 6 + n] - y0, D = x1 * y2 - x2 * y1; if (Math.abs(D) < 1e-30) continue;
    const u = ((a - x0) * y2 - x2 * (b - y0)) / D, w = (x1 * (b - y0) - (a - x0) * y1) / D; if (u < -1e-4 || w < -1e-4 || u + w > 1.0001) continue; return [0, 1, 2].map(c => k.v[i + c] * (1 - u - w) + k.v[i + 3 + c] * u + k.v[i + 6 + c] * w);
  } return null;
}
