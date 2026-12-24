/* Tam motor: indirilen STEP'in katıları ekranda.
   İş POST /api/cad/assembly (reuse) ile başlar; GLB çakışma ölçümünden önce
   hazırdır. Hazır olana kadar CAD planının ana parçaları gösterilir ve durum
   satırı işin KENDİ sayacını yazar. Ağaç, seçili parça ve montaj adımları
   sunucunun kaydındandır (hrma/export/glb_export.py scene_record); burada
   ölçü, kütle ya da sıra üretilmez. Hareketler assembly_sequence'in takma
   yolunun kendisidir; süreleri yalnız gösterimdir. */
import { $, $$, T, TF, RAD, SRV, sakin, nf, esc, say, dil } from './cekirdek.js';
import { kodsuz } from './ret_metni.js';
import { R3 } from './sahne.js';
import { MLZ, malzeme } from './motor.js';
import { bc } from './bicim.js';
import { motorKutlesi, kuruKg, cizilmeyenSay } from './cad.js';
import { glbOku, geometri, kenarGeometrisi, halkalar, cokgenler, cokgenAlani, kapakYaz } from './glb.js';
import '../i18n/i18n_ui_montaj.js';
const THREE = window.THREE;

const el = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
const mm = v => bc('mm', v, 'mm');
const kg = v => v >= 1 ? nf(v, 2) + ' kg' : nf(v * 1000, v < .01 ? 1 : 0) + ' g';
const GRUP = ['10_case', '20_injector', '30_thermal', '40_propellant', '50_nozzle', '60_fasteners', '70_feed', '75_feed_fasteners', '80_gimbal', '85_gimbal_fasteners', '90_turbopump_fuel', '95_turbopump_ox', 'other'];
/* araca bağlantı ve hat girdileri: form alanı → istek alanı, çarpan (kol formda metredir) */
const BAGLANTI = { engine_mount: ['engine_mount'], gimbal_range: ['gimbal_range'], gimbal_actuator_arm: ['gimbal_actuator_arm_mm', 1000], gimbal_material: ['gimbal_material'], thrust_offset_mm: ['thrust_offset_mm', 1], slew_acceleration_deg_s2: ['slew_acceleration_deg_s2', 1], actuator_supply: ['actuator_supply'], line_load_factor_g: ['line_load_factor_g', 1] };
const GOZ = '<svg viewBox="0 0 18 18" aria-hidden="true"><path d="M1.5 9S4.3 4 9 4s7.5 5 7.5 5-2.8 5-7.5 5S1.5 9 1.5 9Z" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="9" cy="9" r="2.3" fill="currentColor"/></svg>';
const SIMGE = { oyna: 'M4.5 2.5v11l9-5.5Z', dur: 'M4 2.5h3v11H4ZM9 2.5h3v11H9Z', geri: 'M11.5 2.5v11L4 8Z', ileri: 'M4.5 2.5v11L12 8Z', bas: 'M3 2.5h2v11H3ZM13 2.5v11L6 8Z', son: 'M11 2.5h2v11h-2ZM3 2.5v11L10 8Z' };
const simge = k => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${SIMGE[k]}" fill="currentColor"/></svg>`;

/* ---------- adlar ---------- */
const var_ = k => window.I18N && window.I18N.has(k);
export function parcaAd(ad) {
  let m; if ((m = /^(grain_segment|grain_spacer|throat_insert_ring)_(\d+)_of_(\d+)$/.exec(ad))) return TF('ui.mt.p.' + m[1], { i: m[2], n: m[3] });
  if ((m = /^(.+?)_(\d+)$/.exec(ad)) && var_('ui.mt.p.' + m[1])) return T('ui.mt.p.' + m[1]) + ' ' + m[2];
  return var_('ui.mt.p.' + ad) ? T('ui.mt.p.' + ad) : var_('ui.m.' + ad) ? T('ui.m.' + ad) : hatAd(ad) || ad.replace(/_/g, ' ');
}
/* 'ox_1_engine_clamp_2_bolts' → taraf 'ox', hat 1, parça 'engine_clamp_bolts', sıra 2. Sıra ya da hat numarası yoksa kalıptaki yeri düşer. */
function hatAd(ad) {
  const m = /^(oxidizer|ox|fuel|actuator)(?:_(\d+))?_(.+)$/.exec(ad); if (!m) return null;
  let no = null; const k = m[3].replace(/_(\d+)(?=_|$)/, (_, n) => { no = n; return ''; }); if (!var_('ui.mt.q.' + k)) return null;
  const doldur = (s, a, v) => s.replace(a, v || '').replace(/^\. /, '').replace(/ +/g, ' ').replace(' :', ':').trim();
  return doldur(T('ui.mt.y.' + (m[1] === 'oxidizer' ? 'ox' : m[1])), '{h}', m[2]).replace('{p}', doldur(T('ui.mt.q.' + k), '{n}', no));
}
const olcuAd = a => var_('ui.mt.d.' + a) ? T('ui.mt.d.' + a) : a.replace(/_/g, ' ');
export function mlzSec(p) {
  const k = p.material.key || ''; if (p.seal) return 'conta'; if (p.kind === 'weld_bead') return 'kaynak'; if (p.class === 'fastener' && p.role === 'fastener') return 'baglanti';
  if (/silica|^ablative$/i.test(k)) return 'silika'; if (/EPDM/i.test(k)) return 'epdm'; if (/carbon_phenolic/.test(k)) return 'karbon'; return MLZ[k] ? k : 'yok';
}
/* 'ISO 4014 - M16 x 110 - 8.8' → 'M16 x 110 8.8'; boyu yalnız sayı olan (pul) standardıyla kalır */
const kisaGos = g => { const p = g.split(' - ').slice(1).join(' '); return !p || /^[\d.]+$/.test(p) ? g : p; };
/* malzeme adı: sayfanın sözlüğü (fuel/case), kaydın adı, tablodaki ad, anahtar */
const mlzAd = p => { const k = p.material.key; for (const o of ['solid.mat.', 'solid.prop.', 'liq.mat.', 'hyb.mat.']) if (k && var_(o + k)) return T(o + k); const m = mlzSec(p); return var_('ui.mt.ml.' + m) ? T('ui.mt.ml.' + m) : p.material.name || k; };

/* ================= MODEL ================= */
/* katı motorda enjektör ve besleme yoktur; o grupta yalnız ateşleyici durur */
export const grupAdi = (g, tur) => T(tur === 'solid' && g === '20_injector' ? 'ui.mt.g.atesleyici' : 'ui.mt.g.' + g);
export class TamMotor {
  constructor(glb, kayit) {
    this.tam = true; this.glb = glb; this.kayit = kayit; this.grup = new THREE.Group(); this.parca = []; this.d = 1e9; this.pt = 0; this.k = 'kati'; this.duzlem = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e6); this.kesitler = new Map();
    const siyah = R3.veri([0, 0, 0, 1], 1, 1); this.ort = { uAtes: { value: 0 }, uKorG: { value: 0 }, uAlanGuc: { value: 0 }, uTarGuc: { value: 1 }, uXa: { value: new THREE.Vector2(0, 1) }, uKorLut: { value: siyah }, uAlanLut: { value: siyah } };
    const yap = new Map(); glb.aglar.forEach((a, i) => { a.no = i; });
    kayit.parts.forEach((p, i) => {
      const mk = mlzSec(p), uye = glb.yaprak.filter(q => q.parca === p.id).sort((a, b) => a.sira - b.sira); if (uye.length !== p.nodes.length || uye.some((q, j) => q.ad !== p.nodes[j])) throw Object.assign(new Error('scene and model carry different parts: ' + p.id), { kod: 'imza' });
      const m = malzeme(mk, this.ort, { i, dis: !!p.thread }), km = malzeme(mk, this.ort, { kapak: true, i }), cz = new THREE.LineBasicMaterial({ color: 0x10181c, transparent: true, opacity: .5, clippingPlanes: [this.duzlem] }), xm = new THREE.MeshBasicMaterial({ color: 0x35cfe6, transparent: true, opacity: .17, depthTest: false, depthWrite: false, clippingPlanes: [this.duzlem] }), kc = new THREE.LineBasicMaterial({ color: 0xe8f4f7, transparent: true, opacity: .5 });
      m.bumpScale *= mk === 'kaynak' ? 1 : .45; m.clippingPlanes = [this.duzlem]; m.clipShadows = true; const o = { ad: p.name, id: p.id, veri: p, mk, m, km, cz, xm, kc, goster: true, gizli: false, x0: p.x_mm[0], x1: p.x_mm[1], r1: p.r_max_mm, uye: [] };
      uye.forEach((q, j) => {
        if (!yap.has(q.ag)) { const g = geometri(q.ag); if (mk === 'kaynak') dikisUv(g, q.ag); if (p.thread) disYaz(g, q.ag, p.thread, p.placements_yz_mm[j]); yap.set(q.ag, { g, e: kenarGeometrisi(q.ag) }); } const { g, e } = yap.get(q.ag), kok = new THREE.Group(), mesh = new THREE.Mesh(g, m), kap = new THREE.Mesh(new THREE.BufferGeometry(), km), kcz = new THREE.LineSegments(new THREE.BufferGeometry(), kc), kn = e ? new THREE.LineSegments(e, cz) : null, xr = new THREE.Mesh(g, xm);
        mesh.castShadow = mesh.receiveShadow = true; kap.receiveShadow = true; kap.visible = kcz.visible = xr.visible = false; xr.renderOrder = 20; kok.add(mesh, xr); if (kn) kok.add(kn); this.grup.add(kok, kap, kcz); [mesh, kap].forEach(x => { x.userData = { ad: p.name, u: j }; });
        const yz = p.placements_yz_mm[j] || null, b = g.boundingBox; o.uye.push({ kok, mesh, kap, kcz, kn, xr, ag: q.ag, taban: q.ote, ote: [0, 0, 0], yz, yon: yz ? yz.map(v => v / (Math.hypot(...yz) || 1)) : [0, 0], kutu: [b.min.x + q.ote[0], b.max.x + q.ote[0]], goster: true });
      }); this.parca.push(o);
    });
    this.x0 = Math.min(...this.parca.map(p => p.x0)); this.x1 = Math.max(...this.parca.map(p => p.x1)); this.R = Math.max(...this.parca.map(p => p.r1)); this.no = new Map(this.parca.map(p => [p.id, p])); this.sinir();
  }
  /* parçanın en geniş yerinin ekseni [mm] (çap ölçüsü oraya yazılır); uçta kalan en büyük değerlerin ortası */
  enGenis(p) { if (p.xg == null) { const { P } = p.uye[0].ag; let r = 0, a = 1e9, b = -1e9; for (let i = 0; i < P.length; i += 3) r = Math.max(r, Math.hypot(P[i + 1], P[i + 2])); for (let i = 0; i < P.length; i += 3) if (Math.hypot(P[i + 1], P[i + 2]) > r - .05) { a = Math.min(a, P[i]); b = Math.max(b, P[i]); } p.xg = (a + b) / 2; } return p.xg; }
  birak() { this.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.parca.forEach(p => [p.m, p.km, p.cz, p.xm, p.kc].forEach(m => m.dispose())); this.kesitler.forEach(k => k.g && (k.g.dispose(), k.c.dispose())); }
  ates() { } alan() { }                     /* Motor arayüzü: tam motor görünümünde ateş ve renk alanı yoktur */
  /* görünen parçaların eksen aralığı ve yarıçapı (kadraj) */
  sinir(l) { let a = 1e9, b = -1e9, r = 1; for (const p of l || this.parca) if (l || p.goster) for (const u of p.uye) { a = Math.min(a, u.kutu[0] + u.ote[0]); b = Math.max(b, u.kutu[1] + u.ote[0]); r = Math.max(r, p.r1 + Math.hypot(u.ote[1], u.ote[2])); } if (a > b) return [this.x0, this.x1, this.R]; if (!l) { this.g0 = a; this.g1 = b; this.Rg = r; } return [a, b, r]; }
  yerlestir() {
    for (const p of this.parca) for (const u of p.uye) { const g = p.goster && u.goster; u.kok.visible = g; u.kok.position.set(u.taban[0] + u.ote[0], u.taban[1] + u.ote[1], u.taban[2] + u.ote[2]); }
    this.kapaklar(); R3.r.shadowMap.needsUpdate = true;
  }
  /* kesit düzlemi z = d (motor eksenli uzayda sabit); d ≥ R: kesit yok */
  kes(d) { if (d === this.d) return; this.d = d; this.kapaklar(); R3.r.shadowMap.needsUpdate = true; }
  get kesik() { return this.d < this.R; }
  kapaklar() {
    /* düzlem tam simetri düzlemindeyken ağın köşeleri üstüne düşer: 2 µm kayma */
    const ac = this.kesik, d = this.d + .002, eski = this.kesitler, yeni = new Map(); this.duzlem.constant = ac ? this.d : 1e6; this.acik = 0;
    for (const p of this.parca) for (const u of p.uye) {
      const g = ac && p.goster && u.goster && this.k !== 'tel', b = u.mesh.geometry.boundingBox, z = d - u.taban[2] - u.ote[2]; if (!g || z <= b.min.z || z >= b.max.z) { u.kap.visible = u.kcz.visible = false; continue; }
      const an = u.ag.no + '|' + z.toFixed(3); let k = yeni.get(an) || eski.get(an); if (!k) { const h = halkalar(u.ag, z), c = cokgenler(h), pos = [], idx = []; this.acik += h.acik; kapakYaz(c, pos, idx); k = { alan: cokgenAlani(c), g: kapakGeo(pos, idx), c: cizgiGeo(h) }; } yeni.set(an, k);
      u.kap.geometry = k.g; u.kcz.geometry = k.c; u.alan = k.alan; u.kap.visible = u.kcz.visible = idxVar(k.g); u.kap.position.set(u.taban[0] + u.ote[0], u.taban[1] + u.ote[1], this.d); u.kcz.position.copy(u.kap.position); u.kcz.position.z += .05;
    }
    eski.forEach((k, a) => { if (!yeni.has(a)) { k.g.dispose(); k.c.dispose(); } }); this.kesitler = yeni;
  }
  kip(k) {
    this.k = k; const saydam = k === 'saydam'; for (const p of this.parca) { /* saydamda dış gövde cam, içindekiler dolu */
      const dis = ['case', 'jacket', 'closure', 'manifold', 'nozzle_housing', 'flange', 'retainer'].includes(p.veri.role) && p.veri.kind !== 'weld_bead', s = saydam && dis; if (p.m.transparent !== s) { p.m.transparent = s; p.m.needsUpdate = true; } p.m.opacity = s ? .16 : 1; p.m.depthWrite = !s; p.cz.color.set(k === 'tel' ? 0x7fd0e2 : s ? 0xbfe2ec : 0x10181c); p.cz.opacity = k === 'tel' ? .55 : s ? .45 : .5; for (const u of p.uye) { u.mesh.visible = k !== 'tel'; u.mesh.renderOrder = s ? 2 : 0; u.mesh.castShadow = !s; } }
    this.kapaklar(); R3.r.shadowMap.needsUpdate = true;
  }
  /* patlatma: assembly_sequence.explode ötelemeleri × t */
  patlat(t) {
    if (this.adimda) return; if (this.pt === t && this.pt0) return; this.pt = t; this.pt0 = 1; const ac = this.kayit.sequence.explode;
    /* takma sırası kurulamayan montajda öteleme yoktur (explode: null): parçalar yerinde durur */
    if (!ac) this.parca.forEach(p => p.uye.forEach(u => { u.ote = [0, 0, 0]; u.goster = true; }));
    for (const o of ac ? ac.offsets : []) { const p = this.no.get(o.part); if (!p) continue; (o.instances || p.uye.map((_, i) => i + 1)).forEach(i => { const u = p.uye[i - 1]; u.ote = [t * o.offset_mm[0], t * (o.offset_mm[1] + o.radial_mm * u.yon[0]), t * (o.offset_mm[2] + o.radial_mm * u.yon[1])]; u.goster = true; }); }
    this.yerlestir(); this.sinir();
  }
  /* montaj adımı k (0 tabanlı), t ∈ [0, 1]: önce yandan (radyal) iniş, sonra eksenel yol (assembly_sequence sözleşmesi) */
  adim(k, t) {
    const S = this.kayit.sequence.steps; for (const p of this.parca) for (const u of p.uye) u.goster = false; this.oynayan = [];
    for (let i = 0; i <= k; i++) for (const h of S[i].moves) {
      const p = this.no.get(h.part), son = i < k || t >= 1; (h.instances || p.uye.map((_, j) => j + 1)).forEach(j => { const u = p.uye[j - 1]; let r = 0, f = 1; if (!son) { const R = h.radial_from_mm || 0, e = Math.abs(h.from_mm[0] - h.to_mm[0]) + Math.abs(h.from_mm[1] - h.to_mm[1]) + Math.abs(h.from_mm[2] - h.to_mm[2]), b = R + e || 1, y = yumusat(t) * b; r = Math.max(0, R - y); f = e ? Math.max(0, Math.min(1, (y - R) / e)) : 1; } u.goster = !(S[i].appears && !son && t < .5); u.ote = [0, 1, 2].map(a => h.from_mm[a] + (h.to_mm[a] - h.from_mm[a]) * f + (a ? r * u.yon[a - 1] : 0)); }); if (i === k) this.oynayan.push(p);
    }
    this.yerlestir();
  }
  /* adımın kadrajı: hareket sürerken yolun iki ucu, bitince yerine oturmuş parça; ikisinde de değdiği parçalar */
  adimSiniri(k, bitti = false) {
    const s = this.kayit.sequence.steps[k], b = [1e9, -1e9, 1], ek = (p, dx, r) => { b[0] = Math.min(b[0], p.x0 + dx); b[1] = Math.max(b[1], p.x1 + dx); b[2] = Math.max(b[2], p.r1 + r); };
    for (const h of s.moves) { const p = this.no.get(h.part); if (!bitti) ek(p, h.from_mm[0], Math.hypot(h.from_mm[1], h.from_mm[2]) + (h.radial_from_mm || 0)); ek(p, h.to_mm[0], Math.hypot(h.to_mm[1], h.to_mm[2])); }
    const ta = s.moves[0].to_mm[0], yeni = new Set(s.moves.map(h => h.part)); s.mates_made.forEach(i => { const e = this.kayit.mates[i]; [e.a, e.b].forEach(a => { if (!yeni.has(a)) ek(this.no.get(a), ta, 0); }); }); if (s.at_bench || s.action === 'start_subassembly') for (const p of this.parca) for (const u of p.uye) if (u.goster && Math.abs(u.ote[0]) > 1) ek(p, u.ote[0], 0); const bos = Math.max((b[1] - b[0]) * .06, this.R * .35); b[2] = Math.max(b[2], this.R * .8); return [b[0] - bos, b[1] + bos, b[2]];
  }
  sec(ad, acik = true) { for (const p of this.parca) { const v = p.ad === ad ? 1 : 0; p.m.userData.u.uSec.value = v; p.km.userData.u.uSec.value = v; for (const u of p.uye) u.xr.visible = !!v && acik; } }
  isinla(ry) { const l = [], d = this.duzlem.constant; for (const p of this.parca) for (const u of p.uye) if (p.goster && u.goster) { if (this.k !== 'saydam' || !p.m.transparent) l.push(u.mesh); if (u.kap.visible) l.push(u.kap); } for (const i of ry.intersectObjects(l, false)) if (i.point.z <= d + .3) return i.object.userData; return null; }
}
/* Ateşleme sahnesi: planın motoru (jet, ışık, kadraj onundur) aynı planın tam
   montajını giyer. Tam motor bu sayfada henüz okunmadıysa motor olduğu gibi kalır. */
const PLANDAN = new WeakMap();
export function tamGiydir(q, parcalar) {
  const k = parcalar.map(p => PLANDAN.get(p)).find(Boolean); if (!k || q.giysi) return q; const t = q.giysi = new TamMotor(k.glb, k.kayit), { uAtes, uKorG, uKorLut, uXa } = q.ort; Object.assign(t.ort, { uAtes, uKorG, uKorLut, uXa });
  /* gaza bakan nozul yüzü: iç konturda duran ve eksene bakan köşeler (kızarma yalnız orada) */
  const son = new Set(); t.parca.forEach(p => p.uye.forEach(u => { const g = u.mesh.geometry; if (son.has(g)) return; son.add(g); if (p.x1 < q.xg || p.veri.count > 1) return; const v = g.attributes.position, n = g.attributes.normal, s = g.attributes.aS; for (let i = 0; i < v.count; i++) { const y = v.getY(i), z = v.getZ(i), r = Math.hypot(y, z) || 1, x = v.getX(i); if (x >= q.xg && x <= q.x1 + 1 && (n.getY(i) * y + n.getZ(i) * z) / r < -.2 && Math.abs(r - q.icR(Math.min(x, q.x1))) < .8) s.setX(i, 1); } s.needsUpdate = true; }));
  t.kes(1e9); t.yerlestir(); q.parca.forEach(p => { p.kok.visible = false; }); q.grup.add(t.grup); q.x0 = Math.min(q.x0, t.x0); return q;
}
const yumusat = t => t * t * (3 - 2 * t), idxVar = g => g.index && g.index.count > 0;
function kapakGeo(pos, idx) { const n = pos.length / 3, g = new THREE.BufferGeometry(), N = new Float32Array(n * 3); for (let i = 0; i < n; i++) N[i * 3 + 2] = 1; g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(N, 3)); g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(n * 2), 2)); g.setAttribute('aS', new THREE.BufferAttribute(new Float32Array(n), 1)); g.setIndex(idx); return g; }
function cizgiGeo(hl) { const v = []; for (const h of hl) for (let i = 0; i < h.length; i++) { const a = h[i], b = h[(i + 1) % h.length]; v.push(a[0], a[1], 0, b[0], b[1], 0); } const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3)); return g; }
/* cıvata gövdesinin dişli bölümü: ucundan diş boyu kadar, hatve aralığıyla (yalnız gölgeleme) */
function disYaz(g, ag, t, yz) { const { P, N } = ag, n = P.length / 3, D = new Float32Array(n * 2), R = t.nominal_diameter_mm / 2; let a = 1e9, b = -1e9; const gov = i => Math.abs(Math.hypot(P[i * 3 + 1] - yz[0], P[i * 3 + 2] - yz[1]) - R) < .02 * R && Math.abs(N[i * 3]) < .1; for (let i = 0; i < n; i++) if (gov(i)) { a = Math.min(a, P[i * 3]); b = Math.max(b, P[i * 3]); } const k = g.boundingBox, uc = Math.abs(k.max.x - b) < Math.abs(a - k.min.x) ? b : a; for (let i = 0; i < n; i++) if (gov(i)) { D[i * 2] = 1; D[i * 2 + 1] = (t.length_mm - Math.abs(uc - P[i * 3])) / t.pitch_mm; } g.setAttribute('aD', new THREE.BufferAttribute(D, 2)); }
/* kaynak dikişinin dokusu: çevre boyunca hilal aralığı dikiş yüksekliğinin 0,32 katı (görünüş) */
function dikisUv(g, ag) { const { P } = ag, uv = g.attributes.uv, n = uv.count; let r0 = 1e9, r1 = 0, x0 = 1e9, x1 = -1e9; for (let i = 0; i < n; i++) { const r = Math.hypot(P[i * 3 + 1], P[i * 3 + 2]); r0 = Math.min(r0, r); r1 = Math.max(r1, r); x0 = Math.min(x0, P[i * 3]); x1 = Math.max(x1, P[i * 3]); } const b = Math.max(r1 - r0, x1 - x0, .1), tk = Math.round(2 * Math.PI * r1 / (b * .32)); for (let i = 0; i < n; i++) { const y = P[i * 3 + 1], z = P[i * 3 + 2], r = Math.hypot(y, z); uv.setXY(i, (Math.atan2(z, y) / (2 * Math.PI) + .5) * tk, .5 + ((P[i * 3] - x0) / (x1 - x0 || 1) - (r - r0) / (r1 - r0 || 1)) * .5); } }

/* ================= İŞ: başlat, izle, getir ================= */
const JSN = { 'Content-Type': 'application/json' };
const iste = async (yol, govde) => { const r = await fetch(yol, govde === undefined ? {} : { method: 'POST', headers: JSN, body: JSON.stringify(govde) }); let g = null; try { g = await r.json(); } catch (e) { } return [r, g]; };
export const SAKLI = new Map();              /* iş kimliği → { glb, kayit }: sekme değişince yeniden okunmaz */
/* hesap yanıtından istek gövdesi; araca bağlantı girdileri formdaki alanlardır */
export function montajGovdesi(y, form) {
  const h = y.motor && typeof y.motor === 'object', t = document.documentElement.dataset.ekran, tip = h ? 'hybrid' : t === 'kati' ? 'solid' : 'liquid', g = { motor_type: tip, motor_data: h ? y.motor : y, reuse: true }; if (h && y.injector) g.injector = y.injector;
  if (tip === 'liquid' && form) { const m = {}; for (const a in BAGLANTI) { const [ad, k] = BAGLANTI[a]; if (form[a] != null && form[a] !== '') m[ad] = k ? +form[a] * k : form[a]; } if (Object.keys(m).length) g.mount = m; } const ad = $('.ust .pr'), a = ad && ad.textContent.trim(); if (a && a !== T('ui.adsiz')) g.project_name = a; return g;
}

/* ================= EKRAN: Cad'e takılan bölüm ================= */
export class TamGorunum {
  constructor(cad) {
    this.c = cad; this.durum = 'yok'; this.gor = 'tam'; this.kapali = new Set(); this.no = 0; const g = $('.gor3', cad.E), s = el('div', 'ab ab2'); s.innerHTML = `<div class="hap" role="group"><button data-v="tam"></button><button data-v="ana"></button><button data-v="montaj"></button></div><p class="tamd" role="status"></p>`; $('.hap', s).setAttribute('aria-label', T('ui.mt.gorunum')); $$('button', s).forEach(b => { b.type = 'button'; b.textContent = T('ui.mt.v.' + b.dataset.v); b.onclick = () => this.sec(b.dataset.v); }); $('.ab', g).after(s); this.bar = s; this.not = $('.tamd', s);
    const o = el('div', 'mbar'); o.hidden = true; o.innerHTML = ['bas', 'geri', 'oyna', 'ileri', 'son'].map(k => `<button type="button" class="dugme-k" data-o="${k}">${simge(k)}</button>`).join('') + '<input class="kaydir" type="range" min="0" step="1" value="0"><output></output>'; $$('button', o).forEach(b => { b.setAttribute('aria-label', T('ui.mt.o.' + b.dataset.o)); b.title = T('ui.mt.o.' + b.dataset.o); b.onclick = () => this.oynat(b.dataset.o); }); this.sur = $('input', o); this.sur.setAttribute('aria-label', T('ui.mt.adimlar')); this.sur.oninput = () => { this.dur(); this.git(+this.sur.value, true); }; $('.alt3', g).append(o); this.mbar = o;
    this.ipucu = el('div', 'ipc'); this.ipucu.hidden = true; g.append(this.ipucu); cad.t.addEventListener('pointermove', e => this.uzerinde(e)); cad.t.addEventListener('pointerleave', () => { this.ipucu.hidden = true; });
    /* ısı haritası ve tasarım kipi (hibrit) ana parçalarda çalışır */
    cad.E.addEventListener('click', e => { if (e.target.closest('[data-h]') && this.acik) this.sec('ana'); }, true); this.yaz();
  }
  get acik() { return !!(this.tam && this.c.motor === this.tam); }
  get montajda() { return this.acik && this.gor === 'montaj'; }
  canli() { return this.montajda && (this.oyn || this.gecis) || this.kadrajda; }

  /* Cad her yeni motorda çağırır (agac) */
  esle() {
    const m = this.c.m; if (this.m === m) return; this.m = m; this.no++; this.dur(); if (this.basit) { atik(this.basit); this.basit = null; } if (this.tam && this.c.motor !== this.tam) this.tam.birak(); this.tam = null; this.listeAna = null; this.is = null; this.imzaYanlis = false; this.hata = null; this.son = null; this.mbar.hidden = true; this.surler(true); if (this.gor === 'montaj') this.gor = 'tam'; clearTimeout(this.z); const y = window.currentResults;
    if (!m || !m.plan) this.durum = 'yok'; else if (R3.yok) this.durum = 'webgl'; else if (!y || !(m.y === y || m.m === y || (y.motor && (m.m === y.motor || m.y === y.motor)))) this.durum = 'onizleme'; else { this.durum = 'basla'; this.basla(montajGovdesi(y, m.govde), this.no); } this.yaz();
  }
  async basla(g, no) {
    try {
      let [r, d] = await iste('/api/cad/assembly', g); if (no !== this.no) return;
      if (r.ok && d && d.status === 'busy') { if (KENDI.has(d.job_id)) await iste(`/api/cad/assembly/${d.job_id}/cancel`, {}); else { this.durum = 'bekle'; this.yaz(); } this.z = setTimeout(() => { if (no === this.no) this.basla(g, no); }, 1500); return; }
      if (!r.ok) { this.durum = 'ret'; this.hata = d ? (window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(d, r.status) : d.message || d.error) : 'HTTP ' + r.status; return this.yaz(); }
      this.is = d.job_id; KENDI.add(d.job_id); this.durum = 'kos'; this.tBas = performance.now(); await this.izle(d, no);
    } catch (e) { if (no === this.no) { this.durum = 'ret'; this.hata = TF('ui.mt.baglanti', { neden: e.message }); this.yaz(); } }
  }
  async izle(d, no) {
    this.son = d; if (d.scene && d.scene.ready && !this.montajda && (!this.tam || (d.scene.stage || 1) > this.asama)) await this.getir(d, no); if (no !== this.no || this.imzaYanlis) return; if (d.state !== 'running') { this.durum = d.state === 'done' ? 'bitti' : d.state === 'interference' ? 'cakisma' : 'ret'; if (this.durum === 'ret') this.hata = d.message[dil() === 'tr' ? 'tr' : 'en']; this.yaz(); if (this.acik && !this.c.secili && !this.montajda) this.c.sag(); return; }
    this.yaz(); this.z = setTimeout(async () => { if (no !== this.no) return; try { const [r, y] = await iste('/api/cad/assembly/' + this.is); if (no !== this.no) return; if (!r.ok) throw new Error(y && y.message || 'HTTP ' + r.status); await this.izle(y, no); } catch (e) { if (no === this.no) { this.durum = this.tam ? 'kopuk' : 'ret'; this.hata = TF('ui.mt.baglanti', { neden: e.message }); this.yaz(); } } }, 600);
  }
  async getir(d, no) {
    const s = d.scene, pi = this.m.plan.plan_signature; if (pi && s.plan_signature !== pi) { this.imzaYanlis = true; this.durum = 'imza'; this.yaz(); return; } this.imzaYanlis = false;
    const sr = s.stage || 1, an = this.is + ':' + sr; let k = SAKLI.get(an); if (!k) { const yol = '/api/cad/assembly/' + this.is, [a, b] = await Promise.all([fetch(yol + '/model.glb?stage=' + sr), fetch(yol + '/scene?stage=' + sr)]); if (!a.ok || !b.ok) throw new Error('HTTP ' + (a.ok ? b.status : a.status)); k = { glb: glbOku(await a.arrayBuffer()), kayit: await b.json() }; if (k.glb.ek.plan_signature !== k.kayit.plan_signature || k.glb.ek.geometry_signature !== k.kayit.geometry_signature || k.glb.ek.geometry_signature !== s.geometry_signature) throw new Error(T('ui.mt.imzaYanlis')); if (SAKLI.size > 3) SAKLI.delete(SAKLI.keys().next().value); SAKLI.set(an, k); }
    if (no !== this.no) return; this.m.plan.parts.forEach(p => PLANDAN.set(p, k)); document.dispatchEvent(new CustomEvent('ui:tam-motor')); const eski = this.tam, acik = this.acik; this.tam = new TamMotor(k.glb, k.kayit); this.imza = k.glb.ek; this.asama = sr;
    /* sonraki aşama (hatlar, turbopompalar): görünen model yerinde yenisiyle değişir */
    if (eski) { if (acik) { const c = this.c; c.sahne.remove(eski.grup); c.motor = this.tam; c.sahne.add(this.tam.grup); c.secili = null; this.tekil = null; this.tam.patlat(c.pt); this.tam.d = NaN; c.kesUyg(); this.tam.kip(c.kip); c.sigdir(); c.agac(); c.sag(); c.ciz(); } eski.birak(); } else if (this.gor !== 'ana') this.goster(true);
  }
  /* sahnedeki motoru değiştir */
  goster(tam) {
    const c = this.c; if (tam === this.acik || !c.motor && !tam) return; if (tam) { this.basit = c.motor; this.listeAna = c.liste; c.liste = []; } else c.liste = this.listeAna || []; const q = tam ? this.tam : this.basit; if (!q) return; if (c.motor) c.sahne.remove(c.motor.grup); c.motor = q; c.sahne.add(q.grup); if (!tam) this.basit = null; c.secili = null; this.tekil = null; q.pt = null; q.pt0 = 0; c.isikYenile(); c.zemin(); q.patlat(c.pt); q.d = NaN; c.kesUyg(); q.kip(c.kip); c.sigdir(); c.agac(); c.sag(); c.ciz();
  }
  sec(v) {
    if (v !== 'ana' && !this.tam) return; if (this.gor === v) return; const once = this.gor; /* ana parçalardan montaja geçerken goster() sağ paneli çizer; adım henüz kurulmamıştır, montaj kipi ondan sonra açılır */ this.gor = v === 'montaj' ? 'tam' : v; if (once === 'montaj') this.montajKapat(); this.goster(v !== 'ana'); if (v === 'montaj') { this.gor = v; this.montajAc(); } this.yaz();
  }
  yaz() {
    $$('button', this.bar).forEach(b => { b.setAttribute('aria-pressed', b.dataset.v === (this.tam ? this.gor : 'ana')); b.disabled = b.dataset.v !== 'ana' && !this.tam || b.dataset.v === 'montaj' && !(this.tam && this.tam.kayit.sequence.ok); }); const pt = $('#cadPat', this.c.E), kap = !!(pt && this.acik && this.tam && !this.tam.kayit.sequence.explode); if (pt) { pt.disabled = kap; pt.closest('.sur').title = kap ? T('ui.mt.patYok') : ''; } const n = this.not, d = this.son, p = d && d.progress; let t = '', s = ''; const sayac = p && say(p.done) && say(p.total) ? ` ${nf(p.done)} / ${nf(p.total)}` : '', as = p && p.stage_text ? p.stage_text[dil() === 'tr' ? 'tr' : 'en'] : '';
    switch (this.durum) {
      case 'basla': t = T('ui.mt.basla'); break; case 'bekle': t = T('ui.mt.bekle'); break; case 'onizleme': t = T('ui.mt.onizleme'); break;
      case 'kos': { /* sayacı olmayan adımda ölçülen süre yazılır: iş sürüyor mu görünsün, yüzde uydurulmaz */ const gec = sayac || ` ${nf(Math.floor((performance.now() - this.tBas) / 1000))} s`; t = this.tam ? p && p.stage === 'scene' ? T('ui.mt.olcumSirada') : `${as}${gec}` : `${T('ui.mt.hazirlaniyor')} ${as}${gec}`; s = 'kos'; break; }
      case 'bitti': t = TF('ui.mt.bitti', { n: d.summary.solids, c: d.summary.interferences }) + (d.summary.chambers ? ' · ' + TF('ui.mt.odaBiri', { n: d.summary.chambers.count }) : ''); s = 'iyi'; if (d.manufacturing_refusal) { t = T('ui.mt.imalatRet'); s = 'kotu'; } break; case 'cakisma': t = TF('ui.mt.cakisma', { n: d.summary ? d.summary.interferences : 0 }); s = 'kotu'; break;
      case 'imza': t = T('ui.mt.imzaYanlis'); s = 'kotu'; break; case 'kopuk': t = this.hata; s = 'kotu'; break; case 'ret': t = TF('ui.mt.ret', { neden: String(SRV(this.hata || '')).replace(/^\[[^\]]+\]\s+/, '') }); s = 'kotu'; break;
    } n.textContent = t; n.title = t; n.dataset.s = s; n.hidden = !t; this.bar.hidden = this.durum === 'yok' || this.durum === 'webgl';
  }

  /* ---------- ağaç ---------- */
  agac() {
    const c = this.c, E = c.E, K = this.tam.kayit, ul = $('#agac', E); $('#agb', E).textContent = TF('ui.mt.agac', { n: K.parts.length, k: K.solid_count }); ul.replaceChildren(); $('#agek', E).replaceChildren();
    GRUP.forEach(g => {
      const l = K.parts.filter(p => (p.group || 'other') === g); if (!l.length) return; const li = el('li', 'grp'), b = el('button', 'gb'), goz = el('button', 'goz'), ak = !this.kapali.has(g), n = l.reduce((s, p) => s + p.count, 0); b.type = goz.type = 'button'; b.setAttribute('aria-expanded', ak); b.innerHTML = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m4 2 4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'; b.append(el('b', '', grupAdi(g, K.motor_type)), el('small', '', String(n)));
      b.onclick = e => { e.stopPropagation(); if (this.kapali.has(g)) this.kapali.delete(g); else this.kapali.add(g); this.agac(); }; const ps = l.map(p => this.tam.no.get(p.id)), gor = ps.some(p => p.goster); goz.innerHTML = GOZ; goz.setAttribute('aria-pressed', gor); goz.setAttribute('aria-label', TF('ui.gosterGizle', { ad: grupAdi(g, K.motor_type) })); goz.onclick = e => { e.stopPropagation(); ps.forEach(p => { p.goster = !gor; }); this.tekil = null; this.gorYenile(); }; li.append(b, goz); ul.append(li); if (!ak) return;
      l.forEach(p => {
        const o = this.tam.no.get(p.id), r = el('li', 'pr1' + (p.name === c.secili ? ' a' : '') + (o.goster ? '' : ' g')), a = el('button', 'p'), i = el('i'), w = el('span'), z = el('button', 'goz'); r.dataset.p = p.name; if (this.montajda) r.classList.toggle('bekler', !o.uye.some(u => u.goster)); a.type = z.type = 'button'; i.style.background = MLZ[o.mk].renk; w.append(el('b', '', parcaAd(p.name) + (p.count > 1 ? ` × ${p.count}` : '')), el('small', '', p.designation ? `${p.id} · ${p.designation}` : p.id)); a.append(i, w); z.innerHTML = GOZ; z.setAttribute('aria-pressed', o.goster); z.setAttribute('aria-label', TF('ui.gosterGizle', { ad: parcaAd(p.name) }));
        z.onclick = e => { e.stopPropagation(); o.goster = !o.goster; this.tekil = null; this.gorYenile(); }; r.append(a, z); ul.append(r);
      });
    });
    if (K.missing.length) { const d = el('details'), s = el('summary', '', cizilmeyenSay(K.missing.length)), u = el('ul'); K.missing.forEach(n => { const li = el('li', '', parcaAd(n.name || n.id)); const nk = 'ui.mt.n.' + n.reason_code; li.title = dil() === 'tr' && var_(nk) ? T(nk) : n.reason || ''; u.append(li); }); d.append(s, u); $('#agek', E).append(d); }
  }
  gorYenile() { this.tam.yerlestir(); if (!this.montajda) this.tam.sinir(); this.agac(); this.c.ciz(); }

  /* ---------- sağ panel ---------- */
  dl(l) { const d = el('dl', 'dl'); l.filter(a => a && a[1] != null && a[1] !== '').forEach(a => { const v = el('div'), dd = el('dd', '', a[1]); if (a[2]) dd.title = a[2]; v.append(el('dt', '', a[0]), dd); d.append(v); }); return d; }
  sag() {
    const e = $('#csag', this.c.E), c = this.c; e.replaceChildren(); if (this.montajda && !c.secili) return this.adimPanel(e); const p = c.secili && this.tam.parca.find(q => q.ad === c.secili); if (p) this.parcaPanel(e, p); else this.butunPanel(e); const k = el('div', 'kis'); k.innerHTML = T('ui.cadKisa'); e.append(k);
  }
  butunPanel(e) {
    const K = this.tam.kayit, m = this.c.m, d = this.son, M = K.mass, x = this.tam, dolu = M.loaded && M.loaded.mass_kg, bos = M.empty && M.empty.mass_kg; e.append(el('h2', '', T('ui.butunMotor')), el('h3', '', T({ hybrid: 'ui.hibrit', solid: 'ui.kati', liquid: 'ui.sivi' }[K.motor_type])), el('p', 'plan', TF('ui.mt.kati', { n: K.solid_count, p: K.parts.length })));
    const od = K.chambers && K.chambers.count; if (od > 1) e.append(el('p', 'not1 odalar', TF('ui.mt.odalar', { n: od })));
    e.append(this.dl([[T('ui.d.toplamBoy'), mm(x.x1 - x.x0)], [T('ui.d.enCap'), 'Ø' + mm(x.R * 2)], say(m.dt) && [T('ui.d.bogazCap'), 'Ø' + mm(m.dt)], say(m.de) && [T('ui.d.cikisCap'), 'Ø' + mm(m.de)], [T('ui.mt.bosKutle'), say(bos) ? kg(bos) : null], [T('ui.mt.doluKutle'), say(dolu) && say(bos) && dolu > bos * 1.0001 ? kg(dolu) : null], [T('ui.d.kutleMotor'), motorKutlesi(m.y)]]));
    /* hesaplanan kuru kütle montajınkinden büyükse (hibritte tank) nedeni yazılır: dolu motor 12,38, kuru 13,49 kg açıklamasız duruyordu */
    const kuru = kuruKg(m.y); if (say(kuru) && say(bos) && kuru - bos > .005 * kuru) e.append(el('p', 'not1 kurufark', TF('ui.mt.kuruFark.' + K.motor_type, { f: nf(kuru - bos, 2) })));
    /* tersi: sıvıda hesap baş tarafını ve birleşimleri saymaz (Kütleler bölümü de bunu yazar); 52,32 ⟷ 46,62 kg açıklamasız duruyordu */
    else if (K.motor_type === 'liquid' && say(kuru) && say(bos) && bos - kuru > .005 * kuru) e.append(el('p', 'not1 kurufark', TF('ui.mt.kuruFazla.liquid', { f: nf(bos - kuru, 2) })));
    const yok = K.parts.filter(p => p.mass_kg == null); if (yok.length) e.append(el('p', 'not1', TF('ui.kutleHaric', { liste: yok.slice(0, 4).map(p => parcaAd(p.name)).join(', ') + (yok.length > 4 ? ' ' + TF('ui.mt.daha', { n: yok.length - 4 }) : '') })));
    const z = el('div', 'imza'), st = d && d.summary && d.summary.geometry_signature, sat = (ad, v, ok) => { const r = el('div'); r.dataset.ok = ok; r.append(el('span', '', ad), el('code', '', v)); return r; }; z.append(el('h2', '', T('ui.mt.ayni')), sat(T('ui.mt.imzaPlan'), this.imza.plan_signature, this.imza.plan_signature === m.plan.plan_signature), st ? sat(T('ui.mt.imzaStep'), st, st === this.imza.geometry_signature) : sat(T('ui.mt.imzaStep'), T('ui.mt.stepBekler'), '')); e.append(z);
    const yc = K.parts.map(q => q.load_check).find(Boolean); if (yc && !yc.ok) e.append(el('p', 'not1', T('ui.mt.yc.yok')));
    const X = M.extra; if (X) e.append(this.dl([[T('ui.mt.ekKutle'), kg(X.mass_kg), T('ui.mt.ekKutleIp')]])); const R = d && d.manufacturing_refusal; if (R) e.append(el('h2', 'ara', T('ui.mt.imalatRet')), el('p', 'not1', kodsuz(window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(R, 422) : R.message))); const acikSira = K.sequence.not_sequenced || [], birim = K.sequence.units_without_order || []; birim.forEach(x => e.append(el('p', 'not1', TF('ui.mt.birimSira', { g: grupAdi(x.group, K.motor_type), n: x.parts.length })))); if (acikSira.length) { const q = el('details'), u = el('ul'); acikSira.forEach(n => { const li = el('li', '', parcaAd(n.name)); li.title = T('ui.mt.sn.' + n.reason_key); u.append(li); }); q.append(el('summary', '', TF('ui.mt.siraYok', { n: acikSira.length })), u); e.append(q); }
    if (d && d.downloadable) { const a = el('a', 'dug ana', T('ui.mt.stepIndir')); a.href = `/api/cad/assembly/${this.is}/download`; a.setAttribute('download', ''); e.append(a, el('p', 'not1', T('ui.mt.stepNot'))); } e.append(el('p', 'not1', T('ui.parcaSecin')));
  }
  parcaPanel(e, o) {
    const p = o.veri, K = this.tam.kayit; e.append(el('h2', '', T('ui.seciliParca')), el('h3', '', parcaAd(p.name)), el('p', 'plan', p.designation ? `${p.id} · ${p.designation}` : p.id)); const z = el('div', 'mlz'), i = el('i'), w = el('div'); i.style.background = MLZ[o.mk].renk; w.append(el('b', '', mlzAd(p) || T('ui.malzemeYok')), el('small', '', p.class && var_('ui.mt.s.' + p.class) ? T('ui.mt.s.' + p.class) : '')); z.append(i, w); e.append(z);
    const n = p.count; e.append(this.dl([n > 1 && [T('ui.mt.adet'), nf(n)], [T('ui.d.boy'), n > 1 ? null : mm(p.x_mm[1] - p.x_mm[0])], [T('ui.d.disCap'), n > 1 ? null : 'Ø' + mm(p.r_max_mm * 2)], [T('ui.d.eksen'), n > 1 ? null : `${nf(p.x_mm[0], 1)} … ${nf(p.x_mm[1], 1)} mm`], [T('ui.d.hacim'), say(p.volume_mm3) ? nf(p.volume_mm3 / 1000, p.volume_mm3 < 1e4 ? 2 : 1) + ' cm³' : null], [T('ui.d.yogunluk'), say(p.density_kg_m3) ? nf(p.density_kg_m3) + ' kg/m³' : null, p.density_source || ''], [T('ui.d.kutle'), say(p.mass_kg) ? kg(p.mass_kg) + (n > 1 ? ` (${n} × ${kg(p.mass_kg / n)})` : '') : T('ui.verilmedi')]]));
    const k = K.sequence.steps.findIndex(s => s.action !== 'start_subassembly' && s.moves.some(h => h.part === p.id)), ug = el('div', 'ikid'), t = el('button', 'dug', T(this.tekil === p.id ? 'ui.mt.hepsi' : 'ui.mt.yalniz')); t.type = 'button'; t.onclick = () => { const a = this.tekil !== p.id; this.tekil = a ? p.id : null; this.tam.parca.forEach(q => { q.goster = !a || q === o; }); this.gorYenile(); if (!this.montajda) { this.c.sigdir(1); } this.c.sag(); }; ug.append(t); if (k >= 0) { const b = el('button', 'dug', TF('ui.mt.adimaGit', { n: k + 1 })); b.type = 'button'; b.onclick = () => { this.c.parcaSec(p.name); if (this.gor !== 'montaj') this.sec('montaj'); this.git(k); }; ug.append(b); } e.append(ug);
    const bg = this.baglantilar(p.id, Object.keys(K.mates)); if (bg.length) { e.append(el('h2', 'ara', T('ui.mt.baglanti2'))); e.append(this.bagListe(bg)); }
    const y = p.load_check; if (y && say(y.moment_n_m)) e.append(el('h2', 'ara', T('ui.mt.yc')), this.dl([[T('ui.mt.yc.moment'), nf(y.moment_n_m, 0) + ' N·m'], [T('ui.mt.yc.basinc'), `${nf(y.design_pressure_bar, 1)} + ${nf(y.equivalent_pressure_bar, 1)} bar`, T('ui.mt.yc.basincIp')], [T('ui.mt.yc.en'), T('ui.mt.yc.' + y.governing)], [T('ui.mt.yc.sf'), TF('ui.mt.yc.sfd', { s: nf(y.governing_sf, 2), g: nf(y.governing_required, 1) })]]), el('p', 'not1', T(y.ok ? 'ui.mt.yc.tamam' : 'ui.mt.yc.yok')));
    if (p.dims.length) { e.append(el('h2', 'ara', T('ui.mt.olculer'))); const u = el('ul', 'okl'); p.dims.forEach(d => { const li = el('li'), v = d.value, kn = var_('ui.mt.k.' + d.tag) ? T('ui.mt.k.' + d.tag) : d.tag; li.append(el('span', '', olcuAd(d.name)), el('b', '', (d.count ? d.count + ' × ' : '') + (typeof v === 'number' ? nf(v, Number.isInteger(v) ? 0 : 2) : String(v)) + (d.unit ? ' ' + (d.unit === 'deg' ? '°' : d.unit) : '')), el('small', '', kn)); li.title = d.source || ''; u.append(li); }); e.append(u); }
  }
  /* parçanın eşleşmeleri, karşı parçaya göre: kayıttaki tür, geçme ve boşluk */
  baglantilar(id, liste) {
    const M = this.tam.kayit.mates, g = new Map(); liste.forEach(i => { const e = M[i]; if (!e || (e.a !== id && e.b !== id)) return; const o = e.a === id ? e.b : e.a; if (!g.has(o)) g.set(o, []); g.get(o).push(e); });
    return [...g].map(([o, l]) => { const s = new Set(); l.forEach(e => { const f = e.fit; let t = T('ui.mt.e.' + e.kind); if (f && f.class) t = TF('ui.mt.e.gecme', { s: f.class, a: nf(f.min_diametral_clearance_mm, 3), b: nf(f.max_diametral_clearance_mm, 3) }); else if (f && f.input_required === 'bond_line_thickness_mm') t = T('ui.mt.e.yapisma'); s.add(t); }); return [parcaAd(this.tam.no.get(o).ad), [...s].join('; ')]; });
  }
  bagListe(l) { const u = el('ul', 'bagl'); l.forEach(([a, b]) => { const li = el('li'); li.append(el('b', '', a), el('span', '', b)); u.append(li); }); return u; }

  /* ---------- montaj adımları ---------- */
  montajAc() { this.c.secili = null; this.c.motor.sec(null); this.surler(false); this.mbar.hidden = false; this.sur.max = this.tam.kayit.sequence.steps.length - 1; this.tam.adimda = true; this.git(0); if (!sakin.matches) this.oynat('oyna'); }
  montajKapat() { this.dur(); this.gecis = null; this.surler(true); this.mbar.hidden = true; if (this.tam) { this.tam.adimda = false; this.tam.pt0 = 0; this.tam.parca.forEach(p => p.uye.forEach(u => { u.goster = true; })); this.tam.patlat(this.c.pt); } this.c.secili = null; if (this.tam) this.tam.sec(null); this.c.sigdir(1); this.c.agac(); this.c.sag(); this.c.ciz(); }
  surler(a) { $$('.alt3 .sur,.alt3 .cda', this.c.E).forEach(e => { e.hidden = !a; }); }
  oynat(k) { const n = this.tam.kayit.sequence.steps.length - 1; if (k === 'oyna') { if (this.oyn) return this.dur(); if (this.k >= n && this.f >= 1) this.git(0); this.oyn = true; $('[data-o=oyna]', this.mbar).innerHTML = simge('dur'); $('[data-o=oyna]', this.mbar).setAttribute('aria-label', T('ui.mt.o.dur')); if (!this.gecis) this.gecis = { t: this.f < 1 ? this.f : 1 }; this.c.ciz(); return; } this.dur(); this.git(k === 'bas' ? 0 : k === 'son' ? n : Math.max(0, Math.min(n, this.k + (k === 'ileri' ? 1 : -1))), k !== 'ileri'); }
  dur() { this.oyn = false; const b = $('[data-o=oyna]', this.mbar); if (b) { b.innerHTML = simge('oyna'); b.setAttribute('aria-label', T('ui.mt.o.oyna')); } }
  /* adıma git; hazir: hareketsiz, parça yerinde */
  git(k, hazir = false) { this.k = k; this.f = hazir || sakin.matches ? 1 : 0; this.gecis = this.f < 1 ? { t: 0 } : null; this.bekle = 0; this.sur.value = k; this.sur.style.setProperty('--o', (k / (+this.sur.max || 1) * 100) + '%'); $('output', this.mbar).textContent = `${k + 1} / ${+this.sur.max + 1}`; this.tam.adim(k, this.f); this.hedef = this.tam.adimSiniri(k, this.f >= 1); if (sakin.matches || !this.kad) { this.kad = this.hedef.slice(); this.kadraj(); } this.kadrajda = true; this.agacIsaret(); this.c.sag(); this.c.ciz(); }
  /* takılmamış parçalar ağaçta soluk */
  agacIsaret() { $$('.agac .pr1', this.c.E).forEach(r => { const p = this.tam.parca.find(q => q.ad === r.dataset.p); r.classList.toggle('bekler', !p.uye.some(u => u.goster)); r.classList.toggle('su', this.tam.oynayan.includes(p)); }); }
  kadraj() { const t = this.tam; [t.g0, t.g1, t.Rg] = this.kad; this.c.sigdir(1, 1); }
  /* her karede: adım ilerlemesi ve kadraj yumuşatması */
  kare(dt) {
    if (!this.montajda) { this.kadrajda = false; return; } if (this.kad && this.hedef) { const f = sakin.matches ? 1 : 1 - Math.exp(-dt / .28); let u = 0; this.kad = this.kad.map((v, i) => { const y = v + (this.hedef[i] - v) * f; u = Math.max(u, Math.abs(this.hedef[i] - y)); return y; }); this.kadrajda = u > .4; this.kadraj(); }
    const g = this.gecis; if (!g) { if (this.oyn) { this.bekle += dt; if (this.bekle > .55) this.sonraki(); } return; } g.t = Math.min(1, g.t + dt / this.sure()); this.f = g.t; this.tam.adim(this.k, g.t); if (g.t >= 1) { this.gecis = null; this.bekle = 0; if (!this.oyn) { this.hedef = this.tam.adimSiniri(this.k, true); this.kadrajda = true; } }
  }
  sure() { const s = this.tam.kayit.sequence.steps[this.k]; return s.appears ? .7 : /^(place_base|start_subassembly)$/.test(s.action) ? .35 : 1.15; }
  sonraki() { const n = this.tam.kayit.sequence.steps.length - 1; if (this.k >= n) { this.dur(); return; } this.git(this.k + 1); }
  cumle(s) { const ad = s.moves.map(h => this.tam.no.get(h.part)), a = s.action === 'insert' && ad[0].veri.seal ? 'place_seal' : s.action, ana = ad.reduce((x, y) => (y.veri.volume_mm3 || 0) > (x.veri.volume_mm3 || 0) ? y : x); return TF('ui.mt.a.' + a, { p: parcaAd((a === 'mount_subassembly' ? ana : ad[0]).ad) }); }
  adimPanel(e) {
    const K = this.tam.kayit, S = K.sequence.steps, s = S[this.k], id = s.moves.map(h => h.part); e.append(el('h2', '', TF('ui.mt.adimNo', { i: this.k + 1, n: S.length })), el('h3', '', this.cumle(s)));
    const sat = []; if (s.insert_direction) sat.push([T('ui.mt.yon'), T('ui.mt.y.' + ({ '-x': 'eksi', '+x': 'arti', radial_in: 'radyal', lateral_in: 'yan' }[s.insert_direction]))]); if (s.at_bench) sat.push([T('ui.mt.yer'), T('ui.mt.tezgah')]);
    s.moves.forEach(h => { const p = this.tam.no.get(h.part).veri, n = h.instances ? h.instances.length : p.count; sat.push([parcaAd(p.name), n > 1 ? `${n} ×` + (p.designation ? ' ' + kisaGos(p.designation) : '') : p.id]); }); e.append(this.dl(sat));
    const f = this.sikma(s); if (f) { const d = el('div', 'tork'); d.append(el('b', '', f.torque_nm != null ? nf(f.torque_nm, 1) + ' N·m' : T('ui.mt.torkYok')), el('span', '', f.torque_nm != null ? T('ui.mt.tork') : TF('ui.mt.torkGirdi', { ad: olcuAd(String(f.input_required).replace(/_nm$/, '')) })), el('span', 'sira', TF('ui.mt.sira', { l: f.cross_pattern.join(' – ') }))); e.append(d); }
    const ek = []; id.forEach(i => { const c = K.seals[i], p = this.tam.no.get(i).veri; if (c && say(c.squeeze_ratio)) ek.push([T('ui.mt.conta'), TF('ui.mt.contaSatir', { s: nf(c.squeeze_ratio * 100, 1), d: nf(c.gland_fill_ratio * 100, 1) })]); if (p.kind === 'weld_bead') { const l = p.dims.find(d => /^(weld_)?leg$/.test(d.name)); ek.push([T('ui.mt.kaynak'), (l ? TF('ui.mt.kaynakSatir', { v: nf(l.value, 1) }) + ' ' : '') + p.welds.map(w => parcaAd(this.tam.no.get(w).ad)).join(' + ')]); } const t = K.threads.find(q => q.nut === i); if (t) ek.push([T('ui.mt.dis'), TF('ui.mt.disSatir', { a: nf(t.grip_length_mm, 1), b: nf(t.protrusion_mm, 1) })]); }); if (ek.length) e.append(this.dl(ek));
    const bag = id.flatMap(i => this.baglantilar(i, s.mates_made)), tek = new Map(bag.map(b => [b.join('|'), b])); if (tek.size) { e.append(el('h2', 'ara', T('ui.mt.degen'))); e.append(this.bagListe([...tek.values()])); }
    e.append(el('h2', 'ara', T('ui.mt.butunAdimlar'))); const ol = el('ol', 'adl'); S.forEach((q, i) => { const li = el('li'), b = el('button', i === this.k ? 'a' : i < this.k ? 'gecti' : ''); b.type = 'button'; if (i === this.k) b.setAttribute('aria-current', 'step'); b.append(el('i', '', String(i + 1)), el('span', '', this.cumle(q))); b.onclick = () => { this.dur(); this.git(i); }; li.append(b); ol.append(li); }); e.append(ol); const akt = $('.a', ol); if (akt) { const y = akt.offsetTop - ol.offsetTop - ol.clientHeight / 2 + 16; ol.scrollTop = Math.max(0, y); }
    const sn = S[this.k + 1]; e.insertBefore(el('p', 'sonra', sn ? TF('ui.mt.sonraki', { a: this.cumle(sn) }) : T('ui.mt.bittiAdim')), $('.dl', e));
  }
  /* sıkma bilgisi: somunlu birleşimde tork somun adımındadır, değeri aynı birleşimin cıvata kaydından okunur */
  sikma(s) { const f = s.fastening, K = this.tam.kayit, id = s.moves.map(h => h.part); if (!f || s.action === 'insert_bolts' && K.threads.some(q => id.includes(q.fastener))) return null; const e = K.threads.find(q => id.includes(q.nut)), c = e && K.sequence.steps.find(q => q.fastening && q.moves[0].part === e.fastener); return f.torque_nm == null && c ? Object.assign({}, f, { torque_nm: c.fastening.torque_nm, input_required: c.fastening.input_required }) : f; }
  /* cıvata sıkma sırası: numaralar cıvataların üstünde (çakışan yazılmaz) */
  ust(iz, yon) {
    if (!this.montajda) return ''; const s = this.tam.kayit.sequence.steps[this.k], f = this.sikma(s); if (!f || this.f < 1) return ''; const h = s.moves[0], p = this.tam.no.get(h.part), l = [], dolu = []; f.cross_pattern.forEach((b, i) => { const u = p.uye[(h.instances ? h.instances[b - 1] : b) - 1], x = (u.kutu[0] + u.kutu[1]) / 2; if (Math.abs(yon.x) < .75 && u.yon[0] * -yon.y + u.yon[1] * -yon.z < .1) return; const q = iz(x, u.yz[0] + u.yon[0] * 9, u.yz[1] + u.yon[1] * 9); if (dolu.some(d => Math.abs(d[0] - q[0]) < 24 && Math.abs(d[1] - q[1]) < 22)) return; dolu.push(q); l.push(`<circle cx="${q[0].toFixed(1)}" cy="${q[1].toFixed(1)}" r="10.5" fill="#0c1215" stroke="#7fe9f8"/><text x="${q[0].toFixed(1)}" y="${(q[1] + 4.4).toFixed(1)}" text-anchor="middle" style="stroke:none">${i + 1}</text>`); }); return l.join('');
  }
  /* üstünde durulan parçanın adı */
  uzerinde(e) {
    if (!this.acik || e.buttons || this.oyn || e.pointerType === 'touch') { this.ipucu.hidden = true; return; } if (this.bk) return; this.bk = requestAnimationFrame(() => { this.bk = 0; const u = this.acik && this.c.isin(e), k = this.ipucu; if (!u) { k.hidden = true; return; } k.hidden = false; const r = this.c.t.getBoundingClientRect(), p = this.tam.parca.find(q => q.ad === u.ad); k.textContent = parcaAd(u.ad) + (p.veri.designation ? ' · ' + kisaGos(p.veri.designation) : ''); const x = e.clientX - r.left, y = e.clientY - r.top; k.style.left = Math.min(x + 14, r.width - k.offsetWidth - 8) + 'px'; k.style.top = Math.max(8, y - 34) + 'px'; });
  }
}
const KENDI = new Set();
const atik = q => q.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); });
