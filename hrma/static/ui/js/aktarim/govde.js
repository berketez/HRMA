/* Dışa aktarma isteklerinin gövdeleri.
   Girdi: /calculate* yanıtının kendisi (y). Çıktı: { uc, govde, ad, tur, mime }.
   Gövde eski sayfanın düğmesinin gönderdiğiyle bayt bayt aynıdır; bekçisi
   tests/ui/test_ui_aktarim.py (iki sayfayı gerçek tarayıcıda karşılaştırır).
   Hesaplanmayan alan gövdeye konmaz: sayı burada üretilmez. */
import { dil } from '../cekirdek.js';
import { sayfalar } from './excel.js';

const sonlu = v => typeof v === 'number' && isFinite(v) ? v : null;
const deger = id => { const e = document.getElementById(id); return e ? e.value : undefined; };
const gun = () => new Date().toISOString().split('T')[0];

/* ---------- motor adı: üç eski sayfanın kendi kuralı ---------- */
const HIBRIT_ADSIZ = 'HRMA_Motor', SIVI_AD = 'HRMA_LIQUID', KATI_AD = 'HRMA_SOLID';
export function hibritAdi(y) {
  const m = y.motor || {}, b = (m.design_summary && m.design_summary.title) || '';
  return m.motor_name || (b ? b.split(' - ')[0].trim() : '') || String(deger('motor_name') || '').trim() || HIBRIT_ADSIZ;
}
const hibritDosya = y => hibritAdi(y).replace(/[^\w.-]+/g, '_');
const katiAdi = y => (y.motor_geometry && y.motor_geometry.motor_name) || KATI_AD;

/* ---------- .eng için motor kaydı ---------- */
function katiEng(y) {
  const g = y.motor_geometry || {}, c = y.thrust_curve || {}, d = y.cad_design && y.cad_design.case_design && y.cad_design.case_design.outer_diameter, k = y.design_summary && y.design_summary.masses && y.design_summary.masses.dry_mass_kg;
  const o = {
    motor_name: 'HRMA-SOLID', total_impulse: y.total_impulse, thrust: y.average_thrust, burn_time: y.burn_time, isp: y.specific_impulse,
    propellant_mass_total: y.propellant_mass, chamber_pressure: y.chamber_pressure, motor_geometry: g,
    throat_diameter: g.throat_diameter, chamber_diameter: g.chamber_diameter, chamber_length: g.chamber_length, exit_diameter: g.exit_diameter
  };
  if (Number.isFinite(d)) o.case_outer_diameter = d / 1000;          /* mm → m */
  if (Number.isFinite(k)) o.dry_mass = k;
  if (Array.isArray(c.time) && Array.isArray(c.thrust) && c.time.length === c.thrust.length && c.time.length > 3) {
    o.thrust_curve = { time: c.time, thrust: c.thrust };
    if (c.basis) o.thrust_curve.basis = c.basis;
  }
  return o;
}
const siviEng = y => Object.assign({}, y, { motor_name: SIVI_AD });

/* ---------- PDF rapor ---------- */
function katiPdf(y) {
  const g = y.motor_geometry || {}, mm = v => sonlu(v) === null ? null : v * 1000;
  const o = { motor_name: deger('motor_name') || 'HRMA-SOLID', motor_type: 'solid', grain_type: deger('grain_type') };
  const a = {
    propellant_type: y.propellant_name || y.propellant_type, chamber_diameter: mm(g.chamber_diameter), chamber_length: mm(g.chamber_length),
    throat_diameter: sonlu(y.throat_diameter), exit_diameter: sonlu(y.exit_diameter), grain_density: sonlu(y.density), propellant_mass: sonlu(y.propellant_mass),
    expansion_ratio: sonlu(y.expansion_ratio), max_thrust: sonlu(y.max_thrust), thrust: sonlu(y.max_thrust), specific_impulse: sonlu(y.specific_impulse),
    burn_time: sonlu(y.burn_time), total_impulse: sonlu(y.total_impulse), chamber_pressure: sonlu(y.chamber_pressure), exit_velocity: sonlu(y.exit_velocity), mass_flow_rate: sonlu(y.mass_flow_rate)
  };
  Object.keys(a).forEach(k => { if (a[k] !== null && a[k] !== undefined && a[k] !== '') o[k] = a[k]; });
  return o;
}
const siviPdf = y => ({
  motor_name: SIVI_AD, motor_type: 'liquid', propellant_type: y.propellant_name,
  oxidizer_type: y.oxidizer_type || deger('oxidizer_type'), fuel_type: y.fuel_type || deger('fuel_type'),
  chamber_diameter: y.chamber_diameter, chamber_length: y.chamber_length,
  throat_diameter: y.throat_diameter != null ? y.throat_diameter * 1000 : undefined, exit_diameter: y.exit_diameter != null ? y.exit_diameter * 1000 : undefined,
  chamber_pressure: y.chamber_pressure, of_ratio: y.mixture_ratio, expansion_ratio: y.expansion_ratio
});
const pdfSayi = v => { const n = Number(v); return v !== undefined && v !== null && v !== '' && isFinite(n) ? n : null; };
/* tasarım ortamı deniz seviyesi değilse rapor o ortamın Isp'sini basar */
export const tasarimOrtami = y => { const d = y && y.design_ambient; return d && typeof d === 'object' && d.is_sea_level === false ? d : null; };
function siviSonuc(y) {
  const F = pdfSayi(y.thrust), t = pdfSayi(y.burn_time), a = Array.isArray(y.altitude_performance) ? y.altitude_performance : [];
  return Object.assign({}, y, {
    performance: Object.assign({
      thrust: F, specific_impulse: pdfSayi(tasarimOrtami(y) ? y.isp_design_ambient : y.isp_sea_level), chamber_pressure: pdfSayi(y.chamber_pressure),
      exit_velocity: a.length ? pdfSayi(a[0].exit_velocity) : null, mass_flow_rate: pdfSayi(y.total_mass_flow), burn_time: t,
      total_impulse: F !== null && t !== null ? F * t : null
    }, y.performance || {})
  });
}

/* dosya adında Türkçe harf ve boşluk kalmaz: "İrtifaya göre" → irtifaya_gore */
const duzAd = b => b.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ı/g, 'i').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');

/* ---------- istekler ---------- */
const ZIP = 'application/zip', PDF = 'application/pdf', XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', DXF = 'dxf', JSN = 'application/json';
/* geometri isteği: üç motorda aynı biçim, farklı kayıt ve ad */
/* Katının CAD gövdesi: geometri bloğu ve CAD planının okuduğu öbür alanlar. Yalnız geometri gidince (eski sayfa öyle
   yapıyor) astar ve yalıtım borusu dosyalara girmiyor, barut kütlesiz kalıyordu; ekrandaki plan bütün yanıttan kurulur. */
const katiCad = y => Object.assign({ motor_geometry: y.motor_geometry, cad_design: y.cad_design, nozzle_design: y.nozzle_design, propellant_type: y.propellant_type, density: y.density }, y.motor_geometry);
function geometri(tur, y, uc, ek) {
  if (tur === 'hibrit') return { uc, govde: Object.assign({ motor_data: y.motor, motor_name: deger('motor_name') || HIBRIT_ADSIZ, motor_type: 'hybrid' }, ek) };
  if (tur === 'kati') return { uc, govde: Object.assign({ motor_data: katiCad(y), motor_name: katiAdi(y), motor_type: 'solid' }, ek) };
  /* kanal sığma hükmü geometri bloğunda yoktur; gönderilmezse CAD iki katmanlı cidarı tek parça çizer (eski sayfayla aynı) */
  return { uc, govde: Object.assign({ motor_data: Object.assign({}, y.motor_geometry, { motor_name: SIVI_AD, cooling_system: y.cooling_system }), motor_name: SIVI_AD, motor_type: 'liquid' }, ek) };
}
const kok = (tur, y) => tur === 'hibrit' ? hibritDosya(y) : tur === 'kati' ? katiAdi(y) : SIVI_AD;

/* grafik belgesinin damgası için sonucun yalnız geçerlilik alanları */
function gecerlilikKaydi(y) {
  const o = {}, m = y.motor || {}, t = y.design_summary || m.design_summary;
  if (y.validity || m.validity) o.validity = y.validity || m.validity;
  if (t) o.design_summary = { status: t.status, numerical_validity: t.numerical_validity };
  return o;
}

export const ISTEK = {
  pdf(tur, y, { rapor }) {
    const uc = '/api/export-pdf/' + rapor;
    if (tur === 'hibrit') return { uc, mime: PDF, ad: `${hibritDosya(y)}_${rapor}_report.pdf`, govde: { lang: dil(), motor_data: Object.assign({}, y.motor, { motor_name: hibritAdi(y), motor_type: 'hybrid' }), analysis_results: y } };
    const k = tur === 'kati';
    const pr = new URLSearchParams(location.search).get('project');   /* kayıtlı projede kapakta ve dosya adında projenin adı durur */
    return { uc, mime: PDF, ad: `${pr ? duzAd(pr) : (k ? 'solid' : 'liquid') + '_motor'}_${rapor}_${Date.now()}.pdf`, govde: { lang: dil(), motor_data: Object.assign(k ? katiPdf(y) : siviPdf(y), pr ? { motor_name: pr } : {}), analysis_results: k ? y : siviSonuc(y), chart_source: 'server' } };   /* grafikleri sunucu aynı yanıttan kurar: hrma/export/report_charts.py */
  },
  excel(tur, y) { const ad = `${kok(tur, y)}_analysis_${gun()}.xlsx`; return { uc: '/api/export-xlsx', mime: XLSX, ad, govde: { filename: ad, sheets: sayfalar(tur, y) } }; },
  step: (tur, y) => Object.assign(geometri(tur, y, '/api/export-step'), { mime: ZIP, ad: kok(tur, y) + '_STEP_package.zip' }),
  /* katı ve sıvıda eski sayfanın ağ modeli veren tek düğmesi STEP + STL paketidir */
  stl(tur, y) {
    if (tur === 'hibrit') return Object.assign(geometri(tur, y, '/api/export-stl-zip'), { mime: ZIP, ad: hibritDosya(y) + '_STL_package.zip' });
    return { uc: tur === 'kati' ? '/export_solid_motor_cad' : '/export_liquid_cad', govde: { results: y }, mime: ZIP, ad: tur === 'kati' ? 'HRMA_SOLID_CAD.zip' : `liquid_engine_cad_${Date.now()}.zip` };
  },
  tank: (tur, y) => ({ uc: '/export_tank_cad', govde: { tank_data: y.propellant_tanks }, mime: ZIP, ad: `propellant_tanks_cad_${Date.now()}.zip` }),
  dxf: (tur, y) => Object.assign(geometri(tur, y, '/api/export-dxf', { lang: dil() }), { mime: DXF, ad: kok(tur, y) + '_profile.dxf' }),
  cizim(tur, y) {
    if (tur === 'kati') return { uc: '/api/export-drawings-pdf', govde: { motor_data: katiCad(y), lang: dil() }, mime: PDF, ad: 'HRMA_SOLID_technical_drawings.pdf' };
    return Object.assign(geometri(tur, y, '/api/export-drawings-pdf', { lang: dil() }), { mime: PDF, ad: kok(tur, y) + '_technical_drawings.pdf' });
  },
  /* .eng metni JSON içinde döner; dosya adını sunucu verir */
  eng(tur, y) {
    if (tur === 'hibrit') return { uc: '/api/export-openrocket', govde: { motor_data: y.motor, motor_name: deger('motor_name') || HIBRIT_ADSIZ }, mime: JSN, icerik: 'eng_file_content', adAlani: 'download_filename', ad: hibritDosya(y) + '.eng' };
    return { uc: '/api/export-eng', govde: { motor_data: tur === 'kati' ? katiEng(y) : siviEng(y) }, mime: JSN, icerik: 'content', adAlani: 'filename', ad: tur === 'kati' ? 'HRMA-SOLID.eng' : SIVI_AD + '.eng' };
  },
  paket: (tur, y) => Object.assign(geometri(tur, y, '/api/export-complete-zip', Object.assign({ lang: dil() }, tur === 'hibrit' ? {} : { eng_motor_data: tur === 'kati' ? katiEng(y) : siviEng(y) })), { mime: ZIP, manifest: true, ad: kok(tur, y) + '_complete_package.zip' }),
  grafik: (tur, y, { grafik, baslik }) => ({ uc: '/api/export-chart-pdf', govde: { lang: dil(), motor_result: gecerlilikKaydi(y), chart_data: grafik, chart_title: baslik, motor_name: tur === 'hibrit' ? hibritAdi(y) : tur === 'kati' ? katiAdi(y) : SIVI_AD }, mime: PDF, ad: `${kok(tur, y)}_${duzAd(baslik)}.pdf` })
};
