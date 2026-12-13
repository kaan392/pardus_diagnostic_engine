#!/usr/bin/env python3
"""
Bilgi tabanı doğrulayıcı.

Yeni senaryo eklerken çalıştırın:   python3 tools/validate_kb.py

Hata (çıkış kodu 1):
  * alanlar eksik / geçersiz severity
  * aynı id iki kez kullanılmış
  * aynı kategori içinde aynı pattern iki kez var (ikincisi hiç eşleşmez)
  * solution için repair fonksiyonu yok
Uyarı:
  * çok kısa pattern (yanlış eşleşme riski; tek kelimelik kısa pattern'ler
    sınıflandırıcıda kelime sınırıyla eşleştiği için uyarı vermez)
Bilgi (sorun değil, bilerek çözülmüş):
  * aynı pattern farklı kategorilerde -> classifier.CATEGORY_PRIORITY sırasıyla kazanan seçilir
  * aynı problem adı farklı kategorilerde -> (kategori, problem) çiftiyle ayrışır
"""
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.analyzers.classifier import CATEGORY_PRIORITY  # noqa: E402
KB = ROOT / "app" / "knowledge_base"
REPAIR = ROOT / "app" / "repair"
REQUIRED = ("id", "pattern", "problem", "severity", "solution")
SEVERITIES = {"info", "low", "medium", "high", "critical"}


def repair_functions(category):
    path = REPAIR / f"{category}_repairs.py"
    if not path.exists():
        return set()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}


def main():
    errors, warnings, infos = [], [], []
    seen_ids = {}
    patterns = defaultdict(list)
    problems = defaultdict(set)
    total = 0

    for path in sorted(KB.glob("*.json")):
        category = path.stem
        functions = repair_functions(category)

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}: JSON hatası: {exc}")
            continue

        for item in data:
            total += 1
            ident = item.get("id", "?")

            for key in REQUIRED:
                if not item.get(key):
                    errors.append(f"{ident}: '{key}' alanı eksik")

            if item.get("severity") not in SEVERITIES:
                errors.append(f"{ident}: geçersiz severity {item.get('severity')!r}")

            if ident in seen_ids:
                errors.append(f"{ident}: id tekrar ediyor ({seen_ids[ident]})")
            seen_ids[ident] = path.name

            if item.get("solution") and item["solution"] not in functions:
                errors.append(
                    f"{ident}: '{item['solution']}' için {category}_repairs.py içinde fonksiyon yok"
                )

            pattern = (item.get("pattern") or "").lower()
            if pattern:
                patterns[pattern].append((category, ident))
                if len(pattern) < 5 and not (pattern.isalnum() and len(pattern) <= 6):
                    warnings.append(f"{ident}: pattern çok kısa: {pattern!r}")

            problems[item.get("problem")].add(category)

    for pattern, owners in patterns.items():
        if len(owners) < 2:
            continue
        categories = {c for c, _ in owners}
        ids = ", ".join(i for _, i in owners)
        if len(categories) < len(owners) and len(categories) == 1:
            errors.append(f"aynı kategoride tekrarlayan pattern {pattern!r}: {ids}")
        else:
            winner = min(
                categories,
                key=lambda c: CATEGORY_PRIORITY.index(c) if c in CATEGORY_PRIORITY else 99,
            )
            infos.append(f"pattern {pattern!r} birden çok kategoride ({ids}); kazanan: {winner}")

    for problem, categories in problems.items():
        if len(categories) > 1:
            infos.append(f"problem adı birden çok kategoride: {problem} -> {sorted(categories)} (sorun değil)")

    print(f"{total} senaryo, {len(errors)} hata, {len(warnings)} uyarı, {len(infos)} bilgi")
    for line in errors:
        print("HATA :", line)
    for line in warnings:
        print("UYARI:", line)
    for line in infos:
        print("BİLGİ:", line)

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
