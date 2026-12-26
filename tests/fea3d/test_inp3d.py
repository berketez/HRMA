"""V308 FEA3D kalem 5 — CalculiX ``.inp`` yazıcı (``hrma.fea3d.inp3d``).

ccx GEREKTİRMEZ (CI'da koşar). Bekçiler:
* yapı: düğüm/eleman sayısı, C3D10 orta düğüm permütasyonu (9↔10), yüz
  yükü etiketi ``P{f+1}``, koordinat geri okuması, belirlenimcilik;
* kısıt bütünlüğü (19 Kas ccx bulgusu): ``*BOUNDARY`` ∪ ``*EQUATION``
  bağımlı DOF'ları = sabit ∪ slave; bağımlı DOF tekil, SPC'de yok, başka
  denklemde bağımsız terim değil (master'sız slave düşmez);
* güvenlik: istemci metni dosyaya girmez, sayı alanı ≤ 20 karakter, yol
  kapıları (göreli/olmayan dizin, kötü iş adı, var olan dosya, sembolik
  bağ), boyut tavanı (dosya oluşmaz), desteklenmeyen özellik adlı ret.
"""

import math
import os
import re

import numpy as np
import pytest

from hrma.fea3d import inp3d
from hrma.fea3d.constraints3d import constraint_rows, eliminate
from hrma.fea3d.inp3d import InpError, render_inp, write_inp
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (BodyForceLoad, CyclicSymmetry, DisplacementBC,
                              FilmLoad, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, NodalForceLoad,
                              PressureLoad, Pretension, Step)
from hrma.mesh.topology import TET10_TO_CCX
from tests.fea3d import lame_v1 as v1


def _bolumler(metin):
    """{anahtar kelime satırı: [veri satırları]} sırasıyla (liste)."""
    out = []
    for s in metin.splitlines():
        if s.startswith('**'):
            continue
        if s.startswith('*'):
            out.append((s, []))
        else:
            out[-1][1].append(s)
    return out


def _kisitli_doflar(model, metin):
    """(*BOUNDARY DOF'ları, *EQUATION bağımlıları, bağımsız terimler)."""
    nset = {}
    bol = _bolumler(metin)
    for k, veri in bol:
        if k.startswith('*NSET'):
            ad = k.split('NSET=')[1]
            nset[ad] = [int(x) for s in veri for x in s.split(',')]
    sinir, bagimli, bagimsiz = [], [], []
    for k, veri in bol:
        if k == '*BOUNDARY':
            for s in veri:
                a = [x.strip() for x in s.split(',')]
                dug = nset[a[0]] if a[0] in nset else [int(a[0])]
                for d in range(int(a[1]), int(a[2]) + 1):
                    sinir += [3 * (n - 1) + d - 1 for n in dug]
        if k == '*EQUATION':
            i = 0
            while i < len(veri):
                n_t = int(veri[i])
                girdi = []
                i += 1
                while len(girdi) < 3 * n_t:
                    girdi += [x.strip() for x in veri[i].split(',')]
                    i += 1
                terim = [(int(girdi[3 * t]), int(girdi[3 * t + 1]))
                         for t in range(n_t)]
                bagimli.append(3 * (terim[0][0] - 1) + terim[0][1] - 1)
                bagimsiz += [3 * (n - 1) + d - 1 for n, d in terim[1:]]
    return sinir, bagimli, bagimsiz


@pytest.fixture(scope='module')
def cevrimsel():
    model, m = v1.model_kur_sektor(2, 3, 3, math.pi / 6, kip='cyclic')
    return model, render_inp(model)


class TestYapi:
    def test_dugum_eleman_ve_permutasyon(self, cevrimsel):
        model, deck = cevrimsel
        bol = dict((k, v) for k, v in _bolumler(deck.text))
        dug = bol['*NODE, NSET=NALL']
        ele = bol['*ELEMENT, TYPE=C3D10, ELSET=EALL']
        assert len(dug) == model.n_nodes and len(ele) == model.n_elems
        e0 = [int(x) for x in ele[0].split(',')]
        assert e0[0] == 1
        assert e0[1:] == [int(n) + 1 for n in
                          model.elements[0][list(TET10_TO_CCX)]]
        # 9↔10 (sıfır tabanlı 8↔9) takası literal: ccx 9. düğüm = HRMA 10.
        assert e0[1 + 8] == model.elements[0][9] + 1
        assert e0[1 + 9] == model.elements[0][8] + 1
        X = np.array([[float(x) for x in s.split(',')[1:]] for s in dug])
        assert abs(X - model.nodes).max() <= 5e-15 * abs(model.nodes).max()

    def test_yuz_yuku_etiketi(self, cevrimsel):
        model, deck = cevrimsel
        bol = _bolumler(deck.text)
        dl = [v for k, v in bol if k == '*DLOAD'][0]
        yuz = model.groups['INNER'].ids
        assert len(dl) == len(yuz)
        for s, (e, f) in zip(dl, yuz):
            a = [x.strip() for x in s.split(',')]
            assert (int(a[0]), a[1]) == (e + 1, f'P{f + 1}')
            assert float(a[2]) == v1.P

    def test_belirlenimci_ve_imza(self, cevrimsel):
        model, deck = cevrimsel
        assert render_inp(model).text == deck.text
        assert f'** mesh_signature {model.mesh_signature_computed}' in \
            deck.text

    def test_kisit_butunlugu(self, cevrimsel):
        """19 Kas ccx bulgusu: master'sız slave (dönme düğümünde u_y = 0)
        yazılmıyordu → ccx'te serbest kaldı, çözüme rijit dönme girdi."""
        model, deck = cevrimsel
        sinir, bagimli, bagimsiz = _kisitli_doflar(model, deck.text)
        from hrma.fea3d.solve3d import _kisitlar
        sabit, _ = _kisitlar(model, bos_izin=True)
        T, g, bag, _ = eliminate(model.n_dof, sabit, np.zeros(sabit.size),
                                 constraint_rows(model))
        beklenen = set(range(model.n_dof)) - set(bag.tolist())
        assert set(sinir) | set(bagimli) == beklenen
        assert len(bagimli) == len(set(bagimli))
        assert not set(bagimli) & set(sinir)
        assert not set(bagimli) & set(bagimsiz)
        assert deck.info['n_mpc_zero_dofs'] >= 1
        assert deck.info['n_equations'] == len(bagimli)


class TestGuvenlik:
    def _kotu_adli(self):
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        g = {k: Group(*v) for k, v in m.groups.items()}
        return Model3D(
            nodes=m.nodes, elements=m.elems, element_type='tet10', groups=g,
            materials={'çelik\n*STEP\n*END STEP': Material3D(
                E=2e11, nu=0.3, source='kaynak\n*NODE')},
            sections={'ALL': 'çelik\n*STEP\n*END STEP'},
            bcs=(DisplacementBC('x\n*BOUNDARY\nNALL, 1, 3', 'N_X0',
                                (0, 1, 2)),),
            loads=(PressureLoad('p ** yorum', 'X1', 1e6),
                   NodalForceLoad('f', 'N_X1', (0.0, 0.0, -5.0))),
            steps=(Step('adım\n*END STEP', 'static', ('p ** yorum', 'f'),
                        ('displacement',)),),
            meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
            mesh_generator=m.generator, mesh_params=m.params)

    def test_istemci_metni_dosyaya_girmez(self):
        model = self._kotu_adli()
        deck = render_inp(model)
        metin = deck.text
        metin.encode('ascii')  # ASCII dışı (ç, ı) yok
        for parca in ('çelik', 'kaynak', 'yorum', 'adım', 'NALL, 1, 3'):
            assert parca not in metin
        assert metin.count('*STEP') == 1 and metin.count('*END STEP') == 1
        for k in re.findall(r'(?:NSET|ELSET|NAME)=([^,\s]+)', metin):
            assert inp3d.INP_NAME_RE.match(k), k
        assert deck.names['materials'] == {'çelik\n*STEP\n*END STEP': 'MAT_1'}
        assert '*CLOAD' in metin and 'NS_' in metin

    def test_sayi_alani_en_cok_20(self, cevrimsel):
        _, deck = cevrimsel
        for s in deck.text.splitlines():
            if s.startswith('*'):
                continue
            for alan in s.split(','):
                assert len(alan.strip()) <= inp3d.INP_FIELD_MAX, s
        assert max(len(inp3d._f(x)) for x in (
            -1.2345678901234567e-05, 3.0616169978683832e-18,
            -0.05000000000000001, -1e300)) <= 20

    @pytest.mark.parametrize('is_adi', ['../dis', 'a/b', '', '1abc', 'a b',
                                        'x' * 41, 'ç', None])
    def test_kotu_is_adi(self, tmp_path, cevrimsel, is_adi):
        with pytest.raises(InpError):
            write_inp(cevrimsel[0], str(tmp_path), is_adi)
        assert os.listdir(tmp_path) == []

    def test_dizin_kapilari(self, tmp_path, cevrimsel):
        model = cevrimsel[0]
        with pytest.raises(InpError):
            write_inp(model, 'goreli', 'is')
        with pytest.raises(InpError):
            write_inp(model, str(tmp_path / 'yok'), 'is')
        d = write_inp(model, str(tmp_path), 'is')
        assert os.path.isfile(d.info['path'])
        with pytest.raises(InpError, match='zaten var'):
            write_inp(model, str(tmp_path), 'is')
        hedef = tmp_path / 'baska.txt'
        hedef.write_text('dokunma')
        os.symlink(hedef, tmp_path / 'bag.inp')
        with pytest.raises(InpError):
            write_inp(model, str(tmp_path), 'bag')
        assert hedef.read_text() == 'dokunma'

    def test_boyut_tavani_dosya_olusmaz(self, tmp_path, cevrimsel,
                                        monkeypatch):
        monkeypatch.setattr(inp3d, 'INP_MAX_BYTES', 1000)
        with pytest.raises(InpError, match='tavan'):
            write_inp(cevrimsel[0], str(tmp_path), 'is')
        assert os.listdir(tmp_path) == []


class TestDesteklenmeyen:
    def _kutu(self, **kw):
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        g = {k: Group(*v) for k, v in m.groups.items()}
        temel = dict(
            nodes=m.nodes, elements=m.elems, element_type='tet10', groups=g,
            materials={'c': Material3D(E=2e11, nu=0.3, source='t',
                                       conductivity=40.0)},
            sections={'ALL': 'c'},
            bcs=(DisplacementBC('a', 'N_X0', (0, 1, 2)),),
            meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
            mesh_generator=m.generator, mesh_params=m.params)
        temel.update(kw)
        return Model3D(**temel)

    def test_govde_kuvveti(self):
        model = self._kutu(loads=(BodyForceLoad('b', 'ALL', (0, 0, -1.0)),),
                           steps=(Step('s', 'static', ('b',),
                                       ('displacement',)),))
        with pytest.raises(InpError, match='gövde'):
            render_inp(model)

    def test_isil_adim(self):
        model = self._kutu(loads=(FilmLoad('f', 'X1', 10.0, 300.0),),
                           steps=(Step('t', 'thermal', ('f',),
                                       ('temperature',)),))
        with pytest.raises(InpError):
            render_inp(model)

    def test_on_yuk(self):
        # V308 FEA3D-F1B2: ön yük yazılıyor; DIŞ yüzdeki kesit (B yanında
        # eleman yok) çözücüyle aynı kapıdan adıyla reddedilir (eski
        # beklenti: 'F1b-2').
        model = self._kutu(mpcs=(Pretension('on', 'X1', 'force', 1e3),),
                           steps=(Step('s', 'static', (), ('displacement',)),))
        with pytest.raises(InpError, match='dış yüz'):
            render_inp(model)

    def test_celisen_bc_adli(self):
        model, m = v1.model_kur_sektor(1, 2, 2, math.pi / 6, kip='cyclic')
        yeni = self._ek_bc(model, model.groups,
                           DisplacementBC('kayma', 'N_SYM_A', (2,), 1e-6))
        with pytest.raises(InpError, match='çelişen'):
            render_inp(yeni)

    def _ek_bc(self, model, groups, bc):
        return Model3D(
            nodes=model.nodes, elements=model.elements, element_type='tet10',
            groups=groups, materials=model.materials,
            sections=model.sections, bcs=model.bcs + (bc,),
            loads=model.loads, mpcs=model.mpcs, steps=model.steps,
            meta=model.meta, inputs=model.inputs,
            mesh_generator=model.mesh_generator,
            mesh_params=model.mesh_params)

    def test_homojen_olmayan_mpc(self):
        """Ana yüzde (z > 0) u_z = 1e-6 → bağımlı u_z sabit değer alır
        (g ≠ 0): *EQUATION homojendir, ek düğümsüz yazılamaz → adlı ret."""
        model, m = v1.model_kur_sektor(1, 2, 2, math.pi / 6, kip='cyclic')
        a = model.groups['N_SYM_A'].ids
        a = a[model.nodes[a, 2] > 0.0]
        groups = dict(model.groups)
        groups['N_KAYMA'] = Group('node', a)
        yeni = self._ek_bc(model, groups,
                           DisplacementBC('kayma', 'N_KAYMA', (2,), 1e-6))
        with pytest.raises(InpError, match='homojen'):
            render_inp(yeni)
