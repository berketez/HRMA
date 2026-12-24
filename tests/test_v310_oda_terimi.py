"""Türkçe terim: yanma odası "oda"dır, "kamara" değil (karar 23 Ara 2026, G10).

Ekranda, raporda ve kılavuzda aynı parça iki adla geçiyordu. Bu sınama
kullanıcının okuyabileceği metni tarar: sözlüklerin dizgeleri, Türkçe kılavuz
ve sunucunun Türkçe cümleleri. Kod sembolü (``kamara_uzantisi``,
``ui.az.y.kamaraDuvari``), yorum ve belge dizgesi kapsam dışıdır.
"""
import ast
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SOZLUKLER = sorted(list((KOK / 'hrma/static/js').glob('i18n*.js'))
                   + list((KOK / 'hrma/static/ui/i18n').glob('*.js')))
KILAVUZ = KOK / 'docs/user_guide/HRMA-Kullanma-Kilavuzu-TR.tex'
#: "kamara" ve ekli biçimleri; büyük harfle süren camelCase ile alt çizgili
#: semboller sözcük değildir.
TERIM = re.compile(r'(?<![\w.])(?:kamara|Kamara|KAMARA)(?![A-Z_])\w*')


def _yorumsuz(js):
    """Yorumları boşlukla değiştirir, satır numarası korunur."""
    bos = lambda m: re.sub(r'[^\n]', ' ', m.group(0))            # noqa: E731
    return re.sub(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|"
                  r'/\*.*?\*/|//[^\n]*',
                  lambda m: m.group(0) if m.group(0)[0] in '\'"' else bos(m),
                  js, flags=re.S)


def _bul(metin):
    return ['%d: %s' % (metin.count('\n', 0, m.start()) + 1, ' '.join(
        metin[max(0, m.start() - 40):m.end() + 30].split()))
        for m in TERIM.finditer(metin)]


def _sunucu_dizgeleri(kaynak):
    """Belge dizgesi olmayan dizge sabitleri (f-dizge parçaları dahil)."""
    agac = ast.parse(kaynak)
    belge = {id(d.value) for d in ast.walk(agac) if isinstance(d, ast.Expr)}
    return [(d.lineno, d.value) for d in ast.walk(agac)
            if isinstance(d, ast.Constant) and isinstance(d.value, str)
            and id(d) not in belge]


@pytest.mark.parametrize('yol', SOZLUKLER, ids=lambda y: y.name)
def test_sozlukte_kamara_yok(yol):
    assert _bul(_yorumsuz(yol.read_text(encoding='utf-8'))) == []


def test_kilavuzda_kamara_yok():
    assert _bul(KILAVUZ.read_text(encoding='utf-8')) == []


def test_sunucu_cumlelerinde_kamara_yok():
    kotu = []
    for y in sorted((KOK / 'hrma').rglob('*.py')):
        kaynak = y.read_text(encoding='utf-8')
        if not TERIM.search(kaynak):
            continue
        for satir, d in _sunucu_dizgeleri(kaynak):
            # tek sözcüklük dizge alan adı ya da ölçüt adıdır
            if ' ' in d.strip() and TERIM.search(d):
                kotu.append('%s:%d %s' % (y.relative_to(KOK), satir, d[:70]))
    assert kotu == []


def test_tarayici_sozcugu_gorur_sembolu_gormez():
    js = ("// kamara yorumu\n'ui.az.y.kamaraDuvari': 'Kamaranın duvarı', /* "
          "kamara */ 'a': 'http://x kamaraya'")
    assert [b.split(':')[0] for b in _bul(_yorumsuz(js))] == ['2', '2']
    assert _bul("kamara_uzantisi fea.kamara_uzantisi 'oda', odanın") == []
    py = 'def f():\n    """kamara"""\n    return "ana kamara", "kamara_x"\n'
    assert [d for _, d in _sunucu_dizgeleri(py) if TERIM.search(d)] == [
        'ana kamara']
