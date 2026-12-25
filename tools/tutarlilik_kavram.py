"""Analiz kartlarının kavram listesi (V310/T13); motor ekranı listesine ektir.

``tools/tutarlilik/kavram.py`` motorun kendi ekranlarını kapsar. Buradaki her
kavram analiz kartında görünen bir addır ve beklenen değeri MOTORUN yanıtından
okunur: kart, motorun sayısını ya kendi satırında ya da "motorda …" notunda
aynı basamakta yazmalıdır. Kartın kendi hesabı (3B debi, tepe gerilme) motorun
sayısı değildir, listeye girmez; onun yanındaki motor notu girer.

``GIRDI``: kartın sunucuya gönderdiği gövdedeki alan ↔ motorun yayımladığı
değer. ``kiyasla(o)``: ``tools/tutarlilik/kiyas.py`` kuralı, iki liste birden.
"""
from tools.tutarlilik import kiyas
from tools.tutarlilik.kavram import A, BAR, K, LISTE, MM, ilk, yol

M = 'motor.'
R_U = 8314.462618          # J/(kmol·K), CODATA 2018 (panels/cfd_panel.js ile aynı)
DEBI = 'Debi|Mass flow'
CIKIS = 'Çıkışta Mach, kesit ortalaması|Exit Mach, section average'


def BOS(r):                # motor bu sayıyı yayımlamıyor
    return None


def _bol(r, y):
    v = yol(r, y)
    return R_U / v if v else None


def kip(yol_, ad):
    """Motorun silindir kip tablosundan (düz oda) bir kipin frekansı [Hz]."""
    return lambda r: next((q['frequency_hz'] for q in yol(r, yol_) or []
                           if q.get('label') == ad), None)


def ortak(cikis_cap, mach, debi, vakum, sf, akma, bogaz_T, kipler):
    """Üç motorda da bulunan kartların kavramları (akış, FEA, kararlılık)."""
    akis, sfad = r'^analiz/(cfd|akis3b)', 'Emniyet katsayısı, yerel gerilme|Safety factor, local stress'
    return [
        K('an_cikis_cap', 'm', cikis_cap, 'Çıkış', 'Exit', 'cizim', r'^analiz/(cfd|isil)$'),
        K('an_debi', 'kg/s', debi, DEBI, DEBI, 'alt', akis),
        K('an_mach', None, mach, CIKIS, CIKIS, 'alt', akis),
        K('an_vakum', 'N', vakum, 'Vakum itkisi', 'Vacuum thrust', 'alt', '^analiz/akis3b'),
        K('an_sf', None, sf, sfad, sfad, 'alt', '^analiz/yapisal$'),
        K('an_akma', 'Pa', akma, 'Akma dayanımı', 'Yield strength', 'dl', '^analiz/yapisal$'),
        K('an_bogaz_T', 'K', bogaz_T, 'Tepe cidar sıcaklığı', 'Peak wall temperature', 'alt', '^analiz/isil$'),
    ] + [K('an_kip_' + a, 'Hz', kip(kipler, a), r'%s \| Silindir, Hz' % a,
           r'%s \| Cylinder, Hz' % a, 'tablo', r'^analiz/kararlilik') for a in ('1L', '1T', '2T')]


_C = M + 'structural_analysis.chamber_analysis.'
HIBRIT = ortak(
    A(M + 'exit_diameter'), A(M + 'nozzle_flow_quasi1d.exit.mach'),
    A(M + 'mdot_total'), A(M + 'thrust_altitude_analysis.vacuum_thrust'),
    A(_C + 'hoop_safety_factor'), A(_C + 'yield_strength_used_MPa', 1e6),
    A(M + 'nozzle_material_analysis.throat_thermal.throat_wall_temperature_K'),
    M + 'acoustic_modes.modes') + [
    # belirsizlik kartının tasarım noktası motorun kendisidir
    K('an_bel_isp', 's', A(M + 'isp'), 'Tasarım değeri', 'Design value', 'dl', '^analiz/belirsizlik$'),
]
_K = 'structural_analysis.case_analysis.'
KATI = ortak(
    A('exit_diameter', MM), A('nozzle_design.performance.exit_mach'),
    BOS, BOS, A(_K + 'safety_factor'), A(_K + 'yield_strength_mpa', 1e6),
    A('nozzle_design.performance.throat_recovery_temperature_k'),
    'acoustic_modes.modes') + [
    # taramanın taban noktası motorun kendisidir ("bu motor")
    K('an_tar_impuls', 'Ns', A('total_impulse'), 'Toplam itki', 'Total impulse', 'dl', '^analiz/tarama$'),
    K('an_tar_tepe', 'Pa', A('throat_sizing.peak_chamber_pressure_bar', BAR), 'Tepe basınç', 'Peak pressure', 'dl', '^analiz/tarama$'),
    K('an_tar_sf', None, A(_K + 'safety_factor'), 'Kasa emniyeti', 'Case safety factor', 'dl', '^analiz/tarama$'),
]
_L = 'structural_analysis.chamber_structure.wall_layers.0.'
_P = 'detailed_feed_system.turbopump_analysis.'
_CH = 'combustion_analysis.stability_analysis.'
TP = '^analiz/turbopompa$'


def _tp(kimlik, boyut, alan, tr, en, k=1.0):
    """Turbopompa kartının iki sütunu: yakıt ve oksitleyici pompası."""
    return [K('an_%s_%s' % (kimlik, a), boyut, A(_P + '%s_pump.%s' % (b, alan), k),
              r'%s \| %s pompası' % (tr, c), r'%s \| %s pump' % (en, d), 'tablo', TP)
            for a, b, c, d in (('yak', 'fuel', 'Yakıt', 'Fuel'),
                               ('oks', 'oxidizer', 'Oksitleyici', 'Oxidizer'))]


SIVI = ortak(
    A('exit_diameter_mm', MM), A('altitude_performance.0.exit_mach_number'),
    A('mass_flow_ledger.throat_mass_flow_kg_s'), A('thrust_vacuum'),
    A(_L + 'safety_factor'), A(_L + 'yield_at_temperature_MPa', 1e6), BOS,
    _CH + 'acoustic_modes.modes') + [
    K('an_chug', 'Hz', A(_CH + 'chug_loop.frequency_hz'), r'Besleme hattı ve oda \(chug\) \| Frekans', r'Feed line and chamber \(chug\) \| Frequency', 'tablo', '^analiz/kararlilik$'),
    K('an_dp_oran', None, A(_CH + 'chug_loop.dp_ratio_j'), r'Enjektör basınç düşümü / oda basıncı \| Değer', r'Injector pressure drop / chamber pressure \| Value', 'tablo', '^analiz/kararlilik$'),
    *_tp('devir', 'rpm', 'rotational_speed', 'Motorun yayımladığı devir', 'Speed published by the engine'),
    *_tp('cark', 'm', 'impeller_diameter', 'Çark çapı', 'Impeller diameter'),
    *_tp('npsh', 'm', 'npsh_available', 'Mevcut NPSH', 'NPSH available'),
    *_tp('npshg', 'm', 'npsh_required', 'Gereken NPSH', 'NPSH required'),
    K('an_turbin_kademe', None, A(_P + 'turbine.stage_count'), r'Kademe \| Motor sonucu', r'Stages \| Engine result', 'tablo', TP),
    K('an_turbin_kanat', 'm/s', A(_P + 'turbine.blade_tip_speed'), r'Kanat hızı \| Motor sonucu', r'Blade speed \| Engine result', 'tablo', TP),
    K('an_turbin_guc', 'W', A(_P + 'turbine.power_output', 1e3), r'Güç \| Motor sonucu', r'Power \| Engine result', 'tablo', TP),
    K('an_turbin_devir', 'rpm', A(_P + 'turbine.rotational_speed'), r'Mil devri \| Motor sonucu', r'Shaft speed \| Engine result', 'tablo', TP),
    K('an_kanal_hedef', None, A(_L + 'safety_factor_target'), 'Basınca dayanım, emniyet', 'Pressure strength, safety factor', 'alt', '^analiz/gerilme3b:channel$'),
]
EK = {'hybrid': HIBRIT, 'solid': KATI, 'liquid': SIVI}
#: İstek gövdesi alanı -> motorun yayımladığı değer (SI)
GAZ = {
    'P0_Pa': ilk(A(M + 'nozzle_flow_quasi1d.inputs.P0_Pa'),
                 A('nozzle_flow_quasi1d.inputs.P0_Pa'), A('chamber_pressure', BAR)),
    'T0_K': ilk(A(M + 'chamber_temperature'), A('chamber_temperature')),
    'gamma': ilk(A(M + 'gamma'), A('gamma')),
    'R_J_per_kgK': ilk(A(M + 'nozzle_flow_quasi1d.inputs.R_J_kgK'),
                       A('nozzle_flow_quasi1d.inputs.R_J_kgK'),
                       lambda r: _bol(r, 'molecular_weight'))}


def kiyasla(o, liste=None):
    """Motor listesi + analiz listesi; ``liste`` verilirse yalnız o."""
    eski = kiyas.LISTE
    t = o['motor']
    kiyas.LISTE = {t: list(liste if liste is not None else LISTE[t] + EK[t])}
    try:
        return kiyas.kiyasla(o)
    finally:
        kiyas.LISTE = eski
