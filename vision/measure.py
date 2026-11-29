"""D8 / T-40, T-42: çalışan servisin bellek ve istek süresini ölçer.

Kullanım (servis açıkken, ayrı bir terminalde):
    python -m vision.measure --photo foto.jpg --pid <servis-süreç-no> [--runs 5]

`--pid` verilmezse yalnız süre ölçülür. Süreç no: Windows'ta Görev Yöneticisi > Ayrıntılar > PID
(uvicorn'u başlatan python.exe), Mac/Linux'ta `ps aux | grep uvicorn`.
Çıktının son satırı README'deki ölçüm tablosuna yapıştırılacak biçimdedir.
"""
from __future__ import annotations

import argparse
import platform
import statistics
import time
import uuid
from pathlib import Path

import httpx


def summarize(seconds: list[float]) -> dict:
    return {
        "istek_sayisi": len(seconds),
        "ilk_sn": round(seconds[0], 2),  # ilk istek modeli ısıtmış olabilir
        "medyan_sn": round(statistics.median(seconds), 2),
        "en_uzun_sn": round(max(seconds), 2),
    }


def rss_mb(pid: int | None) -> float | None:
    if pid is None:
        return None
    try:
        import psutil
    except ImportError as exc:
        raise SystemExit("bellek için psutil gerekir: python -m pip install psutil") from exc
    proc = psutil.Process(pid)
    return round(sum(p.memory_info().rss for p in [proc, *proc.children(recursive=True)]) / 1024 / 1024)


def analyze_once(client: httpx.Client, url: str, photo: Path, user_id: str) -> float:
    started = time.perf_counter()
    resp = client.post(f"{url}/analyze", files={"image": (photo.name, photo.read_bytes())}, data={"userId": user_id})
    elapsed = time.perf_counter() - started
    if resp.status_code != 200:
        raise SystemExit(f"/analyze {resp.status_code} döndü: {resp.text[:200]}")
    return elapsed


def run(url: str, photo: Path, pid: int | None, runs: int, user_id: str, client: httpx.Client | None = None) -> dict:
    client = client or httpx.Client(timeout=60)
    idle = rss_mb(pid)
    times = [analyze_once(client, url.rstrip("/"), photo, user_id) for _ in range(runs)]
    result = {**summarize(times), "bosta_mb": idle, "sonra_mb": rss_mb(pid)}
    result["bilgisayar"] = f"{platform.system()} {platform.release()}"
    return result


def table_row(r: dict) -> str:
    cell = lambda v: "-" if v is None else v  # noqa: E731
    return (f"| {r['bilgisayar']} | {cell(r['bosta_mb'])} | {cell(r['sonra_mb'])} | "
            f"{r['ilk_sn']} | {r['medyan_sn']} | {r['en_uzun_sn']} |")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--photo", type=Path, required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--pid", type=int)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--user-id", default=str(uuid.uuid4()))
    a = ap.parse_args()
    r = run(a.url, a.photo, a.pid, a.runs, a.user_id)
    print(r)
    print("| Bilgisayar | Boşta MB | /analyze sonrası MB | İlk istek sn | Medyan sn | En uzun sn |")
    print("|---|---|---|---|---|---|")
    print(table_row(r))
    print("Not: bu istekler gerçek depoya yazar; denemeden sonra görselleri Supabase'ten silin.")


if __name__ == "__main__":
    main()
