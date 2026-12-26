"""``/api/tasarim-uzayi`` için iş arayüzü: başlat, ilerleme, iptal, sonuç.

Arama dakikalar sürer ve motorların konsol çıktısını susturur (süreç geneline
etki eder), bu yüzden sunucu sürecinde DEĞİL, ayrı süreçte koşar
(``hrma.utils.job_process.ProcessJob``): iptal süreci gerçekten durdurur,
yarım arama "tamam" diye yayımlanmaz, ilerleme gerçek değerlendirme
sayacıdır. Bu modül Flask bilmez; uç ince bir kabuktur (bağlama taslağı:
kanıt dizini ``BAGLAMA.md``).

Akış::

    body  → validate_request(body)    # RequirementRejected.problems → 422
          → start(body)               # ExplorationJob; kimliği uç verir
          → job.snapshot()            # durum + ilerleme (GET)
          → job.cancel()              # DELETE
          → job.snapshot()['result']  # biten işin explore() yanıtı
"""

import json
import time
from typing import Any, Dict, List, Optional

from hrma.utils.job_process import ProcessJob
from hrma.utils.job_runner import STATE_DONE, STATE_RUNNING

from . import config as C
from .requirements import RequirementRejected, parse_requirements

SCHEMA = 'hrma.design_space.job/1'
#: İstek gövdesinin alanları (bilinmeyen alan adıyla reddedilir).
BODY_FIELDS = ('requirement', 'stage', 'architectures', 'start_points',
               'objectives', 'weights', 'seed')
#: Süre sınırı [s]: güvenlik tavanı. Bütçe değerlendirme SAYISIDIR; sınır
#: dolarsa iş ``timed_out`` olur, sonuç kesilip yayımlanmaz.
TIME_LIMIT_S = 1800.0
#: Süreç başına bellek sınırı: güvenlik tavanı. Ölçülen tepe 0,5 GB'ın altında
#: (25 kN geniş tarama, 23 Ara 2026); aşan iş ``memory_limit_exceeded`` olur.
MEMORY_LIMIT_BYTES = 2 * 1024 ** 3
#: Süreç başına iş parçacığı (motorların doğrusal cebiri küçüktür) ve
#: sınıfların süreçlere bölünüşü: iki süreç, kullanıcının makinesini
#: doldurmadan duvar süresini yarıya yakın indirir.
THREADS = 1
CLASS_GROUPS = (('liquid',), ('hybrid', 'solid'))


def _options(body: Dict[str, Any]) -> Dict[str, Any]:
    from .explorer import (DEFAULT_OBJECTIVES, _check_objectives,
                           _check_stage)
    sorun = [{'field': str(k)[:60], 'reason': 'unknown_field'}
             for k in body if k not in BODY_FIELDS]
    tohum = body.get('seed', C.DEFAULT_SEED)
    if isinstance(tohum, bool) or not isinstance(tohum, int) or tohum < 0:
        sorun.append({'field': 'seed', 'reason': 'not_a_number',
                      'value': str(tohum)[:60]})
    for ad, tip in (('architectures', list), ('start_points', list),
                    ('objectives', list), ('weights', dict)):
        if body.get(ad) is not None and not isinstance(body[ad], tip):
            sorun.append({'field': ad, 'reason': 'not_a_list'
                          if tip is list else 'not_an_object'})
    if sorun:
        raise RequirementRejected(sorun)
    amac = tuple(body.get('objectives') or DEFAULT_OBJECTIVES)
    agirlik = body.get('weights')
    _check_objectives(amac, agirlik)
    asama = body.get('stage') or 'wide'
    _check_stage(asama, body.get('architectures'))
    return {'objectives': amac, 'weights': agirlik, 'seed': tohum,
            'stage': asama, 'architectures': body.get('architectures'),
            'start_points': body.get('start_points')}


def validate_request(body: Any) -> Dict[str, Any]:
    """İşi başlatmadan önce hızlı denetim; mimari anahtarları dâhil."""
    if not isinstance(body, dict):
        raise RequirementRejected([{'field': '(root)',
                                    'reason': 'not_an_object'}])
    from .explorer import _starts_for, selected_architectures
    req = parse_requirements(body.get('requirement'))
    sec = _options(body)
    for a in selected_architectures(req, sec['architectures']):
        _starts_for(a, sec['start_points'])
    return dict(sec, requirement=req)


def explore_part_job(body: Dict[str, Any], classes: List[str],
                     progress=None) -> List[Dict[str, Any]]:
    """Ayrı süreçte koşan gövde: verilen motor sınıflarının aramaları."""
    from .explorer import (_json, _planned, budgets_for, explore_class,
                           selected_architectures)
    sec = validate_request(body)
    req, asama = sec['requirement'], sec['stage']
    butce = budgets_for(req, asama)
    tum = selected_architectures(req, sec['architectures'])
    say = {'n': 0, 'uygun': 0}
    out = []
    for c in classes:
        archs = [a for a in tum if a.motor_class == c]

        def bildir(satir, _c=c):
            say['n'] += 1
            say['uygun'] += (satir['status'] == 'feasible'
                             and satir['fidelity'] == 'full_engine')
            if progress is not None:
                progress(_c, done=say['n'], total=toplam,
                         detail={'found_feasible': say['uygun']})
        toplam = _planned([a for a in tum if a.motor_class in classes],
                          asama, butce)
        out.append(explore_class(
            req, c, archs, objectives=sec['objectives'], seed=sec['seed'],
            stage=asama, budget=butce[c], start_points=sec['start_points'],
            report=bildir))
    return json.loads(json.dumps(out, default=_json))


class ExplorationJob:
    """Tek arama işi. Kimlik ve saklama uçtadır (iş kuyruğu).

    Motor sınıfları ``CLASS_GROUPS`` ile iki sürece bölünür; sınıf aramaları
    bağımsız olduğundan sonuç tek süreçli :func:`explorer.explore` ile
    aynıdır (süre alanları hariç; bekçili).
    """

    def __init__(self, body: Dict[str, Any], *,
                 timeout_s: float = TIME_LIMIT_S):
        from .explorer import _planned, budgets_for, selected_architectures
        sec = validate_request(body)
        self._sec = sec
        req = sec['requirement']
        tum = selected_architectures(req, sec['architectures'])
        self._budgets = budgets_for(req, sec['stage'])
        gruplar = [[c for c in g if any(a.motor_class == c for a in tum)]
                   for g in CLASS_GROUPS]
        self._planned = _planned(tum, sec['stage'], self._budgets)
        self._started = time.monotonic()
        self._result: Optional[Dict[str, Any]] = None
        self._jobs: List[ProcessJob] = []
        try:
            for g in filter(None, gruplar):
                self._jobs.append(ProcessJob(
                    'hrma.design_space.jobs:explore_part_job',
                    {'body': body, 'classes': g}, timeout_s=timeout_s,
                    memory_limit_bytes=MEMORY_LIMIT_BYTES,
                    threads=THREADS))
        except BaseException:
            self.cancel()
            raise

    @property
    def state(self) -> str:
        """Bir parça biterse öteki beklenir; biri düşerse iş düşmüştür (ve
        kalan parçalar durdurulur)."""
        durum = [j.state for j in self._jobs]
        for d in durum:
            if d not in (STATE_RUNNING, STATE_DONE):
                self.cancel()
                return d
        return STATE_DONE if all(d == STATE_DONE for d in durum) \
            else STATE_RUNNING

    def wait(self, timeout: Optional[float] = None) -> bool:
        son = None if timeout is None else time.monotonic() + timeout
        for j in self._jobs:
            kalan = None if son is None else max(0.0, son - time.monotonic())
            if not j.wait(kalan):
                return False
        return True

    def cancel(self) -> bool:
        """``False``: iş çoktan bitmişti."""
        return any([j.cancel() for j in self._jobs])

    def result(self) -> Dict[str, Any]:
        """Biten işin yanıtı (``explore`` şeması); bitmediyse hata."""
        from .explorer import _json, assemble
        if self._result is None:
            s = self._sec
            parcalar = [p for j in self._jobs for p in j.result()]
            r = assemble(s['requirement'], parcalar,
                         objectives=s['objectives'], weights=s['weights'],
                         seed=s['seed'], stage=s['stage'],
                         budgets=self._budgets,
                         wall_s=max(j.report()['elapsed_s']
                                    for j in self._jobs))
            self._result = json.loads(json.dumps(r, default=_json))
        return self._result

    def snapshot(self) -> Dict[str, Any]:
        """Uç yanıtı. ``result`` yalnız ``state == 'done'`` iken doludur."""
        durum = self.state
        rapor = [j.report() for j in self._jobs]
        satir = [r['progress'] or {} for r in rapor]
        return {
            'schema': SCHEMA, 'state': durum,
            'message': next((r['message'] for r in rapor
                             if r['state'] == durum), None),
            'elapsed_s': max((r['elapsed_s'] for r in rapor), default=0.0),
            'time_limit_s': rapor[0]['timeout_s'] if rapor else None,
            'progress': {
                'searching': [p['stage'] for r, p in zip(rapor, satir)
                              if r['state'] == STATE_RUNNING and p],
                'evaluated': sum(p.get('done') or 0 for p in satir),
                # "En çok": arama, yeni nokta üretemezse erken biter.
                'budget': self._planned,
                'found_feasible': sum(
                    (p.get('detail') or {}).get('found_feasible') or 0
                    for p in satir)},
            'result': self.result() if durum == STATE_DONE else None}


def start(body: Dict[str, Any], *, timeout_s: float = TIME_LIMIT_S
          ) -> ExplorationJob:
    return ExplorationJob(body, timeout_s=timeout_s)
