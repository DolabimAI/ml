"""C# API üzerinden gerçek Python'la uçtan uca deneme: Z-D36 (422 no_candidates), T-24 ve T-32/T-33.

Yalnız standart kütüphane. Kullanım (depo kökünden, C# API ve ml servisi açıkken):

    python -m recommendation.api_check
    python -m recommendation.api_check --api http://localhost:5076 --python http://localhost:8000 --cards 50

Ön koşullar:
  - ml servisi çalışıyor (`python -m uvicorn service.main:app --host 127.0.0.1 --port 8000`).
  - C# API çalışıyor ve `appsettings.Development.json`'da `Python:UseFakeRecommender = false`.
    Fotoğraf analizi için `Python:UseFake = true` yeterli (dolap betikle kurulur).
  - Dışa aktarma anahtarı aynı dosyadaki `Admin:Key`'den okunur; ekrana ya da rapora yazılmaz.

Akış:
  1. Yeni bir test hesabı açılır, 18 parçalık kışlık dolap kurulur (tarzlar bilerek ayarlanır:
     hiçbir parçada `spor` yok, `is` havuzu 3 üst × 2 alt × 1 ayakkabı = 6 kombin).
  2. Z-D36: `spor` etkinliğiyle istek → 422 `no_candidates` ve hiçbir oturum yazılmamalı.
  3. T-24: `is` oturumunda art arda "ikisi de olmaz"; aynı kombin oturumda iki kez gelmemeli, aday bitince
     `noMoreCandidates` dönmeli ve son kart HICBIRI olmalı.
  4. T-32/T-33: `gunluk` oturumlarında kararlar (ilk 10 öğrenme kararında en az bir beğeni ve bir red);
     sonra `--cards` kadar kart. Seçilme biçimleri dışa aktarmadan okunur.
  5. Dışa aktarma (C10) indirilir, sonuçlar kontrol edilir; zip ve özet `data/api_check/` altına yazılır
     (`data/` Git dışında). Test hesabı en sonda silinir (`--keep-account` ile kalır).

Geçme ölçütü (T-33, öneri): soğuk başlangıçtan sonra hem `model` hem `kesif` var ve keşif sayısı
Binom(n; 0,10) için yaklaşık %95 aralığında. Seçilen yorum; plan belgesinde sayı yok.
"""

from __future__ import annotations

import argparse
import csv
import http.client
import io
import json
import math
import random
import secrets
import struct
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_API = "http://localhost:5076"
DEFAULT_PYTHON = "http://localhost:8000"
DEFAULT_SETTINGS = Path(__file__).resolve().parents[2] / "api/src/DolApp.Api/appsettings.Development.json"
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data/api_check"
ISTANBUL = timezone(timedelta(hours=3))
COLD_START_LIMIT = 10  # learned_settings.json: cold_start_limit
EXPLORATION_RATE = 0.10  # learned_settings.json: exploration_rate

# (alt tür, renk, ton, tarzlar). Sıcaklık aralıkları shared/subtypes.json'dan: hepsi -10..20 °C hissedilende geçer
# (kazak ve bot 15 °C'ye, kaban 12'ye, mont 10'a kadar; üstünde havuz küçülür ama boşalmaz).
WARDROBE: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("kazak", "lacivert", "koyu", ("gunluk",)),
    ("kazak", "gri", "acik", ("gunluk",)),
    ("kazak", "siyah", "koyu", ("gunluk", "is")),
    ("sweatshirt", "bej", "acik", ("gunluk",)),
    ("sweatshirt", "yesil", "koyu", ("gunluk",)),
    ("gomlek", "beyaz", "acik", ("gunluk", "is")),
    ("gomlek", "mavi", "acik", ("gunluk", "is")),
    ("kot", "mavi", "koyu", ("gunluk",)),
    ("kot", "siyah", "koyu", ("gunluk",)),
    ("kot", "gri", "acik", ("gunluk",)),
    ("kumas_pantolon", "siyah", "koyu", ("gunluk", "is")),
    ("kumas_pantolon", "bej", "acik", ("gunluk", "is")),
    ("bot", "kahverengi", "koyu", ("gunluk",)),
    ("bot", "siyah", "koyu", ("gunluk",)),
    ("spor_ayakkabi", "beyaz", "acik", ("gunluk",)),
    ("klasik_ayakkabi", "siyah", "koyu", ("gunluk", "is")),
    ("kaban", "lacivert", "koyu", ("gunluk",)),
    ("mont", "siyah", "koyu", ("gunluk",)),
)
TEMP_RANGE = (-10.0, 20.0)


class CheckError(RuntimeError):
    """Denemenin sürdürülemeyeceği hata (servis kapalı, beklenmeyen cevap)."""


@dataclass
class Response:
    status: int
    body: Any
    raw: bytes = b""

    @property
    def code(self) -> str | None:
        return self.body.get("code") if isinstance(self.body, dict) else None


class Client:
    def __init__(self, base_url: str, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None

    def request(self, method: str, path: str, *, json_body: Any = None, data: bytes | None = None,
                content_type: str | None = None, headers: dict[str, str | bytes] | None = None) -> Response:
        # Başlık değeri bytes verilirse olduğu gibi gider (Admin:Key'de Türkçe harf var; http.client str'yi latin-1 kodlar).
        all_headers = {"Accept": "application/json", **(headers or {})}
        if self.token:
            all_headers["Authorization"] = f"Bearer {self.token}"
        if json_body is not None:
            data = json.dumps(json_body).encode()
            content_type = "application/json"
        if content_type:
            all_headers["Content-Type"] = content_type
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=all_headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return _response(resp.status, resp.read(), resp.headers.get("Content-Type", ""))
        except urllib.error.HTTPError as error:
            return _response(error.code, error.read(), error.headers.get("Content-Type", ""))
        except urllib.error.URLError as error:
            raise CheckError(f"{self.base_url} ulaşılamadı: {error.reason}") from error
        except (ConnectionError, TimeoutError, http.client.HTTPException) as error:
            raise CheckError(f"{method} {path}: bağlantı koptu ({error!r})") from error

    def expect(self, status: int, method: str, path: str, **kwargs: Any) -> Any:
        response = self.request(method, path, **kwargs)
        if response.status != status:
            raise CheckError(f"{method} {path}: {status} beklendi, {response.status} geldi ({response.body!r})")
        return response.body


def _response(status: int, raw: bytes, content_type: str) -> Response:
    body: Any = None
    if raw and "json" in content_type:
        body = json.loads(raw)
    return Response(status, body, raw)


def _placeholder_png() -> bytes:
    """8×8 gri PNG. C# dosyanın ilk baytlarına bakar; taklit analiz içeriği kullanmaz."""
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    rows = b"".join(b"\x00" + b"\x99\x99\x99" * 8 for _ in range(8))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _multipart(field_name: str, filename: str, payload: bytes, mime: str) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _by_value(items: list[dict[str, Any]], value: str, kind: str) -> dict[str, Any]:
    for item in items:
        if item["value"] == value:
            return item
    raise CheckError(f"Listede {kind} '{value}' yok")


@dataclass
class CardLog:
    comparison_id: int
    session_id: int
    style: str
    prior_learning: int  # Kart istenmeden önce verilmiş öğrenme kararı sayısı (T-32).
    single: bool
    left: frozenset[int]
    right: frozenset[int]
    action: str = ""


@dataclass
class Run:
    started: datetime
    items: dict[int, tuple[str, str, str, tuple[str, ...]]] = field(default_factory=dict)
    sessions_created: list[int] = field(default_factory=list)
    cards: list[CardLog] = field(default_factory=list)
    learning_decisions: int = 0
    weather: dict[str, Any] = field(default_factory=dict)
    no_candidates: dict[str, Any] = field(default_factory=dict)
    t24: dict[str, Any] = field(default_factory=dict)


class Checker:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.api = Client(args.api)
        self.rng = random.Random(args.seed)
        self.run = Run(started=datetime.now(ISTANBUL))
        self.lookups: dict[str, Any] = {}
        self.context: dict[str, Any] = {}

    # --- hazırlık -------------------------------------------------------------------------------------------

    def preflight(self) -> str:
        admin_key = self._admin_key()
        try:
            with urllib.request.urlopen(self.args.python.rstrip("/") + "/health", timeout=10) as resp:
                if resp.status != 200:
                    raise CheckError(f"ml /health {resp.status}")
        except urllib.error.URLError as error:
            raise CheckError(f"ml servisi kapalı ({self.args.python}): {error.reason}") from error
        settings = json.loads(Path(self.args.settings).read_text(encoding="utf-8"))
        if settings.get("Python", {}).get("UseFakeRecommender", False):
            raise CheckError("Python:UseFakeRecommender açık; gerçek Python denenmez. Ayarı false yapıp API'yi yeniden başlat.")
        return admin_key

    def _admin_key(self) -> str:
        path = Path(self.args.settings)
        if not path.exists():
            raise CheckError(f"Ayar dosyası yok: {path}")
        key = json.loads(path.read_text(encoding="utf-8")).get("Admin", {}).get("Key", "")
        if not key:
            raise CheckError("Ayar dosyasında Admin:Key boş; dışa aktarma okunamaz.")
        return key

    def register(self) -> str:
        stamp = self.run.started.strftime("%Y%m%d%H%M%S")
        email = f"ml-apicheck-{stamp}-{secrets.token_hex(2)}@dolabim.test"
        body = self.api.expect(201, "POST", "/api/account/register", json_body={
            "firstName": "Deneme", "lastName": "Otomatik", "email": email, "birthDate": "2000-01-01",
            "password": "Dn-" + secrets.token_urlsafe(12) + "9a", "consentAccepted": True,
        })
        self.api.token = body["accessToken"]
        self.api.expect(204, "POST", "/api/me/onboarding")
        return email

    def load_lookups(self) -> None:
        self.lookups = self.api.expect(200, "GET", "/api/lookups")
        cities = self.api.expect(200, "GET", "/api/cities")
        city = next((c for c in cities if c.get("plateCode") == self.args.plate), None)
        if city is None:
            raise CheckError(f"Plaka {self.args.plate} şehir listesinde yok")
        date = self.args.date or (datetime.now(ISTANBUL).date() + timedelta(days=1)).isoformat()
        time_of_day = _by_value(self.lookups["timesOfDay"], self.args.time_of_day, "vakit")
        self.context = {"cityId": city["id"], "date": date, "timeOfDayId": time_of_day["id"], "wantsAccessories": False}
        weather = self.api.expect(200, "GET", f"/api/weather?cityId={city['id']}&date={date}&timeOfDayId={time_of_day['id']}")
        self.run.weather = {"city": city["name"], "date": date, "timeOfDay": self.args.time_of_day,
                            "feelsLikeTemp": weather["feelsLikeTemp"], "condition": weather["condition"].get("value")}
        temp = float(weather["feelsLikeTemp"])
        if not TEMP_RANGE[0] <= temp <= TEMP_RANGE[1]:
            raise CheckError(f"Hissedilen {temp} °C; dolap {TEMP_RANGE[0]}..{TEMP_RANGE[1]} °C için kuruldu. "
                             "--date, --plate ya da --time-of-day ile başka bir hava seç.")

    def build_wardrobe(self) -> None:
        png = _placeholder_png()
        subtypes = self.lookups["subtypes"]
        for index, (subtype, color, tone, styles) in enumerate(WARDROBE, start=1):
            body, content_type = _multipart("image", f"parca-{index}.png", png, "image/png")
            draft = self.api.expect(201, "POST", "/api/clothes/analyze", data=body, content_type=content_type)
            approved = self.api.expect(200, "POST", f"/api/clothes/{draft['clothingId']}/approve", json_body={
                "subtypeId": _by_value(subtypes, subtype, "alt tür")["id"],
                "mainColorId": _by_value(self.lookups["colors"], color, "renk")["id"],
                "toneId": _by_value(self.lookups["tones"], tone, "ton")["id"],
                "isPatterned": False,
                "styleIds": [_by_value(self.lookups["styles"], s, "tarz")["id"] for s in styles],
            })
            self.run.items[draft["clothingId"]] = (subtype, color, tone, styles)
        status = approved["wardrobeStatus"]
        if not status["isReady"]:
            raise CheckError(f"Dolap hazır değil: {status}")

    # --- istekler -------------------------------------------------------------------------------------------

    def _session(self, style: str) -> Response:
        style_id = _by_value(self.lookups["styles"], style, "tarz")["id"]
        response = self.api.request("POST", "/api/comparisons/sessions", json_body={**self.context, "eventStyleId": style_id})
        if response.status == 201:
            self.run.sessions_created.append(response.body["sessionId"])
        return response

    def _log_card(self, card: dict[str, Any], session_id: int, style: str) -> CardLog:
        log = CardLog(card["id"], session_id, style, self.run.learning_decisions, card["isSingleCard"],
                      frozenset(i["id"] for i in card["left"]), frozenset(i["id"] for i in card["right"]))
        self.run.cards.append(log)
        return log

    def check_no_candidates(self) -> None:
        response = self._session("spor")
        self.run.no_candidates = {"status": response.status, "code": response.code}

    def check_t24(self, attempts: int = 5) -> None:
        for attempt in range(1, attempts + 1):
            response = self._session("is")
            if response.status != 201:
                self.run.t24 = {"error": f"{response.status} {response.code}"}
                return
            session_id, card = response.body["sessionId"], response.body["comparison"]
            seen: list[frozenset[int]] = []
            repeats, cards, single_seen = [], [], False
            while True:
                log = self._log_card(card, session_id, "is")
                cards.append(log.comparison_id)
                for outfit in (log.left, log.right) if not log.single else (log.left,):
                    if outfit in seen:
                        repeats.append(sorted(outfit))
                    seen.append(outfit)
                if repeats:
                    self.run.t24 = {"session_id": session_id, "attempt": attempt, "cards": cards,
                                    "outfits_seen": len(seen), "repeats": repeats, "no_more_candidates": False}
                    if not log.single:
                        self.api.expect(200, "POST", f"/api/comparisons/{log.comparison_id}/reject-both")
                        log.action = "reject_both"
                        self.run.learning_decisions += 1
                    else:
                        self._complete(log, "not_liked")
                    return
                if log.single:
                    # Tek kartta "ikisi de olmaz" yok (400); kartı kapatıp yeni oturum dene.
                    self._complete(log, "not_liked")
                    single_seen = True
                    break
                rejected = self.api.expect(200, "POST", f"/api/comparisons/{log.comparison_id}/reject-both")
                log.action = "reject_both"
                self.run.learning_decisions += 1
                if rejected.get("noMoreCandidates"):
                    self.run.t24 = {"session_id": session_id, "attempt": attempt, "cards": cards,
                                    "outfits_seen": len(seen), "repeats": repeats, "no_more_candidates": True}
                    return
                card = rejected
                if len(cards) > 10:
                    break
            if not single_seen:
                self.run.t24 = {"session_id": session_id, "cards": cards, "repeats": repeats,
                                "no_more_candidates": False, "error": "10 karttan sonra hâlâ aday var"}
                return
        self.run.t24 = {"error": f"{attempts} denemede de tek kart geldi; T-24 tamamlanamadı"}

    def _complete(self, log: CardLog, decision: str, side: str | None = None) -> None:
        if side is not None:
            self.api.expect(200, "POST", f"/api/comparisons/{log.comparison_id}/select", json_body={"side": side})
        self.api.expect(200, "POST", f"/api/comparisons/{log.comparison_id}/complete", json_body={"decision": decision})
        log.action = f"{side or 'tek'}:{decision}"
        if not log.single:
            self.run.learning_decisions += 1  # AYNI_ öğrenme örneği üretmez.

    def _dark_count(self, outfit: frozenset[int]) -> int:
        return sum(1 for item_id in outfit if self.run.items.get(item_id, ("", "", ""))[2] == "koyu")

    def check_t33(self) -> None:
        """Sentetik tercih: koyu parçası çok olan kartı seç; 2+ koyu parçaysa beğen. Ara sıra "ikisi de olmaz"."""
        card: dict[str, Any] | None = None
        session_id = 0
        forced = ["liked", "reject_both", "not_liked"]  # İlk kararlar: model iki sınıf görsün.
        while sum(1 for c in self.run.cards if c.style == "gunluk" and c.prior_learning >= COLD_START_LIMIT) < self.args.cards:
            if card is None:
                response = self._session("gunluk")
                if response.status != 201:
                    raise CheckError(f"gunluk oturumu açılamadı: {response.status} {response.code}")
                session_id, card = response.body["sessionId"], response.body["comparison"]
            log = self._log_card(card, session_id, "gunluk")
            card = None
            if log.single:
                self._complete(log, "liked")
                continue
            dark_left, dark_right = self._dark_count(log.left), self._dark_count(log.right)
            side = "left" if dark_left > dark_right else "right" if dark_right > dark_left else self.rng.choice(["left", "right"])
            best = max(dark_left, dark_right)
            if forced:
                action = forced.pop(0)
            elif self.rng.random() < 0.2:
                action = "reject_both"
            else:
                action = "liked" if best >= 2 else "not_liked"
            if action == "reject_both":
                rejected = self.api.expect(200, "POST", f"/api/comparisons/{log.comparison_id}/reject-both")
                log.action = "reject_both"
                self.run.learning_decisions += 1
                card = None if rejected.get("noMoreCandidates") else rejected
            else:
                self._complete(log, action, side)

    # --- dışa aktarma ve rapor ------------------------------------------------------------------------------

    def export(self, admin_key: str) -> dict[str, list[dict[str, str]]]:
        response = self.api.request("GET", "/api/admin/export", headers={"X-Admin-Key": admin_key.encode("utf-8"), "Accept": "application/zip"})
        if response.status != 200:
            raise CheckError(f"Dışa aktarma {response.status} {response.code}")
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = self.run.started.strftime("%Y%m%d-%H%M%S")
        (OUTPUT_DIR / f"export-{stamp}.zip").write_bytes(response.raw)
        tables = {}
        with zipfile.ZipFile(io.BytesIO(response.raw)) as archive:
            for name in archive.namelist():
                if name.endswith(".csv"):
                    text = archive.read(name).decode("utf-8-sig")
                    tables[Path(name).stem] = list(csv.DictReader(io.StringIO(text)))
        return tables

    def report(self, tables: dict[str, list[dict[str, str]]]) -> tuple[dict[str, Any], bool]:
        modes = {row["id"]: row["value"] for row in tables["learned_pick_modes"]}
        results = {row["id"]: row["value"] for row in tables["result_statuses"]}
        rows = {int(row["id"]): row for row in tables["comparisons"]}
        own_sessions = {str(s) for s in self.run.sessions_created}
        codes = {row["participant_code"] for row in tables["comparison_sessions"] if row["id"] in own_sessions}
        code = codes.pop() if len(codes) == 1 else None
        summary: dict[str, Any] = {"weather": self.run.weather, "participant_code": code, "checks": {}}
        ok = True

        # Z-D36: 422 no_candidates ve oturum yazılmadı.
        session_count = sum(1 for row in tables["comparison_sessions"] if row["participant_code"] == code)
        nc_ok = (self.run.no_candidates.get("status") == 422 and self.run.no_candidates.get("code") == "no_candidates"
                 and session_count == len(self.run.sessions_created))
        summary["checks"]["Z-D36 no_candidates"] = {
            "ok": nc_ok, **self.run.no_candidates,
            "sessions_in_export": session_count, "sessions_created": len(self.run.sessions_created)}
        ok &= nc_ok

        # T-24: tekrar yok, aday bitince noMoreCandidates, son kart HICBIRI.
        t24 = dict(self.run.t24)
        if "error" not in t24:
            t24["results"] = [results.get(rows[c]["result_id"], "?") if c in rows else "dışa aktarmada yok" for c in t24["cards"]]
            t24["ok"] = (not t24["repeats"] and t24["no_more_candidates"]
                         and all(r == "HICBIRI" for r in t24["results"]))
        else:
            t24["ok"] = False
        summary["checks"]["T-24"] = t24
        ok &= t24["ok"]

        # T-32/T-33: soğuk başlangıç ilk 10 öğrenme kararına kadar; sonra model/kesif.
        mismatches, after = [], []
        for log in self.run.cards:
            row = rows.get(log.comparison_id)
            if row is None:
                mismatches.append({"comparison": log.comparison_id, "problem": "dışa aktarmada yok"})
                continue
            mode = modes.get(row["learned_pick_mode_id"], "?")
            if log.prior_learning < COLD_START_LIMIT and mode != "soguk_baslangic":
                mismatches.append({"comparison": log.comparison_id, "prior": log.prior_learning, "mode": mode})
            if log.prior_learning >= COLD_START_LIMIT:
                after.append(mode)
        counts = {m: after.count(m) for m in sorted(set(after))}
        n = len(after)
        low, high = _binomial_interval(n, EXPLORATION_RATE)
        explore = counts.get("kesif", 0)
        t33_ok = n > 0 and counts.get("model", 0) > 0 and explore > 0 and low <= explore <= high
        notes = []
        if n and counts.get("soguk_baslangic", 0) == n:
            notes.append("Soğuk başlangıçtan sonra hep soguk_baslangic: model tek sınıf kalmış ya da UseFakeRecommender açık.")
        summary["checks"]["T-32"] = {"ok": not mismatches, "cold_start_cards":
                                     sum(1 for c in self.run.cards if c.prior_learning < COLD_START_LIMIT),
                                     "mismatches": mismatches}
        summary["checks"]["T-33"] = {"ok": t33_ok, "cards_after_cold_start": n, "modes": counts,
                                     "kesif_expected_range": [low, high], "notes": notes}
        ok &= not mismatches and t33_ok
        summary["learning_decisions"] = self.run.learning_decisions
        summary["cards"] = [{"id": c.comparison_id, "style": c.style, "prior": c.prior_learning, "single": c.single,
                             "action": c.action,
                             "mode": modes.get(rows[c.comparison_id]["learned_pick_mode_id"]) if c.comparison_id in rows else None,
                             "result": results.get(rows[c.comparison_id]["result_id"]) if c.comparison_id in rows else None}
                            for c in self.run.cards]
        return summary, ok


def save_run(run: Run) -> Path:
    """Kart kaydını dışa aktarmadan önce yazar; dışa aktarma düşerse `--from-run` ile rapor yeniden alınır."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"run-{run.started.strftime('%Y%m%d-%H%M%S')}.json"
    data = asdict(run)
    data["started"] = run.started.isoformat()
    data["items"] = {str(k): v for k, v in run.items.items()}
    for card in data["cards"]:
        card["left"], card["right"] = sorted(card["left"]), sorted(card["right"])
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_run(path: str | Path) -> Run:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cards = [CardLog(**{**c, "left": frozenset(c["left"]), "right": frozenset(c["right"])}) for c in data.pop("cards")]
    items = {int(k): tuple(v[:3]) + (tuple(v[3]),) for k, v in data.pop("items").items()}
    started = datetime.fromisoformat(data.pop("started"))
    return Run(started=started, items=items, cards=cards, **data)


def _binomial_interval(n: int, p: float, coverage: float = 0.95) -> tuple[int, int]:
    """Binom(n, p) için ortadaki yaklaşık %95'i kapsayan en dar tamsayı aralığı (iki uçtan %2,5 kesilir)."""
    if n == 0:
        return 0, 0
    pmf = [math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(n + 1)]
    tail = (1 - coverage) / 2
    low, acc = 0, 0.0
    while acc + pmf[low] < tail:
        acc += pmf[low]
        low += 1
    high, acc = n, 0.0
    while acc + pmf[high] < tail:
        acc += pmf[high]
        high -= 1
    return low, high


def _print_summary(summary: dict[str, Any]) -> None:
    w = summary["weather"]
    print(f"\nHava: {w['city']} {w['date']} {w['timeOfDay']}, hissedilen {w['feelsLikeTemp']} °C, {w['condition']}")
    print(f"Katılımcı kodu (dışa aktarma): {summary['participant_code']}; öğrenme kararı: {summary['learning_decisions']}")
    for name, check in summary["checks"].items():
        mark = "GEÇTİ" if check["ok"] else "KALDI"
        details = {k: v for k, v in check.items() if k not in ("ok", "cards")}
        print(f"  [{mark}] {name}: {json.dumps(details, ensure_ascii=False)}")


def _finish(checker: Checker, admin_key: str) -> int:
    print("Dışa aktarma indiriliyor…")
    summary, ok = checker.report(checker.export(admin_key))
    out = OUTPUT_DIR / f"summary-{checker.run.started.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_summary(summary)
    print(f"\nÖzet: {out}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="C# API + gerçek Python: no_candidates, T-24, T-32/T-33")
    parser.add_argument("--api", default=DEFAULT_API, help=f"C# API adresi (varsayılan {DEFAULT_API})")
    parser.add_argument("--python", default=DEFAULT_PYTHON, help=f"ml servisi adresi (varsayılan {DEFAULT_PYTHON})")
    parser.add_argument("--settings", default=str(DEFAULT_SETTINGS), help="api appsettings.Development.json yolu")
    parser.add_argument("--cards", type=int, default=50, help="Soğuk başlangıçtan sonraki kart sayısı (varsayılan 50)")
    parser.add_argument("--plate", type=int, default=34, help="Şehir plaka kodu (varsayılan 34)")
    parser.add_argument("--date", help="Hava tarihi YYYY-AA-GG (varsayılan yarın)")
    parser.add_argument("--time-of-day", default="ogle", choices=["sabah", "ogle", "aksam", "gece"])
    parser.add_argument("--seed", type=int, default=42, help="Betiğin karar tohumu (Python tarafı tohumsuz)")
    parser.add_argument("--keep-account", action="store_true", help="Test hesabını silme")
    parser.add_argument("--from-run", help="Önceki çalıştırmanın run-*.json kaydından yalnız dışa aktarma ve rapor")
    args = parser.parse_args(argv)

    checker = Checker(args)
    account_open = False
    try:
        if args.from_run:
            checker.run = load_run(args.from_run)
            return _finish(checker, checker._admin_key())
        admin_key = checker.preflight()
        print("Hesap açılıyor…")
        checker.register()
        account_open = True
        checker.load_lookups()
        print(f"Hava: {checker.run.weather}. Dolap kuruluyor ({len(WARDROBE)} parça)…")
        checker.build_wardrobe()
        print("Z-D36: spor isteği (aday yok bekleniyor)…")
        checker.check_no_candidates()
        print("T-24: is oturumunda ikisi de olmaz…")
        checker.check_t24()
        print(f"T-32/T-33: gunluk kararları, soğuk başlangıçtan sonra {args.cards} kart…")
        checker.check_t33()
        print(f"Kart kaydı: {save_run(checker.run)}")
        return _finish(checker, admin_key)
    except CheckError as error:
        print(f"HATA: {error}", file=sys.stderr)
        return 2
    finally:
        if account_open and not args.keep_account:
            response = checker.api.request("DELETE", "/api/me")
            print("Test hesabı silindi." if response.status == 204 else f"Hesap silinemedi: {response.status} {response.code}")


if __name__ == "__main__":
    sys.exit(main())
