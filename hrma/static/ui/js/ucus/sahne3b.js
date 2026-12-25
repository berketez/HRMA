/* Aracın o andaki duruşu, 3B. Dönme matrisi çözücünün yayımladığı
   quaternion'dandır (gövde → doğu, kuzey, yukarı); ara değer üretilmez.
   Gövde, burun ve kanat ölçüleri formdan, hız oku yanıttaki hızdandır. */
import { $, T, TF, nf, say, RAD } from '../cekirdek.js';
import { burun } from './arac.js';
const TH = window.THREE;
export const destek = (() => { if (!TH || /[?&]webgl=yok/.test(location.search)) return false; try { const c = document.createElement('canvas').getContext('webgl2'); if (!c) return false; const e = c.getExtension('WEBGL_lose_context'); if (e) e.loseContext(); return true; } catch (x) { return false; } })();
/* doğu, kuzey, yukarı → sahne (x doğu, y yukarı, z güney) */
const S3 = ([e, n, u]) => new TH.Vector3(e, u, -n);
/* skaler önce quaternion'un gövde eksenleri, ENU'da */
export function eksenler([w, x, y, z]) { return [[1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)], [2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)], [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)]]; }
export const acilar = b => ({ yunus: Math.asin(Math.max(-1, Math.min(1, b[2]))) / RAD, azimut: Math.hypot(b[0], b[1]) < 1e-3 ? null : (Math.atan2(b[0], b[1]) / RAD + 360) % 360 });

export function sahne(el) {
  if (!destek) return null; const r = new TH.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' }); r.outputEncoding = TH.sRGBEncoding; r.toneMapping = TH.ACESFilmicToneMapping; r.toneMappingExposure = .82; const cv = r.domElement; cv.setAttribute('aria-hidden', 'true'); el.prepend(cv);
  const s = new TH.Scene(), cam = new TH.PerspectiveCamera(30, 1, .01, 1000); let A = 32 * RAD, B = 14 * RAD, boy = 1, bekle = 0, birak = null;
  { const o = new TH.Scene(), k = (w, h, c, g, p) => { const m = new TH.Mesh(new TH.PlaneGeometry(w, h), new TH.MeshBasicMaterial({ color: new TH.Color(c).multiplyScalar(g), side: TH.DoubleSide })); m.position.set(...p); m.lookAt(0, 0, 0); o.add(m); }; o.background = new TH.Color('#0b0e11'); k(14, 3, '#ffffff', 7, [0, 9, 5]); k(3, 12, '#e8f4ff', 4, [-10, 2, 4]); k(3, 12, '#ffe9d2', 2, [11, 2, -3]); k(12, 2, '#cfeaff', 3.4, [0, 4, -10]); const pm = new TH.PMREMGenerator(r); s.environment = pm.fromScene(o, .02, .1, 60).texture; pm.dispose(); }
  const gun = new TH.DirectionalLight('#ffffff', 1.5); gun.position.set(4, 8, 5); s.add(gun); const metal = (c, m, p) => new TH.MeshStandardMaterial({ color: c, metalness: m, roughness: p, side: TH.DoubleSide }), arac = new TH.Group(), yer = new TH.Group(); s.add(arac, yer); const ok = new TH.Group(), okM = new TH.MeshBasicMaterial({ color: '#45e2f5' }), okG = new TH.Mesh(new TH.CylinderGeometry(1, 1, 1, 12), okM), okU = new TH.Mesh(new TH.ConeGeometry(1, 1, 20), okM); ok.add(okG, okU); s.add(ok);
  function bosalt(g) { while (g.children.length) { const c = g.children.pop(); c.parent = null; if (c.geometry) c.geometry.dispose(); } }
  function govde(o) {
    bosalt(arac); bosalt(yer); boy = o.L; const R = o.d / 2, X = x => o.L / 2 - x, pr = [...burun(o.tip, o.Ln, R, 40), [o.L, R]], don = l => { const g = new TH.LatheGeometry(l.map(([x, q]) => new TH.Vector2(Math.max(q, 1e-5), X(x))), 72); g.rotateZ(-Math.PI / 2); return g; };
    arac.add(new TH.Mesh(don(pr.slice(0, 41)), metal('#c9ced3', .55, .3)), new TH.Mesh(don([[o.Ln, R], [o.L, R]]), metal('#8f979f', .92, .27)), new TH.Mesh(don([[o.L, R], [o.L, R * .55], [o.L - R * .3, R * .4], [o.L - R * .3, 0]]), metal('#2a2d31', .6, .55)));
    if (o.kanat) { const q = o.kanat, sh = new TH.Shape(); sh.moveTo(X(q.x), R * .98); sh.lineTo(X(q.x + q.m), R + q.s); sh.lineTo(X(q.x + q.m + q.ct), R + q.s); sh.lineTo(X(q.x + q.cr), R * .98); const e = Math.max(.002, o.d * .02), g = new TH.ExtrudeGeometry(sh, { depth: e, bevelEnabled: false }); g.translate(0, 0, -e / 2); const m = metal('#6f7780', .85, .34); for (let i = 0; i < q.n; i++) { const f = new TH.Mesh(g, m); f.rotation.x = 2 * Math.PI * i / q.n; arac.add(f); } }
    /* yatay düzlem: zemin değil, duruşun okunacağı yön halkası */
    const h = o.L * .62, cz = (l, c) => new TH.LineSegments(new TH.BufferGeometry().setFromPoints(l), new TH.LineBasicMaterial({ color: c, transparent: true, opacity: .55 })), hal = []; for (let i = 0; i < 72; i++) { const a = i * 5 * RAD, b = a + 5 * RAD; hal.push(new TH.Vector3(h * Math.sin(a), 0, -h * Math.cos(a)), new TH.Vector3(h * Math.sin(b), 0, -h * Math.cos(b))); if (i % 2 === 0) { const u = i % 18 === 0 ? .9 : .96; hal.push(new TH.Vector3(h * Math.sin(a), 0, -h * Math.cos(a)), new TH.Vector3(u * h * Math.sin(a), 0, -u * h * Math.cos(a))); } } yer.add(cz(hal, '#8a969e'), cz([new TH.Vector3(0, -h, 0), new TH.Vector3(0, h, 0)], '#4a5258')); yer.userData.h = h; istek();
  }
  function koy(b, hiz) {
    arac.visible = !!b; if (b) { const [x, y, z] = b.map(S3), m = new TH.Matrix4(); m.makeBasis(x, y, z); arac.setRotationFromMatrix(m); }
    const v = hiz ? Math.hypot(...hiz) : 0; ok.visible = v > .5; if (ok.visible) { const d = S3(hiz).normalize(), u = boy * .13, k = boy * .006, b0 = boy * .52; ok.quaternion.setFromUnitVectors(new TH.Vector3(0, 1, 0), d); okG.scale.set(k, u, k); okG.position.set(0, b0 + u / 2, 0); okU.scale.set(k * 4, k * 12, k * 4); okU.position.set(0, b0 + u + k * 6, 0); } istek();
  }
  function ciz() { bekle = 0; const w = el.clientWidth, h = el.clientHeight; if (!w || !h) return; const p = Math.min(2, devicePixelRatio || 1); if (cv._w !== w || cv._h !== h || cv._p !== p) { r.setPixelRatio(p); r.setSize(w, h, false); cv._w = w; cv._h = h; cv._p = p; } cam.aspect = w / h; const u = boy * 1.66 / (2 * Math.tan(15 * RAD)) / Math.min(1, w / h * 1.05); cam.position.set(u * Math.cos(B) * Math.sin(A), u * Math.sin(B), u * Math.cos(B) * Math.cos(A)); cam.lookAt(0, 0, 0); cam.updateProjectionMatrix(); r.render(s, cam); if (birak) birak(yonler()); }
  /* yön harflerinin ekrandaki yeri */
  function yonler() { const h = (yer.userData.h || 1) * 1.1, w = el.clientWidth, y = el.clientHeight; return [['kuzey', [0, 1, 0]], ['dogu', [1, 0, 0]], ['guney', [0, -1, 0]], ['bati', [-1, 0, 0]]].map(([a, v]) => { const p = S3(v).multiplyScalar(h).project(cam); return { a, x: (p.x + 1) / 2 * w, y: (1 - p.y) / 2 * y, on: p.z < 1 }; }); }
  const istek = () => { if (!bekle) bekle = requestAnimationFrame(ciz); };
  let sur = null; el.onpointerdown = e => { sur = [e.clientX, e.clientY]; el.setPointerCapture(e.pointerId); }; el.onpointermove = e => { if (!sur) return; A -= (e.clientX - sur[0]) * .008; B = Math.max(-1.2, Math.min(1.35, B + (e.clientY - sur[1]) * .006)); sur = [e.clientX, e.clientY]; istek(); }; el.onpointerup = el.onpointercancel = () => { sur = null; };
  el.onkeydown = e => { const d = { ArrowLeft: [-.12, 0], ArrowRight: [.12, 0], ArrowUp: [0, .1], ArrowDown: [0, -.1] }[e.key]; if (!d) return; e.preventDefault(); A += d[0]; B = Math.max(-1.2, Math.min(1.35, B + d[1])); istek(); };
  const ro = new ResizeObserver(istek); ro.observe(el);
  return { govde, koy, istek, yonBagla: f => { birak = f; }, matris: () => arac.matrixWorld.elements.slice(), yok: () => { ro.disconnect(); r.dispose(); cv.remove(); } };
}
export { $, T, TF, nf };
