"""Deneme sayfası + SAHTE sağlayıcılar (TEST ALTYAPISI; hesap ve kota yok).

    python -m tests.ai_bridge.deneme_sahte [port]

Kutuya yazılan ilk sözcük senaryoyu seçer: merhaba, hesapla, kaydet, uzun,
kabuk, hata, coken (bkz. ``sahte_codex.py`` / ``sahte_claude.py``).
"""
import os
import sys
import tempfile

from hrma.ai_bridge.dev_page import serve
from hrma.ai_bridge.manager import Bridge
from tests.ai_bridge.conftest import BURASI, hesap_sunucusu


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8971
    with tempfile.TemporaryDirectory(prefix='hrma-ai-deneme-') as kok, \
            hesap_sunucusu() as hrma:
        os.environ.setdefault('SAHTE_DURUM', os.path.join(kok, 'giris'))
        return serve(Bridge(
            finder=lambda p: [sys.executable, str(BURASI / f'sahte_{p}.py')],
            opener=lambda url: print('AÇILACAKTI:', url, file=sys.stderr),
            projects_root=kok, hrma_port=hrma.port), port)


if __name__ == '__main__':
    sys.exit(main())
