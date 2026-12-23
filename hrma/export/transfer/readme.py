# -*- coding: utf-8 -*-
"""``OKU_BENI.md`` / ``README.md``: tek tablodan TR ve EN (B1 §1.3).

Metin elle sayı taşımaz; sayılar manifestten gelir. Araç adımı "sınandı"
diyebilmek için bu depoda gerçekten koşmuş olmalıdır (yalnız CalculiX ve
VTU okuyucuları); gerisi "içe aktarma denenmedi" der.
"""
from hrma.export.transfer.textsafe import markdown_text as md
from hrma.export.transfer.texts import ROLES

_TEXT = {
    'title': ('HRMA mühendislik aktarım paketi', 'HRMA engineering transfer package'),
    'what': (
        'Bu paket HRMA\'nın çözdüğü analiz modelini olduğu gibi taşır: ağ, malzeme, '
        'yük, sınır koşulu ve sonuç alanları. Yeni bir hesap içermez. Modelin bilinen '
        'sınırları `manifest.json` içindedir.',
        'This package carries the analysis model that HRMA solved, as it is: mesh, '
        'material, loads, boundary conditions and result fields. It contains no new '
        'calculation. The known limits of the model are listed in `manifest.json`.'),
    'units': ('Birimler ve eksenler', 'Units and axes'),
    'units_body': (
        'Ağ dosyalarının birim takımı: {units}. Programı bu takıma ayarlayın; dosyada '
        'birim bildiren bir komut yoktur. Tabloların birimi sütun adındadır.',
        'Unit system of the mesh files: {units}. Set your program to these units; the '
        'files contain no unit command. Tables carry the unit in the column name.'),
    'solid': ('3B parçalar', '3D parts'),
    'solid_body': (
        'Bunlar HRMA\'nın bitmiş 3B gerilme hesaplarının modelleridir; ağ, sonucun '
        'okunduğu en ince ağdır. Dönel ya da simetrik parçada yalnız bir dilim vardır; '
        'dilim simetrisi mesnet ve bağlarla verilir. Bütün modeller doğrusal elastiktir. '
        'HRMA\'nın sonucu `results/` altındadır; kendi çözümünüzü onunla karşılaştırın.',
        'These are the models of finished HRMA 3D stress runs; the mesh is the finest one, '
        'from which the result was read. A rotational or symmetric part is modelled as one '
        'sector, with symmetry given by supports and ties. All models are linear elastic. '
        'The HRMA result is under `results/`; compare your own solution with it.'),
    'frame_ok': (
        '2B cidar ağının ekseni CAD ile hizalıdır: `y = z_hrma + L_k`, L_k = {L_k} m; `y = 0` '
        'enjektör yüzüdür, nozul `y = L_k` kesitinde başlar.',
        'The axis of the 2D wall mesh is aligned with the CAD: `y = z_hrma + L_k`, L_k = {L_k} m; '
        '`y = 0` is the injector face and the nozzle starts at `y = L_k`.'),
    'frame_no': (
        'CAD ötelemesi kanıtlanamadı ({reason}). 2B cidar ağı HRMA analiz '
        'çerçevesindedir: `y = 0` kamara-nozul birleşimidir.',
        'The CAD offset could not be proven ({reason}). The 2D wall mesh stays in the HRMA '
        'analysis frame: `y = 0` is the chamber-nozzle junction.'),
    'tools': ('Araç başına adımlar', 'Steps per tool'),
    'files': ('Dosyalar', 'Files'),
    'files_head': ('| Dosya | İçerik | Durum |', '| File | Content | Status |'),
    'missing': ('Yayımlanmayanlar', 'Not published'),
    'missing_body': (
        'Aşağıdakiler pakette yoktur; yerlerine tahmini değer konmamıştır.',
        'The items below are not in the package; no estimate was put in their place.'),
    'diff': ('Hedef araç farkları', 'Differences in the target tool'),
    'check': ('Bütünlük denetimi', 'Integrity check'),
    'published': ('yayımlandı', 'published'),
    'experimental': ('deneysel', 'experimental'),
}

#: (araç, TR, EN, gereken dosya uzantısı). CalculiX adımı yalnız çözülebilir
#: deste (``*_model``) varsa yazılır.
_TOOLS = [
    ('CalculiX', '`ccx -i <deste adı>` (uzantısız). CalculiX 2.23 ile koşularak '
     'sınandı. `RF` toplamı, kısıtlı kesite etkiyen dış yükü de içerir.',
     'Run `ccx -i <deck name>` (without extension). Tested by running CalculiX 2.23. '
     'The `RF` total also contains the external load acting on the fixed section.',
     '.inp'),
    ('Abaqus/CAE', 'File > Import > Model ile `.inp` dosyasını seçin. İçe aktarma '
     'denenmedi.', 'Use File > Import > Model and select the `.inp` file. Import not '
     'tested.', '.inp'),
    ('ANSYS Mechanical APDL', '`CDREAD,DB,<ad>,cdb` komutuyla okutun. İçe aktarma '
     'denenmedi.', 'Read the file with `CDREAD,DB,<name>,cdb`. Import not tested.',
     '.cdb'),
    ('ANSYS Workbench', 'External Model sistemi blok biçimli `.cdb` ve `.inp` okur; '
     'birim takımını yukarıdaki takım seçin. İçe aktarma denenmedi.',
     'The External Model system reads blocked `.cdb` and `.inp` files; '
     'select the unit system given above. Import not tested.',
     '.cdb'),
    ('Nastran', '`.bdf` dosyasını `INCLUDE` ile ya da doğrudan çözün (SOL 101). İçe '
     'aktarma denenmedi.', 'Run the `.bdf` file directly or with `INCLUDE` (SOL 101). '
     'Import not tested.', '.bdf'),
    ('ANSYS Engineering Data', '`ansys_engineering_data.xml` MatML 3.1 şemasına uyar. '
     'İçe aktarma denenmedi.', '`ansys_engineering_data.xml` conforms to the MatML 3.1 '
     'schema. Import not tested.', '.xml'),
    ('ParaView', '`results/` altındaki `.vtu` dosyalarını açın. Dosyalar VTK '
     'kütüphanesiyle geri okunarak sınandı.', 'Open the `.vtu` files under `results/`. '
     'The files were tested by reading them back with the VTK library.', '.vtu'),
]


def render(manifest, lang):
    """Manifest → Markdown metni. ``lang``: ``'tr'`` ya da ``'en'``."""
    k = {'tr': 0, 'en': 1}[lang]

    def t(key):
        return _TEXT[key][k]
    transform = manifest['frames']['transform']
    motor = manifest['motor']
    out = [f"# {t('title')} — {md(motor['name'])}", '', t('what'), '',
           f"HRMA {md(manifest['hrma']['version'])} · {md(manifest['hrma']['generated_at'])}",
           '', f"## {t('units')}", '', t('units_body').format(units=', '.join(
               manifest['units']['analysis'][q] for q in (
                   'length', 'force', 'stress', 'mass', 'time', 'temperature'))), '']
    solid = any(row['role'].startswith('solid_') for row in manifest['files'])
    flat = any(row['path'].startswith(('mesh/structural', 'mesh/thermal', 'geometry',
                                       'loads/gas')) for row in manifest['files'])
    if not flat:
        pass
    elif transform['L_k_m'] is not None:
        out.append(t('frame_ok').format(L_k=repr(transform['L_k_m'])))
    else:
        out.append(t('frame_no').format(reason=md(transform.get('reason', '-'))))
    if solid:
        out += ['', f"## {t('solid')}", '', t('solid_body')]
    names = [row['path'] for row in manifest['files']]
    solvable = any(row['role'].endswith('_model') for row in manifest['files'])
    out += ['', f"## {t('tools')}", '']
    for tool, tr, en, ext in _TOOLS:
        if tool == 'CalculiX' and not solvable:
            continue
        if any(name.endswith(ext) for name in names):
            out.append(f'- **{tool}:** {(tr, en)[k]}')
    out += ['', f"## {t('files')}", '', t('files_head'), '|---|---|---|']
    for row in manifest['files']:
        state = t(row['status'])
        if row['status'] == 'experimental':
            state += f": {md(row['experimental_reason'][lang])}"
        out.append(f"| `{row['path']}` | {md(ROLES[row['role']][lang])} | {state} |")
    if manifest['not_published']:
        out += ['', f"## {t('missing')}", '', t('missing_body'), '']
    out += [f"- {md(row['item'][lang])}: {md(row['reason'][lang])}"
            for row in manifest['not_published']]
    out += ['', f"## {t('diff')}", '']
    out += [f"- **{md(row['tool'])}:** {md(row['topic'][lang])}; {md(row['effect'][lang])}"
            for row in manifest['target_tool_differences']]
    out += ['', f"## {t('check')}", '', '```', 'shasum -a 256 -c SHA256SUMS.txt', '```', '']
    return '\n'.join(out)
