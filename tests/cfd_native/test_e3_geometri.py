# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · ölçüler ve ağ denetimi (``native/cfd/src/e3_metrics.hpp``).

Ölçütler G1–G3: ``native/cfd/tools/euler3d/KABUL_3B.md``.
"""

from __future__ import annotations

import copy

import pytest

from tests.cfd_native.test_e3_ortak import HAVA, YAPILAR, hata_adi, olcum

G1_KAPANIS = 1e-14
G2_HACIM = 1e-12


def _cekirdek(a, **k):
    import hrma_cfd_native as m
    return m.e3.Euler3D(a, **{**HAVA, **k})


def _aglar():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    x = o.izgara_dugumleri((6, 5, 4), o.bukum)
    a = o.tek_blok(x, o.hepsi('slip_wall'))
    r = np.random.default_rng(11)
    ic = np.zeros(x.shape)
    ic[1:-1, 1:-1, 1:-1] = 0.03 * r.uniform(-1, 1, (5, 4, 3, 3))
    return {
        'bukum': a,
        'rastgele': o.tek_blok(x + ic, o.hepsi('slip_wall')),
        'bolunmus': o.ikiye_bol(a, 2, o.DONUS_B),
        'halka': o.halka_dilimi((5, 4, 4)),
        'dilim': o.lule_dilimi(12, 4, 3, np.radians(30.0)),
        'oh': o.lule_oh(10, 4, 3),
    }


def olc_olculer():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = {}
    for ad, a in _aglar().items():
        c = _cekirdek(a)
        r = c.mesh_report()
        hacim = yuz = 0.0
        for b, blok in enumerate(a['blocks']):
            g = c.metrics(b)
            hacim = max(hacim, float(np.max(np.abs(
                g['volume'] / o.k_hacim(blok['nodes']) - 1))))
            S, _ = o.k_yuzler(blok['nodes'])
            for d, q in enumerate(('face_i', 'face_j', 'face_k')):
                yuz = max(yuz, float(np.max(np.abs(g[q] - S[d]))
                                     / np.max(np.abs(S[d]))))
        s[ad] = dict(kapanis=r['worst_closure'], hacim=hacim, yuz=yuz,
                     dugum=r['worst_node_gap'])
    # Tam çevre lülesinin toplam hacmi: çokgen kesitli dönel cisim (bağımsız).
    nc = 4
    z, rw = o.sivi_duvar(10)
    n = 4 * nc
    cokgen = 0.5 * n * np.sin(2 * np.pi / n)
    dz = np.diff(z)
    bek = float(np.sum(cokgen * dz * (rw[1:] ** 2 + rw[1:] * rw[:-1] + rw[:-1] ** 2) / 3))
    c = _cekirdek(_aglar()['oh'])
    s['oh_hacim'] = sum(float(c.metrics(b)['volume'].sum()) for b in range(5)) / bek - 1
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kapanis_hacim_ve_yuz_vektoru(cfg):
    s = olcum(cfg, 'test_e3_geometri', 'olc_olculer')
    toplam = s.pop('oh_hacim')
    print(f'BİLGİ [{cfg}] {s} OH toplam hacim {toplam:.1e}')
    for ad, q in s.items():
        assert q['kapanis'] <= G1_KAPANIS, ad
        assert q['hacim'] <= G2_HACIM and q['yuz'] <= G2_HACIM, ad
        assert q['dugum'] <= 1e-12, ad
    assert abs(toplam) <= G2_HACIM


def olc_retler():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    x = o.izgara_dugumleri((4, 4, 4), o.bukum)
    iyi = o.ikiye_bol(o.tek_blok(x, o.hepsi('slip_wall')), 2)

    def boz(f):
        a = copy.deepcopy(iyi)
        f(a)
        return hata_adi(_cekirdek, a)

    def dugum(a):
        a['blocks'][1]['nodes'][0, 2, 2, 1] += 1e-6

    def sol_elli(a):
        a['blocks'][0]['nodes'] = np.ascontiguousarray(a['blocks'][0]['nodes'][:, ::-1])

    def cokuk(a):
        a['blocks'][0]['nodes'][0] = a['blocks'][0]['nodes'][1]

    def sifir_yuz(a):
        # j- yüzü bir doğruya çöker; yama 'slip_wall' olduğu için ret.
        for b in a['blocks']:
            b['nodes'][:, 0] = b['nodes'][:, 0, :1]

    s = dict(
        iyi=hata_adi(_cekirdek, iyi),
        dugum=boz(dugum),
        bosluk=boz(lambda a: a['patches'].pop()),
        cift=boz(lambda a: a['patches'].append(dict(a['patches'][0]))),
        aralik=boz(lambda a: a['patches'][0].update(range=[[0, 5], [0, 4]])),
        transform=boz(lambda a: a['interfaces'][0].update(transform=[1, 1, 3])),
        normal_isaret=boz(lambda a: a['interfaces'][0].update(transform=[-1, 2, 3])),
        teget_isaret=boz(lambda a: a['interfaces'][0].update(transform=[1, -2, 3])),
        donus=boz(lambda a: a['interfaces'][0].update(rotation_deg=1.0)),
        sol_elli=boz(sol_elli), cokuk=boz(cokuk), sifir_yuz=boz(sifir_yuz),
        sema=boz(lambda a: a.update(schema='baska/1')),
        birim=boz(lambda a: a.update(length_unit='mm')),
        tur=boz(lambda a: a['patches'][0].update(kind='bilinmeyen')),
        viskoz=boz(lambda a: a['patches'][0].update(kind='noslip_adiabatic')),
        eksik=boz(lambda a: a['patches'][0].update(kind='inlet_total', params={'p0': 1e5})),
        fazla=boz(lambda a: a['patches'][0].update(params={'q': 1.0})),
        nan=boz(lambda a: a['blocks'][0]['nodes'].__setitem__((0, 0, 0, 0), np.nan)),
        ince=hata_adi(_cekirdek, o.tek_blok(o.izgara_dugumleri((4, 1, 4)),
                                            o.hepsi('slip_wall'))),
    )
    a = copy.deepcopy(iyi)
    a['patches'][0]['kind'] = 'noslip_adiabatic'
    s['viskoz_acik_secim'] = hata_adi(_cekirdek, a, noslip_as_slip=True)
    return s


BEKLENEN = dict(dugum='arayuz/dugum', bosluk='kaplama/bosluk', cift='kaplama/cift',
                aralik='topoloji/aralik', transform='arayuz/transform',
                normal_isaret='arayuz/transform', teget_isaret='arayuz/dugum',
                donus='arayuz/dugum', sol_elli='hucre/hacim', cokuk='hucre/hacim',
                sifir_yuz='yuz/alan', sema='sema', birim='sema', tur='yama/tur',
                viskoz='yama/tur', eksik='yama/parametre', nan='blok/dugum',
                ince='yama/kalinlik')


@pytest.mark.parametrize('cfg', YAPILAR)
def test_bozuk_ag_adiyla_reddedilir(cfg):
    s = olcum(cfg, 'test_e3_geometri', 'olc_retler')
    assert s['iyi'][0] == 'KABUL', s['iyi']
    assert s['viskoz_acik_secim'][0] == 'KABUL'
    assert s['fazla'][0] == 'ValueError' and 'bilinmeyen anahtar' in s['fazla'][1]
    for ad, kod in BEKLENEN.items():
        sinif, ileti = s[ad]
        assert sinif == 'MeshError' and f'[{kod}]' in ileti, (ad, sinif, ileti)
