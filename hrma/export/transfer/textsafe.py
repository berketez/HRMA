# -*- coding: utf-8 -*-
"""İstemci metninin dosyaya güvenli girişi (enjeksiyon kapısı).

Deste dosyaları KOMUT dosyasıdır: ``.inp`` içinde satır başındaki ``*`` bir
anahtar, ``.cdb`` içinde her satır (ve ``$`` sonrası) bir APDL komutudur —
``/SYS`` ve ``/SYSTEM`` işletim sistemi komutu çalıştırır; ``.bdf``te her
satır bir karttır (``INCLUDE`` dosya okur). Bu yüzden dışarıdan gelen metin
desteye HAM girmez: ad olarak ``card_name`` (beyaz liste), açıklama olarak
``comment_text`` (tek satır, ASCII beyaz liste) süzgecinden geçer.
"""
import re
import unicodedata

from hrma.export.transfer.limits import CARD_NAME_MAX_CHARS, MAX_NOTE_CHARS

_CARD_NAME = re.compile(r'[^A-Z0-9_]+')
_COMMENT = re.compile(r'[^A-Za-z0-9 .,:;()\[\]_+=/<>^-]+')
_CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]+')

#: NFKD'nin ayrıştırmadığı Türkçe harf ve sık simgeler.
_ASCII_MAP = str.maketrans({
    'ı': 'i', 'İ': 'I', '→': '->', '⟷': '<->', '×': 'x', '·': '*',
    '≤': '<=', '≥': '>=', '–': '-', '—': '-', '−': '-', '°': ' deg ',
    'γ': 'gamma', 'ν': 'nu', 'π': 'pi', '²': '^2', '³': '^3',
})


def to_ascii(text):
    """Metni ASCII'ye indirger (Türkçe harfler en yakın harfe)."""
    mapped = str(text).translate(_ASCII_MAP)
    return (unicodedata.normalize('NFKD', mapped)
            .encode('ascii', 'ignore').decode('ascii'))


def card_name(value, default, maxlen=CARD_NAME_MAX_CHARS):
    """Deste etiketi: yalnız ``A-Z 0-9 _``, harfle başlar, uzunluk sınırlı."""
    cleaned = _CARD_NAME.sub('_', to_ascii(value or '').upper()).strip('_')
    if not cleaned:
        cleaned = default
    if not cleaned[0].isalpha():
        cleaned = 'M_' + cleaned
    return cleaned[:maxlen].rstrip('_')


def comment_text(value, maxlen=200):
    """Deste açıklama satırının gövdesi: tek satır, beyaz listeli ASCII."""
    flat = _CONTROL.sub(' ', str(value))
    return ' '.join(_COMMENT.sub(' ', to_ascii(flat)).split())[:maxlen]


def note_text(value, maxlen=MAX_NOTE_CHARS):
    """JSON/MD gösterim metni: denetim karakteri yok, tek satır, kırpılmış."""
    flat = ' '.join(_CONTROL.sub(' ', str(value)).split())
    return flat if len(flat) <= maxlen else flat[:maxlen - 1] + '…'


def markdown_text(value, maxlen=MAX_NOTE_CHARS):
    """Markdown gövdesine giren dış metin: biçim ve HTML karakterleri kaçışlı."""
    text = note_text(value, maxlen)
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return re.sub(r'([\\`*_\[\]|#!])', r'\\\1', text)


def csv_text(value):
    """CSV metin hücresi: hesap tablosunda formül olarak yorumlanamaz."""
    text = note_text(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text
