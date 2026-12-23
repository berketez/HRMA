#!/usr/bin/env python3
"""Uç yanıtlarının anlık görüntüsü: özgün ağaç ⟷ bölünmüş ağaç.

    python tools/app_bol/yanit.py kos --kok AGAC --cikti DIZIN [--dilim K/N]
    python tools/app_bol/yanit.py karsilastir OZGUN1 OZGUN2 BOLUNMUS [--rapor X.json]

``kos`` bir ağacı kendi sürecinde içe aktarır ve şunları çağırır: uç
kataloğunun bütün ölçülebilir POST uçları (taban yükleriyle), örnek
projelerin ``/calculate*`` hesapları, parametresiz GET uçları (ağa çıkan ya
da makinede iş yapanlar hariç) ve bir 404. Gövdeler dosyaya yazılır.

``karsilastir`` özgün ağacın İKİ ayrı koşusunu da ister: bölünmüş ağaçtaki
bir fark ancak aynı alan özgün ağaçta da koşudan koşuya değişiyorsa
"belirlenimci değil" sayılır; değilse bölünmeye atfedilir ve komut 1 ile
çıkar. İkili gövdelerde (zip/xlsx/pdf) içerik karşılaştırılır.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

#: Ağa çıkan ya da kullanıcının makinesinde iş yapan GET uçları çağrılmaz.
GET_HARIC = re.compile(r'(update|tile|map-pack|correlation|database-status)')


def _uclar(A, U, kok):
    for yol in U.olculebilir_uclar():
        yield 'POST ' + yol, U.kayit(yol).cagri_yolu, lambda y=yol: U.taban_yuk(y)
    for p in sorted((kok / 'examples').glob('*.hrma')):
        d = json.loads(p.read_text(encoding='utf-8'))
        uc = {'hybrid': '/calculate', 'solid': '/calculate_solid',
              'liquid': '/calculate_liquid'}[d['motor_type']]
        yield f'ORNEK {p.stem}', uc, lambda d=d: d['inputs']['fields']
    for r in sorted(A.app.url_map.iter_rules(), key=lambda r: r.rule):
        if 'GET' in r.methods and not r.arguments and not GET_HARIC.search(r.rule):
            yield 'GET ' + r.rule, r.rule, None
    yield 'GET 404', '/api/boyle-bir-uc-yok', None


def _kod_izini_sabitle():
    """``identity.model.code`` paketin bütün kaynak dosyalarının özetidir ve
    ``result_id``ye girer: iki ağaçta tanım gereği farklıdır. Sabitlenince
    geriye yalnız hesabın farkı kalır."""
    from hrma.utils import result_identity as R
    R.code_fingerprint('hrma')                 # arka plan işi bitsin
    with R._code_lock:
        R._code_cache['hrma'] = 'karsilastirma-icin-sabit'


def kos(kok: Path, cikti: Path, k: int, n: int, yalniz: str = ''):
    kok, cikti = kok.resolve(), cikti.resolve()
    cikti.mkdir(parents=True, exist_ok=True)
    for ad in ('HRMA_PROJECTS_DIR', 'HRMA_USER_DATA_DIR', 'HRMA_TILE_CACHE_DIR'):
        os.environ[ad] = str(cikti.parent / 'kullanici' / ad.lower())
        os.makedirs(os.environ[ad], exist_ok=True)
    os.environ['HRMA_HEADLESS'] = '1'
    os.chdir(kok)
    sys.path.insert(0, str(kok))
    import hrma.app as A
    from tests.support import uc_katalogu as U
    assert Path(A.__file__).resolve().is_relative_to(kok), A.__file__
    _kod_izini_sabitle()
    A.app.config['TESTING'] = True
    istemci, baslik = A.app.test_client(), U.headers()
    with (cikti / f'dizin_{k}_{n}.jsonl').open('w', encoding='utf-8') as f:
        for i, (ad, yol, yuk) in enumerate(_uclar(A, U, kok)):
            if i % n != k or not re.search(yalniz, ad):
                continue
            t = time.monotonic()
            r = (istemci.get(yol, headers=baslik) if yuk is None else
                 istemci.post(yol, json=yuk(), headers=baslik))
            veri = r.get_data()
            dosya = hashlib.sha1(ad.encode()).hexdigest()[:16] + '.bin'
            (cikti / dosya).write_bytes(veri)
            f.write(json.dumps({'ad': ad, 'durum': r.status_code, 'tur': r.mimetype,
                                'bayt': len(veri), 'dosya': dosya,
                                'sha256': hashlib.sha256(veri).hexdigest(),
                                'sure_s': round(time.monotonic() - t, 2)},
                               ensure_ascii=False) + '\n')
            f.flush()


def _dizin(d: Path) -> dict:
    return {x['ad']: x for y in sorted(d.glob('dizin_*.jsonl'))
            for x in map(json.loads, y.read_text(encoding='utf-8').splitlines())}


def _acilim(veri: bytes, tur: str):
    """Karşılaştırılabilir biçim: JSON ağacı, zip üyeleri ya da satırlar."""
    if veri[:2] == b'PK':
        with zipfile.ZipFile(io.BytesIO(veri)) as z:
            return {u: _acilim(z.read(u), '') for u in sorted(z.namelist())}
    if 'json' in tur:
        return json.loads(veri)
    if veri[:5] == b'%PDF-':
        # Sıkıştırılmış akışın boyu bile basılan saate bağlı: içerik açılır.
        from pypdf import PdfReader
        return {f'sayfa {i}': s.get_contents().get_data().splitlines()
                for i, s in enumerate(PdfReader(io.BytesIO(veri)).pages, 1)}
    if veri[:12] == b'ISO-10303-21':
        # OCC renk atamalarını süreçten sürece başka sırada yazar (özgün ağaçta
        # da iki biçim çıktı, 23 Ara 2026): varlık numarası ve sıra düşülür.
        return sorted(re.sub(r'#\d+', '#', x)
                      for x in veri.decode('utf-8').splitlines())
    try:
        return veri.decode('utf-8').splitlines()
    except UnicodeDecodeError:
        return veri


def _fark(x, y, yol=''):
    """Yaprak yolları; dizi sırası numarayla, sözlük anahtarı adıyla."""
    if type(x) is not type(y):
        return {yol + '!tür'}
    if isinstance(x, dict):
        s = {f'{yol}.{a}!anahtar' for a in set(x) ^ set(y)}
        if list(x) != list(y) and set(x) == set(y):
            s.add(yol + '!anahtar sırası')
        return s.union(*(_fark(x[a], y[a], f'{yol}.{a}') for a in set(x) & set(y)))
    if isinstance(x, list):
        if len(x) != len(y):
            return {yol + '!uzunluk'}
        return set().union(*(_fark(a, b, f'{yol}[{i}]')
                             for i, (a, b) in enumerate(zip(x, y))))
    return set() if x == y or (x != x and y != y) else {yol or '<kök>'}


def karsilastir(d1: Path, d2: Path, d3: Path) -> dict:
    a, b, c = _dizin(d1), _dizin(d2), _dizin(d3)
    s = {'uc': len(a), 'eksik': sorted((set(a) ^ set(c)) | (set(a) ^ set(b))),
         'bayt_esit': [], 'belirlenimci_degil': {}, 'BOLUNMEYE_ATFEDILEN': {}}
    for ad in sorted(set(a) & set(b) & set(c)):
        x, y, z = a[ad], b[ad], c[ad]
        if x['durum'] == z['durum'] and x['sha256'] == z['sha256']:
            s['bayt_esit'].append(ad)
            continue
        if x['durum'] != z['durum'] or x['tur'] != z['tur']:
            s['BOLUNMEYE_ATFEDILEN'][ad] = [f'durum {x["durum"]} → {z["durum"]}']
            continue
        g = [_acilim((d / e['dosya']).read_bytes(), e['tur'])
             for d, e in ((d1, x), (d2, y), (d3, z))]
        ozgun = _fark(g[0], g[1])
        fazla = (_fark(g[0], g[2]) - ozgun) and (_fark(g[1], g[2]) - ozgun)
        hedef = 'BOLUNMEYE_ATFEDILEN' if fazla else 'belirlenimci_degil'
        s[hedef][ad] = sorted(fazla or ozgun)[:12] or ['yalnız sıkıştırma/kapsayıcı baytları']
    s['ozet'] = {'uc': len(a), 'bayt_esit': len(s['bayt_esit']),
                 'belirlenimci_degil': len(s['belirlenimci_degil']),
                 'BOLUNMEYE_ATFEDILEN': len(s['BOLUNMEYE_ATFEDILEN']),
                 'durum': {str(k): sum(1 for e in c.values() if e['durum'] == k)
                           for k in sorted({e['durum'] for e in c.values()})},
                 'sure_s': [round(sum(e['sure_s'] for e in d.values()), 1)
                            for d in (a, b, c)]}
    return s


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    alt = a.add_subparsers(dest='kip', required=True)
    k = alt.add_parser('kos')
    k.add_argument('--kok', type=Path, required=True)
    k.add_argument('--cikti', type=Path, required=True)
    k.add_argument('--dilim', default='0/1')
    k.add_argument('--yalniz', default='', help='uç adı için düzenli ifade')
    f = alt.add_parser('karsilastir')
    f.add_argument('dizin', type=Path, nargs=3)
    f.add_argument('--rapor', type=Path)
    s = a.parse_args()
    if s.kip == 'kos':
        kos(s.kok, s.cikti, *map(int, s.dilim.split('/')), s.yalniz)
        return 0
    r = karsilastir(*s.dizin)
    if s.rapor:
        s.rapor.write_text(json.dumps(r, ensure_ascii=False, indent=1) + '\n',
                           encoding='utf-8')
    print(json.dumps({k: v for k, v in r.items() if k != 'bayt_esit'},
                     ensure_ascii=False, indent=1))
    return 1 if r['BOLUNMEYE_ATFEDILEN'] or r['eksik'] else 0


if __name__ == '__main__':
    sys.exit(main())
