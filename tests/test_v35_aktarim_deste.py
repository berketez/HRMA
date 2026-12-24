# -*- coding: utf-8 -*-
"""V3.5 AKTARIM — desteler (.inp / .cdb / .bdf) bağımsız geri okuma.

Beklentiler: kapalı biçimli silindir (Pappus hacmi, p·π·a²), bu dosyada elle
kurulan ağ ve dış okuyucular (pyNastran, ansys-mapdl-reader). Okuyucular
yazıcı modüllerini KULLANMAZ. Ölçüt sınırları yazıcı koşmadan önce
``docs/scofield/raw/OH/V35/aktarim/kabul_olcutu.md`` dosyasına yazıldı.
"""
import ast
import gzip
import json
import math
import pathlib
import re

import numpy as np
import pytest
import scipy.sparse as sp
from scipy.sparse.linalg import spsolve

from hrma.export.transfer import abaqus_inp, limits, mapdl_cdb, nastran_bdf
from hrma.export.transfer import sources, textsafe
from hrma.export.transfer.model import (AxisymModel, Material, ThermalStep,
                                        TransferInputError,
                                        end_traction_pressure)
from hrma.export.transfer.numfmt import (deck_number, fortran_e21_13e3,
                                         nastran_field)
from tests.support.kanit import kanit_gerekli

A, B, L, P = 0.050, 0.080, 0.200, 10.0e6     # kalın cidar silindir [m, Pa]
E, NU = 200.0e9, 0.30
OFFSET = 0.35
KOK = pathlib.Path(__file__).resolve().parents[1]
GIRDI = KOK / 'docs' / 'scofield' / 'raw' / 'OH' / 'V35' / 'aktarim' / 'girdi'


def yanit(ad):
    with gzip.open(kanit_gerekli(GIRDI / f'{ad}.json.gz')) as f:
        return json.load(f)


def kamara_boyu(motor):
    return json.loads(kanit_gerekli(GIRDI / 'chamber_length.json').read_text(
        encoding='utf-8'))['chamber_length_m'][motor]


def silindir(n_ax=12, n_rad=6, *, uc_kuvveti=0.0, mesnet='END_ZMIN',
             boy=L, z0=-0.05, baslik='Lame cylinder', **degisen):
    """HRMA ağ üreticisinden bağımsız, elle kurulan silindir ağı."""
    z = z0 + np.linspace(0.0, boy, n_ax + 1)
    r = np.linspace(A, B, n_rad + 1)
    nodes = np.array([(zi, rj) for zi in z for rj in r])
    grid = np.arange(len(nodes)).reshape(n_ax + 1, n_rad + 1)
    elems = [(grid[i, j], grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1])
             for i in range(n_ax) for j in range(n_rad)]
    basinc = [(i * n_rad, 4, P) for i in range(n_ax)]
    if uc_kuvveti:
        p_uc = end_traction_pressure(nodes, grid[0], uc_kuvveti)
        basinc += [(j, 1, p_uc) for j in range(n_rad)]
    kw = dict(kind='structural', title=baslik, nodes_zr_m=nodes, elems=elems,
              node_grid=grid, z_offset_m=OFFSET, frame='cad',
              material=Material('STEEL_TEST', E_Pa=E, nu=NU,
                                density_kg_m3=7850.0, expansion_1_K=1.2e-5),
              pressures=basinc, fixed_axial_sets=(mesnet,))
    kw.update(degisen)
    return AxisymModel(**kw)


# ---------------------------------------------------------------------------
# Bağımsız okuyucular: {dugum: (r, z)}, {eleman: (n1..n4)}, [(el, yuz, p)]
# ---------------------------------------------------------------------------
def oku_inp(metin):
    dugum, eleman, yuk, film, kume, anahtar = {}, {}, [], [], {}, None
    par = {}
    for satir in metin.splitlines():
        if satir.startswith('**'):
            continue
        if satir.startswith('*'):
            parca = [p.strip() for p in satir[1:].split(',')]
            anahtar = parca[0].upper()
            par = dict(p.upper().split('=') for p in parca[1:] if '=' in p)
            continue
        alan = [a.strip() for a in satir.split(',')]
        if anahtar == 'NODE':
            dugum[int(alan[0])] = (float(alan[1]), float(alan[2]))
        elif anahtar == 'ELEMENT':
            eleman[int(alan[0])] = tuple(int(a) for a in alan[1:])
        elif anahtar == 'DLOAD':
            yuk.append((int(alan[0]), int(alan[1][1:]), float(alan[2])))
        elif anahtar == 'FILM':
            film.append((int(alan[0]), int(alan[1][1:]), float(alan[2]), float(alan[3])))
        elif anahtar == 'NSET':
            kume.setdefault(par['NSET'], []).extend(int(a) for a in alan if a)
    return {'dugum': dugum, 'eleman': eleman, 'yuk': yuk, 'film': film, 'kume': kume}


def oku_cdb(metin):
    dugum, eleman, yuk, film, kume = {}, {}, [], {}, {}
    satirlar = iter(metin.splitlines())
    for satir in satirlar:
        if satir.startswith('NBLOCK'):
            next(satirlar)
            for s in satirlar:
                if s.startswith('N,'):
                    break
                sayi = [float(s[27 + 21 * k:48 + 21 * k]) for k in range(2)]
                dugum[int(s[:9])] = tuple(sayi)
        elif satir.startswith('EBLOCK'):
            next(satirlar)
            for s in satirlar:
                if s.strip() == '-1':
                    break
                alan = [int(s[k:k + 10]) for k in range(0, len(s), 10)]
                eleman[alan[10]] = tuple(alan[11:11 + alan[8]])
        elif satir.startswith('CMBLOCK'):
            _, ad, _, n = [p.strip() for p in satir.split(',')]
            next(satirlar)
            kume[ad] = []
            while len(kume[ad]) < int(n):
                s = next(satirlar)
                kume[ad] += [int(s[k:k + 10]) for k in range(0, len(s), 10)]
        elif satir.startswith('SFE'):
            _, e, f, tur, kval, v = [p.strip() for p in satir.split(',')]
            if tur == 'PRES':
                yuk.append((int(e), int(f), float(v)))
            else:
                film.setdefault((int(e), int(f)), {})[int(kval)] = float(v)
    return {'dugum': dugum, 'eleman': eleman, 'yuk': yuk, 'kume': kume,
            'film': [(e, f, d[2], d[0]) for (e, f), d in film.items()]}


def oku_bdf(metin, tmp_path):
    pytest.importorskip('pyNastran')
    from pyNastran.bdf.bdf import BDF
    yol = tmp_path / 'deste.bdf'
    yol.write_text(metin, encoding='ascii')
    m = BDF(debug=None)
    m.read_bdf(str(yol), xref=False)
    eleman = {e: tuple(c.nodes) for e, c in m.elements.items()}
    assert {c.type for c in m.elements.values()} == {'CQUADX4'}
    yuk = []
    for y in m.loads[1]:
        ciftler = [frozenset((eleman[y.eid][k], eleman[y.eid][(k + 1) % 4]))
                   for k in range(4)]
        yuk.append((y.eid, ciftler.index(frozenset((y.ga, y.gb))) + 1, y.pa))
        assert y.pa == y.pb and y.theta == 0.0
    return {'dugum': {n: (g.xyz[0], g.xyz[2]) for n, g in m.nodes.items()},
            'eleman': eleman, 'yuk': yuk, 'model': m,
            'kume': {'SPC': sorted(n for s in m.spcs[1] for n in s.nodes)}}


def isaretli_alan(d, e):
    p = np.array([d['dugum'][n] for n in e])
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1)
                              - np.roll(p[:, 0], -1) * p[:, 1]))


def hacim(d):
    """Green: V = 2π ∮ (r²/2) dz — ürünün Pappus toplamından ayrı formül."""
    v = 0.0
    for e in d['eleman'].values():
        for a, b in zip(e, e[1:] + e[:1]):
            (r1, z1), (r2, z2) = d['dugum'][a], d['dugum'][b]
            v += 2 * math.pi * (z2 - z1) * (r1 * r1 + r1 * r2 + r2 * r2) / 6
    return v


def eksenel_bileske(d, yuzler=None):
    """Σ p·ΔA (kesit alanı farkı); +z çıkışa doğru, basınç elemana doğru."""
    t = 0.0
    for e, f, p in d['yuk']:
        if yuzler and f not in yuzler:
            continue
        uc = d['eleman'][e]
        r1, r2 = d['dugum'][uc[f - 1]][0], d['dugum'][uc[f % 4]][0]
        t += p * math.pi * (r2 * r2 - r1 * r1)
    return t


def q4_coz(d, E, nu, bbar=False):
    """Destedeki modeli çözen bağımsız eksenel simetrik Q4 (2×2 Gauss).

    HRMA çözücüsünden ayrı yazıldı ((r, z) sırası, kendi B ve yük vektörü).
    ``bbar``: hacimsel gerinim eleman ortalamasıyla değiştirilir (Hughes, The
    Finite Element Method, Böl. 4.5). Döner: (u (N, 2), von Mises (M, 4)).
    """
    nd = np.array([d['dugum'][i + 1] for i in range(len(d['dugum']))])
    el = np.array([d['eleman'][i + 1] for i in range(len(d['eleman']))]) - 1
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    D = np.diag([2 * mu] * 3 + [mu])                       # rr, zz, tt, rz
    D[:3, :3] += lam
    XI, ET = np.array([-1, 1, 1, -1.0]), np.array([-1, -1, 1, 1.0])
    X, M, Bs, ws = nd[el], len(el), [], []
    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, e = a / math.sqrt(3), b / math.sqrt(3)
        N = (1 + x * XI) * (1 + e * ET) / 4
        dN = np.array([XI * (1 + e * ET), ET * (1 + x * XI)]) / 4
        J = np.einsum('ka,mai->mki', dN, X)
        g = np.einsum('mik,ka->mia', np.linalg.inv(J), dN)
        r = X[:, :, 0] @ N
        B = np.zeros((M, 4, 8))
        B[:, 0, 0::2], B[:, 1, 1::2] = g[:, 0], g[:, 1]
        B[:, 2, 0::2] = N / r[:, None]
        B[:, 3, 0::2], B[:, 3, 1::2] = g[:, 1], g[:, 0]
        Bs.append(B)
        ws.append(2 * math.pi * r * np.linalg.det(J))
    if bbar:
        ort = sum(w[:, None] * B[:, :3].sum(axis=1)
                  for w, B in zip(ws, Bs)) / sum(ws)[:, None]
        for B in Bs:
            B[:, :3] += ((ort - B[:, :3].sum(axis=1)) / 3)[:, None, :]
    K = sum(np.einsum('m,mia,ij,mjb->mab', w, B, D, B) for w, B in zip(ws, Bs))
    dof = np.stack([2 * el, 2 * el + 1], axis=-1).reshape(M, 8)
    n = 2 * len(nd)
    A_ = sp.coo_matrix((K.ravel(), (np.repeat(dof, 8, 1).ravel(),
                                    np.tile(dof, (1, 8)).ravel())), (n, n)).tocsr()
    F = np.zeros(n)
    for e, f, p in d['yuk']:
        i, j = el[e - 1][f - 1], el[e - 1][f % 4]
        t = nd[j] - nd[i]
        for k, m in ((i, j), (j, i)):
            F[[2 * k, 2 * k + 1]] += 2 * math.pi * p * np.array(
                [-t[1], t[0]]) * (2 * nd[k, 0] + nd[m, 0]) / 6
    tutulan = 2 * np.array(d['kume']['END_ZMIN']) - 1
    serbest = np.setdiff1d(np.arange(n), tutulan)
    u = np.zeros(n)
    u[serbest] = spsolve(A_[serbest][:, serbest].tocsc(), F[serbest])
    s = np.stack([np.einsum('ij,mja,ma->mi', D, B, u[dof]) for B in Bs], axis=1)
    vm = np.sqrt(0.5 * ((s[..., 0] - s[..., 1]) ** 2 + (s[..., 1] - s[..., 2]) ** 2
                        + (s[..., 2] - s[..., 0]) ** 2) + 3 * s[..., 3] ** 2)
    return u.reshape(-1, 2), vm


def destele(model, tmp_path):
    return {'inp': oku_inp(abaqus_inp.write_inp(model)),
            'cdb': oku_cdb(mapdl_cdb.write_cdb(model)),
            'bdf': oku_bdf(nastran_bdf.write_bdf(model), tmp_path)}


TOL = {'inp': 1e-12, 'cdb': 1e-12, 'bdf': 1e-9}


# ---------------------------------------------------------------------------
class TestUcDesteAyniModel:
    def test_koordinat_baglanti_yuk_ayni(self, tmp_path):
        m = silindir(uc_kuvveti=P * math.pi * A * A, mesnet='END_ZMAX')
        d = destele(m, tmp_path)
        bek = {i + 1: (r, z + OFFSET) for i, (z, r) in enumerate(m.nodes_zr_m)}
        for ad, x in d.items():
            assert len(x['dugum']) == 13 * 7 and len(x['eleman']) == 72, ad
            sapma = max(abs(x['dugum'][n][k] - bek[n][k]) for n in bek for k in (0, 1))
            assert sapma <= TOL[ad] * L, (ad, sapma)
            assert x['eleman'] == d['inp']['eleman'], ad
            assert min(isaretli_alan(x, e) for e in x['eleman'].values()) > 0, ad
            assert sorted((e, f) for e, f, _ in x['yuk']) == sorted(
                [(6 * i + 1, 4) for i in range(12)] + [(j + 1, 1) for j in range(6)])
        zmax = [n for n, (_, z) in bek.items() if abs(z - (L - 0.05 + OFFSET)) < 1e-12]
        assert d['inp']['kume']['END_ZMAX'] == d['cdb']['kume']['END_ZMAX'] == zmax
        assert d['bdf']['kume']['SPC'] == zmax

    def test_hacim_silindir_kapali_bicim(self, tmp_path):
        bek = math.pi * (B * B - A * A) * L
        for ad, x in destele(silindir(), tmp_path).items():
            assert abs(hacim(x) / bek - 1) <= TOL[ad], ad
        assert abs(silindir().volume_m3() / bek - 1) <= 1e-12

    def test_uc_kuvveti_toplami_tam(self, tmp_path):
        """Kapalı uç: yüz çekişinin toplamı −p·π·a² (Lamé kapalı uç yükü)."""
        F = P * math.pi * A * A
        d = destele(silindir(uc_kuvveti=F, mesnet='END_ZMAX'), tmp_path)
        for ad, x in d.items():
            assert abs(eksenel_bileske(x, (1,)) / -F - 1) <= max(TOL[ad], 1e-10), ad
            assert eksenel_bileske(x, (4,)) == 0.0        # silindirde ΔA = 0

    def test_konik_ic_yuzde_basinc_kesit_alani_farki(self, tmp_path):
        """Konik iç yüz: Σ p dA_z = p·π(r_1² − r_2²)'nin işaretlisi (kapalı biçim)."""
        m = silindir()
        nodes = m.nodes_zr_m.copy()
        k = (nodes[:, 0] + 0.05) / L
        nodes[:, 1] = nodes[:, 1] - 0.02 * k * (B - nodes[:, 1]) / (B - A)
        m2 = silindir(nodes_zr_m=nodes)
        # iç yarıçap 50 → 30 mm daralır: basınç çıkışa (+z) doğru iter.
        bek = P * math.pi * (0.050 ** 2 - 0.030 ** 2)
        assert abs(m2.pressure_resultant()[0] / bek - 1) < 1e-12
        for ad, x in destele(m2, tmp_path).items():
            assert abs(eksenel_bileske(x) / bek - 1) <= max(TOL[ad], 1e-10), ad


class TestDisOkuyucular:
    def test_mapdl_reader_archive(self, tmp_path):
        reader = pytest.importorskip('ansys.mapdl.reader')
        m = silindir()
        yol = tmp_path / 'deste.cdb'
        yol.write_text(mapdl_cdb.write_cdb(m), encoding='ascii')
        ar = reader.Archive(str(yol), parse_vtk=False)
        assert ar.n_node == 91 and ar.n_elem == 72
        np.testing.assert_allclose(ar.nodes[:, :2], m.deck_coords(), rtol=0, atol=1e-13)
        assert [list(map(int, e)) for e in ar.ekey] == [[1, 182]]
        assert ar.key_option[1] == [[3, 1]]
        el = np.array([e[10:14] for e in ar.elem])
        np.testing.assert_array_equal(el, m.deck_elems + 1)
        assert set(ar.node_components) == {
            'INNER_SURFACE', 'OUTER_SURFACE', 'END_ZMIN', 'END_ZMAX'}
        assert set(ar.element_components) == {
            'E_INNER_SURFACE', 'E_OUTER_SURFACE', 'E_END_ZMIN', 'E_END_ZMAX'}

    def test_pynastran_malzeme_ve_kisit(self, tmp_path):
        d = oku_bdf(nastran_bdf.write_bdf(silindir()), tmp_path)['model']
        mat = d.materials[1]
        assert (mat.e, mat.nu, mat.rho) == (E, NU, 7850.0)
        assert d.properties[1].type == 'PSOLID' and d.properties[1].mid == 1
        assert {g.ps for g in d.nodes.values()} == {'2456'}
        assert d.spcs[1][0].components == '3'
        assert d.sol == 101

    def test_cdb_malzeme_satirlari(self):
        metin = mapdl_cdb.write_cdb(silindir())
        bul = {m[1].strip(): float(m[2]) for m in re.finditer(
            r'^MPDATA,R5\.0, 1,(\w+ *),\s*1, 1, ([^,]+),$', metin, re.M)}
        assert bul == {'EX': E, 'PRXY': NU, 'DENS': 7850.0, 'ALPX': 1.2e-5}


class TestYayimlananModel:
    """Uç yanıtı → deste → bağımsız okuma/çözüm ⟷ uç yanıtının sayıları."""

    @pytest.mark.parametrize('motor', ['hybrid', 'solid'])
    def test_deste_cozulen_modeli_tasir(self, tmp_path, motor):
        """K1–K4 ve K8: desteyi okuyan üçüncü çözüm yayımlanan tepeyi verir."""
        y = yanit(f'{motor}_fea_structural_response')['fea']
        boy = kamara_boyu(motor)
        m = sources.structural_model(y, motor, boy).model
        ham = np.array(y['mesh']['nodes'])
        kd = y['meta']['cozucu']['kuvvet_dengesi']
        for ad, x in destele(m, tmp_path).items():
            assert (len(x['dugum']), len(x['eleman'])) == (
                y['mesh']['n_nodes'], y['mesh']['n_elems']), ad
            xy = np.array([x['dugum'][i + 1] for i in range(len(ham))])
            sapma = np.abs(xy - np.column_stack([ham[:, 1], ham[:, 0] + boy])).max()
            assert sapma <= TOL[ad] * np.ptp(ham[:, 0]), ad
            assert sum(f == 4 for _, f, _ in x['yuk']) == y['mesh']['n_axial'], ad
            assert eksenel_bileske(x, (4,)) == pytest.approx(
                kd['ic_basinc_eksenel_n'], rel=1e-8 if ad == 'bdf' else 1e-9), ad
            assert eksenel_bileske(x) == pytest.approx(
                kd['uygulanan_eksenel_yuk_n'], rel=1e-7), ad
        d = oku_inp(abaqus_inp.write_inp(m))
        mal = y['meta']['cozucu']['malzeme']
        _, vm = q4_coz(d, mal['E_Pa'], mal['nu'])
        assert vm.max() == pytest.approx(y['scalars']['von_mises_gauss_max_pa'], rel=1e-4)

    def test_iki_katmanli_cidar_yalniz_ag(self, tmp_path):
        y = yanit('liquid_fea_structural_response')
        with pytest.raises(TransferInputError) as h:
            sources.structural_model(y, 'liquid', kamara_boyu('liquid'))
        assert h.value.code == 'two_layer_not_supported'
        m = sources.mesh_only_model(y, 'liquid', kamara_boyu('liquid')).model
        metin = abaqus_inp.write_inp(m)
        assert '*STEP' not in metin and '*MATERIAL' not in metin
        d, c = oku_inp(metin), oku_cdb(mapdl_cdb.write_cdb(m))
        assert d['eleman'] == c['eleman'] and len(d['eleman']) == y['fea']['mesh']['n_elems']
        assert not d['yuk'] and not c['yuk']
        assert {k for k in c['kume'] if k.startswith('LAYER')} == {
            'LAYER_LINER', 'LAYER_CHANNELS', 'LAYER_CLOSEOUT'}

    def test_kati_kasa_ag_silindirinden_uzun(self):
        """Katıda L_k kasa boyudur; ağdaki kısaltılmış silindir onun yerine geçmez."""
        fea = yanit('solid_fea_structural_response')['fea']
        L_k, _ = sources.frame_offset(fea, kamara_boyu('solid'))
        assert L_k == 0.464 or L_k == pytest.approx(0.464, abs=1e-12)
        assert sources.frame_offset(fea)[0] is None
        z0 = min(z for z, _ in fea['mesh']['nodes'])
        assert L_k + z0 == pytest.approx(0.464 - 0.1382931668593933, abs=1e-12)

    def test_uyusmayan_kamara_boyu_cerceveyi_ispatsiz_birakir(self):
        fea = yanit('hybrid_fea_structural_response')['fea']
        L_k, kayit = sources.frame_offset(fea, kamara_boyu('hybrid') + 1e-3)
        assert L_k is None and kayit['check']['status'] == 'fail'

    @pytest.mark.parametrize('yol, deger, kod', [
        ('load_model.gamma', None, 'missing_field'),
        ('load_model.gamma', 1.0, 'invalid_field'),
        ('load_model.gamma', 1.3, 'pressure_resultant_mismatch'),
        ('load_model.p_c_pa', 3.0e6 * 1.001, 'pressure_resultant_mismatch'),
        ('load_model.distribution', 'coolant_uniform_closeout', 'unsupported_load'),
        ('meta.cozucu.malzeme.E_Pa', None, 'missing_field'),
        ('meta.cozucu.malzeme.nu', True, 'invalid_field'),
        ('meta.cozucu.kuvvet_dengesi.mesnet', 'arka_govde', 'unknown_support'),
        ('meta.kisit_duyarliligi.yayimlanan_kip', 'z_max', 'support_mismatch'),
        ('meta.cozucu.yukler.outer_pressure_Pa', 1e5, 'unsupported_load'),
        ('mesh.coordinate_units', 'mm', 'unexpected_unit'),
        ('mesh.nodes', [[0, 1], [2]], 'invalid_mesh'),
        ('mesh', None, 'not_modelled'),
    ])
    def test_bozuk_yanit_adli_ret(self, yol, deger, kod):
        fea = yanit('hybrid_fea_structural_response')['fea']
        dugum = fea
        *ara, son = yol.split('.')
        for k in ara:
            dugum = dugum[k]
        dugum[son] = deger
        with pytest.raises(TransferInputError) as h:
            sources.structural_model(fea, 'x', 0.7)
        assert h.value.code == kod

    @pytest.mark.parametrize('oku, yaz', [(oku_inp, abaqus_inp.write_inp),
                                          (oku_cdb, mapdl_cdb.write_cdb)])
    def test_film_yuku_yayimlanan_isi_gucunu_verir(self, oku, yaz):
        """M5: destedeki h ve T_gaz + yayımlanan son sıcaklık → ``qdot_inner_W[-1]``.

        Q = Σ h ∫ (T_gaz − T) 2πr ds; doğrusal kenarda kapalı biçim. Beklenti
        çözücünün enerji bütçesidir (uç yanıtı), yazıcının sayısı değil.
        """
        y = yanit('hybrid_fea_thermal_response')
        d = oku(yaz(sources.thermal_model(
            y, yanit('hybrid_wall_profile_response'), 'x').model))
        T, Q = y['fea']['fields']['temperature_final_K'], 0.0
        for e, f, t_gaz, h in d['film']:
            a, b = d['eleman'][e][f - 1], d['eleman'][e][f % 4]
            (r1, z1), (r2, z2) = d['dugum'][a], d['dugum'][b]
            Q += 2 * math.pi * h * math.hypot(r2 - r1, z2 - z1) * (
                t_gaz * (r1 + r2) / 2
                - (T[a - 1] * (2 * r1 + r2) + T[b - 1] * (r1 + 2 * r2)) / 6)
        assert Q == pytest.approx(y['fea']['energy']['qdot_inner_W'][-1], rel=1e-9)

    def test_baska_kosunun_gaz_profili_reddedilir(self):
        y = yanit('hybrid_fea_thermal_response')
        wp = yanit('hybrid_wall_profile_response')
        assert len(sources.thermal_model(y, wp, 'x').model.films) == y['fea']['mesh']['n_axial']
        wp['wall_profile']['h_g'] = [1.01 * h for h in wp['wall_profile']['h_g']]
        with pytest.raises(TransferInputError, match='wall_profile_mismatch'):
            sources.thermal_model(y, wp, 'x')


class TestTersMutasyon:
    """Bozulan model okuyucu denetimlerinde kırmızı vermelidir."""

    def test_ters_baglanti_reddedilir(self):
        m = silindir()
        with pytest.raises(TransferInputError, match='inverted_element'):
            silindir(elems=m.elems[:, [0, 3, 2, 1]])

    def test_yanlis_yuz_bileskeyi_bozar(self, tmp_path):
        F = P * math.pi * A * A
        m = silindir(uc_kuvveti=F, mesnet='END_ZMAX')
        m.pressures = [(e, 3 if f == 1 else f, p) for e, f, p in m.pressures]
        d = oku_inp(abaqus_inp.write_inp(m))
        assert abs(eksenel_bileske(d) / -F - 1) > 1.0

    def test_cerceve_kaymasi_yakalanir(self):
        d = oku_inp(abaqus_inp.write_inp(silindir(z_offset_m=OFFSET + 1e-3)))
        assert abs(min(z for _, z in d['dugum'].values()) - (OFFSET - 0.05)) > 9e-4


class TestSayiBicimi:
    KOTU = [4.7180852863378592e-05, -0.037997768989716199, 1.0, 193e9, -1.0 / 3e11,
            0.0, 7.0e-12, -14769183.386973644]

    @pytest.mark.parametrize('v', KOTU)
    def test_alan_uzunlugu_ve_geri_okuma(self, v):
        t = deck_number(v)
        assert len(t) <= limits.DECK_FIELD_MAX_CHARS
        assert float(t) == pytest.approx(v, rel=5e-13, abs=0)
        f = fortran_e21_13e3(v)
        assert len(f) == 21 and re.fullmatch(r' ?-?\d\.\d{13}E[+-]\d{3}', f)
        assert float(f) == pytest.approx(v, rel=1e-13, abs=0)
        n = nastran_field(v)
        assert len(n) <= 16 and '.' in n
        geri = float(re.sub(r'(?<=[\d.])([+-]\d+)$', r'e\1', n))
        assert geri == pytest.approx(v, rel=1e-9, abs=0)

    def test_on_yedi_basamak_siniri_asar(self):
        """M11: %.17g alanı 20 karakteri aşar (CalculiX 22 karakteri reddetti)."""
        assert max(len('%.17g' % v) for v in self.KOTU) > limits.DECK_FIELD_MAX_CHARS

    @pytest.mark.parametrize('v', [float('nan'), float('inf')])
    def test_sonlu_olmayan_sayi_reddedilir(self, v):
        for yaz in (deck_number, fortran_e21_13e3, nastran_field):
            with pytest.raises(ValueError):
                yaz(v)


class TestFailClosed:
    @pytest.mark.parametrize('degisen, kod', [
        ({'material': None}, 'missing_material'),
        ({'material': Material('X', E_Pa=E)}, 'missing_material_property'),
        ({'material': Material('X', E_Pa=float('nan'), nu=NU)}, 'missing_material_property'),
        ({'pressures': []}, 'incomplete_model'),
        ({'fixed_axial_sets': ()}, 'incomplete_model'),
        ({'fixed_axial_sets': ('ELSEWHERE',)}, 'invalid_support'),
        ({'pressures': [(0, 9, 1.0)]}, 'invalid_load'),
        ({'pressures': [(0, 4, float('inf'))]}, 'invalid_load'),
        ({'elems': [[0, 1, 2, 9999]]}, 'invalid_mesh'),
        ({'nodes_zr_m': [[0.0, float('nan')]]}, 'invalid_mesh'),
        ({'z_offset_m': float('nan')}, 'invalid_frame'),
        ({'kind': 'thermal'}, 'missing_material_property'),
    ])
    def test_adli_ret(self, degisen, kod):
        with pytest.raises(TransferInputError) as hata:
            silindir(**degisen)
        assert hata.value.code == kod

    def test_egik_uc_yuzune_uc_kuvveti_yazilmaz(self):
        with pytest.raises(TransferInputError, match='end_face_not_flat'):
            end_traction_pressure([[0.0, 0.05], [0.001, 0.08]], [0, 1], 100.0)


class TestEnjeksiyon:
    KOTU_AD = ('X\n*DLOAD\nEALL, P2, 9e9\r\n/SYS,rm -rf ~\n$ INCLUDE \'/etc/passwd\'\n'
               '\u2028*INCLUDE, INPUT=/etc/passwd $/SYS,id ! ${x} %x% Şüpheli "ı"')

    @staticmethod
    def _komutlar(metin, tur):
        s = metin.splitlines()
        if tur == 'inp':
            return [x for x in s if x.startswith('*') and not x.startswith('**')]
        if tur == 'cdb':
            return [x for x in s if not x.startswith('/COM')]
        return [x for x in s if not x.startswith('$')]

    @pytest.mark.parametrize('tur, yaz', [
        ('inp', abaqus_inp.write_inp), ('cdb', mapdl_cdb.write_cdb),
        ('bdf', nastran_bdf.write_bdf)])
    def test_dusman_metin_komut_uretemez(self, tur, yaz):
        temiz = yaz(silindir(baslik='clean'))
        kotu = yaz(silindir(baslik=self.KOTU_AD, notes=(self.KOTU_AD,)))
        assert self._komutlar(kotu, tur) == self._komutlar(temiz, tur)
        for im in ('$', '!', '%', '\r', '"') if tur != 'bdf' else ('!', '%', '\r', '"'):
            assert im not in kotu
        kotu.encode('ascii')

    def test_kume_ve_malzeme_adi_beyaz_listede(self):
        for ham in (self.KOTU_AD, '9=1,TYPE=X', '', None, '../../etc', 'ığüşöç'):
            assert re.fullmatch(r'[A-Z][A-Z0-9_]{0,31}', textsafe.card_name(ham, 'DEF'))

    def test_csv_formul_kacisi(self):
        for ham in ('=cmd|x', '+1', '-1', '@x', '\t=1+1'):
            assert textsafe.csv_text(ham)[0] == "'"


class TestTermalDeste:
    def test_film_satirlari_iki_destede_ayni(self):
        n_rad = 6
        filmler = [(i * n_rad, 4, 3000.0 - 10 * i, 900.0 + i) for i in range(12)]
        m = silindir(kind='thermal', pressures=[], fixed_axial_sets=(), films=filmler,
                     material=Material('G', density_kg_m3=1800.0, conductivity_W_mK=100.0,
                                       specific_heat_J_kgK=710.0),
                     thermal_step=ThermalStep(0.02, 512, 293.15))
        inp, cdb = abaqus_inp.write_inp(m), mapdl_cdb.write_cdb(m)
        bek = [(e + 1, f, t, h) for e, f, t, h in filmler]
        assert oku_inp(inp)['film'] == bek and oku_cdb(cdb)['film'] == bek
        assert 'TYPE=DCAX4' in inp and 'ET,        1,292' in cdb
        assert '*HEAT TRANSFER, DIRECT\n0.02, 10.24\n' in inp
        makro = mapdl_cdb.write_thermal_macro(m, 'x$/SYS,rm\n')
        assert 'CDREAD,DB,SYS_rm,cdb' in makro and 'EXPERIMENTAL' in makro


class TestNastranKapisi:
    def test_kapi_kaynak_yoksa_kapali(self):
        acik, neden = nastran_bdf.card_gate()
        assert acik is all(s['qrg'] for s in nastran_bdf.NASTRAN_CARD_SOURCES.values())
        assert acik or 'doğrulanmadı' in neden['tr']

    def test_her_yazilan_kartin_kaydi_var(self):
        kartlar = {re.match(r'[A-Z0-9]+', s)[0] for s in nastran_bdf.write_bdf(
            silindir()).split('BEGIN BULK\n')[1].splitlines()
            if s[0].isalpha() and s != 'ENDDATA'}
        assert kartlar == set(nastran_bdf.NASTRAN_CARD_SOURCES)


def test_yazicilar_uc_yanitini_gormez():
    """B1 F2: yazıcı modüllerinde yanıt okuyan katman ithal edilmez."""
    kok = pathlib.Path(abaqus_inp.__file__).parent
    for ad in ('abaqus_inp', 'mapdl_cdb', 'nastran_bdf', 'vtu', 'tables', 'materials'):
        yol = kok / f'{ad}.py'
        for n in ast.walk(ast.parse(yol.read_text(encoding='utf-8'))):
            if isinstance(n, ast.ImportFrom):
                assert 'sources' not in (n.module or '') and 'sources' not in {
                    a.name for a in n.names}, ad
