# tests/cfd/dogrulama_v310 — 2B akış doğrulaması (kabul: native/cfd/tools/dogrulama/KABUL_2B.md)
"""Araçları ``native/cfd/tools/dogrulama`` altından yükler; yerel çekirdek yoksa testler atlanır."""
import pathlib
import sys

ARAC = pathlib.Path(__file__).resolve().parents[3] / 'native' / 'cfd' / 'tools' / 'dogrulama'
if str(ARAC) not in sys.path:
    sys.path.insert(0, str(ARAC))
