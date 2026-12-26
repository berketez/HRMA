"""Modal ikinci yol: CalculiX ``*FREQUENCY`` (V35; OLCUT.md §M8–M9).

Ürün yolu DEĞİLDİR (karar §27-11: ccx pakete girmez). ``inp3d.render_inp``
metni (aynı ağ, malzeme, kısıt; ağ imzası başlıkta) alınır; malzemeye
``*DENSITY`` eklenir ve adım bloğu ``*FREQUENCY`` ile değiştirilir. Ön
gerilmeli koşuda önce ``*STEP, NLGEOM`` + ``*STATIC`` (ccx gerilme
rijitliğini yalnız NLGEOM'lu statik adımın ardından ``*STEP, PERTURBATION``
ile alır; CalculiX 2.23 kılavuzu ``*FREQUENCY`` ve ``*STEP`` bölümleri,
sayfa doğrulanmadı — davranış M9 kıyasıyla ölçüldü).

ÖLÇÜLDÜ (22 Ara 2026, ccx 2.23): C3D10 kütlesi 4 noktalı kuralla (derece 2)
integre ediliyor; HRMA kütlesi kesindir (derece 7). Aynı ağda fark ayrık
düzeydedir (kaba plakada %1,65). Bu yüzden özdeş ayrık problem kıyası
``four_point_mass`` ile kurulur (EK 1, M8b).

``.dat`` ayrıştırması: "E I G E N V A L U E   O U T P U T" (mod, ω², ω, f),
"E F F E C T I V E   M O D A L   M A S S" (mod, 3 öteleme + 3 dönme).
"""

from __future__ import annotations

import os
import re

import numpy as np
import scipy.sparse as sp

from hrma.fea3d.ccx_run import CcxRunError, run_ccx
from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       jacobians, shape_functions)
from hrma.fea3d.inp3d import INP_JOB_RE, InpError, _f, render_inp
from hrma.fea3d.mass3d import assemble_scalar, element_density

__all__ = ['four_point_mass', 'render_modal_inp', 'run_modal_ccx', 'read_modal_dat']


def four_point_mass(model):
    """ccx C3D10 ile aynı kütle: 4 noktalı Gauss, ⊗ I₃ (yalnız kıyas için)."""
    N, dN = shape_functions(GAUSS4_POINTS)
    rho = element_density(model)

    def blok(i, j):
        X = model.nodes[model.elements[i:j]]
        w = np.stack([GAUSS4_WEIGHTS[g] * jacobians(X, dN[g])[1]
                      for g in range(4)], axis=1) * rho[i:j, None]
        return np.einsum('eg,ga,gb->eab', w, N, N)
    Ms = assemble_scalar(blok, model.elements, model.n_nodes)
    return sp.kron(Ms, sp.identity(3, format='csr'), format='csr')


def render_modal_inp(model, n_modes, prestress_step=None) -> str:
    """Modal .inp metni; ``prestress_step`` verilirse önce o statik adım."""
    deck = render_inp(model, prestress_step or model.steps[0].name)
    satirlar = deck.text.splitlines()
    ad_ters = {v: k for k, v in deck.names['materials'].items()}
    out = []
    malzeme = None
    i = 0
    while i < len(satirlar):
        s = satirlar[i]
        m = re.match(r'^\*MATERIAL, NAME=(MAT_\d+)$', s)
        if m:
            malzeme = model.materials[ad_ters[m.group(1)]]
        if s.startswith('*STEP'):
            break
        out.append(s)
        if s == '*ELASTIC':
            i += 1
            out.append(satirlar[i])
            if malzeme is None or malzeme.rho is None:
                raise InpError('modal .inp: yoğunluk yok')
            out += ['*DENSITY', _f(malzeme.rho)]
        i += 1
    if prestress_step is not None:
        statik = satirlar[i:]
        if statik[0] != '*STEP':
            raise InpError('beklenmeyen statik adım biçimi')
        out += ['*STEP, NLGEOM'] + statik[1:]
        out.append('*STEP, PERTURBATION')
    else:
        out.append('*STEP')
    out += ['*FREQUENCY', str(int(n_modes)), '*NODE FILE', 'U', '*END STEP']
    return '\n'.join(out) + '\n'


def read_modal_dat(yol):
    """(ω² (m,), f [Hz] (m,), etkin kütle (m, 6))."""
    with open(yol, encoding='ascii', errors='strict') as f:
        satirlar = f.read().splitlines()

    def blok(baslik, n_alan):
        """Başlıktan sonraki ilk ardışık sayı satırları."""
        bas = [i for i, s in enumerate(satirlar)
               if s.replace(' ', '') == baslik]
        if len(bas) != 1:
            raise CcxRunError(f'.dat: {baslik} bloğu {len(bas)} kez')
        veri = []
        for s in satirlar[bas[0] + 1:]:
            a = s.split()
            if len(a) >= n_alan + 1 and a[0].isdigit():
                veri.append([float(x) for x in a[1:n_alan + 1]])
            elif veri:
                break
        if not veri:
            raise CcxRunError(f'.dat: {baslik} boş')
        return np.array(veri)
    oz = blok('EIGENVALUEOUTPUT', 3)
    m_eff = blok('EFFECTIVEMODALMASS', 6)
    return oz[:, 0], oz[:, 2], m_eff


def run_modal_ccx(model, workdir, job, n_modes, prestress_step=None):
    """Yazar, koşturur, okur. Dönüş: (ω², f, m_eff, koşu bilgisi)."""
    if not INP_JOB_RE.match(job):
        raise InpError('iş adı geçersiz')
    yol = os.path.join(os.fspath(workdir), job + '.inp')
    with open(yol, 'x', encoding='ascii', newline='\n') as f:
        f.write(render_modal_inp(model, n_modes, prestress_step))
    bilgi = run_ccx(workdir, job)
    w2, fr, me = read_modal_dat(bilgi['dat'])
    return w2, fr, me, bilgi
