"""Ortak kod listesi. Tek kaynak shared/codes.json dosyasıdır.

Alt tür, renk ve ton kodları C# ve öneri modülüyle harfi harfine aynı olmalıdır.
Görüntü ve öneri modülleri kodları bu dosyadan okur, kendi içlerinde yeniden yazmaz.

Üç depo karşılaştırması (4. hafta planı Ortak-5) için listeler düz metin dökülür:

    python -m service.codes            # üç liste, başlık ve öznitelikle
    python -m service.codes colors     # yalnız kodlar, satır başına bir kod (diff için)
"""
from __future__ import annotations

import argparse
import json
from functools import lru_cache
from pathlib import Path

CODES_PATH = Path(__file__).resolve().parent.parent / "shared" / "codes.json"


@lru_cache(maxsize=1)
def load_codes() -> dict:
    with CODES_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def subtype_values() -> tuple[str, ...]:
    return tuple(s["value"] for s in load_codes()["subtypes"])


def subtype_category(value: str) -> str:
    for s in load_codes()["subtypes"]:
        if s["value"] == value:
            return s["category"]
    raise KeyError(value)


def color_values() -> tuple[str, ...]:
    return tuple(c["value"] for c in load_codes()["colors"])


def tone_values() -> tuple[str, ...]:
    return tuple(load_codes()["tones"])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ortak kod listelerini düz metin döker (Ortak-5).")
    parser.add_argument("list", nargs="?", choices=("subtypes", "colors", "tones"),
                        help="Yalnız bu listenin kodları, satır başına bir kod")
    args = parser.parse_args(argv)
    data = load_codes()
    if args.list == "subtypes":
        print("\n".join(subtype_values()))
    elif args.list == "colors":
        print("\n".join(color_values()))
    elif args.list == "tones":
        print("\n".join(tone_values()))
    else:
        print(f"# subtypes ({len(data['subtypes'])})")
        for s in data["subtypes"]:
            print(f"{s['value']}\t{s['category']}")
        print(f"# colors ({len(data['colors'])})")
        for c in data["colors"]:
            print(f"{c['value']}\t{c['group']}")
        print(f"# tones ({len(data['tones'])})")
        print("\n".join(data["tones"]))


if __name__ == "__main__":
    main()
