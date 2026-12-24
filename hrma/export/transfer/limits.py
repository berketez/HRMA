# -*- coding: utf-8 -*-
"""Aktarım paketinin sayısal ve biçim sabitleri — TEK yer.

Fiziksel sabitler burada YAZILMAZ (``hrma.constants`` / ``materials_db``
ithal edilir). Buradakiler biçim kuralları ve denetim toleranslarıdır.
"""

#: Manifest şema kimliği (B1 tasarımı §1.2).
MANIFEST_SCHEMA_ID = 'hrma.engineering_package.v1'

#: Abaqus/CalculiX destelerinde sayı biçimi. ÖLÇÜLDÜ (A1_olcum.md §4.2):
#: CalculiX 2.23, 22 karakterlik alanı (``%.17g``) "*ERROR reading *NODE"
#: ile reddetti; ``%.13g`` ile en uzun alan 19 karakterdir. Bedeli: deste
#: bit-aynı değil, bağıl yuvarlama ≤ 5e-14.
DECK_FLOAT_FORMAT = '%.13g'

#: Destede izin verilen en uzun sayı alanı [karakter]. Abaqus "Input syntax
#: rules": kayan noktalı sayı üs dâhil en çok 20 karakter; CalculiX için
#: yukarıdaki ölçümle uyumludur.
DECK_FIELD_MAX_CHARS = 20

#: Yayımlanan iç basınç eksenel bileşkesi ⟷ desteye yazılan yüz basınçlarının
#: bileşkesi: bağıl tolerans. Kenar ortalaması çözücünün integralini TAM
#: koruduğundan kalan yalnız yuvarlamadır; aşılırsa yük modeli çözülen
#: modelinki değildir → deste YAZILMAZ.
PRESSURE_RESULTANT_REL_TOL = 1.0e-9

#: ``L_k`` (CAD ⟷ analiz çerçevesi ötelemesi) için iki yayımlanan alanın
#: uyuşma toleransı [m] (B1 F7: 1e-6 mm).
FRAME_OFFSET_TOL_M = 1.0e-9

#: Uç yüzünün eksene dik sayılması için z yayılımı / yüz genişliği sınırı.
END_FACE_FLATNESS_REL_TOL = 1.0e-9

#: HRMA termal çözücüsünün sabit adımının yayımlanan ``times_s`` dizisinden
#: okunması için bağıl eşitlik toleransı (float64 toplama yuvarlaması).
TIME_STEP_UNIFORMITY_REL_TOL = 1.0e-9

#: Abaqus/CalculiX veri satırında en çok 16 tamsayı (Abaqus *NSET kuralı).
ABAQUS_IDS_PER_LINE = 16

#: Abaqus etiket sınırı 80 karakter; ANSYS bileşen adı 32 karakterdir.
#: İkisine de sığan ortak üst sınır.
CARD_NAME_MAX_CHARS = 32

#: Paket boyut kapıları (kaynak tüketimi): düğüm ve eleman üst sınırı.
#: ``hrma.app.FEA_MAX_ELEMS`` 80 000'dir; pay bırakıldı.
MAX_NODES = 250_000
MAX_ELEMENTS = 250_000

#: Gösterim metinlerinin (künye, neden) kırpılma uzunluğu.
MAX_NOTE_CHARS = 1200
