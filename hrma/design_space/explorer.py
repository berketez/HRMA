"""Kaşif: mimari başına arama, uygun adayların Pareto kümesi, karşılaştırma.

Kurallar (giriş planı §6-7):

* "En iyi tasarım" ilanı yoktur. Ağırlık verilmezse sıralama ÜRETİLMEZ.
* Ağırlık verilirse formül, ağırlıklar ve normalleştirme aralıkları yanıtta
  yazılıdır.
* Uygun olmayan aday Pareto'ya ve sıralamaya girmez; nedeni listelenir.
* Bütçe değerlendirme SAYISIYLA tanımlıdır ve tohum sabittir: aynı girdi
  aynı sonucu verir (süre alanları hariç).

Arama motoru ``pymoo``: karışık değişkenli genetik algoritma (mimari ve
malzeme ayrık, tasarım değişkenleri birim küpte sürekli), baskınlık
sıralamasıyla hayatta kalma. Hibritte arama motorun yürüyüşsüz kipiyle yapılır,
yayımlanan her hibrit aday TAM motorla yeniden boyutlandırılmıştır.
"""

import json
import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import config as C
from . import constraints as K
from .candidates import (NOT_ENUMERATED, Architecture, Evaluator,
                         enumerate_architectures)
from .requirements import RequirementRejected, RequirementSet

SCHEMA = 'hrma.design_space/1'

#: Ölçütler: ad → (aday ``metrics`` alanı, yön, birim, tanım).
OBJECTIVES = {
    'loaded_mass': ('loaded_mass_kg', 'min', 'kg',
                    'propulsion system at ignition: dry + loaded propellant'),
    'dry_mass': ('dry_mass_kg', 'min', 'kg', 'propulsion system without '
                 'propellant; items the engine does not weigh are listed per '
                 'candidate in mass_not_included'),
    'isp': ('isp_s', 'max', 's', 'delivered total impulse / (g0 x burned '
            'propellant) at the required ambient pressure'),
    'length': ('length_m', 'min', 'm', 'engine plus propellant tanks stacked '
               'in line (flight_vehicle.derive_airframe)'),
    'outer_diameter': ('outer_diameter_m', 'min', 'm', 'widest of engine and '
                       'propellant tanks'),
    'complexity': ('complexity', 'min', '', 'number of subsystem types, each '
                   'named in the candidate; a count, not a cost or '
                   'reliability score'),
}
DEFAULT_OBJECTIVES = ('loaded_mass', 'isp', 'length', 'complexity')


def dominates(a: Sequence[float], b: Sequence[float]) -> bool:
    """Küçültme yönünde: a, b'yi baskılar mı?"""
    return all(x <= y for x, y in zip(a, b)) and any(
        x < y for x, y in zip(a, b))


def pareto_indices(points: Sequence[Sequence[float]]) -> List[int]:
    """Baskılanmayan noktalar, giriş sırasıyla. Aynı nokta bir kez kalır."""
    out = []
    for i, p in enumerate(points):
        if any(dominates(q, p) for q in points):
            continue
        if any(list(points[j]) == list(p) for j in out):
            continue
        out.append(i)
    return out


# --- Arama çekirdeği (motordan bağımsız; yapay problemle sınanır) -----------

def search(n_arch: int, n_mat: Sequence[int], n_var: Sequence[int],
           evaluate: Callable[[int, int, Tuple[float, ...]],
                              Tuple[Sequence[float], float]],
           n_obj: int, n_eval: int, seed: int,
           population: int = C.POPULATION, n_repair: int = 0) -> None:
    """``evaluate(mimari, malzeme, u) → (küçültülecek ölçütler, ihlal)``.

    İki aşama. (1) Bütçenin ``STRATIFIED_FRACTION`` kadarı mimarilere EŞİT
    bölünür (orta nokta + Sobol dizisi): dar bir uygun bölgesi olan mimari
    yalnız örnekleme şansıyla elenmesin. (2) Kalan bütçeyle NSGA-II, birinci
    aşamanın en iyilerinden başlar. Arada ``n_repair`` > 0 ise ONARIM: uygun
    noktası çıkmamış mimariler, ihlali en az olandan başlayarak, toplam ihlali
    CMA-ES ile azaltır ve ilk uygun noktada durur (uygun bölge sıvıda dardır:
    soğutma iki yandan sınırlar). Onarım bütçesi ``n_eval``e eklenir.

    Sonuç döndürmez: çağıran kendi değerlendirmelerini zaten toplar (elenen
    bütün noktalar da rapora girer). İhlal 0 ise nokta uygundur.
    """
    from pymoo.algorithms.moo.nsga2 import NSGA2
    from pymoo.core.mixed import (MixedVariableDuplicateElimination,
                                  MixedVariableMating)
    from pymoo.core.population import Population
    from pymoo.core.problem import ElementwiseProblem
    from pymoo.core.variable import Choice, Real
    from pymoo.optimize import minimize
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
    from scipy.stats import qmc

    boyut = max(n_var)
    sayac = {'n': 0}
    bellek: Dict[Any, Tuple[List[float], float]] = {}

    def coz(i, m, u):
        anahtar = (i, m, tuple(u))
        if anahtar not in bellek:
            f, ihlal = evaluate(i, m, tuple(u))
            bellek[anahtar] = ([float(v) for v in f], float(ihlal))
            sayac['n'] += 1
        return bellek[anahtar]

    # (1) Katmanlı örnekleme.
    adet = max(1, int(C.STRATIFIED_FRACTION * n_eval) // n_arch)
    ilk: List[Dict[str, Any]] = []
    for i in range(n_arch):
        noktalar = [(0.5,) * n_var[i]]
        if adet > 1:
            # Aynı tohum: aynı iticili mimariler aynı (Pc, O/F, ε)
            # noktalarını paylaşır, yanma verisi bir kez çözülür; mimariler
            # de aynı noktalarda karşılaştırılmış olur.
            dizi = qmc.Sobol(d=n_var[i], scramble=True, seed=seed)
            kuvvet = max(1, math.ceil(math.log2(adet - 1)))
            noktalar += [tuple(float(x) for x in p)
                         for p in dizi.random_base2(kuvvet)[:adet - 1]]
        for j, u in enumerate(noktalar):
            m = j % n_mat[i]
            coz(i, m, u)
            x: Dict[str, Any] = {f'u{k}': (u[k] if k < n_var[i] else 0.5)
                                 for k in range(boyut)}
            if n_arch > 1:
                x['arch'] = i
            if max(n_mat) > 1:
                x['mat'] = m
            ilk.append(x)

    # (1b) Onarım.
    if n_repair > 0:
        import cma
        en_iyi: Dict[int, Tuple[float, int, Tuple[float, ...]]] = {}
        for (i, m, u), (_f, ihlal) in bellek.items():
            if i not in en_iyi or ihlal < en_iyi[i][0]:
                en_iyi[i] = (ihlal, m, u)
        hedef_n = sayac['n'] + int(n_repair)
        n_eval += int(n_repair)
        for i in sorted(en_iyi, key=lambda k: (en_iyi[k][0], k)):
            ihlal, m, u = en_iyi[i]
            if ihlal <= 0.0 or n_var[i] < 2:
                continue
            if sayac['n'] >= hedef_n:
                break
            es = cma.CMAEvolutionStrategy(
                list(u), C.REPAIR_SIGMA,
                {'bounds': [0.0, 1.0], 'seed': int(seed) + 1, 'verbose': -9,
                 'popsize': C.REPAIR_POPSIZE,
                 'maxiter': C.REPAIR_MAX_GENERATIONS})
            bulundu = False
            while not es.stop() and not bulundu and sayac['n'] < hedef_n:
                X_ = es.ask()
                V = []
                for x in X_:
                    v = tuple(float(z) for z in x)
                    g = coz(i, m, v)[1]
                    V.append(g)
                    d_x: Dict[str, Any] = {
                        f'u{k}': (v[k] if k < n_var[i] else 0.5)
                        for k in range(boyut)}
                    if n_arch > 1:
                        d_x['arch'] = i
                    if max(n_mat) > 1:
                        d_x['mat'] = m
                    ilk.append(d_x)
                    bulundu = bulundu or g <= 0.0
                es.tell(X_, V)

    degisken: Dict[str, Any] = {f'u{k}': Real(bounds=(0.0, 1.0))
                                for k in range(boyut)}
    if n_arch > 1:
        degisken['arch'] = Choice(options=list(range(n_arch)))
    if max(n_mat) > 1:
        degisken['mat'] = Choice(options=list(range(max(n_mat))))

    def coz_x(x):
        i = int(x.get('arch', 0))
        return coz(i, int(x.get('mat', 0)) % n_mat[i],
                   tuple(float(x[f'u{k}']) for k in range(n_var[i])))

    # (2) Başlangıç nüfusu: önce ihlali az olan, eşitse baskınlık cephesi.
    deger = [coz_x(x) for x in ilk]
    cephe_no = NonDominatedSorting().do(
        np.array([f for f, _ in deger]), return_rank=True)[1]
    sira = sorted(range(len(ilk)),
                  key=lambda k: (deger[k][1], int(cephe_no[k]), k))
    bas = [ilk[k] for k in sira[:population]]
    kalan = n_eval - sayac['n']
    if kalan < population or len(bas) < 2:
        return

    class _Problem(ElementwiseProblem):
        def __init__(self):
            super().__init__(vars=degisken, n_obj=n_obj, n_ieq_constr=1)

        def _evaluate(self, x, out, *args, **kwargs):
            f, ihlal = coz_x(x)
            out['F'], out['G'] = f, [ihlal]

    eleme = MixedVariableDuplicateElimination()
    alg = NSGA2(pop_size=len(bas), n_offsprings=population,
                sampling=Population.new(X=np.array(bas, dtype=object)),
                mating=MixedVariableMating(eliminate_duplicates=eleme),
                eliminate_duplicates=eleme)
    minimize(_Problem(), alg, ('n_eval', len(bas) + int(kalan)),
             seed=int(seed), verbose=False)


# --- Keşif ------------------------------------------------------------------

def _objective_vector(row: Dict[str, Any], objectives) -> Optional[List[float]]:
    m = row.get('metrics') or {}
    out = []
    for ad in objectives:
        alan, yon, _b, _t = OBJECTIVES[ad]
        v = K.num(m.get(alan))
        if v is None:
            return None
        out.append(v if yon == 'min' else -v)
    return out


def _check_objectives(objectives, weights):
    sorun = []
    if not objectives:
        sorun.append({'field': 'objectives', 'reason': 'missing_required'})
    for ad in objectives:
        if ad not in OBJECTIVES:
            sorun.append({'field': 'objectives', 'reason': 'unknown_value',
                          'value': str(ad)[:60],
                          'accepted': list(OBJECTIVES)})
    if weights is not None:
        for ad, w in weights.items():
            if ad not in objectives:
                sorun.append({'field': f'weights.{ad}',
                              'reason': 'not_an_objective'})
            elif K.num(w) is None or float(w) < 0.0:
                sorun.append({'field': f'weights.{ad}',
                              'reason': 'out_of_band', 'band': [0, None]})
        eksik = [ad for ad in objectives if ad not in weights]
        for ad in eksik:
            sorun.append({'field': f'weights.{ad}',
                          'reason': 'missing_required',
                          'message': 'every objective needs an explicit '
                                     'weight (0 switches it off).'})
        if not sorun and sum(float(w) for w in weights.values()) <= 0.0:
            sorun.append({'field': 'weights', 'reason': 'all_zero'})
    if sorun:
        raise RequirementRejected(sorun)


class _ClassRun:
    """Bir motor sınıfının araması: değerlendirilen her nokta saklanır."""

    def __init__(self, ev: Evaluator, archs: List[Architecture],
                 objectives, screening: bool):
        self.ev, self.archs = ev, archs
        self.objectives, self.screening = objectives, screening
        self.rows: Dict[str, Dict[str, Any]] = {}

    def __call__(self, i, m, u):
        a = self.archs[i]
        d = a.decode(u, m)
        from .candidates import candidate_id
        kimlik = candidate_id(a, d)
        row = self.rows.get(kimlik)
        if row is None:
            row = self.ev.evaluate(a, d, screening=self.screening)
            self.rows[kimlik] = row
        f = _objective_vector(row, self.objectives)
        if f is None:
            return ([C.NOT_SCORED_PENALTY] * len(self.objectives),
                    C.NOT_SCORED_PENALTY)
        return f, (0.0 if row['status'] == 'feasible'
                   else max(row['total_violation'], 1e-6))


def _probe(ev: Evaluator, archs: List[Architecture]
           ) -> Tuple[List[Architecture], List[Dict[str, Any]]]:
    """Mimari düzeyinde verisi olmayanı baştan ayırır (tek ucuz koşu).

    Yalnız kapsamı "mimari" olan ``not_evaluated`` kayıtlara bakılır: orada
    tasarım değişkeni ne olursa olsun hüküm yoktur, bütçe harcanmaz.
    """
    kalan, elenen = [], []
    for a in archs:
        neden = ev.architecture_gap(a)
        if neden:
            elenen.append({'architecture': a.key, 'motor_class': a.motor_class,
                           'status': 'not_evaluated', 'reasons': neden})
        else:
            kalan.append(a)
    return kalan, elenen


def _select_finalists(rows, objectives, n):
    """Tam motora gidecek adaylar: önce her mimarinin temsilcisi,
    sonra cephe; belirlenimci sıra (ölçüt vektörü, sonra kimlik)."""
    uygun = [r for r in rows if r['status'] == 'feasible']
    vek = {r['id']: _objective_vector(r, objectives) for r in uygun}
    uygun = [r for r in uygun if vek[r['id']] is not None]
    uygun.sort(key=lambda r: (vek[r['id']], r['id']))
    secilen: List[Dict[str, Any]] = []

    def ekle(r):
        if r not in secilen and len(secilen) < n:
            secilen.append(r)

    cephe = [uygun[i] for i in pareto_indices([vek[r['id']] for r in uygun])]
    # Her ölçütün uç noktası.
    for k in range(len(objectives)):
        if uygun:
            ekle(min(uygun, key=lambda r: (vek[r['id']][k], r['id'])))
    # Her mimariden bir temsilci (ilk ölçütün en iyisi).
    for ad in sorted({r['architecture'] for r in uygun}):
        ekle(min((r for r in uygun if r['architecture'] == ad),
                 key=lambda r: (vek[r['id']][0], r['id'])))
    for r in cephe:
        ekle(r)
    return secilen


def _ranking(rows, objectives, weights):
    """Kullanıcının ağırlıklarıyla sıralama; formülü yanıtta yazılıdır."""
    vek = [_objective_vector(r, objectives) for r in rows]
    alt = [min(v[k] for v in vek) for k in range(len(objectives))]
    ust = [max(v[k] for v in vek) for k in range(len(objectives))]
    top = sum(float(weights[ad]) for ad in objectives)
    sira = []
    for r, v in zip(rows, vek):
        p = sum(float(weights[ad]) / top
                * (0.0 if ust[k] == alt[k] else
                   (v[k] - alt[k]) / (ust[k] - alt[k]))
                for k, ad in enumerate(objectives))
        sira.append({'id': r['id'], 'weighted_distance': p})
    sira.sort(key=lambda s: (s['weighted_distance'], s['id']))
    aralik = {}
    for k, ad in enumerate(objectives):
        ters = -1.0 if OBJECTIVES[ad][1] == 'max' else 1.0
        aralik[ad] = sorted([ters * alt[k], ters * ust[k]])
    return {
        'order': sira, 'weights': {a: float(weights[a]) for a in objectives},
        'normalization_range': aralik,
        'formula': 'weighted_distance = sum_k w_k / sum(w) x |value_k - '
                   'best_k| / (worst_k - best_k), over the Pareto set only; 0 '
                   'means best in every weighted objective. The order follows '
                   'the weights the user entered; it is not a recommendation.'}


def explore(req: RequirementSet, *,
            objectives: Sequence[str] = DEFAULT_OBJECTIVES,
            weights: Optional[Dict[str, float]] = None,
            seed: int = C.DEFAULT_SEED,
            budget: Optional[Dict[str, Dict[str, int]]] = None,
            architectures: Optional[Sequence[str]] = None,
            progress: Optional[Callable[[Dict[str, Any]], None]] = None
            ) -> Dict[str, Any]:
    """Gereksinim → uygun adaylar, Pareto kümesi, elenenler ve nedenleri.

    ``architectures``: yalnız bu mimari anahtarları (kullanıcı daraltması).
    ``progress``: gerçek sayaçlarla çağrılır (biten değerlendirme / bütçe).
    """
    objectives = tuple(objectives)
    _check_objectives(objectives, weights)
    taban = (C.DEFAULT_BUDGET if req.mission is None
             else C.DEFAULT_BUDGET_MISSION)
    butce = {c: dict(taban[c]) for c in C.MOTOR_CLASSES}
    for c, b in (budget or {}).items():
        butce[c].update(b)
    t0 = time.perf_counter()
    ev = Evaluator(req)
    tum = enumerate_architectures(req)
    if architectures is not None:
        bilinen = {a.key for a in tum}
        yok = [k for k in architectures if k not in bilinen]
        if yok:
            raise RequirementRejected([{
                'field': 'architectures', 'reason': 'unknown_value',
                'value': yok, 'accepted': sorted(bilinen)}])
        tum = [a for a in tum if a.key in set(architectures)]

    adaylar: List[Dict[str, Any]] = []
    elenen_mimari: List[Dict[str, Any]] = []
    sure: Dict[str, float] = {}
    tarama_ozeti: Dict[str, Any] = {}
    tarama_elenen: List[Dict[str, Any]] = []
    for c in C.MOTOR_CLASSES:
        archs = [a for a in tum if a.motor_class == c]
        if not archs:
            continue
        ts = time.perf_counter()
        archs, elenen = _probe(ev, archs)
        elenen_mimari += elenen
        hibrit = c == 'hybrid'
        elemeli = butce[c]['full'] > 0
        if hibrit:
            kalan = []
            for a in archs:
                h = ev.calibrate_hybrid(a)
                if h is None:
                    kalan.append(a)
                else:
                    elenen_mimari.append({
                        'architecture': a.key, 'motor_class': c,
                        'status': 'rejected', 'reasons': [h]})
            archs = kalan
        if not archs:
            sure[c] = time.perf_counter() - ts
            continue
        kosu = _ClassRun(ev, archs, objectives, screening=elemeli)
        n = butce[c]['screen']

        def degerlendir(i, m, u, _k=kosu, _c=c, _n=n):
            s = _k(i, m, u)
            if progress:
                progress({'motor_class': _c, 'evaluated': len(_k.rows),
                          'budget': _n})
            return s
        search(len(archs), [len(a.materials) for a in archs],
               [len(a.variables) for a in archs], degerlendir,
               len(objectives), n, seed,
               n_repair=butce[c].get('repair', 0))
        rows = list(kosu.rows.values())
        if elemeli:
            harita = {a.key: a for a in archs}
            secilen = _select_finalists(rows, objectives, butce[c]['full'])
            tarama_ozeti[c] = _screen_summary(rows, len(secilen))
            tarama_elenen += [r for r in rows if r['status'] != 'feasible']
            rows = [ev.evaluate(harita[r['architecture']], r['variables'])
                    for r in secilen]
        adaylar += rows
        sure[c] = time.perf_counter() - ts

    adaylar.sort(key=lambda r: (r['architecture'], r['id']))
    uygun = [r for r in adaylar if r['status'] == 'feasible'
             and _objective_vector(r, objectives) is not None]
    vek = [_objective_vector(r, objectives) for r in uygun]
    cephe = [uygun[i] for i in pareto_indices(vek)]
    elenen = [{'id': r['id'], 'architecture': r['architecture'],
               'motor_class': r['motor_class'], 'status': r['status'],
               'variables': r['variables'], 'reasons': r['reasons'],
               'stage': r['fidelity']}
              for r in sorted(adaylar + tarama_elenen,
                              key=lambda r: (r['architecture'], r['id'],
                                             r['fidelity']))
              if r['status'] != 'feasible']
    durum = 'ok' if cephe else 'no_feasible_candidate'
    out = {
        'schema': SCHEMA, 'status': durum,
        'basis': 'architectures sized to the same requirement with the HRMA '
                 'engine classes; constraints are the engines own verdicts; '
                 'candidates that satisfy every constraint and are not '
                 'dominated form the Pareto set',
        'warnings': [], 'source': 'hrma.design_space',
        'requirement': req.to_dict(),
        'objectives': [{'name': ad, 'field': OBJECTIVES[ad][0],
                        'direction': OBJECTIVES[ad][1],
                        'unit': OBJECTIVES[ad][2],
                        'definition': OBJECTIVES[ad][3]} for ad in objectives],
        'pareto': cephe,
        'feasible': uygun,
        'comparison': comparison_table(uygun, cephe, objectives),
        'excluded': elenen,
        'excluded_summary': _reason_counts(elenen),
        'architectures_not_scored': elenen_mimari,
        'not_enumerated': [n for n in NOT_ENUMERATED
                           if n['motor_class'] in req.motor_classes],
        'ranking': (None if weights is None or not cephe
                    else _ranking(cephe, objectives, weights)),
        'ranking_status': ('not_requested: no weights were given, so no order '
                           'is produced' if weights is None else
                           'user_weights' if cephe else
                           'not_evaluated: no feasible candidate'),
        'method': {
            'algorithm': 'NSGA-II with mixed variables (pymoo)',
            'seed': int(seed), 'budget': {
                c: butce[c] for c in C.MOTOR_CLASSES
                if c in req.motor_classes},
            'engine_runs': dict(ev.engine_runs),
            'screening_runs': dict(ev.screen_runs),
            'screening': tarama_ozeti or None,
            'search_bands': {k: {'band': list(v[:2]), 'basis': v[2]}
                             for k, v in C.SEARCH_BANDS.items()}},
        'timing_s': {**{c: round(s, 2) for c, s in sure.items()},
                     'total': round(time.perf_counter() - t0, 2)},
    }
    if not cephe:
        out['warnings'].append({
            'code': 'warn.design_space.no_feasible_candidate',
            'severity': 'warning', 'params': out['excluded_summary'],
            'fallback': 'No candidate satisfied every constraint. The '
                        'excluded list names the constraint each one '
                        'failed.'})
    return out


def _reason_counts(elenen) -> Dict[str, int]:
    say: Dict[str, int] = {}
    for r in elenen:
        for n in {x.split(':', 1)[0] for x in r['reasons']}:
            say[n] = say.get(n, 0) + 1
    return dict(sorted(say.items(), key=lambda kv: (-kv[1], kv[0])))


def _screen_summary(rows, secilen: int) -> Dict[str, Any]:
    """Arama aşamasının sayımı (sayıları YAYIMLANMAZ, yalnız adetler)."""
    return {'evaluated': len(rows), 'sent_to_full_engine': secilen,
            'feasible': sum(r['status'] == 'feasible' for r in rows),
            'excluded_reasons': _reason_counts(
                [r for r in rows if r['status'] != 'feasible']),
            'note': 'searched with the engine fast mode; screened numbers '
                    'are not published, only the counts and the reasons'}


def comparison_table(uygun, cephe, objectives) -> List[Dict[str, Any]]:
    """Aynı gereksinim, N mimari: her mimarinin uygun adaylarından her
    ölçütte ulaşılan uç değer ve o uca ulaşan adayın kimliği."""
    cid = {r['id'] for r in cephe}
    out = []
    for ad in sorted({r['architecture'] for r in uygun}):
        grup = [r for r in uygun if r['architecture'] == ad]
        satir = {'architecture': ad, 'motor_class': grup[0]['motor_class'],
                 'feasible_count': len(grup),
                 'pareto_count': sum(r['id'] in cid for r in grup),
                 'extremes': {}}
        for o in objectives:
            alan, yon, birim, _ = OBJECTIVES[o]
            sec = (min if yon == 'min' else max)(
                grup, key=lambda r: (r['metrics'][alan], r['id'])
                if yon == 'min' else (r['metrics'][alan], ))
            satir['extremes'][o] = {'value': sec['metrics'][alan],
                                    'unit': birim, 'id': sec['id']}
        out.append(satir)
    return out


def deterministic_view(result: Dict[str, Any]) -> str:
    """Süre alanları çıkarılmış JSON (iki koşunun aynılığı için)."""
    d = {k: v for k, v in result.items() if k != 'timing_s'}
    return json.dumps(d, sort_keys=True, default=_json)


def _json(o):
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        return o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return str(o)
