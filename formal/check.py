#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HRMA biçimsel doğrulama kapısı.

Üç denetim yapar ve herhangi biri düşerse çıkış kodu 1 döner:

1. DERLEME  — `lake build` çalıştırır; çıktıda `sorry`/`sorryAx` arar.
2. AKSİYOM  — registry.json'daki HER teorem için `#print axioms` çalıştırır;
              teorem yoksa veya `sorryAx`'a dayanıyorsa hata verir. Bu denetim
              derleme önbelleği sessiz kaldığında bile ispat deliklerini yakalar.
3. BAĞ      — registry.json'daki her kaydın iki ucunu ÇAPAYLA bulur:
              (a) Lean tarafı: lean_file içinde `theorem <kısa ad>` bildirimi
                  (satır başında; ardından tanımlayıcı devam etmez, yani
                  `integral_affine` `integral_affine_moment`'e uymaz);
              (b) Python tarafı: python_file içinde `anchor` metni.
              Satır numaraları (lean_line / python_line) YALNIZ İPUCUDUR:
              çapa dosyada TEK bir satırda bulunursa bağ yerindedir; ipucu
              kaymışsa yalnız bilgi notu basılır (--update-hints yazar).
              Fail-closed: dosya yoksa/depo dışıysa, kayıt şeması bozuksa,
              çapa dosyada hiç yoksa ya da BİRDEN FAZLA satırda geçiyorsa
              HATA. Çoklu isabette ipucuna "en yakın"ı seçmek YOKTUR —
              belirsiz bağ, registry'deki çapa ayırt edici yapılarak çözülür.

Kullanım:
    python3 formal/check.py                # tam denetim (derleme dahil)
    python3 formal/check.py --skip-build   # yalnız aksiyom + bağ denetimi
    python3 formal/check.py --links-only   # yalnız bağ denetimi (Lean gerekmez)
    python3 formal/check.py --links-only --update-hints
                                           # bağ temizse kaymış satır ipuçlarını
                                           # registry.json'a yazar

Neden var: Lean ile Python arasındaki bağ elle tutuluyor. Bu betik, bağın
sessizce çürümesini (satır kayması, dosya taşınması, deftere girmemiş delikli
ispat) makine düzeyinde engeller.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

FORMAL_DIR = Path(__file__).resolve().parent
REPO_DIR = FORMAL_DIR.parent
REGISTRY_PATH = FORMAL_DIR / "registry.json"

# `sorry` içeren derleme uyarıları: "declaration uses 'sorry'" veya sorryAx.
SORRY_RE = re.compile(r"\bsorry(Ax)?\b")
AXIOM_LINE_RE = re.compile(r"'([^']+)' depends on axioms: \[([^\]]*)\]")
NO_AXIOM_LINE_RE = re.compile(r"'([^']+)' does not depend on any axioms")

FAIL = "HATA"
OK = "TAMAM"


#: Her kaydın taşıması ZORUNLU alanlar ve tipleri. Eksik/yanlış tipli alan
#: bağ denetiminde açık HATA olur (KeyError ile çökmek yerine).
REQUIRED_FIELDS: dict[str, type] = {
    "theorem": str,
    "lean_file": str,
    "lean_line": int,
    "python_file": str,
    "python_line": int,
    "anchor": str,
}


def load_registry(path: Path = REGISTRY_PATH) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise SystemExit(f"{FAIL}: {path.name} biçimi bozuk — 'entries' listesi yok.")
    entries = data["entries"]
    if not entries:
        raise SystemExit(f"{FAIL}: registry.json boş — denetlenecek teorem yok.")
    return entries


def mathlib_error(formal_dir: Path = FORMAL_DIR) -> str | None:
    """Mathlib yerelde yoksa derleme/aksiyom adımı BAŞLATILMAZ.

    `lake build` eksik paketi kendiliğinden ağdan klonlar (gigabaytlar, saatler).
    22 Ara 2026'da betik bayraksız çağrılınca tam olarak bu oldu. İndirme,
    formal/README.md'deki kurulum adımıyla bilinçli yapılır.
    """
    if (formal_dir / ".lake" / "packages" / "mathlib" / "lakefile.lean").is_file() \
            or (formal_dir / ".lake" / "packages" / "mathlib" / "lakefile.toml").is_file():
        return None
    return ("Mathlib yerelde yok (formal/.lake/packages/mathlib); derleme "
            "başlatılmadı. Kurulum: `cd formal && lake exe cache get`. Yalnız "
            "bağ denetimi için: python3 formal/check.py --links-only")


def run_build() -> list[str]:
    """`lake build` çalıştırır; hataları döndürür (boş liste = temiz)."""
    errors: list[str] = []
    print("[1/3] lake build ...", flush=True)
    proc = subprocess.run(
        ["lake", "build"],
        cwd=FORMAL_DIR,
        capture_output=True,
        text=True,
        timeout=3600,
    )
    out = proc.stdout + proc.stderr
    tail = "\n".join(out.strip().splitlines()[-3:])
    if proc.returncode != 0:
        errors.append(f"lake build başarısız (çıkış {proc.returncode}). Son satırlar:\n{tail}")
        return errors
    print(f"      {tail}")
    for line in out.splitlines():
        # Aksiyom bilgi satırlarını atla; onları 2. adım ayrıca değerlendiriyor.
        if AXIOM_LINE_RE.search(line) or NO_AXIOM_LINE_RE.search(line):
            if "sorryAx" in line:
                errors.append(f"derleme çıktısında sorryAx'lı aksiyom satırı: {line.strip()}")
            continue
        if SORRY_RE.search(line):
            errors.append(f"derleme çıktısında sorry izi: {line.strip()}")
    return errors


def run_axiom_check(entries: list[dict]) -> list[str]:
    """Her teorem için #print axioms çalıştırıp sorryAx arar."""
    errors: list[str] = []
    print("[2/3] aksiyom denetimi (#print axioms) ...", flush=True)
    check_dir = FORMAL_DIR / ".lake"
    check_dir.mkdir(exist_ok=True)
    check_file = check_dir / "check_axioms.lean"
    lines = ["import LeanLab", ""]
    lines += [f"#print axioms {e['theorem']}" for e in entries]
    check_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    proc = subprocess.run(
        ["lake", "env", "lean", str(check_file)],
        cwd=FORMAL_DIR,
        capture_output=True,
        text=True,
        timeout=1800,
    )
    out = proc.stdout + proc.stderr
    if proc.returncode != 0:
        head = "\n".join(out.strip().splitlines()[:8])
        errors.append(
            f"#print axioms derlemesi başarısız (çıkış {proc.returncode}) — "
            f"muhtemelen defterdeki bir teorem Lean'de yok. İlk satırlar:\n{head}"
        )
    reported: dict[str, str] = {}
    for line in out.splitlines():
        m = AXIOM_LINE_RE.search(line)
        if m:
            reported[m.group(1)] = m.group(2)
            continue
        m = NO_AXIOM_LINE_RE.search(line)
        if m:
            reported[m.group(1)] = ""
    for e in entries:
        name = e["theorem"]
        if name not in reported:
            errors.append(f"{name}: #print axioms çıktısı alınamadı (teorem mevcut mu?)")
            continue
        axioms = reported[name]
        if "sorryAx" in axioms:
            errors.append(f"{name}: ispat delikli — sorryAx'a dayanıyor: [{axioms}]")
    if not errors:
        print(f"      {len(entries)} teoremin tamamı doğrulandı; hiçbirinde sorryAx yok.")
    return errors


def lean_decl_pattern(short: str) -> re.Pattern[str]:
    """`theorem <short>` BİLDİRİMİ: satır başı (öznitelik/niteleyici olabilir),
    ardından tanımlayıcı devam etmez. Yorum içindeki anılma bildirim sayılmaz."""
    return re.compile(
        r"^\s*(?:@\[[^\]]*\]\s*)*"
        r"(?:(?:private|protected|noncomputable|nonrec)\s+)*"
        rf"theorem\s+{re.escape(short)}(?![\w'.!?])"
    )


def _validate_entry(e: object, idx: int) -> list[str]:
    """Kayıt şeması: zorunlu alanlar, tipler, pozitif ipucu, tek satırlı çapa."""
    if not isinstance(e, dict):
        return [f"kayıt #{idx}: sözlük değil ({type(e).__name__})"]
    name = e.get("theorem", f"kayıt #{idx}")
    errs = []
    for key, typ in REQUIRED_FIELDS.items():
        val = e.get(key)
        # bool, int'in alt sınıfıdır; True'yu satır 1 diye kabul etmeyiz.
        if val is None or not isinstance(val, typ) or isinstance(val, bool):
            errs.append(f"{name}: '{key}' alanı yok ya da {typ.__name__} değil")
    if errs:
        return errs
    if not e["theorem"].rsplit(".", 1)[-1].strip():
        errs.append(f"kayıt #{idx}: teorem (kısa) adı boş")
    for key in ("lean_line", "python_line"):
        if e[key] < 1:
            errs.append(f"{name}: '{key}' ipucu ≥ 1 olmalı ({e[key]})")
    anchor = e["anchor"]
    if not anchor.strip():
        errs.append(f"{name}: 'anchor' boş — boş çapa her satıra uyar")
    if "\n" in anchor or "\r" in anchor:
        errs.append(f"{name}: 'anchor' tek satır olmalı (satır sonu içeriyor)")
    return errs


def _resolve_in_repo(rel: str, repo_dir: Path, suffix: str) -> tuple[Path | None, str | None]:
    """Depo-göreli yolu çözer; mutlak yol, depo dışı ya da yanlış uzantı HATA."""
    if Path(rel).is_absolute():
        return None, f"mutlak yol kabul edilmez: {rel}"
    root = repo_dir.resolve()
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None, f"depo dışına çıkan yol: {rel}"
    if path.suffix != suffix:
        return None, f"beklenen uzantı {suffix}: {rel}"
    if not path.is_file():
        return None, f"dosya yok: {rel}"
    return path, None


@dataclass
class LinkReport:
    """Bağ denetiminin sonucu: hatalar + bayat ipuçları (bilgi)."""
    errors: list[str] = field(default_factory=list)
    #: (kayıt indisi, alan adı, eski ipucu, çapanın bulunduğu satır)
    stale_hints: list[tuple[int, str, int, int]] = field(default_factory=list)
    checked: int = 0


def _hits(lines: list[str], match) -> list[int]:
    return [i + 1 for i, ln in enumerate(lines) if match(ln)]


def link_check(entries: list, repo_dir: Path = REPO_DIR) -> LinkReport:
    """Saf bağ denetimi (yazdırmaz). Çapa tekil bulunursa bağ yerindedir;
    satır numarası yalnız ipucudur. Yoksa ya da belirsizse HATA."""
    rep = LinkReport()
    cache: dict[Path, list[str] | str] = {}

    def lines_of(path: Path) -> list[str] | str:
        if path not in cache:
            try:
                cache[path] = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as exc:
                cache[path] = f"okunamadı ({type(exc).__name__}: {exc})"
        return cache[path]

    for idx, e in enumerate(entries):
        schema = _validate_entry(e, idx)
        if schema:
            rep.errors.extend(schema)
            continue
        rep.checked += 1
        name = e["theorem"]
        short = name.rsplit(".", 1)[-1]
        decl = lean_decl_pattern(short)
        sides = (
            ("lean", e["lean_file"], ".lean", "lean_line",
             decl.search, f"`theorem {short}` bildirimi"),
            ("python", e["python_file"], ".py", "python_line",
             lambda ln, a=e["anchor"]: a in ln, f"çapa {e['anchor']!r}"),
        )
        for _side, rel, suffix, hint_key, match, what in sides:
            hint = e[hint_key]
            label = f"{name} → {rel}"
            path, err = _resolve_in_repo(rel, repo_dir, suffix)
            if err:
                rep.errors.append(f"{label}: {err}")
                continue
            lines = lines_of(path)
            if isinstance(lines, str):
                rep.errors.append(f"{label}: {lines}")
                continue
            hits = _hits(lines, match)
            if not hits:
                rep.errors.append(f"{label}: {what} dosyada hiç yok")
            elif len(hits) > 1:
                rep.errors.append(
                    f"{label}: {what} BELİRSİZ — {len(hits)} satırda geçiyor "
                    f"({', '.join(map(str, hits))}); ipucu ({hint}) seçici "
                    "sayılmaz. registry.json'da çapayı ayırt edici yap.")
            elif hits[0] != hint:
                rep.stale_hints.append((idx, hint_key, hint, hits[0]))
    return rep


def locate(entry: dict, repo_dir: Path = REPO_DIR) -> dict[str, int]:
    """Kaydın iki ucunun BUGÜNKÜ satırları: {"lean_line": …, "python_line": …}.

    Satır numarasına ihtiyacı olan bekçi (ör. çapanın hangi işlevde durduğunu
    sınayan) kayıttaki ipucunu değil bunu okur. Bağ bozuksa ValueError.
    """
    rep = link_check([entry], repo_dir)
    if rep.errors:
        raise ValueError("; ".join(rep.errors))
    lines = {"lean_line": entry["lean_line"], "python_line": entry["python_line"]}
    lines.update({key: new for _idx, key, _old, new in rep.stale_hints})
    return lines


def run_link_check(entries: list, repo_dir: Path = REPO_DIR) -> list[str]:
    print("[3/3] bağ denetimi (registry ↔ Lean ↔ Python, çapa tabanlı) ...", flush=True)
    rep = link_check(entries, repo_dir)
    for idx, key, old, new in rep.stale_hints:
        print(f"      not: {entries[idx]['theorem']} {key} ipucu {old} → çapa {new}. "
              "satırda (bağ yerinde; --update-hints ile yazılır)")
    if not rep.errors:
        print(f"      {rep.checked} kaydın Lean ve Python çapalarının tamamı "
              f"tekil ve yerinde; bayat satır ipucu: {len(rep.stale_hints)}.")
    return rep.errors


def update_hints(entries: list, registry_path: Path = REGISTRY_PATH,
                 repo_dir: Path = REPO_DIR) -> tuple[list[str], int]:
    """Bağlar temizse kaymış ipuçlarını registry'ye yazar. Hata varsa YAZMAZ.

    Döner: (hatalar, güncellenen ipucu sayısı)."""
    rep = link_check(entries, repo_dir)
    if rep.errors:
        return rep.errors, 0
    if not rep.stale_hints:
        return [], 0
    with open(registry_path, encoding="utf-8") as f:
        data = json.load(f)
    for idx, key, old, new in rep.stale_hints:
        if data["entries"][idx][key] != old:      # eşzamanlı değişiklik
            return [f"{registry_path.name} denetim sırasında değişti; yazılmadı"], 0
        data["entries"][idx][key] = new
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    tmp = registry_path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(registry_path)
    return [], len(rep.stale_hints)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skip-build", action="store_true",
                    help="lake build adımını atla (aksiyom + bağ denetimi kalır)")
    ap.add_argument("--links-only", action="store_true",
                    help="yalnız registry bağ denetimi (Lean araç zinciri gerekmez)")
    ap.add_argument("--update-hints", action="store_true",
                    help="bağlar temizse kaymış satır ipuçlarını registry.json'a yaz")
    args = ap.parse_args()

    entries = load_registry()
    # Şema bozuksa hiçbir adıma geçilmez (aksiyom adımı da teorem adına
    # dayanır); bozuk kayıt KeyError ile değil açık HATA ile düşer.
    schema_errors = [err for i, e in enumerate(entries) for err in _validate_entry(e, i)]
    if schema_errors:
        print(f"{FAIL} — registry.json şeması bozuk, {len(schema_errors)} sorun:")
        for err in schema_errors:
            print(f"  ✗ {err}")
        return 1
    errors: list[str] = []

    if args.links_only:
        print("[1/3] lake build — atlandı (--links-only)")
        print("[2/3] aksiyom denetimi — atlandı (--links-only)")
    elif (missing := mathlib_error()):
        errors.append(missing)
    else:
        if args.skip_build:
            print("[1/3] lake build — atlandı (--skip-build)")
        else:
            errors += run_build()
        errors += run_axiom_check(entries)
    errors += run_link_check(entries)

    if args.update_hints and not errors:
        upd_errors, n = update_hints(entries)
        errors += upd_errors
        if not upd_errors:
            print(f"      registry.json: {n} satır ipucu güncellendi.")

    print()
    if errors:
        print(f"{FAIL} — {len(errors)} sorun:")
        for err in errors:
            print(f"  ✗ {err}")
        return 1
    if args.links_only:
        print(f"{OK} — kayıt defterindeki {len(entries)} kaydın bağları yerinde "
              "(derleme ve aksiyom denetimi bu koşuda atlandı).")
    elif args.skip_build:
        print(f"{OK} — kayıt defterindeki {len(entries)} teorem: sorryAx yok, "
              "tüm bağlar yerinde (derleme bu koşuda atlandı).")
    else:
        print(f"{OK} — kayıt defterindeki {len(entries)} teorem: derleme temiz, "
              "sorryAx yok, tüm bağlar yerinde.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
