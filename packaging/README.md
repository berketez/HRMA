# HRMA Kurulum Paketleri Üretimi

Tek tıkla kurulan paketler. Her iki paket de **internet
gerektirmez** — Python 3.12 runtime'ı ve TÜM bağımlılıklar (build123d/OCC,
CoolProp, rocketcea, kaleido...) gömülüdür. Çıktılar `dist/` dizinine düşer
(git'e girmez).

## Üretim (tamamı macOS üzerinde çalışır — Windows makinesi GEREKMEZ)

```bash
# 0) Gerekli araçlar: brew install makensis  (NSIS, exe'yi Mac'te derler)
#    Python 3.12 (anaconda base kullanıldı — pip cross-platform indirme yapar)

# 1) Runtime'ları indir:
#    - python-build-standalone cpython-3.12 aarch64-apple-darwin install_only.tar.gz → runtime/pbs-mac.tar.gz
#    - python.org python-3.12.10-embed-amd64.zip → runtime/python-embed-win.zip

# 2) Bağımlılık payload'ları (requirements_bundle.txt pinli):
python3 -m pip install --target mac/libs -r requirements_bundle.txt
python3 -m pip install --target mac/libs --no-deps build123d==0.11.1 ocp-gordon==0.2.0
bash build_win_payload.sh          # win_amd64 wheel'leriyle win/payload üretir

# 3) macOS: .app + DMG
bash build_mac_app.sh              # HRMA.app (bundled python + libs + app)
bash test_bundle_mac.sh            # import + sunucu duman testi (zorunlu)
bash build_dmg.sh                  # dist/HRMA-Setup-X.Y.Z-macOS.dmg (sürümü hrma/__init__.py'den okur)

# 4) Windows: NSIS installer (Mac üstünde cross-compile)
#    -DVERSION zorunlu: verilmezse hrma.nsi "0.0.0-dev" adlı exe üretir.
#    Sürümün tek kaynağı hrma/__init__.py — oradaki __version__ değerini geçir.
makensis -DVERSION=X.Y.Z hrma.nsi  # HRMA-Setup-X.Y.Z.exe

# 5) Yayın (sürüm bump → build → publish sırası):
#    a) hrma/__init__.py içinde __version__ değerini yükselt
#    b) Yukarıdaki 3. ve 4. adımlarla dmg + exe'yi yeni sürümle derle
#    c) GitHub Release oluştur (README indirme bağlantılarını artık sürüm adı
#       commit'i yazar — tools/surum_commit_uret.py; yayın betiği ağaca dokunmaz):
bash publish_release.sh "Sürüm notları..."
```

### Yayın treni betikleri (3.0.7'den itibaren depoda)

| Betik | İş | Kullanım |
|---|---|---|
| `tools/surum_commit_uret.py` | Sürüm adı commit'inin dosyaları: `__version__`, `hrma/data/changelog.json`, `release_notes_vX.Y.Z.md`, `CHANGELOG.md`, README'nin 4 indirme satırı + `**HRMA vX.Y.Z**` (kapı 1/10'un aradığı her şey) | `python3 tools/surum_commit_uret.py --surum X.Y.Z --tarih AAAA-AA-GG --baslik "…" --surum-notu <taslak> --changelog <taslak> [--kuru]` |
| `packaging/aday_uret.sh` | Bakım hattından aday dalı `aday/vX.Y.Z-rc.N` (kaynak eksi iç doküman dizinleri, ebeveyn `origin/main`, tek commit); denetim tutmazsa dal yok, çıkış 4 | `packaging/aday_uret.sh <rc-no> [kaynak] [--push [--ci]]` |
| `packaging/paket/mac.sh` | `.app` + duman testi + DMG; önce kapı 2/10 ön denetimi | paket worktree'sinde, aday dalında: `bash packaging/paket/mac.sh` |
| `packaging/paket/win.sh` | Windows payload + NSIS kurucusu (Mac üstünde); önce aynı ön denetim | `bash packaging/paket/win.sh` (`MAKENSIS=<yol>` isteğe bağlı) |

Paket worktree'si AYRIK HEAD'de değil aday dalında durur:
`git -C <paket-worktree> switch aday/vX.Y.Z-rc.N` (dalın üst akışını
`aday_uret.sh --push` ayarlar). Ön denetim tutmazsa paket betikleri derlemeye
başlamadan 8 ile çıkar; günlükler `dist/paket_gunluk/` (ya da `PAKET_GUNLUK`).

### Yayın sırası (3.0.6'dan itibaren: etiket yayınlanan commit'e açılır)

1. Yayın commit'i aday dalına push edilir; `tests` iş akışı o SHA'da yeşil biter.
2. Paket ağacının üst akışı o aday dalıdır (kapı 2/10 `HEAD == @{u}` ister).
   İmzalı manifest (3.1.0): `IMZA_ANAHTARI=zincir:hrma-yayin bash
   packaging/publish_release.sh` manifesti üretir, imzalar ve yükler. Anahtar
   başka makinedeyse `tools/manifest_imzala.py` `uret` → `mesaj` → `imza-ekle`
   ile hazırlanır ve `dist/HRMA-release-manifest.json` olarak konur. Kapı 8/10
   manifest, iki SBOM (`dist/HRMA-X.Y.Z-{macOS,Windows}.sbom.json`; derleme
   betikleri yazar) ve kaynaktaki açık anahtar olmadan açılmaz. Gizli anahtar
   GitHub'a (Actions secret dahil) konmaz: korunan şey hesabın ele geçmesidir.
   Taslağı GitHub arayüzünden elle yayına çevirmek bu adımı atlar.
3. `publish_release.sh` kapıyı koşturur, HEAD SHA'sını kapıdan önce okur ve
   `gh release create --target <SHA>` ile etiketi TAM O commit'e açar. Uzakta
   aynı adlı etiket başka bir commit'i gösteriyorsa yayın yapılmaz (gh o durumda
   `--target`'ı yok sayardı).
4. `main` yayından SONRA taşınır. main push'u `tests`'i aynı SHA için yeniden
   tetiklerse kapı 4/10 o süren kopyayı beklemez (yeşil kopya varsa BİLGİ satırı);
   iptal edilmiş/başarısız koşu yine KALDI.

v3.0.5'te (28 Eki) etiket `--target`'sız açıldığı için main yayından önce push
edildi ve kapı aynı commit'in ikinci `tests` koşusunu ~57 dk bekledi.

## Kritik kararlar (değiştirmeden önce oku)

- **numpy==1.26.4 pini zorunlu** (repo requirements.txt notu). `build123d` ve
  `ocp-gordon` metadata'da numpy>=2 deklare eder ama 1.26.4 ile çalıştıkları
  kanıtlı → bu ikisi **--no-deps** ile kurulur.
- **kaleido==0.2.1 + plotly==6.0.1** çifti test edilmiş kombinasyon.
- **rocketcea**: Windows'ta PyPI wheel var (1.2.1); macOS wheel'i YOK →
  build_mac_app.sh çalışan anaconda ortamından derlenmiş kopyayı alır
  (arm64 + numpy 1.26.4 ABI eşleşmesi şart). O kopya Homebrew'un
  libgfortran'ına mutlak yolla bağlıdır; `kitaplik_yerlestir.py gfortran`
  bağlantıyı paketin içine çevirir. 3.0.7 ve öncesinde bu adım yoktu ve
  Homebrew gcc'si olmayan Mac'te RocketCEA yüklenmiyordu (24 Ara 2026 ölçümü).
- **gmsh==4.15.1** (3.1.0, GPL-2+): 3B gerilmenin CAD parçalarından kurulan
  ağı. `pip install --target` paylaşılan kitaplığı hata vermeden atlar; tekerlek
  `kitaplik_yerlestir.py gmsh` ile açılır, sağlaması betikte pinlidir. Ağsız
  derleme: `HRMA_GMSH_TEKERLEK_MAC=<yol>`, `HRMA_GMSH_TEKERLEK_WIN=<yol>`.
- **Paket = depo**: `paket_icerik.py` kopyalanan `app/` ağacını `git ls-files`
  ile iki yönlü karşılaştırır. `.gitignore`daki bir dosya (önbellek, yayıncı
  PDF'i) pakete girerse derleme durur; paketi temiz bir worktree'den derleyin.
- **Alt süreçler**: paket dondurulmuş (PyInstaller) değildir, `sys.executable`
  gömülü Python'dur. `paket_duman.py` ürünün açtığı her Python alt sürecini
  (3B akış ve gerilme işi, CAD işçileri, MCP sunucusu, ölçüm) gerçekten açar;
  `test_bundle_mac.sh` onu Homebrew ve Anaconda okunamaz hâlde koşar. Yeni bir
  süreç açan yer `tests/test_v310_paket_icerik.py`de beyan edilir.
- **macOS Terminal yalnız `.command` uzantılı dosyayı çalıştırır** — .app
  başlatıcısındaki runner dosyası bu yüzden .command'dir (2026-07-13 tespiti).
- **Windows kurulumu per-user** ($LOCALAPPDATA\HRMA): yönetici istemez,
  uygulama dizini yazılabilir (data/ sqlite + cache oraya yazıyor).
- Kullanıcının dışa aktardığı rapor, CAD ve çizim dosyaları kaydetme
  penceresiyle kaydedilir; pencere **İndirilenler** klasöründe açılır
  (pywebview 6.2.1: macOS `NSDownloadsDirectory`, Windows İndirilenler
  bilinen klasörü). **Belgeler/HRMA** (menü: Open Output Folder;
  launcher.py cwd'yi oraya alır) proje dosyalarını (`projects/`) ve
  Windows'ta günlüğü (`hrma_log.txt`) tutar; CAD üreticileri artık
  her istekte kendi geçici dizinine yazar, `cad_exports/` boş kalır.
- launcher.py: port 8080-8090 tarar, HRMA zaten çalışıyorsa ikinci kopya
  açmaz; HRMA_PORT env ile port zorlanabilir (destek senaryosu).

## Bilinen sınırlar

- Paketler **imzasız**: Windows SmartScreen "Ek bilgi → Yine de çalıştır",
  macOS Gatekeeper "sağ tık → Aç" ister (OKU_BENI dosyaları ekibe verilecek).
- macOS paketi **Apple Silicon (arm64)** içindir; Intel Mac'te çalışmaz.
- Windows exe Mac'te derlenir; Mac'te açılamaz. Her sürümde Windows bilgisayarda,
  kurulu klasörde koşulur: `python\python.exe app\paket_duman.py` (8 deneme,
  çıkış 0) ve Başlat menüsündeki ölçüm kısayolu.
