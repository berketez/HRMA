import { RAD } from './cekirdek.js';
import { jetDurumu, alanOrani, akkor, seriAra } from './jet.js';
import { R3 } from './sahne.js';
const THREE = window.THREE;
/* ================= CAD KATILARI → 3B MOTOR =================
   Katılar CAD planının (hrma/export/motor_assembly.py build_plan) profile_rz_mm çokgenlerinin eksen etrafında döndürülmesidir; ölçü eklenmez.
   Kenar pahı yalnız normal yumuşatmasıdır, geometri profilin kendisidir. */
export const MLZ = {
  inconel_718: { ad: 'Inconel 718', renk: '#a39c93', m: 1, p: .34, iz: 1 },
  cucrzr: { ad: 'CuCrZr (C18150)', renk: '#d08a63', m: 1, p: .3, iz: .55 },
  ss_304: { ad: 'Paslanmaz çelik 304', renk: '#c2c5c9', m: 1, p: .29, iz: 1 },
  steel: { ad: 'Çelik', renk: '#9ea4ab', m: 1, p: .35, iz: 1 },
  graphite: { ad: 'Grafit', renk: '#3a3b3f', m: .55, p: .5, iz: .6 },
  htpb: { ad: 'HTPB', renk: '#a8763b', m: 0, p: .58, iz: .15 },
  kndx: { ad: 'KNDX (potasyum nitrat–dekstroz)', renk: '#d8c7a2', m: 0, p: .72, iz: .2 },
  silika: { ad: 'Silika-fenolik (MX-2600 sınıfı)', renk: '#7d5534', m: 0, p: .74, iz: .5 },
  epdm: { ad: 'EPDM/fenolik yalıtım bandı', renk: '#4b4038', m: 0, p: .82, iz: .3 },
  /* tam motor montajında geçen öteki malzemeler (hrma/export/glb_export.py kaydı) */
  steel_4130: { ad: 'Çelik 4130', renk: '#8d949c', m: 1, p: .33, iz: 1 },
  karbon: { ad: 'Karbon-fenolik (MX-4926 sınıfı)', renk: '#2f2e31', m: 0, p: .62, iz: .5 },
  conta: { ad: 'Florokarbon O-halka', renk: '#1b1c1f', m: 0, p: .42, iz: 0 },
  baglanti: { ad: 'Çelik 8.8', renk: '#b4bac1', m: 1, p: .27, iz: .5 },
  kaynak: { ad: 'Kaynak dikişi', renk: '#a7a2a0', m: 1, p: .36, iz: 1, dikis: 1 },
  yok: { ad: null, renk: '#a9adb3', m: 1, p: .36, iz: 1 }
};
export const mlzAnahtar = p => { const k = p.material && p.material.key; if (!k) return 'yok'; if (/silica/i.test(k)) return 'silika'; if (/EPDM/.test(k)) return 'epdm'; return MLZ[k] ? k : 'yok'; };
/* profil yönü: saat yönünün tersi (dış normal = (dr, −dx)) */
function profilCcw(p, tag) { let a = 0; for (let i = 0; i < p.length; i++) { const q = p[(i + 1) % p.length]; a += p[i][0] * q[1] - q[0] * p[i][1]; } if (a >= 0) return [p, tag]; const n = p.length, P = [...p].reverse(), T = tag ? p.map((_, i) => tag[(2 * n - 2 - i) % n]) : null; return [P, T]; }
/* dönel katı; sicak: gaza bakan yüz (planın HOT_GAS kenar etiketi) */
function donel(prof, tag, { seg = 144, pah = 1.1, atla } = {}) {
  const [p, t] = profilCcw(prof, tag), n = p.length, pos = [], nor = [], uv = [], sc = [], idx = [];
  const k = p.map((a, i) => { const b = p[(i + 1) % n], dx = b[0] - a[0], dr = b[1] - a[1], L = Math.hypot(dx, dr); return { a, b, L, nx: dr / (L || 1), nr: -dx / (L || 1), h: t && t[i] && t[i].includes('HOT_GAS') ? 1 : 0, sil: a[1] < 1e-6 && b[1] < 1e-6 || L < 1e-9 }; });
  let ark = 0; const ort = (u, v) => { const x = u.nx + v.nx, r = u.nr + v.nr, l = Math.hypot(x, r) || 1; return [x / l, r / l]; };
  for (let i = 0; i < n; i++) {
    const e = k[i]; if (e.sil || atla && atla(e)) { ark += e.L; continue; } const o = k[(i + n - 1) % n], s = k[(i + 1) % n];
    const yum = (u, v) => !u.sil && !v.sil && u.nx * v.nx + u.nr * v.nr > .9; const bb = Math.min(pah, e.L * .3), ist = [];
    const no = yum(o, e) ? ort(o, e) : o.sil ? [e.nx, e.nr] : ort(o, e), ns = yum(e, s) ? ort(e, s) : s.sil ? [e.nx, e.nr] : ort(e, s);
    ist.push([0, no]); if (!yum(o, e) && !o.sil) ist.push([bb / e.L, [e.nx, e.nr]]); if (!yum(e, s) && !s.sil) ist.push([1 - bb / e.L, [e.nx, e.nr]]); ist.push([1, ns]);
    const taban = pos.length / 3; for (const [f, m] of ist) { const x = e.a[0] + (e.b[0] - e.a[0]) * f, r = e.a[1] + (e.b[1] - e.a[1]) * f; for (let j = 0; j <= seg; j++) { const a = j / seg * 2 * Math.PI, c = Math.cos(a), z = Math.sin(a); pos.push(x, r * c, r * z); nor.push(m[0], m[1] * c, m[1] * z); uv.push(j / seg * 6, (ark + e.L * f) / 46); sc.push(e.h); } }
    for (let q = 0; q < ist.length - 1; q++) for (let j = 0; j < seg; j++) { const a = taban + q * (seg + 1) + j, b = a + 1, c = a + seg + 1, d = c + 1; idx.push(a, c, b, b, c, d); } ark += e.L;
  }
  return geo(pos, nor, uv, sc, idx);
}
function geo(pos, nor, uv, sc, idx) { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setAttribute('aS', new THREE.Float32BufferAttribute(sc, 1)); g.setIndex(idx); return g; }
/* delikli plaka: planın holes alanı (n, çap, halka yarıçapı) */
function plaka(prof, dl) {
  const x0 = Math.min(...prof.map(p => p[0])), x1 = Math.max(...prof.map(p => p[0])), R = Math.max(...prof.map(p => p[1])), s = new THREE.Shape(); s.absarc(0, 0, R, 0, 2 * Math.PI);
  const mer = Array.from({ length: dl.n }, (_, i) => { const a = i / dl.n * 2 * Math.PI; return [Math.cos(a) * dl.ring_r_mm, Math.sin(a) * dl.ring_r_mm]; }); for (const [y, z] of mer) { const h = new THREE.Path(); h.absarc(y, z, dl.d_mm / 2, 0, 2 * Math.PI, true); s.holes.push(h); }
  const g = new THREE.ShapeGeometry(s, 72), a = g.attributes.position, pos = [], nor = [], uv = [], sc = [], idx = []; for (const [x, n, h] of [[x0, -1, 0], [x1, 1, 1]]) { const t = pos.length / 3; for (let i = 0; i < a.count; i++) { pos.push(x, a.getX(i), a.getY(i)); nor.push(n, 0, 0); uv.push(0, Math.hypot(a.getX(i), a.getY(i)) / 46); sc.push(h); } const q = g.index.array; for (let i = 0; i < q.length; i += 3) idx.push(t + q[i], t + q[n > 0 ? i + 1 : i + 2], t + q[n > 0 ? i + 2 : i + 1]); }
  const boru = (y, z, r, ic) => { const t = pos.length / 3, S = ic ? 20 : 144; for (const x of [x0, x1]) for (let j = 0; j <= S; j++) { const b = j / S * 2 * Math.PI, c = Math.cos(b), d = Math.sin(b); pos.push(x, y + r * c, z + r * d); nor.push(0, ic ? -c : c, ic ? -d : d); uv.push(j / S, x / 46); sc.push(0); } for (let j = 0; j < S; j++) { const b = t + j; idx.push(b, b + S + 1, b + 1, b + 1, b + S + 1, b + S + 2); } };
  boru(0, 0, R); for (const [y, z] of mer) boru(y, z, dl.d_mm / 2, 1); return geo(pos, nor, uv, sc, idx);
}
/* kesit yüzü: z = d düzleminin katıyla kesişimi, y = ±√(r² − d²) */
function kesitSekli(prof, d, dl, x0k = 0) {
  const D0 = Math.abs(d), p = [], n = prof.length, cut = (a, b) => { const f = (D0 - a[1]) / (b[1] - a[1]); return [a[0] + (b[0] - a[0]) * f, D0]; };
  for (let i = 0; i < n; i++) { const a = prof[i], b = prof[(i + 1) % n], ai = a[1] >= D0, bi = b[1] >= D0; const ekle = (u, v) => { const N = D0 > .01 ? Math.max(1, Math.ceil(Math.abs(v[1] - u[1]) / 3)) : 1; for (let q = 1; q <= N; q++) p.push([u[0] + (v[0] - u[0]) * q / N, u[1] + (v[1] - u[1]) * q / N]); };
    if (ai && bi) ekle(a, b); else if (ai) ekle(a, cut(a, b)); else if (bi) { p.push(cut(a, b)); ekle(cut(a, b), b); } }
  if (p.length < 3) return []; const y = r => Math.sqrt(Math.max(0, r * r - D0 * D0)); let par = [p.map(q => [q[0], y(q[1])])];
  if (dl) { // dikdörtgen plaka: delikler y aralığından çıkarılır
    const x = p.map(q => q[0]), a = Math.min(...x), b = Math.max(...x), Y = y(Math.max(...p.map(q => q[1]))), bos = []; for (let i = 0; i < dl.n; i++) { const t = i / dl.n * 2 * Math.PI, cy = Math.cos(t) * dl.ring_r_mm, cz = Math.sin(t) * dl.ring_r_mm, h = (dl.d_mm / 2) ** 2 - (cz - d) ** 2; if (h > 0) bos.push([cy - Math.sqrt(h), cy + Math.sqrt(h)]); }
    bos.sort((u, v) => u[0] - v[0]); let s = -Y; const o = []; for (const [u, v] of bos) { o.push([s, u]); s = v; } o.push([s, Y]); return o.map(([u, v]) => [[a, u], [b, u], [b, v], [a, v]]);
  }
  return [par[0], par[0].map(q => [q[0], -q[1]])];
}
function sekilGeo(cok) { // [[x,y]...] çokgenleri → düzlemsel geometri (z = 0, +z normali)
  const pos = [], idx = []; for (const c of cok) { const v = c.filter((q, i) => { const o = c[(i + c.length - 1) % c.length]; return Math.hypot(q[0] - o[0], q[1] - o[1]) > 1e-5; }).map(q => new THREE.Vector2(q[0], q[1])); if (v.length < 3) continue; if (THREE.ShapeUtils.area(v) < 0) v.reverse(); const t = pos.length / 3; for (const q of v) pos.push(q.x, q.y, 0); for (const f of THREE.ShapeUtils.triangulateShape(v, [])) idx.push(t + f[0], t + f[1], t + f[2]); }
  const n = pos.length / 3; return geo(pos, Array.from({ length: n * 3 }, (_, i) => i % 3 === 2 ? 1 : 0), new Array(n * 2).fill(0), new Array(n).fill(0), idx);
}
/* keskin kenar çizgileri: köşe çemberleri + boyuna çizgiler */
function kenarGeo(prof, boyuna = 8) {
  const [p] = profilCcw(prof), n = p.length, v = [], S = 96; const kes = i => { const a = p[(i + n - 1) % n], b = p[i], c = p[(i + 1) % n], u = [b[0] - a[0], b[1] - a[1]], w = [c[0] - b[0], c[1] - b[1]], l = Math.hypot(...u) * Math.hypot(...w); return l < 1e-9 || (u[0] * w[0] + u[1] * w[1]) / l < .9; };
  for (let i = 0; i < n; i++) if (p[i][1] > .01 && kes(i)) for (let j = 0; j < S; j++) for (const q of [j, j + 1]) { const a = q / S * 2 * Math.PI; v.push(p[i][0], p[i][1] * Math.cos(a), p[i][1] * Math.sin(a)); }
  for (let j = 0; j < boyuna; j++) { const a = j / boyuna * 2 * Math.PI, c = Math.cos(a), s = Math.sin(a); for (let i = 0; i < n; i++) { const b = p[(i + 1) % n]; v.push(p[i][0], p[i][1] * c, p[i][1] * s, b[0], b[1] * c, b[1] * s); } }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3)); return g;
}
/* soğutma kanallı astar: çözücünün kanal ölçüleri; CAD planında henüz ayrı parça değil */
function kanalliAstar(ic, { wall, kh, kw, nk }) {
  const pos = [], nor = [], uv = [], sc = [], idx = [], ad = 2 * Math.PI / nk, N = ic.length, eg = ic.map((p, i) => { const a = ic[Math.max(0, i - 1)], b = ic[Math.min(N - 1, i + 1)], m = (b[1] - a[1]) / ((b[0] - a[0]) || 1), l = Math.hypot(1, m); return [-m / l, 1 / l]; });
  const serit = (f0, f1, h) => { const t = pos.length / 3; for (let i = 0; i < N; i++) for (const f of [f0, f1]) { const [a, r, nn] = f(ic[i], eg[i]); const c = Math.cos(a), s = Math.sin(a); pos.push(ic[i][0], r * c, r * s); const [nx, nr, nt] = nn; nor.push(nx, nr * c - nt * s, nr * s + nt * c); uv.push(0, ic[i][0] / 46); sc.push(h); } for (let i = 0; i < N - 1; i++) { const b = t + i * 2; idx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2); } };
  for (let k = 0; k < nk; k++) { const m = k * ad, yr = p => kw / 2 / (p[1] + wall), d = 0; const g = (s, r, n) => (p, e) => [m + s * yr(p), p[1] + r, n(e)];
    serit(g(-1, wall, e => [e[0], e[1], .25]), g(1, wall, e => [e[0], e[1], -.25]), d); serit(g(1, wall, e => [0, 0, -1]), g(1, wall + kh, e => [e[0] * .4, e[1] * .4, -.9]), d); serit(g(-1, wall + kh, e => [e[0] * .4, e[1] * .4, .9]), g(-1, wall, () => [0, 0, 1]), d);
    serit(g(1, wall + kh, e => [e[0], e[1], -.35]), (p, e) => [m + ad / 2, p[1] + wall + kh, [e[0], e[1], 0]], d); serit((p, e) => [m + ad / 2, p[1] + wall + kh, [e[0], e[1], 0]], (p, e) => [m + ad - yr(p), p[1] + wall + kh, [e[0], e[1], .35]], d); }
  return geo(pos, nor, uv, sc, idx);
}

/* ---- malzeme ---- */
const DOKU = R3.yok ? null : (() => { // torna izi: eksen boyunca ince değişen pürüz ve kabartma
  const yap = (f, n = 1024) => { const c = document.createElement('canvas'); c.width = 64; c.height = n; const x = c.getContext('2d'), d = x.createImageData(64, n); let h = 4242; const rn = () => (h = (h * 48271) % 2147483647) / 2147483647; const s = f(n, rn); for (let i = 0; i < n; i++) for (let j = 0; j < 64; j++) { const v = Math.max(0, Math.min(255, s[i] + (rn() - .5) * 7)); const q = (i * 64 + j) * 4; d.data[q] = d.data[q + 1] = d.data[q + 2] = v; d.data[q + 3] = 255; } x.putImageData(d, 0, 0); const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 16; return t; };
  const g = (n, r, A) => { const o = new Float32Array(n); for (const [p, a] of A) { const v = Array.from({ length: p }, () => r() - .5); for (let i = 0; i < n; i++) { const u = i * p / n, k = Math.floor(u), f = u - k; o[i] += a * (v[k % p] + (v[(k + 1) % p] - v[k % p]) * f * f * (3 - 2 * f)); } } return o; };
  /* kaynak dikişi: art arda hilaller (görünüş; dikişin kesiti katının kendisidir) */
  const dikis = (() => { const c = document.createElement('canvas'); c.width = 128; c.height = 64; const x = c.getContext('2d'), d = x.createImageData(128, 64); for (let i = 0; i < 64; i++) for (let j = 0; j < 128; j++) { const v = i / 63 * 2 - 1, u = (j / 128 + .42 * v * v) % 1, w = u < .8 ? u / .8 : (1 - u) / .2, h = .5 - .5 * Math.cos(w * Math.PI), q = (i * 128 + j) * 4; d.data[q] = d.data[q + 1] = d.data[q + 2] = 60 + 150 * h; d.data[q + 3] = 255; } x.putImageData(d, 0, 0); const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 16; return t; })();
  return { dikis, puruz: yap((n, r) => g(n, r, [[9, 26], [70, 34], [420, 60]]).map(v => 200 + v)), kabart: yap((n, r) => g(n, r, [[60, 26], [300, 70], [512, 90]]).map(v => 128 + v)) };
})();
const HATCH = [[1, 3.4], [-1, 3.4], [1, 2.3], [-1, 2.3], [1, 4.6], [-1, 4.6]];
export function malzeme(mk, ort, { kapak = false, i = 0, dis = false } = {}) {
  const z = MLZ[mk], c = new THREE.Color(z.renk); if (kapak) c.lerp(new THREE.Color('#ffffff'), .1); c.convertSRGBToLinear();
  const m = new THREE.MeshStandardMaterial(kapak ? { color: c, metalness: z.m * .35, roughness: .62, envMap: R3.ortam, envMapIntensity: .75, side: THREE.DoubleSide } : { color: c, metalness: z.m, roughness: z.p, envMap: R3.ortam, envMapIntensity: z.m ? 1.05 : .8, side: THREE.DoubleSide, roughnessMap: DOKU.puruz, bumpMap: z.dikis ? DOKU.dikis : DOKU.kabart, bumpScale: z.dikis ? .16 : .035 * z.iz });
  m.shadowSide = THREE.DoubleSide; const u = m.userData.u = { uSec: { value: 0 }, uTar: { value: kapak ? 1 : 0 }, uH: { value: new THREE.Vector2(...HATCH[i % HATCH.length]) } };
  if (dis) m.defines = Object.assign({}, m.defines, { DIS: '' });   /* cıvata dişi: yalnız gölgeleme, geometri düz silindirdir */
  m.onBeforeCompile = s => { Object.assign(s.uniforms, u, ort);
    s.vertexShader = 'attribute float aS;varying float vS;varying vec3 vO;\n#ifdef DIS\nattribute vec2 aD;varying vec2 vD;varying vec3 vDx;\n#endif\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvS=aS;vO=position;\n#ifdef DIS\nvD=aD;vDx=normalize(normalMatrix*vec3(1.,0.,0.));\n#endif');
    s.fragmentShader = `varying float vS;varying vec3 vO;
#ifdef DIS
varying vec2 vD;varying vec3 vDx;
#endif
uniform float uSec,uTar,uAtes,uAlanGuc,uTarGuc,uKorG;uniform vec2 uH,uXa;uniform sampler2D uKorLut,uAlanLut;\n` + s.fragmentShader
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        float uu=clamp((vO.x-uXa.x)/(uXa.y-uXa.x),0.,1.);vec3 alanR=vec3(0.);
        if(uAlanGuc>0.&&vS>.5){vec3 ac=texture2D(uAlanLut,vec2(uu,.5)).rgb;alanR=ac;diffuseColor.rgb=mix(diffuseColor.rgb,ac,uAlanGuc);roughnessFactor=mix(roughnessFactor,.72,uAlanGuc);}
        if(uTar>.5){float h=(vO.x+vO.y*uH.x)/(uH.y*1.41421),w=fwidth(h);float l=1.-smoothstep(.055,.055+1.4*w,abs(fract(h)-.5)*1.);l=mix(l*.55,.09,smoothstep(.25,.7,w));diffuseColor.rgb*=1.-l*uTarGuc*1.1;}`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
#ifdef DIS
if(vD.x>.98&&vD.y>0.){float dw=fwidth(vD.y),dt=abs(fract(vD.y)-.5)*4.-1.,ds=fract(vD.y)<.5?-1.:1.;ds*=smoothstep(1.,.86,abs(dt));normal=normalize(normal+vDx*ds*.55*(1.-smoothstep(.22,.5,dw)));}
#endif`)
      .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\nif(uAlanGuc>0.&&vS>.5)metalnessFactor=mix(metalnessFactor,0.,uAlanGuc);')
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
        if(vS>.5){vec3 kr=texture2D(uKorLut,vec2(uu,.5)).rgb;totalEmissiveRadiance+=kr*uAtes*uKorG*(1.-uAlanGuc);if(uAlanGuc>0.){totalEmissiveRadiance+=diffuseColor.rgb*.86;diffuseColor.rgb*=.16;}}
        if(vS>.5&&uAlanGuc<.5){roughnessFactor=max(roughnessFactor,mix(.5,.9,min(uAtes,1.)));metalnessFactor*=mix(.8,.25,min(uAtes,1.));diffuseColor.rgb*=mix(.62,.05,min(uAtes,1.));}
        if(uSec>0.){float fr=pow(1.-abs(dot(normalize(vViewPosition),normal)),2.);totalEmissiveRadiance+=vec3(0.,.62,.78)*uSec*(.05+.45*fr)+vec3(0.,.12,.16)*uSec*uTar;}`)
      .replace('#include <dithering_fragment>', '#include <dithering_fragment>\nfloat tv=max(gl_FragColor.r,max(gl_FragColor.g,gl_FragColor.b)),tl=vS>.5&&uAlanGuc>0.?40.:vS>.5&&uAtes>.02?5.5:1.45;if(tv>tl)gl_FragColor.rgb*=tl/tv;if(vS>.5&&uAlanGuc>0.)gl_FragColor.rgb=mix(gl_FragColor.rgb,alanR*(.84+.16*abs(dot(normalize(vViewPosition),normal))),uAlanGuc);'); };
  return m;
}

/* ---- jet: hesaplanan büyüklüklerden 1B tablolar ---- */
const YAKIT = { // görsel palet (hesaplanmadı): is katmanı, dudaktaki mavi, soğurma
  sivi: { is: [2.5, .86, .15], kenar: [.065, .10, .17], kap: .42, cek: 3.2, bas: [.5, 7] },
  hibrit: { is: [1.5, .62, .15], kenar: [.05, .08, .13], kap: .36, cek: .62, bas: [.2, 7] },
  kati: { is: [1.15, .70, .25], kenar: [.03, .03, .03], kap: .38, cek: 6.5, bas: [-4.6, 2.4] }
};
class Jet {
  constructor(tur, cikis, ic) { this.tur = tur; this.c = cikis; this.ic = ic; this.guc = 0; this.on = 0; this.t = 0; this.N = 384; this.lut = R3.veri(new Float32Array(this.N * 4), this.N, 1); this.icN = 320; this.icLut = R3.veri(new Float32Array(this.icN * 4), this.icN, 1); this.boyKat = 1; this.pcO = 1; this.icGuc = 1; this.kes = [0, 0, 0, 0]; this.icYaz(); this.ayar(1.01325); }
  /* pa: ortam basıncı, bar; pcO: oda basıncının tasarım değerine oranı (pe onunla orantılı, Me sabit) */
  ayar(pa, pcO = 1) {
    const c = this.c, d = this.d = jetDurumu(Object.assign({}, c, { pe: c.pe * pcO, pa })); this.pcO = pcO; const { re, de } = d, Rj = d.dj / 2, L = d.L || 1e9, eg = Math.tan(d.yari * RAD), S = this.S = de * 15 * this.boyKat * (1 + .9 * THREE.MathUtils.smoothstep(d.pr, 1.1, 7.5)), v = new Float32Array(this.N * 4);
    const hava = Math.pow(Math.min(1, pa / 1.01325), .55); this.hava = hava; let mx = 0, eo = 0; const nok = [], lam = Math.max(L, de) * (1.7 - 1.32 * THREE.MathUtils.smoothstep(d.pr, 1.1, 4)), B = L / (2 * Math.PI) * (eg + (re - Rj) / lam);
    for (let i = 0; i < this.N; i++) {
      const s = i / (this.N - 1) * S, f = 2 * Math.PI * s / L, sn = Math.exp(-s / lam);
      // sınır: dudakta Re, ilk eğim tam olarak Prandtl–Meyer dönüşü, dalga boyu L, uzakta tam genişlemiş yarıçap Dj/2; sönüm görsel
      let r = Rj + ((re - Rj) * Math.cos(f) + B * Math.sin(f)) * sn; r = Math.max(.4 * re, r);
      const w = (.045 * re + .036 * s) * (.3 + .7 * hava), cek = 1 - .93 * THREE.MathUtils.smoothstep(s, d.cekirdek * .8, d.cekirdek * 2.1), son = 1 - THREE.MathUtils.smoothstep(s, S * .62, S);
      const yog = Math.pow(Math.min(1.35, (re / r) ** 2), .8 + .35 * Math.max(0, Math.min(1, (d.pr - 1.6) / 6))) * (.25 + .75 * cek) * son; v.set([r + w * .25, w, cek, yog], i * 4); mx = Math.max(mx, r + w * 2.7); nok.push([s, r + w * 2.9]);
    }
    // sınırlayan koni
    eo = 0; for (const [s, r] of nok) if (s > 0) eo = Math.max(eo, (r - re * 1.25) / s); this.koni = [re * 1.25, eo]; this.sinir = nok; R3.veriYaz(this.lut, v);
    this.zayif = .16 + .84 * hava; this.gen = THREE.MathUtils.smoothstep(d.pr, 1.1, 7.5);
  }
  icYaz() { // iç gaz: yarıçap kontur ya da port; sıcaklık istasyon alanından
    const { x0, x1, r, T } = this.ic, n = this.icN, v = new Float32Array(n * 4); let R = 0; const Tc = this.c.tc;
    for (let i = 0; i < n; i++) { const x = x0 + (x1 - x0) * i / (n - 1), t = T(x), q = r(x); R = Math.max(R, q); const g = Math.min(1, Math.pow(t / Tc, 4.6)); v.set([q * .985, t, (.4 + (this.icTepe || 7) * g), .12 + 1.2 * g], i * 4); } this.icR = R; R3.veriYaz(this.icLut, v);
  }
  uygula(U) {
    const y = YAKIT[this.tur], d = this.d, h = this.hava; U.uLut.value = this.lut; U.uIcLut.value = this.icLut; U.uXe.value = this.ic.x1; U.uXb.value = this.ic.x0; U.uS.value = this.S; U.uRe.value = d.re; U.uKoni.value.set(...this.koni);
    U.uRb.value = d.dj / 2 * Math.sqrt(Math.max(.02, d.mj * d.mj - 1)); U.uDel.value = Math.max(-1, Math.min(2.4, d.pr - 1)); U.uUs.value = (d.g - 1) / d.g; U.uTj.value = d.pr > 3.4 ? d.te * Math.pow(1 / 3.4, (d.g - 1) / d.g) : d.tj; U.uT.value = this.t; U.uAtes.value = this.guc; U.uOn.value = this.on * this.S * 1.25;
    U.uIs.value.set(...y.is).multiplyScalar(h * h * this.pcO); U.uKenar.value.set(...y.kenar).multiplyScalar(.6 + 1.6 * (1 - h)); U.uKap.value = y.kap * (.2 + .8 * h); U.uTur.value = 1; U.uBas.value.set(...y.bas); U.uGen.value = this.gen; U.uCekGuc.value = y.cek * this.pcO * (1 + 1.1 * this.gen); U.uIcGuc.value = this.icGuc * this.pcO; U.uIcR.value = this.icR; U.uIcT.value = this.kes[3] ? this.icT != null ? this.icT : this.kes[1] > 0 ? 0 : .38 : 0; U.uKes.value.set(...this.kes); U.uAdim.value = this.adim || 1;
  }
}

/* ---- motor ---- */
export class Motor {
  constructor(kayit, { tarama = 1, icYuz = false } = {}) {
    const tur = kayit.tur, P = kayit.parcalar; this.tur = tur; this.kayit = kayit; this.c = kayit.cikis; this.grup = new THREE.Group(); this.parca = []; this.d = 1e9; const x = P.flatMap(p => p.geometry.profile_rz_mm.map(q => q[0])), r = P.flatMap(p => p.geometry.profile_rz_mm.map(q => q[1])); this.x0 = Math.min(...x); this.x1 = Math.max(...x); this.R = Math.max(...r);
    const lule = P.find(p => p.name === 'nozzle_housing').geometry, np = lule.profile_rz_mm, nh = np.length / 2; this.kontur = np.slice(0, nh); this.xg = this.kontur[0][0]; this.xb = this.kontur.reduce((a, b) => b[1] < a[1] ? b : a)[0]; this.et = np[np.length - 1][1] - np[0][1];
    this.ort = { uAtes: { value: 0 }, uKorG: { value: tur === 'kati' ? .3 : .55 }, uAlanGuc: { value: 0 }, uTarGuc: { value: tarama }, uXa: { value: new THREE.Vector2(0, this.x1) }, uKorLut: { value: null }, uAlanLut: { value: null } };
    this.duzlem = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e6);
    P.forEach((p, i) => { const mk = mlzAnahtar(p), g = p.geometry, dl = g.holes && g.holes[0]; this.ekle({ ad: p.name, rol: p.role, veri: p, mk, prof: g.profile_rz_mm, dl, geo: dl ? plaka(g.profile_rz_mm, dl) : donel(g.profile_rz_mm, g.edge_tags), i }); });
    const icR = x => x < this.xg ? this.icCap(x) : seriAra(x, this.kontur.map(k => k[0]), this.kontur.map(k => k[1])); this.icR = icR;
    if (kayit.kanal) { const o = kayit.kanal, ic = [...Array.from({ length: 14 }, (_, i) => [this.xg * i / 14, this.kontur[0][1]]), ...this.kontur]; this.kn = o;
      const prof = [...ic, ...[...ic].reverse().map(q => [q[0], q[1] + o.wall + o.kh])]; this.ekle({ ad: 'sogutma', rol: 'sogutma', mk: 'cucrzr', prof, geo: kanalliAstar(ic, o), i: 3, ek: 1 });
      const icy = donel(prof.map((q, i) => i < ic.length ? [q[0], q[1] - .08] : q), prof.map((_, i) => i < ic.length - 1 ? ['HOT_GAS'] : []), { atla: e => !e.h }); const m = new THREE.Mesh(icy, this.parca[this.parca.length - 1].mesh.material); this.parca[this.parca.length - 1].kok.add(m); this.parca[this.parca.length - 1].icy = m; }
    if (icYuz && !kayit.kanal) { /* soğutma kanalı olmayan motorda planın profilleri sıcak yüzü işaretlemez: iç kontur ayrı yüzey olarak renklenir */
      const ic = [...Array.from({ length: 14 }, (_, i) => [this.xg * i / 14, this.kontur[0][1]]), ...this.kontur], pr = [...ic.map(q => [q[0], q[1] - .08]), ...[...ic].reverse().map(q => [q[0], q[1] + .2])], p = this.parca.find(q => q.ad === 'chamber_liner_wall') || this.parca[0]; p.icy = new THREE.Mesh(donel(pr, pr.map((_, i) => i < ic.length - 1 ? ['HOT_GAS'] : []), { atla: q => !q.h }), p.m); p.kok.add(p.icy); }
    const e = this.c, Tl = this.sicaklik(); this.T = Tl; this.jet = new Jet(tur, this.c, { x0: 0, x1: this.x1, r: icR, T: Tl }); this.jet.pa = 1.01325;
    const n = 256, v = new Float32Array(n * 4); for (let i = 0; i < n; i++) { const X = this.x1 * i / (n - 1), t = Tl(X), c = akkor(Math.max(1500, t * .95)), k = 7.5 * Math.pow(t / e.tc, 4.8); v.set([c[0] * k, c[1] * k, c[2] * k, 1], i * 4); } this.ort.uKorLut.value = R3.veri(v, n, 1); this.ort.uAlanLut.value = R3.veri(v, n, 1);
    this.isik = new THREE.PointLight(0xff9b52, 0, this.R * 16, 1.6); this.isik.position.set(this.x1 + this.R * 1.1, 0, 0); this.isik2 = new THREE.PointLight(0xffb070, 0, this.R * 9, 1.8); this.isik2.position.set(this.xb + (this.x1 - this.xb) * .45, 0, 0); this.grup.add(this.isik, this.isik2);
  }
  icCap(x) { let r = 1e9; for (const p of this.kayit.parcalar) { if (p.role === 'closure' || p.role === 'injector_plate') continue; const g = p.geometry.profile_rz_mm, a = Math.min(...g.map(q => q[0])), b = Math.max(...g.map(q => q[0])); if (x >= a && x <= b && p.name !== 'nozzle_housing') r = Math.min(r, this.portR && p.role === 'propellant' ? this.portR(p, x) : Math.min(...g.map(q => q[1]))); } return r > 1e8 ? this.kontur[0][1] : r; }
  /* gaz sıcaklığı: istasyon profili yayımlanan motorda (sıvı) istasyonlar; hibrit ve katıda kontur alan oranından eş entropili (γ, Tc aynı kayıt) */
  sicaklik() {
    const c = this.c, g = this.kayit.gaz; if (g) { const X = g.map(s => s[0]), Y = g.map(s => s[1]); return x => x < X[0] ? c.tc : seriAra(x, X, Y); }
    const rt = Math.min(...this.kontur.map(k => k[1])), Te = c.te || c.tc / (1 + .5 * (c.gamma - 1) * c.me ** 2), n = this.kontur.map(([x, r]) => { const A = (r / rt) ** 2; let a, b; if (x < this.xb) { a = .01; b = 1; for (let i = 0; i < 40; i++) { const m = (a + b) / 2; alanOrani(m, c.gamma) > A ? a = m : b = m; } } else { a = 1; b = 8; for (let i = 0; i < 40; i++) { const m = (a + b) / 2; alanOrani(m, c.gamma) < A ? a = m : b = m; } } return [x, Math.max(Te, c.tc / (1 + .5 * (c.gamma - 1) * a * a))]; });
    return x => x < this.xg ? c.tc : seriAra(x, n.map(q => q[0]), n.map(q => q[1]));
  }
  ekle(o) {
    const kok = new THREE.Group(), m = malzeme(o.mk, this.ort, { i: o.i }), km = malzeme(o.mk, this.ort, { kapak: true, i: o.i }); m.clippingPlanes = [this.duzlem]; m.clipShadows = true;
    const mesh = new THREE.Mesh(o.geo, m), kap = new THREE.Mesh(new THREE.BufferGeometry(), km); mesh.castShadow = mesh.receiveShadow = true; kap.visible = false; kap.receiveShadow = true;
    const kn = new THREE.LineSegments(kenarGeo(o.prof, o.ad === 'sogutma' ? 0 : 0), new THREE.LineBasicMaterial({ color: 0x9fb4bf, transparent: true, opacity: .35, clippingPlanes: [this.duzlem] })), tel = new THREE.LineSegments(kenarGeo(o.prof, 12), new THREE.LineBasicMaterial({ color: 0x7fd0e2, transparent: true, opacity: .42, clippingPlanes: [this.duzlem] })); kn.visible = tel.visible = false;
    kok.add(mesh, kap, kn, tel); kok.userData.ad = o.ad; mesh.userData.ad = kap.userData.ad = o.ad; this.grup.add(kok); const xs = o.prof.map(q => q[0]), rs = o.prof.map(q => q[1]); this.parca.push(Object.assign(o, { kok, mesh, kap, kn, tel, m, km, x0: Math.min(...xs), x1: Math.max(...xs), r1: Math.max(...rs), r0: Math.min(...rs), kay: 0, goster: true }));
  }
  /* kesit düzlemi z = d; d ≥ R: kesit yok */
  kes(d) { if (d === this.d) return; this.d = d; const ac = d < this.R; this.duzlem.constant = ac ? d : 1e6; for (const p of this.parca) this.kapakYap(p, ac ? d : null); this.jet.kes = ac ? [d, this.gazTam || 0, 0, 1] : [0, 0, 0, 0]; R3.r.shadowMap.needsUpdate = true; }
  /* bütün kalacak parçalar (kesit düzlemi uygulanmaz) */
  butun(l) { for (const p of this.parca) if (l.includes(p.ad)) { p.butun = 1; p.m.clippingPlanes = []; p.kap.visible = false; } this.jet.kes[1] = this.xg; }
  kapakYap(p, d) {
    if (p.butun) { p.kap.visible = false; return; } p.kap.geometry.dispose(); if (d == null) { p.kap.visible = false; return; } p.kap.visible = true; let c;
    if (p.ad === 'sogutma') { const o = this.kn, N = p.prof.length / 2, ic = p.prof.slice(0, N), su = []; c = []; // kanal boşlukları kesitten çıkarılır
      for (const s of [1, -1]) { let par = []; const ek = (a, b) => par.push([a, b]); const bosmu = r => { for (let k = 0; k < o.nk; k++) { const a = k * 2 * Math.PI / o.nk; if (Math.cos(a) * s > .2 && Math.abs(Math.sin(a) * r - d) < o.kw / 2) return true; } return false; }; const y = r => Math.sqrt(Math.max(0, r * r - d * d)) * s; if (ic.some(q => q[1] < Math.abs(d))) continue;
        c.push([...ic.map(q => [q[0], y(q[1])]), ...[...ic].reverse().map(q => [q[0], y(q[1] + o.wall)])]); let a = null; for (let i = 0; i < N; i++) { const b = bosmu(ic[i][1] + o.wall + o.kh / 2); if (!b && a == null) a = i; if ((b || i === N - 1) && a != null) { const q = ic.slice(a, i + 1); if (q.length > 1) c.push([...q.map(v => [v[0], y(v[1] + o.wall)]), ...[...q].reverse().map(v => [v[0], y(v[1] + o.wall + o.kh)])]); a = null; } }
        let g = null; for (let i = 0; i < N; i++) { const b = bosmu(ic[i][1] + o.wall + o.kh / 2); if (b && g == null) g = i; if ((!b || i === N - 1) && g != null) { const q = ic.slice(Math.max(0, g - 1), i + 1); if (q.length > 1) su.push([...q.map(v => [v[0], y(v[1] + o.wall)]), ...[...q].reverse().map(v => [v[0], y(v[1] + o.wall + o.kh)])]); g = null; } } }
      if (!p.su) { p.su = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial({ color: 0x0d5f74, roughness: .35, metalness: 0, envMap: R3.ortam, envMapIntensity: .6, emissive: 0x02303c, side: THREE.DoubleSide })); p.kap.add(p.su); } p.su.geometry.dispose(); p.su.geometry = sekilGeo(su); p.su.position.z = -.04;
      p.kap.geometry = sekilGeo(c); p.kap.position.z = d + .12; return; }
    p.kap.geometry = sekilGeo(kesitSekli(p.prof, d, p.dl)); p.kap.position.z = d;
  }
  patlat(t) { // parçalar eksen boyunca sırayla dizilir
    if (this.pt === t) return; this.pt = t; const S = { hibrit: ['forward_closure', 'injector_plate', 'chamber_liner_pre', 'fuel_grain', 'chamber_liner_post', 'case_tube', 'nozzle_housing'], kati: ['forward_closure', 'grain_segment_1_of_3', 'grain_segment_2_of_3', 'grain_segment_3_of_3', 'liner_tube', 'insulation_tube', 'case_tube', 'nozzle_housing'], sivi: ['forward_closure', 'enjektor', 'sogutma', 'chamber_liner_wall', 'nozzle_housing'] }[this.tur].map(a => this.parca.find(p => p.ad === a)).filter(p => p && p.goster);
    const ara = this.R * .55; let x = 0; S.forEach(p => { p.yer = x - p.x0; x += p.x1 - p.x0 + ara; }); const top = x - ara, orta = (this.x0 + this.x1) / 2 - top / 2; let a = 1e9, b = -1e9; for (const p of this.parca) { p.kay = (p.yer == null ? 0 : p.yer + orta) * t; p.kok.position.x = p.kay; if (p.goster) { a = Math.min(a, p.x0 + p.kay); b = Math.max(b, p.x1 + p.kay); } } this.g0 = a; this.g1 = b; R3.r.shadowMap.needsUpdate = true;
  }
  kip(k) { for (const p of this.parca) { p.mesh.visible = k !== 'tel'; if (p.icy) p.icy.visible = k !== 'tel'; p.kap.visible = k !== 'tel' && this.d < this.R; p.tel.visible = k === 'tel'; p.kn.visible = k !== 'tel' && this.kenarli; const s = k === 'saydam'; if (p.m.transparent !== s) { p.m.transparent = s; p.m.needsUpdate = true; } p.m.opacity = s ? .2 : 1; p.m.depthWrite = !s; p.mesh.renderOrder = s ? 2 : 0; if (p.kn.material) p.kn.material.opacity = s ? .6 : .3; } this.k = k; R3.r.shadowMap.needsUpdate = true; }
  /* ateş: guc 0–1; ışıklar ve kızarma birlikte */
  ates(g, dt, on) { const j = this.jet; j.guc = g; j.on = on == null ? g : on; j.t += dt; const tt = g * j.pcO, h = j.hava, y = akkor(this.tur === 'kati' ? 2300 : 2050); this.ort.uAtes.value = tt; const f = .94 + .06 * Math.sin(j.t * 47) * Math.sin(j.t * 31.7); this.isik.intensity = tt * 5.5 * (.12 + .88 * h * h) * f; this.isik2.intensity = tt * 1.1; this.isik.color.setRGB(...y); }
  alan(lut) { if (!lut) { this.ort.uAlanGuc.value = 0; return; } const n = 256, v = new Float32Array(n * 4); for (let i = 0; i < n; i++) { const c = lut(this.x1 * i / (n - 1)); v.set([...c.map(q => tersTon(Math.pow(q / 255, 2.2))), 1], i * 4); } R3.veriYaz(this.ort.uAlanLut.value, v); this.ort.uAlanGuc.value = 1; }
}

/* ton eğrisinin tersi: alan renkleri ekranda renk çubuğuyla aynı görünsün */
const tersTon = y => { y = Math.min(.985, y); const a = 2.51 - 2.43 * y, b = .03 - .59 * y, c = -.14 * y; return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a) / .78; };

/* ---- kamera ve ışık ---- */
export class Bakis {
  constructor(o) { Object.assign(this, { yaw: 0, pitch: 0, uzak: 2000, hx: 0, hy: 0, hz: 0, fov: 22, sx: 0, sy: 0, orto: 0 }, o); this.p = new THREE.PerspectiveCamera(22, 1, 1, 1e5); this.o = new THREE.OrthographicCamera(-1, 1, 1, -1, 1, 1e5); }
  kam(W, H) {
    const c = this.orto ? this.o : this.p, cp = Math.cos(this.pitch), d = new THREE.Vector3(Math.sin(this.yaw) * cp, Math.sin(this.pitch), Math.cos(this.yaw) * cp); c.position.set(this.hx, this.hy, this.hz).addScaledVector(d, this.uzak); c.up.set(Math.sin(this.roll || 0), Math.cos(this.roll || 0), 0); if (Math.abs(this.pitch) > 1.55) c.up.set(0, 0, -Math.sign(this.pitch)); c.lookAt(this.hx, this.hy, this.hz);
    c.near = Math.max(1, this.uzak * .02); c.far = this.uzak * 12; if (this.orto) { const h = this.orto / 2, w = h * W / H; c.left = -w; c.right = w; c.top = h; c.bottom = -h; } else { c.fov = this.fov; c.aspect = W / H; }
    if (this.sx || this.sy) c.setViewOffset(W, H, -this.sx * W, -this.sy * H, W, H); else c.clearViewOffset(); c.updateProjectionMatrix(); c.updateMatrixWorld(); return c;
  }
  iz(v, w, h) { const c = this.orto ? this.o : this.p, q = v.clone().project(c); return [(q.x + 1) / 2 * w, (1 - q.y) / 2 * h, q.z]; }
}
export function isikKur(sahne, m, { ana = 1.1, sol = 0 } = {}) {
  (sahne.userData.isik || []).forEach(q => { if (q.shadow && q.shadow.map) { q.shadow.map.dispose(); q.shadow.map = null; } sahne.remove(q); });   /* önceki motorun ışıkları birikmez */
  const R = m.R, ox = (m.x0 + m.x1) / 2, U = (m.x1 - m.x0) / 2 + R + sol;
  const k = new THREE.DirectionalLight(0xffffff, ana); k.position.set(ox - R * 3, R * 9, R * 7); k.target.position.set(ox, 0, 0); k.castShadow = true; k.shadow.mapSize.set(2048, 2048); const s = k.shadow.camera; s.left = -U; s.right = U; s.top = R * 5; s.bottom = -R * 5; s.near = R; s.far = R * 26; k.shadow.bias = -.0006; k.shadow.normalBias = R * .012; k.shadow.radius = 4; sahne.add(k, k.target);
  const b = new THREE.DirectionalLight(0x8fdcff, .55); b.position.set(R * 2, -R * 3, -R * 8); sahne.add(b); sahne.userData.isik = [k, k.target, b]; return k;
}
