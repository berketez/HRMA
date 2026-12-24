/* Nozul gövdesi ve boğaz eki: tam motor montajının çizdiği ve tarttığı parçalar
   (yanıtta nozzle_geometry.nozzle_construction.drawn). Hibrit ve katı sonuç
   ekranı aynı satırları yazar; kayıt yoksa satır da yoktur. */
import { T, TF, nf, say } from './cekirdek.js';
export function nozulSatirlari(motor) {
  const g = (((motor || {}).nozzle_geometry || {}).nozzle_construction || {}).drawn; if (!g || !say(g.thickness_mm)) return [];
  const mm = v => nf(v, 2) + ' mm', ek = (g.insert || {}).thickness_mm;
  return [[T('ui.ng.govde'), g.governing_condition === 'seal_face' ? TF('ui.ng.contaVar', { v: nf(g.thickness_mm, 2) }) : mm(g.thickness_mm)],
    say(g.required_thickness_mm) && [T('ui.ng.gerek'), mm(g.required_thickness_mm)],
    say(g.safety_factor) && [T('ui.ng.emniyet'), TF('ui.ng.emniyetVar', { v: nf(g.safety_factor, 2), h: nf(g.safety_factor_target, 2) })],
    say(ek) && [T('ui.ng.ek'), mm(ek)]].filter(Boolean);
}
