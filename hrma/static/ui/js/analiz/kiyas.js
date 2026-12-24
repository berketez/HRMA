/* Analiz sayısının yanına motorun kendi sayısı: ikisi ayrı koşulun sonucuysa koşul adıyla yazılır.
   Değerler son hesabın yanıtından okunur (window.currentResults); alan yoksa not da yoktur. */
import { T, TF, nf, say } from '../cekirdek.js';
import { yol } from './kaynak.js';
const motor = () => { const y = window.currentResults || {}; return y.motor || y; };
/* CFD, oda gazını kuramsal sıcaklıkla (kuramsal c*) akıtır; motorun debisi yanma verimini ve boşaltma katsayısını da sayar */
export const debiNotu = () => { const m = motor(), v = [m.mdot_total, yol(m, 'mass_flow_ledger.throat_mass_flow_kg_s')].find(say), t = say(m.total_mass_flow) && say(v) && m.total_mass_flow > v * 1.0005; return say(v) ? TF(t ? 'ui.az.kiyas.debiBogaz' : 'ui.az.kiyas.debi', { v: nf(v, v < 10 ? 3 : 2) }) : T('ui.az.kiyas.verimsiz'); };
/* çıkış Mach'ı: motor ekranı katıda CEA'nın denge genleşmesini, ötekilerde tek boyutlu akışı yazar; CFD sabit γ ile çözer */
const katiMi = m => say(yol(m, 'thermochemistry.nozzle.exit_mach'));
export const machNotu = () => { const m = motor(), k = katiMi(m), v = [k ? yol(m, 'nozzle_design.performance.exit_mach') : null, yol(m, 'nozzle_flow_quasi1d.exit.mach'), yol(m, 'altitude_performance.0.exit_mach_number')].find(say); return say(v) ? TF(k ? 'ui.az.kiyas.machDenge' : 'ui.az.kiyas.mach', { v: nf(v, 2) }) : ''; };
/* ısıl çözüm geçicidir; motor ekranı hibritte kararlı rejimi, katıda gazın toparlanma sıcaklığını yazar */
export const bogazSicaklikNotu = () => { const m = motor(), h = yol(m, 'nozzle_material_analysis.throat_thermal.throat_wall_temperature_K'), k = yol(m, 'nozzle_design.performance.throat_recovery_temperature_k'); return say(h) ? TF('ui.az.kiyas.bogazT', { v: nf(h) }) : say(k) ? TF('ui.az.kiyas.bogazTust', { v: nf(k) }) : ''; };
/* vakum itkisi: motorunki yanma verimini ve nozul kayıplarını, açık çevrimli sıvıda türbin egzozunu da sayar */
export const itkiNotu = () => { const m = motor(), v = [m.thrust_vacuum, yol(m, 'thrust_altitude_analysis.vacuum_thrust')].find(say), t = yol(m, 'cycle_isp_accounting.applied') === true; return say(v) ? TF(t ? 'ui.az.kiyas.itkiTurbin' : 'ui.az.kiyas.itki', { v: v >= 1e4 ? nf(v / 1e3, 2) + ' kN' : nf(v) + ' N' }) : T('ui.az.kiyas.verimsiz'); };
/* köprü kamara (kasa) cidarını bütün boya uygular; CAD'in çizdiği nozul cidarı ayrıysa söylenir */
export const nozulCidarNotu = t => { const m = motor(), n = [yol(m, 'design_summary.masses.inert_breakdown.nozzle_basis.wall_thickness_mm'), yol(m, 'nozzle_geometry.wall_thickness')].find(say); return say(n) && say(t) && Math.abs(n - t) > .01 ? TF('ui.az.kiyas.cidar', { v: nf(n, 2) }) : ''; };
/* boğaz çapı: motorunki. Analiz ağının en dar kesiti boğaza düğüm koymadığı için biraz geniştir; ayrıysa ayrı satırda yazılır */
const bogazCapi = () => { const m = motor(), k = yol(m, 'motor_geometry.throat_diameter'); return say(m.throat_diameter_mm) ? m.throat_diameter_mm : say(k) ? k * 1e3 : null; };
export const bogazYazi = d => { const t = bogazCapi(); return `Ø${nf(t == null ? d : t, 2)} mm`; };
export const agBogazNotu = d => { const t = bogazCapi(); return t != null && say(d) && Math.abs(d - t) > .01 ? TF('ui.az.kiyas.agda', { v: nf(d, 2) }) : ''; };
/* çizilen nozul (tam motor montajı): metal gövde ve boğaz eki; kayıt yoksa not da yoktur */
const cizilenNozul = () => yol(motor(), 'nozzle_geometry.nozzle_construction.drawn') || {};
export const nozulParcaNotu = t => { const g = cizilenNozul(), ek = (g.insert || {}).thickness_mm; return say(t) && say(g.thickness_mm) && say(ek) ? TF('ui.az.isi.ngParca', { v: nf(t, 2), ek: nf(ek, 2), g: nf(g.thickness_mm, 2) }) : ''; };
export const nozulGerekNotu = () => { const g = cizilenNozul(); return say(g.required_thickness_mm) ? TF('ui.az.yap.ngGerek', { g: nf(g.required_thickness_mm, 2), s: nf(g.safety_factor, 2), h: nf(g.safety_factor_target, 2) }) : ''; };
export const birlestir = (...l) => l.filter(Boolean).join('; ');
