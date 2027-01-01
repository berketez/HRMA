# HRMA - Rocket Motor Preliminary Design and Analysis

HRMA takes a hybrid, solid or liquid rocket motor from its requirements to a calculated design in one desktop application: performance, geometry, cooling, structure, flight, 3D model, CAD files and report.

*Hibrit, katı ve sıvı roket motorları için ön tasarım ve analiz yazılımı. Türkçe açıklama aşağıdadır.*

![The complete liquid engine in 3D](docs/user_guide/img/v3_1_0/sivi_3b_en.png)

*The example liquid engine, drawn from the solver's own numbers.*

## Download

**Current release: v3.1.0 (27 December 2026)** · [release notes](https://github.com/berketez/HRMA/releases/tag/v3.1.0)

| Platform | Installer |
|---|---|
| **Windows 10/11** | [**HRMA-Setup-3.1.0.exe**](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-Setup-3.1.0.exe) |
| **macOS 12+ (Apple Silicon)** | [**HRMA-Setup-3.1.0-macOS.dmg**](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-Setup-3.1.0-macOS.dmg) |

Everything is included; no Python or other software is needed, and HRMA works offline. It tells you when a new version is available. Older versions and the optional map packages are on the [releases page](https://github.com/berketez/HRMA/releases).

The installers are unsigned. Windows: "More info → Run anyway". macOS: right-click → Open, or on macOS 15 and later System Settings → Privacy & Security → Open Anyway.

## What it does

| | |
|---|---|
| **Motor design** | Hybrid, solid and liquid motors: thrust chamber, nozzle, grain, injector, tanks and feed system |
| **Combustion** | Chemical equilibrium at the real chamber pressure and mixture ratio |
| **Thermal** | Heat flux along the wall, regenerative, film, ablative and radiation cooling |
| **Structure** | Pressure vessel, bolted joints, axisymmetric and 3D finite elements, natural frequencies |
| **Flow** | Quasi-1D, 2D axisymmetric and 3D nozzle flow |
| **Flight** | Stability, 6-DOF trajectory, tank slosh, launch site map |
| **Uncertainty** | Monte Carlo analysis and ranking of the inputs that matter most |
| **Output** | STEP, STL, DXF, dimensioned drawings, PDF report, Excel, OpenRocket `.eng` |

| | |
|---|---|
| ![Hybrid workspace](docs/user_guide/img/v3_1_0/hibrit_calisma_en.png) | ![Hybrid results](docs/user_guide/img/v3_1_0/hibrit_sonuc_genel_en.png) |
| ![Burn history](docs/user_guide/img/v3_1_0/hibrit_yanma_seyri_en.png) | ![Structural analysis](docs/user_guide/img/v3_1_0/analiz_yapisal_en.png) |

When a required input is missing, the calculation stops and names the field. Outside a model's validity limits no verdict is given, and the reason is shown.

HRMA is a preliminary-design and analysis tool, not a flight-qualification tool. Verify results by physical testing before firing any motor.

## User guide

[English (PDF)](docs/user_guide/HRMA-User-Guide-EN.pdf) · [Türkçe (PDF)](docs/user_guide/HRMA-Kullanma-Kilavuzu-TR.pdf)

## Türkçe

HRMA, hibrit, katı ve sıvı roket motorlarını gereksinimden hesaplanmış tasarıma tek programda götürür: performans, geometri, soğutma, yapısal dayanım, uçuş, 3B model, CAD dosyaları ve rapor. Kurulum dosyaları yukarıdaki tablodadır; ek bir program gerekmez, çevrimdışı çalışır ve yeni sürüm çıkınca haber verir.

HRMA bir ön tasarım ve analiz aracıdır, uçuş onayı aracı değildir. Motoru ateşlemeden önce sonuçları fiziksel testle doğrulayın.

## Problems / Sorun bildirimi

Open an [issue](https://github.com/berketez/HRMA/issues). For security reports see [SECURITY.md](SECURITY.md).

## Licence

Copyright (c) 2026-2027 Berke Tezgöçen.

Versions 3.0.6, 3.0.7 and 3.1.0 were released under GPL-3.0-or-later ([LICENSE](LICENSE)), versions up to 3.0.5 under the MIT licence. Source code of 3.1.0: [HRMA-3.1.0-source.tar.gz](https://github.com/berketez/HRMA/releases/download/v3.1.0/HRMA-3.1.0-source.tar.gz). Third-party components and their licences are listed inside the installation (`licenses/`).
