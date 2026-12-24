# -*- coding: utf-8 -*-
"""3.1.0 CFD 3B · zaman doğru koşu sürücüsü (``hrma.cfd3d.unsteady``).

ÖLÇÜTLER Z6, Z7: ``docs/scofield/raw/OH/V310/cfd3b-zaman/KABUL.md``. Çekirdeğin
sayısal sınamaları ``tests/cfd_native/test_bdf2.py``'dedir. Eklentili yorumlayıcıda
alt süreçle koşar.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile

import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.cfd_native.test_bdf2 import SA

GAZ = dict(gamma=1.4, R=287.053)
P0, T0 = 4.0e5, 300.0


def olc(cfg, islev):
    bilgi = derle(cfg)
    kod = (f'import json; from tests.cfd3d import test_urans3d as t; '
           f'print("SONUC" + json.dumps(t.{islev}()))')
    s = subprocess.run([bilgi['python'], '-c', kod], capture_output=True,
                       env=calistir_ortami(bilgi), timeout=280, cwd=str(KOK), **METIN)
    if s.returncode != 0:
        pytest.fail(f'{islev} [{cfg}] çıkış {s.returncode}:\n{s.stdout[-1500:]}\n{s.stderr[-3000:]}')
    v = json.loads([x for x in s.stdout.splitlines() if x.startswith('SONUC')][-1][5:])
    print(f'BİLGİ {v}')
    return v


def vaka(turbulansli=False, p_cikis=3.2e5, ni=16):
    """Tam çevre küçük nozul (boğaz 10 mm), ses altı ıraksak: (ağ, çekirdek, U0, duvarlar)."""
    import numpy as np

    import hrma_cfd_native as m
    from hrma.cfd3d import nozzle_mesh as nm
    x = np.linspace(-0.02, 0.06, ni + 1)
    r = 0.010 + 6.0 * np.where(x < 0, 1.6, 0.6) * x ** 2
    a = nm.duct_mesh(x, r, n_core=6,
                     wall=('wall', 'noslip_adiabatic' if turbulansli else 'slip_wall'),
                     inlet=('inlet', 'inlet_total', dict(p0=P0, T0=T0)),
                     outlet=('outlet', 'outlet_pressure', dict(p=p_cikis, T=T0)))
    k = dict(viscous=SA) if turbulansli else {}
    s = m.urans3.Urans3D(a, **GAZ, **k)
    U = []
    for b in a['blocks']:
        n = tuple(q - 1 for q in b['nodes'].shape[:3])
        u = np.zeros(((6 if turbulansli else 5),) + n)
        mach = 0.15
        T = T0 / (1 + 0.2 * mach ** 2)
        p = P0 / (1 + 0.2 * mach ** 2) ** 3.5
        rho = p / (GAZ['R'] * T)
        v = mach * math.sqrt(1.4 * GAZ['R'] * T)
        u[0], u[1], u[4] = rho, rho * v, p / 0.4 + 0.5 * rho * v * v
        if turbulansli:
            u[5] = 3.0 * SA['mu_ref']
        U.append(u)
    duvar = [q for q, p in enumerate(a['patches']) if p['name'] == 'wall']
    cikis = [q for q, p in enumerate(a['patches']) if p['name'] == 'outlet']
    return a, s, U, duvar, cikis


def _esit(A, B):
    import numpy as np
    return bool(all(np.array_equal(x, y) for x, y in zip(A, B)))


def olc_surdurme(turbulansli=False):
    import numpy as np

    from hrma.cfd3d import unsteady as un
    a, s, U, duvar, cikis = vaka(turbulansli)
    dt = 4.0 * min(float(d.min()) for d in s.local_dt(U, 1.0))
    p = un.HarmonicPressure(3.2e5, 0.05, 1.0 / (12 * dt))
    sinir = {q: p for q in cikis}
    ortak = dict(dt=dt, boundary=sinir)
    out = {}

    s.start(U)
    tam = un.Recorder(a, duvar)
    ilerleme, anlar = [], []
    sinir = {q: (lambda t: anlar.append(t) or p(t)) for q in cikis}   # sınır hangi anda sorulmuş
    ortak['boundary'] = sinir
    r = un.run(s, a, steps=16, recorder=tam, **ortak,
               progress=lambda *x: ilerleme.append((x[1], x[2], x[3]['remaining_s'])))
    son, tam_kayit = s.state(), tam.arrays()
    out['ic_zaman'] = r['inner']['over_truncation']
    out['tam'] = dict(reason=r['reason'], status=r['status'], n=r['intervals_done'],
                      dusus=r['inner']['drop_decades_min'], cagri=r['inner']['mean_residual_calls'])
    n = len(cikis)
    out['sinir_ani'] = bool(np.array_equal(anlar[n - 1::n], tam_kayit['time']))   # tⁿ⁺¹
    ortak['boundary'] = {q: p for q in cikis}
    out['ilerleme'] = [q[:2] for q in ilerleme] == [(k + 1, 16) for k in range(16)]
    out['kalan'] = ilerleme[-1][2] == 0 and ilerleme[0][2] > 0

    with tempfile.TemporaryDirectory() as d:
        # 1) yedi aralık + ara kayıt; 2) yeni nesne + iptal; 3) yeni nesne ile bitir.
        s.start(U)
        kayit = un.Recorder(a, duvar)
        un.run(s, a, steps=7, recorder=kayit, checkpoint=d, setup=dict(ad='kisa'), **ortak)
        _, z, *_ = vaka(turbulansli)
        kayit2 = un.Recorder(a, duvar)
        un.load_checkpoint(d, z, a, kayit2, setup=dict(ad='kisa'))
        n = [0]
        def iptal():
            n[0] += 1
            return n[0] > 23                          # iç yinelemenin ortasına düşer
        r2 = un.run(z, a, steps=9, recorder=kayit2, checkpoint=d, setup=dict(ad='kisa'),
                    cancel=iptal, poll_interval_s=0.0, **ortak)
        out['iptal'] = [r2['reason'], r2['intervals_done'] < 9]
        _, y, *_ = vaka(turbulansli)
        kayit3 = un.Recorder(a, duvar)
        belge = un.load_checkpoint(d, y, a, kayit3, setup=dict(ad='kisa'))
        kalan = 16 - belge['steps']
        r3 = un.run(y, a, steps=kalan, recorder=kayit3, checkpoint=d, setup=dict(ad='kisa'), **ortak)
        k3 = kayit3.arrays()
        out['bit_ayni'] = _esit(y.state()['U'], son['U']) and y.state()['time'] == son['time']
        out['kayit_ayni'] = all(np.array_equal(k3[q], tam_kayit[q])
                                for q in ('time', 'mass', 'force', 'modes'))
        out['istatistik_ayni'] = bool(np.array_equal(kayit3.mean, tam.mean)
                                      and np.array_equal(kayit3.square, tam.square))
        out['parca'] = len(belge['records'])
        # Bozuk ve uymayan ara kayıt adlı ret.
        import pathlib

        from tests.cfd_native.test_e3_ortak import hata_adi
        ret = {}
        ret['kurulum'] = hata_adi(un.load_checkpoint, d, y, a, None, dict(ad='baska'))[1][:19]
        b = dict(a, blocks=[dict(q, nodes=q['nodes'] * 1.0001) for q in a['blocks']])
        ret['ag'] = hata_adi(un.load_checkpoint, d, y, b, None, dict(ad='kisa'))[1][:19]
        f = next(pathlib.Path(d).glob('durum_*.npz'))
        ham = bytearray(f.read_bytes())
        ham[len(ham) // 2] ^= 1
        f.write_bytes(ham)
        ret['bozuk'] = hata_adi(un.load_checkpoint, d, y, a, None, dict(ad='kisa'))[1][:18]
        out['ret'] = ret
    # Süre bütçesi: ilk aralığın içinde biter, durum başlangıçtır.
    s.start(U)
    r4 = un.run(s, a, steps=3, time_budget_s=1e-6, **ortak)
    out['butce'] = [r4['reason'], r4['intervals_done'], _esit(s.state()['U'], U)]
    # Basınç dalgası gerçekten içeri girdi; eksenel simetrik akışta yan kuvvet yok.
    F = tam_kayit['force'][:, duvar].sum(1)
    yan = tam.map.side_force_from_mode(tam_kayit['modes'][..., 1])
    out['yan'] = float(np.abs(yan).max() / np.abs(F[:, 0]).max())
    # Kalan yan kuvvet iç yinelemenin artığıdır (süpürme sırası simetrik değil): sıkı
    # iç hedefle kaybolur.
    s.start(U)
    siki = un.Recorder(a, duvar)
    un.run(s, a, steps=4, recorder=siki, options=dict(drop=9.0, forcing_min=1e-3), **ortak)
    out['yan_siki'] = float(np.abs(siki.map.side_force_from_mode(
        siki.arrays()['modes'][..., 1])).max() / np.abs(F[:, 0]).max())
    out['cikis_oynama'] = float(np.ptp(tam_kayit['mass'][:, cikis].sum(1)))
    return out


def olc_surdurme_sa():
    return olc_surdurme(True)


@pytest.mark.parametrize('islev', ('olc_surdurme', 'olc_surdurme_sa'))
def test_ara_kayit_bit_ayni_ve_iptal(islev):
    s = olc('fast', islev)
    assert s['tam']['reason'] == 'completed' and s['tam']['n'] == 16
    assert s['tam']['dusus'] >= 2.0 and 0 < s['ic_zaman'][2] <= 0.1 * (1 + 1e-9)
    assert s['ilerleme'] and s['kalan']
    assert s['iptal'] == ['cancelled', True]
    assert s['sinir_ani']
    assert s['bit_ayni'] and s['kayit_ayni'] and s['istatistik_ayni']
    assert s['parca'] == 2
    assert s['ret'] == dict(kurulum='checkpoint_mismatch', ag='checkpoint_mismatch',
                            bozuk='checkpoint_corrupt')
    assert s['butce'] == ['time_budget', 0, True]
    assert s['yan'] < 1e-4 and s['yan_siki'] < 1e-9 and s['cikis_oynama'] > 0


def olc_alt_adim():
    """Yakınsamayan aralık alt adımlarla geçilir; kayıt zamanı eşit aralıklı kalır."""
    import numpy as np

    from hrma.cfd3d import unsteady as un
    from tests.cfd_native.test_e3_ortak import hata_adi
    a, s, U, duvar, cikis = vaka()
    dt = 6.0 * min(float(d.min()) for d in s.local_dt(U, 1.0))
    s.start(U)
    kayit = un.Recorder(a)
    # Karşı basınç basamağı: o aralıkta iki Newton adımı beş onluğa yetmez.
    t = np.array([0.0, 4.5, 4.6, 40.0]) * dt
    basamak = un.TabulatedPressure(t, [3.2e5, 3.2e5, 2.0e5, 2.0e5])
    r = un.run(s, a, dt=dt, steps=10, boundary={q: basamak for q in cikis}, recorder=kayit,
               options=dict(max_iterations=2, drop=5.0))
    z = kayit.arrays()['time']
    out = dict(reason=r['reason'], n=r['intervals_done'], bolunen=r['inner']['split_intervals'],
               aralik=float(np.max(np.abs(np.diff(z) / dt - 1))) if len(z) > 1 else None,
               alt=[int(q) for q in kayit.arrays()['inner'][:, 5]])
    s.start(U)
    kotu = un.run(s, a, dt=dt, steps=2, options=dict(max_iterations=1, drop=11.0))
    out['yakinsamayan'] = [kotu['status'], kotu['reason'], kotu['intervals_done'],
                           _esit(s.state()['U'], U)]
    s.start(U)
    kisa = un.TabulatedPressure([0.0, 1.5 * dt], [3.2e5, 3.2e5])
    out['cizelge'] = hata_adi(lambda: un.run(s, a, dt=dt, steps=3,
                                             boundary={q: kisa for q in cikis}))[1][:21]
    s.start(U)
    r = un.ramp(s, a, dt_first=dt / 5, dt=dt, hold=2)
    out['rampa'] = [r['reason'], s.steps, r['dt_s'] == dt,
                    abs(s.time / (2 * dt * (1 + 1 / 2 + 1 / 4 + 1 / 8)) - 1) < 1e-12]
    out['girdi'] = hata_adi(lambda: un.run(s, a, dt=-1.0, steps=3))[1][:9]
    return out


def test_alt_adim_ve_adli_ret():
    s = olc('fast', 'olc_alt_adim')
    assert s['reason'] == 'completed' and s['n'] == 10
    assert s['bolunen'] >= 1 and s['aralik'] < 1e-9
    assert all(q & (q - 1) == 0 for q in s['alt'])
    assert s['yakinsamayan'] == ['not_converged', 'max_iterations', 0, True]
    assert s['rampa'] == ['completed', 8, True, True]
    assert s['cizelge'] == 'boundary_out_of_range' and s['girdi'] == 'bad_input'


def test_butce_tablosu_olculmeyeni_bos_birakir():
    from hrma.cfd3d import unsteady as un
    s = un.cost_table([dict(cells=1000, duration_s=0.065, dt_s=5e-6, calls_per_step=10.0),
                       dict(cells=1000, duration_s=0.065, dt_s=5e-6, calls_per_step=None)], 1e-6)
    assert s[0]['steps'] == 13000 and s[0]['days'] == pytest.approx(130.0 / 86400)
    assert s[1]['steps'] == 13000 and s[1]['days'] is None
