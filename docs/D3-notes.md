# D3 notları: gerçek modelle ilk kontrol

**Durum: ilk kontrol yapıldı (29 Kasım 2026).** Bu bir **ön denemedir**, ayar başarı ölçüsü olarak kullanılmaz: örnek sayısı 20, ayakkabılar (21–26) etiketsiz olduğu için tam A5 seti değildir.

Araç: `python -m vision.check --photos <klasör> --labels labels.csv --out sonuc.csv` (bkz. README, "Görüntü modülü").
Fotoğraflar ve `labels.csv` (`dosya,alt_tur,renk`) depoya yüklenmez (`data/` `.gitignore`'dadır). Fotoğrafları Onur çekti; 01–20 etiketleri Onur tarafından doğrulandı.

## Ortam

| Alan | Değer |
|---|---|
| Bilgisayar / işletim sistemi | AMD Ryzen 5 5600 (6 çekirdek), 16 GB RAM (15,9 GB kullanılabilir), Windows 11 |
| Python sürümü | 3.13 |
| `transformers` / `torch` sürümleri | 5.23.0 / 2.15.0 (`pip show` ile teyit edildi, 6 Aralık) |
| Tarih | 29 Kasım 2026 |

Not: depo `.python-version` dosyası 3.12 istiyor; bu kontrol 3.13 ile çalıştı.

## Sonuçlar (20 fotoğraf: kıyafetler 01–20)

| Ölçü | Değer |
|---|---|
| Fotoğraf sayısı | 20 |
| Alt tür doğru (en yüksek tahmin) | 18 / 20 |
| Alt tür doğru (0,40 eşiği sonrası) | 18 / 20 |
| Renk doğru | 11 / 20 (düzeltmeden önce aynı fotoğraflarda 9 / 20; o deneme Onur'un bilgisayarında değil, geliştirme sanal makinesinde yapıldı) |
| Fotoğraf başına süre (sn), ilk fotoğraf hariç | ortalama 8,15; medyan 7,84; en uzun 11,92 |
| Servis boşta bellek (MB) | 1340 (ön ölçüm, bkz. README tablosu) |
| `/analyze` sonrası bellek (MB) | 1993 (ön ölçüm) |

`vision.check` ortalaması 14,34 sn çıktı, ancak ilk fotoğraf 132 sn sürdü (modellerin ilk yüklenmesi ve indirilmesi). Süre değerlendirmesi için ilk fotoğraf hariç değer kullanılmalıdır. `/analyze` ucu için ayrıca ölçüldü: medyan 8,74 sn, en uzun 12,27 sn (README tablosu). Ölçüm sırasında işlemci kullanımı %100 görünüyordu. Aynı bilgisayarda 6 Aralık'ta tekrar ölçüldü: ilk istek 8,41 sn, medyan 7,30 sn, en uzun 8,41 sn; bellek 1342 → 2007 MB. İki ölçüm tutarlı (medyan 7,3–8,7 sn, bellek yaklaşık +650 MB). T-40 için başka bir bilgisayarda ölçüm hâlâ gerekiyor.

Ton etiketi bu sette tutulmadı; 20 fotoğrafın 18'inde tahmin "koyu" çıktı (loş çekimler). Ton doğruluğu ölçülmedi.

## Yanlışlar ve gözlemler

### Alt tür

| Dosya | Beklenen | Tahmin | Not |
|---|---|---|---|
| 12 | kot | boş (en yüksek: esofman_alti, güven 0,357) | Eşiğin altında kaldığı için C# tarafı kabul etmez; kullanıcı alt türü seçer. Tasarıma uygun. |
| 20 | kaban | blazer (güven 0,818) | Eşiği geçtiği için yanlış kabul edilir. Asıl sorun bu: kaban ile blazer karışıyor. |

### Renk (9 yanlış)

| Dosya | Beklenen | Tahmin | Not |
|---|---|---|---|
| 02 | lacivert | mavi | Desenli; koyu ton |
| 04 | gri | kahverengi | Desenli |
| 10 | mavi | lacivert | Kot; koyu mavi tonu lacivert okunuyor |
| 13 | lacivert | siyah | Desenli etek |
| 15 | sari | bej | Açık ton; sarı ile bej sınırı |
| 16 | bej | kahverengi | Arka plan temizleme maskesi düşük kontrastlı üründe başarısız (kıyafet pikseli %1'in altında) |
| 18 | beyaz | gri (ton: orta) | Loş çekimde beyaz gri okunuyor |
| 19 | mavi | lacivert | Koyu ton |
| 20 | lacivert | siyah | Koyu kaban |

Yanlışların çoğu mavi–lacivert–siyah ve nötr renk sınırlarında. Olası nedenler (kesinleştirilmedi): parlaklığın düşük olması (beyaz gri, mavi lacivert görünüyor), düşük kontrastlı üründe arka plan temizlemenin başarısızlığı (16) ve bazı renklerin doğası gereği sınırda olması (bej/sarı).

## Ayar değişikliği

Eşik ve etiket ifadeleri `vision/*_settings.json` içindedir; 7 Aralık'ta dondurulur.

### 29 Kasım: siyah kuralı (`vision/color_settings.json`, `vision/color.py`)

- **Önce:** doygunluk 15'in altındaysa nötr kontrolü yapılıyor, siyah kuralı yalnızca nötr renklerde (S < 15 ve V < 20) çalışıyordu.
- **Sonra:** parlaklık 20'nin ve doygunluk 40'ın altındaysa siyah; bu kontrol nötr renklerden önce yapılır (`black_value_max: 20`, `black_saturation_max: 40`).
- **Neden:** siyah etek (14) "pembe" çıkıyordu. Çok koyu pikselde doygunluk anlamsızdır (V %4'te küçük bir RGB farkı S %25 verir). Doygunluk sınırı, koyu ama belirgin renkli kıyafetlerin (koyu yeşil kazak, S %49, V %18) siyaha dönmemesi için eklendi.
- **Sonuç (20 fotoğraf):** siyah etek (14) ve kumaş pantolon (11) doğru oldu; renk 9/20 → 11/20. Koyu yeşil kazak (03) etkilenmedi.

### 29 Kasım: `transformers` 5.x uyumu (`vision/subtype.py`)

`get_text_features` ve `get_image_features` 5.x sürümünde tensör yerine `BaseModelOutputWithPooling` döndürüyor; `_features` yardımcısı iki biçimi de destekliyor. Gerçek çalıştırmada görülen hata: `no attribute 'numpy'`. Düzeltme ve test PR #21'de.

## Açık konular

- Kaban ile blazer karışıklığı (20): etiket ifadeleri iyileştirilebilir; ancak aynı 20 fotoğrafa göre ayar yapılırsa sonuç şişer, yeni fotoğraflarla doğrulanmalıdır.
- Loş çekimde beyaz/gri ve mavi/lacivert hataları: eşik ayarı bu sette yapılmadı.
- Düşük kontrastlı üründe rembg maskesi başarısız (16); çözüm bu hafta kapsamında değil.
- Ayakkabılar (21–26) etiketlenmedi; bu fotoğraflar kontrole dahil değil.
