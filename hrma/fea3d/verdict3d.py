"""3B FEA hüküm satırları — "doğrulanmamış sayı hüküm üretmez" (§27-9).

ÖH V308 FEA3D-F2A kalem 4–5 (B1 §2.1 V1–V7; plan v3_1_v3_2 satır 87).
Uç, sahne ve ekran YOKTUR; F5'e kadar hiçbir alan yayımlanmaz.

HÜKÜM SATIRI (``VerdictRow3D``)
------------------------------
büyüklük · değer · birim · izin verilen değer + kaynağı (materials_db akma
dayanımı / kullanıcının hedef SF'si — yeni sabit YOK) · kazanılmış SF ·
değerlendirme yöntemi + ayrıntısı · gerilme noktası türü (Gauss / düğüm /
eleman içi; ayrı tutulur) · vaka sınıfının doğrulama merdiveni · GCI ·
durum ``verdict`` ya da ``no_verdict`` + adlı neden.

KAPILAR (sıra sabit; ilk kapanan kapı nedeni verir)
--------------------------------------------------
1. ``raw_peak_von_mises``: ham tepe vM (Gauss ya da düğüm) ile hüküm
   VERİLMEZ (§27-9). Ham tepe yalnız bilgi satırıdır.
2. ``evaluation_info_only``: hüküm veren yöntem ``VERDICT_EVALUATION_METHOD``
   (SCL doğrusallaştırması; seçim ölçümle, RAPOR §C). Hacim ortalaması
   bilgi sütunudur.
3. ``unvalidated_case_class``: vaka sınıfının gerekli V basamaklarından
   biri ``passed`` değilse.
4. ``singular_or_unconverged``: değerin ağ merdiveni gci3d kapısından
   (``converged_asymptotic``) geçmediyse — tekillik ya da yakınsamama.
   ``gci_value_mismatch``: merdivenin en ince değeri satırın değeri değilse
   (başka büyüklüğün ya da kaba seviyenin GCI'sı hüküm açamaz).
5. ``allowable_unavailable``: malzeme kaydı / hedef SF / sıcaklık beyanı
   eksik ya da sıcaklık düşümü bu katmana bağlı değilse (fail-closed).
Hepsi açıksa hüküm: kazanılmış SF, değerin GCI üst sınırında
(σ·(1 + GCI_fine21)) hesaplanır (GCI Roache'un hata bandıdır; hüküm bandın
emniyetsiz ucunda verilmez — RAPOR'da bildirim). PASS/FAIL sözcükleri ve
kayan nokta payı ``structural_analysis.safety_factor_target_earned``'dan
(tek tanım).

DEĞERLENDİRME YÖNTEMLERİ
------------------------
(a) ``scl_linearization`` — gerilme sınıflandırma hattı (SCL) boyunca
    doğrusallaştırma: membran σ_m = (1/t)∫σ dx, eğilme σ_b =
    (6/t²)∫σ (t/2 − x) dx (ASME BPVC VIII-2 Bölüm 5, Ek 5-A yaklaşımı —
    **sayfa doğrulanmadı**). Gerilme, hat noktalarında ELEMAN İÇİ değerdir
    (σ = D·B(ξ)·u_e; geri kazanım YOK — SPR köşe kusurundan bağımsız, RAPOR
    §A.2b); nokta birden çok elemanın sınırındaysa o elemanların
    ortalaması alınır (sayım beyan edilir). Eğilme, SCL'ye dik düzlemin üç
    bileşenine (σ_t1t1, σ_t2t2, τ_t1t2) uygulanır; σ_nn ve enine kaymalar
    yalnız membrandır. Beyanlı sapma: Ek 5-A yalnız normal bileşenleri
    önerir; τ_t1t2 eğilmesi tensörel tutarlılık için alınır (sonuç t1/t2
    seçiminden bağımsız). Eşdeğer gerilme von Mises.
(b) ``volume_average`` — beyanlı küre içindeki Gauss noktalarında hacim
    ağırlıklı vM ortalaması. Küre yarıçapı ÇAĞIRANIN beyanıdır (kaynaksız
    varsayılan yok).
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       b_matrices, elasticity_matrix,
                                       element_dof_map, jacobians,
                                       shape_functions, von_mises)
from hrma.fea3d.gci3d import GATE_OPEN_STATUS

__all__ = [
    'VERDICT', 'NO_VERDICT', 'NO_VERDICT_REASONS', 'EVALUATION_METHODS',
    'VERDICT_EVALUATION_METHOD', 'STRESS_POINTS', 'VALIDATION_LADDER',
    'CASE_CLASSES', 'SCL_SEGMENTS', 'SCL_GAUSS_PER_SEGMENT',
    'COMBINATION_RULES', 'COMBINATION_RULE', 'Verdict3DError',
    'VerdictRow3D', 'case_class_validation', 'allowable_from_materials_db',
    'linearize_scl', 'volume_average_von_mises', 'raw_peak_rows',
    'build_verdict_row', 'combine_with_closed_form',
]

VERDICT = 'verdict'
NO_VERDICT = 'no_verdict'
NO_VERDICT_REASONS = ('raw_peak_von_mises', 'evaluation_info_only',
                      'unvalidated_case_class', 'singular_or_unconverged',
                      'gci_value_mismatch', 'allowable_unavailable')
EVALUATION_METHODS = ('scl_linearization', 'volume_average', 'raw_peak')
#: Hüküm veren TEK yöntem (ölçümle seçildi — RAPOR §C).
VERDICT_EVALUATION_METHOD = 'scl_linearization'
STRESS_POINTS = ('gauss', 'node_spr', 'node_average', 'element_interior')

#: V merdiveni (B1 §2.1 tablosu). ``passed`` dışındaki durum hüküm açmaz.
VALIDATION_LADDER = {
    'V1': {'case': 'Lamé kalın silindir (C3D10 ⟷ analitik)',
           'status': 'passed',
           'evidence': 'tests/fea3d/test_v1_lame.py',
           'report': 'docs/scofield/raw/OH/V308/fea3d/RAPOR.md §1'},
    'V2': {'case': 'NAFEMS LE10 kalın plaka', 'status': 'passed',
           'evidence': 'tests/fea3d/test_nafems_le10.py',
           'report': 'docs/scofield/raw/OH/V308/fea3d-f2a/RAPOR.md §A.1'},
    'V3': {'case': 'NAFEMS LE1 eliptik membran', 'status': 'passed',
           'evidence': 'tests/fea3d/test_nafems_le1.py',
           'report': 'docs/scofield/raw/OH/V308/fea3d-f2a/RAPOR.md §A.2b',
           'note': ('2. ön kayıt (ortalama geri kazanım); 1. kayıt SPR '
                    'köşe kusuruyla tutmadı — DEVİR')},
    'V4': {'case': 'sektör ⟷ tam halka (flanş)', 'status': 'partial',
           'note': ('çevrimsel 30/45/90° sektörler Lamé\'de 3e-13 eşit '
                    '(V308 FEA3D §4); tam halka ve flanş ağı yok (F1c)')},
    'V5': {'case': 'cıvata ön yükü yük paylaşımı', 'status': 'passed',
           'evidence': 'tests/fea3d/test_temas.py',
           'report': 'docs/scofield/raw/OH/V308/fea3d-f1b2/RAPOR.md §4',
           'note': 'kutu vakası; VDI 2230 sayfası doğrulanmadı'},
    'V6': {'case': '3B ⟷ 2B eksenel simetrik aynı cidar',
           'status': 'not_run'},
}
#: Vaka sınıfı → gerekli V basamakları. V7 (GCI) her satırda ayrıca
#: kapıdır (``singular_or_unconverged``).
CASE_CLASSES = {
    'pressure_wall_no_hole': ('V1',),
    'thick_plate_bending': ('V2',),
    'membrane_stress_concentration': ('V3',),
    'flange_bolt_sector': ('V1', 'V4', 'V5', 'V6'),
}
#: SCL sayısal integrasyonu: eşit alt parça × parça başına Gauss–Legendre
#: noktası. Fizik değil, quadratür parametresi; yakınsaması testte.
SCL_SEGMENTS = 40
SCL_GAUSS_PER_SEGMENT = 4
#: Nokta bulmada eleman sınır kutusu genişletmesi (kutu boyuna oranla; eğri
#: kenarlı tet10 düğüm kutusunun dışına taşabilir) ve doğal koordinat
#: içerik payı. Arama parametresi, fizik değil.
_KUTU_PAYI = 0.05
_ICERIK_PAYI = 1e-9
_NEWTON_MAX = 30
_NEWTON_TOL = 1e-13

#: Hüküm birleştirme (3B yerel SF ⟷ kapalı form UG-34 / bolted_joint SF).
#: B1 §7 soru 3 — Berke'nin kararı; bu kart kural SEÇMEZ.
COMBINATION_RULES = ('a_local_3d_governs', 'b_minimum_sf',
                     'c_closed_form_governs')
COMBINATION_RULE = None


class Verdict3DError(ValueError):
    """Hüküm katmanı girdisi biçim olarak geçersiz."""


@dataclass(frozen=True)
class VerdictRow3D:
    quantity: str
    value: Optional[float]
    unit: str
    evaluation_method: str
    stress_point: str
    case_class: str
    status: str
    reason: Optional[str]
    reason_detail: Optional[str] = None
    allowable: Optional[float] = None
    allowable_source: Optional[dict] = None
    safety_factor: Optional[float] = None
    safety_factor_at_gci_bound: Optional[float] = None
    verdict: Optional[str] = None
    validation: Optional[dict] = None
    gci: Optional[dict] = None
    evaluation_detail: dict = field(default_factory=dict)

    def to_dict(self):
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


# ---------------------------------------------------------------------------
# Doğrulama merdiveni ve izin verilen değer
# ---------------------------------------------------------------------------
def case_class_validation(case_class):
    """(geçerli mi, ayrıntı). Bilinmeyen sınıf doğrulanmamıştır."""
    gerekli = CASE_CLASSES.get(case_class)
    if gerekli is None:
        return False, {'case_class': case_class, 'required': None,
                       'missing': ['bilinmeyen vaka sınıfı']}
    eksik = [v for v in gerekli
             if VALIDATION_LADDER.get(v, {}).get('status') != 'passed']
    return not eksik, {'case_class': case_class, 'required': list(gerekli),
                       'rungs': {v: VALIDATION_LADDER[v] for v in gerekli},
                       'missing': eksik}


def _sonlu_pozitif(x):
    if isinstance(x, bool) or not isinstance(x, numbers.Real):
        return None
    x = float(x)
    return x if (math.isfinite(x) and x > 0.0) else None


def allowable_from_materials_db(material, design_safety_factor_target,
                                temperature_K):
    """İzin verilen gerilme = materials_db akma dayanımı / hedef SF.

    Dönüş ``(sözlük, None)`` ya da ``(None, neden)``. Akma dayanımı oda
    sıcaklığı değeridir; kaydın düşüm eğrisinin 1,0 noktası (20 °C) dışındaki
    sıcaklıkta düşüm bu katmana BAĞLI DEĞİLDİR (``structural_analysis``
    ``_derate_strength`` özel yöntem; DEVİR) → fail-closed ret.
    """
    from hrma.data import materials_db
    try:
        rec, anahtar = materials_db.get_material_safe(material)
    except KeyError as exc:
        return None, f'malzeme kaydı yok: {exc}'
    akma = _sonlu_pozitif(rec.get('yield_strength'))
    if akma is None:
        return None, 'kayıtta sonlu pozitif yield_strength yok'
    sf = _sonlu_pozitif(design_safety_factor_target)
    if sf is None:
        return None, 'hedef SF (design_safety_factor_target) verilmedi'
    T = _sonlu_pozitif(temperature_K)
    if T is None:
        return None, 'parça sıcaklığı (temperature_K) beyan edilmedi'
    egri = rec.get('derating_curve') or {}
    ref_C = [float(k) for k, v in egri.items() if float(v) == 1.0]
    if not ref_C or abs((T - 273.15) - min(ref_C)) > 1e-9:
        return None, ('sıcaklık düşümü 3B hüküm katmanına bağlı değil: '
                      f'akma {min(ref_C) if ref_C else "?"} °C değeri; '
                      f'beyan edilen {T - 273.15:.2f} °C (DEVİR)')
    return {'material': anahtar, 'yield_strength_Pa': akma,
            'materials_db_source': rec.get('source'),
            'yield_strength_mode': materials_db.strength_mode_declaration(
                anahtar),
            'design_safety_factor_target': sf, 'temperature_K': T,
            'allowable_Pa': akma / sf,
            'formula': 'yield_strength / design_safety_factor_target'}, None


# ---------------------------------------------------------------------------
# Nokta bulma ve eleman içi gerilme
# ---------------------------------------------------------------------------
def _D_listesi(model):
    anahtar, idx = model.element_materials()
    D = np.stack([elasticity_matrix(model.materials[k].E,
                                    model.materials[k].nu) for k in anahtar])
    return D, idx


def _bul(model, p):
    """p noktasını içeren (eleman, ξ) çiftleri (sınırdaysa birden çok)."""
    X = model.nodes[model.elements]                       # (E, 10, 3)
    lo = X.min(axis=1)
    hi = X.max(axis=1)
    pay = _KUTU_PAYI * (hi - lo).max(axis=1, keepdims=True)
    aday = np.nonzero(np.all((p >= lo - pay) & (p <= hi + pay), axis=1))[0]
    bulunan = []
    for e in aday:
        Xe = X[e]
        K = Xe[1:4] - Xe[0]
        try:
            xi = np.linalg.solve(K.T, p - Xe[0])
        except np.linalg.LinAlgError:
            continue
        for _ in range(_NEWTON_MAX):
            N, dN = shape_functions(xi)
            r = p - N[0] @ Xe
            J = Xe.T @ dN[0]
            dxi = np.linalg.solve(J, r)
            xi = xi + dxi
            if np.max(np.abs(dxi)) < _NEWTON_TOL:
                break
        L = np.r_[1.0 - xi.sum(), xi]
        if np.all(L >= -_ICERIK_PAYI):
            bulunan.append((int(e), xi.copy()))
    return bulunan


def _eleman_ici_gerilme(model, u, D, idx, e, xi):
    _, dN = shape_functions(xi)
    Xe = model.nodes[model.elements[e]][None]
    B, _, _ = b_matrices(Xe, dN[0])
    ue = np.asarray(u, dtype=float).reshape(-1)[
        element_dof_map(model.elements[e][None])[0]]
    return D[idx[e]] @ (B[0] @ ue)


def _voigt_tensor(s):
    return np.array([[s[0], s[3], s[4]], [s[3], s[1], s[5]],
                     [s[4], s[5], s[2]]])


def _tensor_voigt(T):
    return np.array([T[0, 0], T[1, 1], T[2, 2], T[0, 1], T[0, 2], T[1, 2]])


def linearize_scl(model, displacement, p_start, p_end,
                  segments=SCL_SEGMENTS, gauss=SCL_GAUSS_PER_SEGMENT):
    """SCL doğrusallaştırması (yöntem (a)); sözlük döner.

    ``p_start`` → ``p_end`` doğrusu kalınlık doğrultusudur (t = uzunluk).
    Bir nokta ağ dışındaysa ``Verdict3DError`` (sessiz atlama yok).
    """
    p0 = np.asarray(p_start, dtype=float).reshape(3)
    p1 = np.asarray(p_end, dtype=float).reshape(3)
    if not (np.all(np.isfinite(p0)) and np.all(np.isfinite(p1))):
        raise Verdict3DError('SCL uçları sonlu olmalı')
    t = float(np.linalg.norm(p1 - p0))
    if not t > 0.0:
        raise Verdict3DError('SCL uzunluğu > 0 olmalı')
    n = (p1 - p0) / t
    yard = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else \
        np.array([0.0, 1.0, 0.0])
    t1 = np.cross(n, yard)
    t1 /= np.linalg.norm(t1)
    t2 = np.cross(n, t1)
    R = np.stack([n, t1, t2])                     # satırlar yerel eksenler
    gx, gw = np.polynomial.legendre.leggauss(int(gauss))
    sinir = np.linspace(0.0, t, int(segments) + 1)
    D, idx = _D_listesi(model)
    xs, ws, sig, paylasilan = [], [], [], 0
    for a, b in zip(sinir[:-1], sinir[1:]):
        for x_, w_ in zip(gx, gw):
            x = 0.5 * (a + b) + 0.5 * (b - a) * x_
            bulunan = _bul(model, p0 + x * n)
            if not bulunan:
                raise Verdict3DError(f'SCL noktası ağ dışında: x = {x:.6g} m')
            paylasilan += len(bulunan) > 1
            s = np.mean([_eleman_ici_gerilme(model, displacement, D, idx, e,
                                             xi) for e, xi in bulunan], axis=0)
            yerel = R @ _voigt_tensor(s) @ R.T
            xs.append(x)
            ws.append(0.5 * (b - a) * w_)
            sig.append(yerel)
    xs = np.array(xs)
    ws = np.array(ws)
    sig = np.array(sig)                           # (P, 3, 3) yerel
    mem = np.einsum('p,pij->ij', ws, sig) / t
    egilme_tam = np.einsum('p,pij->ij', ws * (0.5 * t - xs), sig) * 6.0 / t**2
    maske = np.zeros((3, 3))
    maske[1:, 1:] = 1.0                           # t1t1, t2t2, t1t2
    egilme = egilme_tam * maske
    vm = lambda T: float(von_mises(_tensor_voigt(T)))     # noqa: E731
    vm_bas = vm(mem + egilme)                     # x = 0 ucu
    vm_son = vm(mem - egilme)                     # x = t ucu
    glob = lambda T: _tensor_voigt(R.T @ T @ R).tolist()  # noqa: E731
    return {
        'method': 'scl_linearization', 'stress_point': 'element_interior',
        'p_start': p0.tolist(), 'p_end': p1.tolist(), 'thickness_m': t,
        'local_axes': {'n': n.tolist(), 't1': t1.tolist(), 't2': t2.tolist()},
        'membrane_local': mem.tolist(), 'bending_local': egilme.tolist(),
        'membrane_global_voigt': glob(mem),
        'bending_global_voigt': glob(egilme),
        'vm_membrane': vm(mem), 'vm_membrane_bending_start': vm_bas,
        'vm_membrane_bending_end': vm_son,
        'vm_membrane_bending_max': max(vm_bas, vm_son),
        'n_points': int(xs.size), 'n_points_shared_by_elements': paylasilan,
        'quadrature': {'segments': int(segments), 'gauss': int(gauss)},
        'basis': ('ASME BPVC VIII-2 Part 5 Annex 5-A stress linearization '
                  '(page not verified); bending on the three components '
                  'normal to the SCL (declared deviation: in-plane shear '
                  'included)'),
    }


def volume_average_von_mises(model, field3d, center, radius):
    """Beyanlı kürede Gauss noktası vM'sinin hacim ağırlıklı ortalaması (b)."""
    c = np.asarray(center, dtype=float).reshape(3)
    R = _sonlu_pozitif(radius)
    if R is None or not np.all(np.isfinite(c)):
        raise Verdict3DError('küre merkezi sonlu, yarıçap > 0 olmalı')
    X = model.nodes[model.elements]
    _, dN = shape_functions(GAUSS4_POINTS)
    w = np.empty((X.shape[0], 4))
    for g in range(4):
        w[:, g] = GAUSS4_WEIGHTS[g] * jacobians(X, dN[g])[1]
    icinde = np.linalg.norm(field3d.gauss_xyz - c, axis=2) <= R
    if not np.any(icinde):
        raise Verdict3DError('kürede Gauss noktası yok — ortalama tanımsız')
    V = float(w[icinde].sum())
    return {'method': 'volume_average', 'stress_point': 'gauss',
            'center': c.tolist(), 'radius_m': R,
            'n_gauss_points': int(icinde.sum()), 'volume_m3': V,
            'vm_average': float((w * field3d.von_mises_gauss)[icinde].sum()
                                / V)}


# ---------------------------------------------------------------------------
# Satırlar
# ---------------------------------------------------------------------------
def raw_peak_rows(field3d, case_class):
    """Gauss ve düğüm ham tepe vM — AYRI iki BİLGİ satırı (hüküm yok)."""
    satirlar = []
    for nokta, dizi in (('gauss', field3d.von_mises_gauss),
                        ('node_' + field3d.meta.get('method', 'spr'),
                         field3d.von_mises_nodal)):
        satirlar.append(VerdictRow3D(
            quantity=f'raw_peak_von_mises_{nokta}', value=float(np.max(dizi)),
            unit='Pa', evaluation_method='raw_peak', stress_point=nokta,
            case_class=case_class, status=NO_VERDICT,
            reason='raw_peak_von_mises', reason_detail=(
                'ham tepe vM ile hüküm verilmez (§27-9)')))
    return satirlar


def build_verdict_row(*, quantity, value, evaluation_method, stress_point,
                      case_class, gci=None, allowable=None,
                      model_material_source=None, evaluation_detail=None):
    """Kapıları sırayla uygular; ``VerdictRow3D`` döner (istisna değil).

    ``gci``: ``gci3d.gci_ladder`` çıktısı (bu büyüklüğün merdiveni).
    ``allowable``: ``allowable_from_materials_db`` çıktısı ``(dict, neden)``.
    ``model_material_source``: çözülen modelin ``Material3D.source``'u;
    ``'materials_db:<anahtar>'`` izin malzemesiyle AYNI olmalı (tek büyüklük
    tek sayı: modelin E/ν'si ile akma dayanımı aynı kayıttan). Verilmezse
    ya da uyuşmazsa ``allowable_unavailable`` (fail-closed).
    """
    if evaluation_method not in EVALUATION_METHODS:
        raise Verdict3DError(f'değerlendirme yöntemi {evaluation_method!r}; '
                             f'izinli {EVALUATION_METHODS}')
    if stress_point not in STRESS_POINTS:
        raise Verdict3DError(f'gerilme noktası {stress_point!r}; izinli '
                             f'{STRESS_POINTS}')
    v = None
    if not (isinstance(value, bool) or not isinstance(value, numbers.Real)):
        v = float(value) if math.isfinite(float(value)) else None
    if v is None:
        raise Verdict3DError(f'değer sonlu sayı olmalı: {value!r}')
    ok_sinif, dogrulama = case_class_validation(case_class)
    ortak = dict(quantity=quantity, value=v, unit='Pa',
                 evaluation_method=evaluation_method,
                 stress_point=stress_point, case_class=case_class,
                 validation=dogrulama, gci=gci,
                 evaluation_detail=dict(evaluation_detail or {}))

    def hukumsuz(neden, ayrinti):
        return VerdictRow3D(status=NO_VERDICT, reason=neden,
                            reason_detail=ayrinti, **ortak)
    if evaluation_method == 'raw_peak':
        return hukumsuz('raw_peak_von_mises',
                        'ham tepe vM ile hüküm verilmez (§27-9)')
    if evaluation_method != VERDICT_EVALUATION_METHOD:
        return hukumsuz('evaluation_info_only', (
            f'hüküm veren yöntem {VERDICT_EVALUATION_METHOD}; '
            f'{evaluation_method} bilgi sütunu'))
    if not ok_sinif:
        return hukumsuz('unvalidated_case_class', (
            f'vaka sınıfı {case_class!r}: eksik/geçmemiş doğrulama '
            f'{dogrulama["missing"]}'))
    if not isinstance(gci, dict) or gci.get('status3d') != GATE_OPEN_STATUS \
            or gci.get('gate_open') is not True:
        durum = gci.get('status3d') if isinstance(gci, dict) else None
        return hukumsuz('singular_or_unconverged', (
            f'ağ merdiveni kapısı kapalı (gci3d: {durum}); tekillik ya da '
            'yakınsamama'))
    degerler = gci.get('values')
    if not isinstance(degerler, list) or not degerler or \
            abs(float(degerler[0]) - v) > 1e-12 * max(abs(v), 1.0):
        return hukumsuz('gci_value_mismatch', (
            'GCI merdiveninin en ince değeri bu satırın değeri değil — '
            'başka büyüklüğün ya da seviyenin GCI\'sı hüküm açamaz'))
    izin, neden = (allowable if isinstance(allowable, tuple)
                   else (None, 'izin verilen değer verilmedi'))
    if izin is None:
        return hukumsuz('allowable_unavailable', neden)
    beklenen = f"materials_db:{izin['material']}"
    if model_material_source != beklenen:
        return hukumsuz('allowable_unavailable', (
            f'model malzeme künyesi {model_material_source!r} ≠ izin '
            f'malzemesi {beklenen!r}'))
    from hrma.analysis.structural_analysis import safety_factor_target_earned
    gci_f = float(gci['GCI_fine21'])
    sf = izin['yield_strength_Pa'] / v if v > 0.0 else float('inf')
    sf_sinir = izin['yield_strength_Pa'] / (v * (1.0 + gci_f)) \
        if v > 0.0 else float('inf')
    hedef = safety_factor_target_earned(
        izin['design_safety_factor_target'], sf_sinir, 'fea3d_local_stress')
    ortak.update(allowable=izin['allowable_Pa'], allowable_source=izin,
                 safety_factor=sf, safety_factor_at_gci_bound=sf_sinir)
    ortak['evaluation_detail']['verdict_basis'] = (
        'earned SF at the GCI upper bound value·(1 + GCI_fine21)')
    ortak['evaluation_detail']['target_earned'] = hedef
    return VerdictRow3D(status=VERDICT, reason=None,
                        verdict=hedef['safety_factor_verdict'], **ortak)


# ---------------------------------------------------------------------------
# Birleştirme (kural SEÇİLMEZ)
# ---------------------------------------------------------------------------
def combine_with_closed_form(row3d, closed_form, rule=COMBINATION_RULE):
    """3B yerel satır ⟷ kapalı form SF (UG-34 / bolted_joint).

    ``closed_form``: ``{'name', 'safety_factor', 'verdict', 'source'}``.
    Varsayılan (``COMBINATION_RULE = None``): ikisi de yayımlanır, birleşik
    hüküm YOK + neden (B1 §7 soru 3 — Berke'nin kararı). ``rule`` verilirse
    seçenek hesaplanır ama ``rule_decided`` False kalır (karar yerine geçmez).
    """
    if not isinstance(row3d, VerdictRow3D):
        raise Verdict3DError('row3d bir VerdictRow3D olmalı')
    if not isinstance(closed_form, dict) or not {'name', 'safety_factor',
                                                  'verdict', 'source'} \
            <= set(closed_form):
        raise Verdict3DError('closed_form: name, safety_factor, verdict, '
                             'source alanları zorunlu')
    if rule is not None and rule not in COMBINATION_RULES:
        raise Verdict3DError(f'kural {rule!r}; izinli {COMBINATION_RULES}')
    sf3 = row3d.safety_factor_at_gci_bound if row3d.status == VERDICT \
        else None
    sfk = _sonlu_pozitif(closed_form['safety_factor'])
    out = {'local_3d': row3d.to_dict(), 'closed_form': dict(closed_form),
           'both_published': True,
           'conflict': (row3d.status == VERDICT and closed_form['verdict']
                        is not None and row3d.verdict
                        != closed_form['verdict']),
           'sf_ratio_3d_over_closed_form': (sf3 / sfk if sf3 and sfk
                                            else None),
           'combination_rule': rule,
           'rule_decided': rule is not None and rule == COMBINATION_RULE,
           'combined_verdict': None}
    if rule is None:
        out['reason'] = ('combination_rule_pending_decision: B1 §7 soru 3 '
                         '(Berke) — ikisi de yayımlanır, birleşik hüküm yok')
        return out
    if row3d.status != VERDICT:
        out['reason'] = f'3B satır hükümsüz ({row3d.reason})'
        return out
    if rule == 'a_local_3d_governs':
        aday = row3d.verdict
    elif rule == 'b_minimum_sf':
        aday = (row3d.verdict if (sfk is None or sf3 <= sfk)
                else closed_form['verdict'])
    else:
        aday = closed_form['verdict']
    if out['rule_decided']:
        out['combined_verdict'] = aday
        out['reason'] = None
    else:
        # Karar verilmemiş kural birleşik hüküm YAZMAZ; yalnız önizleme.
        out['combined_verdict_if_rule'] = aday
        out['reason'] = ('kural seçilmedi — yalnız karar hazırlığı '
                         '(rule_decided False, combined_verdict yok)')
    return out
