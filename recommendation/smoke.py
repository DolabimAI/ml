"""Ortak-1: çalışan Python servisine hızlı kontrol (/health, /recommend, /swap).

Sözleşme örnekleri (`tests/contracts/`) gerçek HTTP isteğiyle gönderilir; her isteğin durum
kodu, kısa cevabı ve süresi yazılır. C# devreye girmeden önce Python tarafının ayakta olduğunu
gösterir; çıktı test raporunun "Bulunan cevap" sütununa girebilir. Yalnız standart kütüphane.

Kurgu dolapla çalışır: veritabanına ve görsel deposuna hiçbir şey yazılmaz (/analyze denenmez).

    python -m recommendation.smoke --url http://127.0.0.1:8000

Çıkış kodu: 0 bütün kontroller geçti, 1 en az biri geçmedi, 2 servise bağlanılamadı.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

CONTRACTS = Path(__file__).resolve().parents[1] / "tests" / "contracts"
PICK_MODES = {"soguk_baslangic", "kesif", "model"}


def _contract(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Check:
    name: str
    method: str
    path: str
    body: bytes | None
    verify: Callable[[int, object], str | None]  # sorun yoksa None, varsa kısa açıklama
    summary: Callable[[object], str]


def _verify_health(status, body):
    if status != 200 or not isinstance(body, dict) or body.get("status") != "ok":
        return f"200 ve status=ok beklendi, gelen {status}"
    if "recommendation" not in body.get("modules", ()):
        return "öneri modülü (recommendation) bağlı değil"
    if body.get("codes") != {"subtypes": 35, "colors": 13, "tones": 3}:
        return f"ortak kod sayıları 35/13/3 değil: {body.get('codes')}"
    return None


def _verify_recommend(status, body):
    if status != 200 or not isinstance(body, dict) or body.get("status") != "ok":
        return f"200 ve status=ok beklendi, gelen {status} {body}"
    missing = {"ruleOutfit", "learnedOutfit", "isSameOutfit", "learnedPickMode", "accessoryIds"} - set(body)
    if missing:
        return f"eksik alan: {', '.join(sorted(missing))}"
    for key in ("ruleOutfit", "learnedOutfit"):
        outfit = body[key]
        if not isinstance(outfit, dict) or not outfit.get("itemIds") or not all(
                type(i) is int for i in outfit["itemIds"]):
            return f"{key}.itemIds boş ya da sayı değil"
    if body["learnedPickMode"] not in PICK_MODES:
        return f"bilinmeyen learnedPickMode: {body['learnedPickMode']}"
    return None


def _verify_no_candidates(status, body):
    return None if (status, body) == (200, {"status": "no_candidates"}) else \
        f"200 {{status: no_candidates}} beklendi, gelen {status} {body}"


_SWAP = _contract("swap-request.json")
_CATEGORY = {item["id"]: item["category"] for item in _SWAP["wardrobe"]}
# Değişen yerdeki şu anki parça ve dışlananlar geri gelmemeli (A3 §7).
_SWAP_FORBIDDEN = set(_SWAP["excludedItemIds"]) | {
    i for i in _SWAP["currentOutfit"]["itemIds"] if _CATEGORY[i] == _SWAP["targetCategory"]}


def _verify_swap(status, body):
    if status != 200 or not isinstance(body, dict):
        return f"200 beklendi, gelen {status} {body}"
    if body.get("status") == "no_alternative":
        return None
    if body.get("status") != "ok" or type(body.get("newItemId")) is not int:
        return f"status=ok ve sayı newItemId ya da no_alternative beklendi: {body}"
    if body["newItemId"] in _SWAP_FORBIDDEN:
        return f"şu anki ya da dışlanan parça geri geldi: {body['newItemId']}"
    return None


def _verify_invalid(status, body):
    if status != 422 or not isinstance(body, dict) or body.get("code") != "invalid_request" or not body.get("message"):
        return f"422 {{code: invalid_request, message}} beklendi, gelen {status} {body}"
    return None


def _summary_recommend(body):
    if not isinstance(body, dict) or "ruleOutfit" not in body:
        return str(body)
    return (f"kural {body['ruleOutfit'].get('itemIds')}, öğrenen {body['learnedOutfit'].get('itemIds')}, "
            f"{body['learnedPickMode']}, aksesuar {body['accessoryIds']}")


_RECOMMEND = _contract("recommend-request.json")
CHECKS: tuple[Check, ...] = (
    Check("health", "GET", "/health", None, _verify_health,
          lambda b: f"modüller {b.get('modules')}, kodlar {b.get('codes')}" if isinstance(b, dict) else str(b)),
    Check("recommend", "POST", "/recommend", json.dumps(_RECOMMEND).encode(), _verify_recommend,
          _summary_recommend),
    Check("recommend-no-candidates", "POST", "/recommend",
          json.dumps({**_RECOMMEND, "context": {**_RECOMMEND["context"], "feelsLikeTemp": 50.0}}).encode(),
          _verify_no_candidates, lambda b: str(b)),
    Check("swap", "POST", "/swap", json.dumps(_SWAP).encode(), _verify_swap, lambda b: str(b)),
    Check("recommend-invalid", "POST", "/recommend", b"{bozuk", _verify_invalid,
          lambda b: b.get("code", str(b)) if isinstance(b, dict) else str(b)),
)


def http_send(base_url: str, method: str, path: str, body: bytes | None, timeout: float):
    """İsteği gönderir; (HTTP kodu, JSON gövde, süre ms) döner. Bağlantı kurulamazsa OSError."""
    request = urllib.request.Request(base_url + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    elapsed = (time.perf_counter() - started) * 1000
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = raw.decode("utf-8", errors="replace")[:200]
    return status, payload, elapsed


def main(argv: list[str] | None = None, *, send=http_send) -> int:
    parser = argparse.ArgumentParser(description="Çalışan Python servisine hızlı kontrol (Ortak-1).")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Servis adresi (C# Python:BaseUrl)")
    parser.add_argument("--timeout", type=float, default=30.0, help="İstek başına saniye (C# ile aynı: 30)")
    args = parser.parse_args(argv)
    base_url = args.url.rstrip("/")

    print(f"Servis: {base_url}")
    passed = 0
    for check in CHECKS:
        try:
            status, body, elapsed = send(base_url, check.method, check.path, check.body, args.timeout)
        except OSError as error:  # urllib.error.URLError, bağlantı reddi, zaman aşımı
            print(f"Servise bağlanılamadı ({check.method} {check.path}): {error}")
            print("Servis açık mı, adres ve port doğru mu? (python -m uvicorn service.main:app --host 0.0.0.0 --port 8000)")
            return 2
        problem = check.verify(status, body)
        mark = "OK  " if problem is None else "HATA"
        print(f"{mark} {check.method:<4} {check.path:<10} {status} {elapsed:6.0f} ms  {check.name}: "
              f"{check.summary(body) if problem is None else problem}")
        passed += problem is None
    print(f"{passed}/{len(CHECKS)} kontrol geçti.")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
