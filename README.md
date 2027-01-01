# HRMA - Rocket Motor Analysis Suite

A desktop tool for designing and analyzing hybrid, solid, and liquid rocket motors. Input your parameters, get motor geometry, performance metrics, and an interactive 3D model of your motor built live from the solver output.

Hibrit, katı ve sıvı roket motorları için masaüstü tasarım ve analiz programı. Bu sayfa kurulum dosyalarını taşır.

## Download / İndir

**Current stable release / güncel sürüm: v3.1.0 (27 December 2026)** · [release notes / sürüm notları](https://github.com/berketez/HRMA/releases/tag/v3.1.0)

| Platform | Installer |
|---|---|
| **Windows 10/11** | [**HRMA-Setup-3.1.0.exe**](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-Setup-3.1.0.exe) (double-click, then Next → Next → Install) |
| **macOS 12+ (Apple Silicon)** | [**HRMA-Setup-3.1.0-macOS.dmg**](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-Setup-3.1.0-macOS.dmg) (drag HRMA to Applications) |

Everything is bundled (Python, all libraries, offline charts). HRMA opens in its own window and notifies you when a new version is available. Older versions and the optional map packages are on the [releases page](https://github.com/berketez/HRMA/releases).

The installers are unsigned: Windows SmartScreen shows "More info → Run anyway"; macOS Gatekeeper asks for one approval on first launch (right-click → Open, or on macOS 15 and later System Settings → Privacy & Security → Open Anyway).

![The complete liquid engine in 3D](docs/user_guide/img/v3_1_0/sivi_3b_en.png)

*The example liquid engine, drawn from the solver's own numbers.*

| | |
|---|---|
| ![Hybrid workspace](docs/user_guide/img/v3_1_0/hibrit_calisma_en.png) | ![Hybrid results](docs/user_guide/img/v3_1_0/hibrit_sonuc_genel_en.png) |
| ![Burn history](docs/user_guide/img/v3_1_0/hibrit_yanma_seyri_en.png) | ![Structural analysis](docs/user_guide/img/v3_1_0/analiz_yapisal_en.png) |

## User guide / Kılavuz

[English (PDF)](docs/user_guide/HRMA-User-Guide-EN.pdf) · [Türkçe (PDF)](docs/user_guide/HRMA-Kullanma-Kilavuzu-TR.pdf)

## Problems / Sorun bildirimi

Open an [issue](https://github.com/berketez/HRMA/issues). For security reports see [SECURITY.md](SECURITY.md).

## Licence

Versions 3.0.6, 3.0.7 and 3.1.0 were released under GPL-3.0-or-later ([LICENSE](LICENSE)); versions up to 3.0.5 under the MIT licence. Third-party components and their licences are listed inside the installation (`licenses/`).

Source code of 3.1.0: [HRMA-3.1.0-source.tar.gz](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-3.1.0-source.tar.gz) (on the release page, next to the installers).

3.1.0'ın kaynak kodu sürüm sayfasında, kurulum dosyalarının yanındadır.
