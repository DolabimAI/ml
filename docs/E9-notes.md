# E9 · Analiz kodları raporu (iskelet)

## Durum ve kapsam

E9'un iskeleti hazır (3. hafta planı M4, hedef 29 Kasım). Kod, C10'un dışa aktarmasını
(klasör ya da `.zip`) okuyor ve araştırmanın beş ölçütünü hesaplıyor: tercih oranı, kabul
oranı, değişiklik sayısı, kaçıncı çiftte kabul ve öğrenme eğrisi. Ardından özet CSV ve tek
bir grafik yazıyor. "Tüm kartlar" ile "yalnızca model" ayrı raporlanıyor.

**Şu an yalnız sahte veriyle denendi. Sahte dışa aktarma gerçek kullanıcı verisi değildir;
sayıları tezde sonuç olarak kullanılmaz.** Gerçek CSV, C10 ile (Zehra, 2 Aralık) gelecek.
Kod pilot verisiyle (30 Kasım – 5 Aralık) denenecek, çalışma verisiyle (7–14 Aralık) koşulacak.

**Biçim seçilen yorumdur.** C10'un kesin dosya listesi ve sütunları "DolabımAI C# API Uçları"
belgesinin 5. bölümünde. Bu iskelet yazılırken o bölüm elde değildi; dosya ve sütun adları
`api/db/001_schema.sql` tablolarına göre seçildi. Hepsi tek bir eşleme dosyasında
([analysis/export_format.json](../analysis/export_format.json)) duruyor. 5. bölüm gelince
yalnız bu dosya güncellenir, hesaplama kodu değişmez.

## İşleyiş

```mermaid
flowchart LR
    A["C10 dışa aktarması<br/>(klasör ya da .zip)"] --> B["export.py<br/>export_format.json ile okuma"]
    B --> C["Liste id'leri koda çevrilir<br/>ekip ve persona hesapları çıkarılır"]
    C --> D["metrics.py"]
    D --> E["Tüm kartlar"]
    D --> F["Yalnızca model<br/>(pick_mode = model)"]
    E --> G["report.py<br/>E9-ozet.csv + E9-ogrenme-egrisi.png"]
    F --> G
```

| Dosya | Görev |
| --- | --- |
| [analysis/export_format.json](../analysis/export_format.json) | Dosya ve sütun adları (iç ad → CSV sütunu); biçim değişirse değişen tek dosya |
| [analysis/export.py](../analysis/export.py) | Klasör/.zip okuma, liste tablolarının çevrimi, ekip ve persona hesaplarının çıkarılması, ana parça ve aksesuar değişikliklerinin sayımı |
| [analysis/metrics.py](../analysis/metrics.py) | Beş ölçüt, dilimler (kaçıncı karar) ve haftalar |
| [analysis/report.py](../analysis/report.py) | Rapor, özet CSV, grafik, komut satırı |
| [analysis/fake.py](../analysis/fake.py) | Sahte dışa aktarma üreteci (tohumlu) |
| [analysis/analysis_settings.json](../analysis/analysis_settings.json) | Kayan pencere (10) ve dilim boyu (10) |
| [tests/test_analysis.py](../tests/test_analysis.py) | Elle hesaplanmış küçük dışa aktarmalarla testler |

## Okunan tablolar

| Dosya | Kullanılan sütunlar | Neden |
| --- | --- | --- |
| `participants.csv` | `id`, `is_team`, `is_persona` | Ekip hesapları (3. hafta planı, 4. hafta pilotu) ve persona hesapları (E8 elle testi) ana analize girmez |
| `comparison_sessions.csv` | `id`, `user_id`, `created_at` | Karşılaştırmayı katılımcıya bağlar |
| `comparisons.csv` | `id`, `session_id`, `sequence_no`, `result_id`, `learned_pick_mode_id`, `created_at`, `rule_outfit`, `learned_outfit` (+ diğer sütunlar okunur, kullanılmaz) | Sonuç, çift sırası, seçilme biçimi, zaman; iki kombin tek kart için |
| `outfit_changes.csv` | `comparison_id`, `category_id` (+ diğerleri) | Değişiklik sayısı; aksesuar ayrı sayılır |
| `result_statuses.csv` | `result_key`, `selected`, `acceptance`, `in_preference_analysis`, `in_acceptance_analysis` | Hangi sonucun hangi orana girdiği veriden okunur |
| `learned_pick_modes.csv`, `methods.csv`, `categories.csv` | `id`, `value` | Liste id'lerinin koda çevrilmesi |

`clothes`, `model_predictions` ve `label_changes` dışa aktarma listesinde var, ama beş ölçütün
hiçbiri bunları kullanmıyor; iskelette okunmuyor.

## Ölçütler

| Ölçüt | Tanım | Kaynak |
| --- | --- | --- |
| Tercih oranı (ana) | Tercih analizine giren karşılaştırmalarda kural / öğrenen / ikisi de seçilmedi payı. `_SECILDI`, `_TEMIZ`, `_DEGISIKLIKLE`, `_RED` ve HICBIRI girer. Ek olarak "kart seçildiğinde öğrenenin payı" (HICBIRI paydada yok) | Proje Planı, Geliştirme Planı 3. bölüm |
| Kabul oranı | Yönteme göre temiz / değişiklikle / red payı ve temiz + değişiklikle oranı. Yalnız kural ya da öğrenen kartı seçilip son kararı verilenler. **HICBIRI girmez (T-45)** | Geliştirme Planı, ek karar |
| Değişiklik sayısı | Kabul edilen (temiz ya da değişiklikle) karşılaştırmalarda değişen ana parça sayısı, yönteme göre ortalama ve dağılım. Aynı parçanın art arda değişmesi (26 → 27 → 28) bir parça sayılır; değiştirme sayısı (satır sayısı) ayrıca raporlanır. Aksesuar sayılmaz | Proje Planı |
| Kaçıncı çiftte kabul | Oturumda ilk kabulün `sequence_no`'su; önceki çiftler İkisi de olmaz. Kabulsüz oturumlar ayrı sayılır | Proje Planı |
| Öğrenme eğrisi | Her katılımcının kendi tercih sırasında son 10 karardaki öğrenen/kural/hiçbiri payı; sıra başına katılımcı ortalaması. Kesişme: öğrenenin sonuna kadar önde kaldığı ilk sıra | Proje Planı; E10 ile aynı tanım |
| Dilimler, haftalar | Tercih oranı katılımcının 1–10, 11–20… kararına ve ISO haftasına göre | Proje Planı ("seçim sayısına ve haftaya göre") |
| Tek kart oranı (izleme) | Bütün kartlarda iki kombinin ana parça kümesi aynı olanların payı; BEKLIYOR ve TEPKISIZ dahil | Geliştirme Planı riskler: "tek kart (AYNI) oranı yüksek çıkabilir" |

AYNI_, TEPKISIZ ve BEKLIYOR hiçbir ölçüte girmez. "Yalnızca model", öğrenen kartın modelle
seçildiği karşılaştırmalardır (`learned_pick_mode = model`); keşif ve soğuk başlangıç dışarıda.

## Belirsizlikte seçilen yorumlar

| Konu | Seçilen yorum | Gerekçe |
| --- | --- | --- |
| Dosya ve sütun adları | `001_schema.sql` tabloları; eşleme dosyasında | 5. bölüm elde değildi; biçim değişince yalnız eşleme değişsin |
| Sonuç bayrakları | Dışa aktarılan `result_statuses` tablosundan okunur | Kodda ikinci bir liste tutulmaz; C# ve analiz aynı tabloya bakar |
| HICBIRI ve kabul | Liste tablosu "kabul oranına girer" dese bile girmez | DB belgesinin eski hâli `true` diyordu; genel plan kararı (T-45) geçerli |
| Değişiklik sayısının kapsamı | Yalnız kabul edilen kartlar; red hariç | Ölçüt "kabulden önce kaç ana parça değişti" diye tanımlı |
| Aynı parça iki kez değişirse | Değişen parça yeri (kategori) bir kez sayılır; değiştirme sayısı ayrı bir satır | C7 (api #15) her değiştirmeyi ayrı `outfit_changes` satırı yazıyor; ölçüt parça sayısını soruyor. Kombinde her ana yerde bir parça olduğu için yer = parça |
| Aksesuar değişikliğinin ayırt edilmesi | Kategorisi `aksesuar` olan satırlar | C7 aynı ayrımı yöntem (`ortak_kural`) üzerinden yapıyor; E5'te aksesuar değiştirme yalnız `ortak_kural` ile olduğundan ikisi aynı sonucu verir |
| Kaçıncı çift, tek kart | Tek kartla (AYNI_) biten oturumda kabul sayılmaz | AYNI_ analize girmez; o oturumda tercih kararı varsa "kabulsüz" sayılır |
| Öğrenme eğrisinin x ekseni | Katılımcının kaçıncı tercih kararı (zaman sırası) | E10'un sentetik grafiğiyle karşılaştırılabilsin |
| Ekip hesapları | Varsayılan olarak çıkarılır; `--include-team` ile dahil | 3. hafta planı: "ana analize girmez" |
| Persona hesapları | `is_persona` sütunuyla; varsayılan olarak çıkarılır, `--include-persona` ile dahil | Persona testi (E8) elle yapılan destekleyici kanıttır; gerçek kullanıcı tercihine karışmamalı. C# ayarlarında ekip ve persona e-posta listeleri ayrı (`Study.TeamEmails`, `Study.PersonaEmails`) |
| Hesabını silen katılımcı | Kararları analize girer | C9 (api #16) karşılaştırma satırlarına dokunmuyor; uygulamadaki silme onayı (frontend #13) kararların "kimliksiz araştırma verisi" olarak saklandığını söylüyor. Silinen hesabın ekip/persona işareti C10'da korunmalı (e-posta silmede boşalıyor) |
| Dizi sütunları | `{1,2}` ve `[1,2]` biçimleri okunur; yalnız `rule_outfit` ve `learned_outfit` tek kart için kullanılır | Beş ölçüt kombin içeriğine bakmıyor |
| Tek kart nasıl belirlenir | Sonuç koduna değil iki kombine bakılır (küme eşitliği, sıra önemsiz) | C# `ComparisonRules.IsSingleCard` ile aynı tanım; AYNI_ yalnız son kararı verilmiş tek kartları gösterir, TEPKISIZ ya da BEKLIYOR kalan tek kartları kaçırır |

## Sahte dışa aktarma

`python -m analysis.fake` 5 katılımcı, 1 ekip ve 1 persona hesabı için 7 günlük sahte veri yazar
(tohum 42). Sonuçlar kurgu olasılıklarla üretilir: öğrenen kartın seçilme olasılığı karar
biriktikçe artar, soğuk başlangıç 10 karar, keşif %10. Klasöre `SAHTE_VERI.txt` bırakılır;
rapor bunu görünce özet CSV'nin ilk satırına ve grafiğe "SAHTE VERİ" yazar. Üretilen
dosyalar `data/` altında kalır; `data/` Git dışındadır.

Sahte veride çıkan sayılar yalnız kodun çalıştığını gösterir; hiçbir anlam taşımaz.

## Doğrulama

Bütün paket: **334 test geçti, 1 atlandı.** Bunların **25'i E9** testidir; beklenen değerler
elle hesaplanmış küçük dışa aktarmalardır.

| Alan | Doğrulanan davranış |
| --- | --- |
| Okuma | Liste id'leri koda çevriliyor; `.zip` ve klasör; eksik sütun dosya ve sütun adıyla hata veriyor |
| Ekip ve persona hesapları | Varsayılan olarak çıkıyor; her biri ayrı ayrı istenince dahil |
| Tercih | `_SECILDI` ve HICBIRI giriyor; AYNI_, TEPKISIZ, BEKLIYOR girmiyor |
| T-45 | HICBIRI kabul oranında yok; liste tablosu aksini söylese de |
| Değişiklik | Aksesuar ve red sayılmıyor; aynı parçanın iki kez değişmesi bir parça, iki değiştirme |
| Kaçıncı çift | HB, HB, OT → 3; kabulsüz oturumlar ayrı |
| Öğrenme eğrisi | Kayan pencere katılımcı başına, sonra ortalama; kesişme noktası |
| Tek kart | İki kombinden belirleniyor (TEPKISIZ tek kart sayılıyor, sıra önemsiz); JSON dizileri; boş girdide oran yok |
| Sahte veri ve rapor | Aynı tohum aynı dosyaları üretiyor; bütün sonuç kodları, ekip ve persona hesabı, tekrarlanan değiştirme var; rapor iki bölümde bütün ölçütleri içeriyor; komut grafik ve özet yazıyor |

Testlerin davranışı yakaladığı, kod altı yerden bilerek bozularak denendi (aksesuarın değişiklik
sayılması, ekip hesaplarının çıkarılmaması, persona hesaplarının çıkarılmaması, değiştirme
satırlarının parça diye sayılması, tek kartın sonuç kodundan okunması, kombinlerin sıralı
karşılaştırılması); altısı da testleri kırdı.

```bash
python -m analysis.fake
python -m analysis.report --input data/analysis/sahte_export
python -m unittest tests.test_analysis -v
```

## Sınırlılıklar

- Biçim 5. bölüme göre doğrulanmadı; C10 gelince eşleme ve testler o biçimle tekrar denenmeli.
  Özellikle ekip ve persona işaretinin nasıl geldiği (`is_team`, `is_persona` bu iskeletin seçimidir).
- C7 denemesinde testc5 hesabına SQL'le eklenen `outfit_changes` satırları silinemiyor; bu hesap
  dışa aktarmada ekip olarak işaretlenmezse analize girer.
- İstatistiksel anlamlılık testi (ör. tercih oranı için binom testi) iskelette yok; az veriyle
  (yaklaşık 245 karşılaştırma) sonuçlar betimsel raporlanacak, test eklenirse rapor notuna yazılır.
- Öğrenme eğrisinin sağ ucunda daha az katılımcı bulunur; grafik bunu dipnotta söylüyor.

## Sonraki işler

- "DolabımAI C# API Uçları" 5. bölümünü alıp `export_format.json`'ı ona göre düzeltmek; ekip/persona
  işaretinin hesap silindikten sonra da korunduğunu Zehra ile teyit etmek.
- C10 (2 Aralık): gerçek dışa aktarmayla deneme; pilot verisiyle ilk rapor.
- 7 Aralık: dondurma; çalışma bitince (14 Aralık) gerçek veriyle rapor ve tez grafikleri.
