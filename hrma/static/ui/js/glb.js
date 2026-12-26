/* GLB okuyucu ve kesit alıcı.
   Yalnız hrma/export/glb_export.py'nin yazdığı alt küme okunur (tek tampon,
   üçgen + çizgi, düğümde ötenme, kökte ölçek). Tanınmayan alan sessizce
   geçilmez: "unsupported_glb" hatasıdır. Ağdan başka dosya istenmez.
   Kesit: kapalı üçgen ağın z = d düzlemiyle kesişimi; halkalar delikli
   çokgene çevrilir, kapak yüzü bunlardan kurulur. */
const THREE = window.THREE;
const ret = m => { const e = new Error('unsupported_glb: ' + m); e.kod = 'unsupported_glb'; throw e; };
const SEMA = 'hrma.engine_glb/1';

/* ArrayBuffer → { ek, kok, yaprak: [{ ad, parca, sira, ote, ag }], aglar: [{ P, N, I, E }] } (mm) */
export function glbOku(tampon) {
  const v = new DataView(tampon); if (tampon.byteLength < 28 || v.getUint32(0, true) !== 0x46546c67 || v.getUint32(4, true) !== 2 || v.getUint32(8, true) !== tampon.byteLength) ret('header');
  const n = v.getUint32(12, true); if (v.getUint32(16, true) !== 0x4e4f534a) ret('first chunk'); const d = JSON.parse(new TextDecoder().decode(new Uint8Array(tampon, 20, n))), bas = 28 + n; if (v.getUint32(24 + n, true) !== 0x004e4942) ret('binary chunk');
  const ek = d.asset && d.asset.extras; if (!ek || ek.schema !== SEMA) ret('schema'); if (d.extensionsRequired || d.extensionsUsed || (d.buffers || []).length !== 1 || d.buffers[0].uri || d.skins || d.animations) ret('feature');
  const al = i => { const a = d.accessors[i], b = d.bufferViews[a.bufferView], k = { SCALAR: 1, VEC3: 3 }[a.type], T = { 5126: Float32Array, 5125: Uint32Array }[a.componentType]; if (!k || !T || a.sparse || a.byteOffset || b.byteStride) ret('accessor'); return new T(tampon, bas + b.byteOffset, a.count * k); };
  const aglar = d.meshes.map(m => { const o = { E: null }; m.primitives.forEach(p => { if (p.mode === 1) o.E = al(p.attributes.POSITION); else if (p.mode === 4) { o.P = al(p.attributes.POSITION); o.N = al(p.attributes.NORMAL); o.I = al(p.indices); } else ret('primitive mode'); }); return o; });
  const kok = d.nodes[d.scenes[d.scene || 0].nodes[0]]; if (!kok.scale || kok.scale.some(s => s !== .001)) ret('root scale');
  const yaprak = d.nodes.filter(q => q.mesh != null).map(q => { if (q.rotation || q.matrix || q.scale) ret('node transform'); return { ad: q.name, parca: q.extras.part_id, sira: q.extras.instance, ote: q.translation || [0, 0, 0], ag: aglar[q.mesh] }; });
  return { ek, kok: kok.name, yaprak, aglar };
}

/* ağ → çizim geometrisi: torna izi dokusu için uv, sıcak yüz niteliği 0 */
export function geometri(ag, uk = 6) {
  const { P, N, I } = ag, n = P.length / 3, uv = new Float32Array(n * 2); for (let i = 0; i < n; i++) { const x = P[i * 3], y = P[i * 3 + 1], z = P[i * 3 + 2]; uv[i * 2] = (Math.atan2(z, y) / (2 * Math.PI) + .5) * uk; uv[i * 2 + 1] = (Math.abs(N[i * 3]) > .7 ? Math.hypot(y, z) : x) / 46; }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(P, 3)); g.setAttribute('normal', new THREE.BufferAttribute(N, 3)); g.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); g.setAttribute('aS', new THREE.BufferAttribute(new Float32Array(n), 1)); g.setIndex(new THREE.BufferAttribute(I, 1)); g.computeBoundingBox(); g.computeBoundingSphere(); return g;
}
export function kenarGeometrisi(ag) { if (!ag.E || !ag.E.length) return null; const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(ag.E, 3)); return g; }

/* ağın z = d kesiti: kapalı halkalar [[x, y], …]. Ortak kenarın kesişimi iki
   üçgende aynı sayıdan hesaplanır (uçlar sıralanır), halka bu yüzden kapanır. */
export function halkalar({ P, I }, d) {
  const son = new Map(), an = (x, y) => (Math.round(x * 1e4) + 33554432) * 134217728 + Math.round(y * 1e4) + 33554432, nk = [];
  const kes = (a, b) => { const za = P[a * 3 + 2], zb = P[b * 3 + 2]; if (za > zb || (za === zb && (P[a * 3] > P[b * 3] || (P[a * 3] === P[b * 3] && P[a * 3 + 1] > P[b * 3 + 1])))) { const t = a; a = b; b = t; } const A = P[a * 3 + 2], B = P[b * 3 + 2], f = (d - A) / (B - A); return [P[a * 3] + (P[b * 3] - P[a * 3]) * f, P[a * 3 + 1] + (P[b * 3 + 1] - P[a * 3 + 1]) * f]; };
  for (let i = 0; i < I.length; i += 3) {
    const a = I[i], b = I[i + 1], c = I[i + 2], u = P[a * 3 + 2] > d, v = P[b * 3 + 2] > d, w = P[c * 3 + 2] > d; if (u === v && v === w) continue;
    /* tek kalan köşe k; üçgenin dönüş yönü korunur */
    const [k, p, q, ust] = u !== v && u !== w ? [a, b, c, u] : v !== u && v !== w ? [b, c, a, v] : [c, a, b, w]; let s = kes(k, p), e = kes(k, q); if (!ust) { const t = s; s = e; e = t; } const ks = an(...s), ke = an(...e); if (ks === ke) continue;
    const l = son.get(ks); if (l) l.push([ke, s]); else son.set(ks, [[ke, s]]);
  }
  let acik = 0; for (const [ilk, l] of son) while (l.length) { const h = []; let k = ilk; for (; ;) { const m = son.get(k); if (!m || !m.length) { acik++; break; } const [s, p] = m.pop(); h.push(p); k = s; if (k === ilk) break; } if (h.length > 2 && k === ilk) nk.push(h); }
  nk.acik = acik; return nk;
}
const alan = h => { let s = 0; for (let i = 0, n = h.length; i < n; i++) { const a = h[i], b = h[(i + 1) % n]; s += a[0] * b[1] - b[0] * a[1]; } return s / 2; };
const icinde = (p, h) => { let ic = false; for (let i = 0, j = h.length - 1; i < h.length; j = i++) if ((h[i][1] > p[1]) !== (h[j][1] > p[1]) && p[0] < (h[j][0] - h[i][0]) * (p[1] - h[i][1]) / (h[j][1] - h[i][1]) + h[i][0]) ic = !ic; return ic; };
/* halkalar → [{ dis, delik: […] }]; iç içelik derinliği çift olan dış, tek olan delik */
export function cokgenler(hl) {
  const l = hl.map(h => ({ h, a: Math.abs(alan(h)) })).filter(q => q.a > 1e-4).sort((p, q) => q.a - p.a), out = []; l.forEach((q, i) => { const o = [(q.h[0][0] + q.h[1][0]) / 2, (q.h[0][1] + q.h[1][1]) / 2]; q.ust = null; q.der = 0; for (let j = 0; j < i; j++) if (icinde(o, l[j].h)) { q.der++; q.ust = l[j]; } });
  l.forEach(q => { if (q.der % 2 === 0) { q.c = { dis: q.h, delik: [] }; out.push(q.c); } else if (q.ust && q.ust.c) q.ust.c.delik.push(q.h); }); return out;
}
export const cokgenAlani = c => c.reduce((s, q) => s + Math.abs(alan(q.dis)) - q.delik.reduce((t, h) => t + Math.abs(alan(h)), 0), 0);
/* kapak yüzü: +z normalli düzlemsel ağ (z = 0) */
export function kapakYaz(c, pos, idx, dx = 0, dy = 0) {
  for (const { dis, delik } of c) {
    const V = h => h.map(p => new THREE.Vector2(p[0], p[1])), D = V(dis), H = delik.map(V); if (THREE.ShapeUtils.area(D) < 0) D.reverse(); H.forEach(h => { if (THREE.ShapeUtils.area(h) > 0) h.reverse(); });
    const t = pos.length / 3, u = THREE.ShapeUtils.triangulateShape(D, H); for (const p of [D, ...H].flat()) pos.push(p.x + dx, p.y + dy, 0); for (const f of u) idx.push(t + f[0], t + f[1], t + f[2]);
  }
}
