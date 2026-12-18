# E9 · Analiz kodları raporu (iskelet)

## Durum ve kapsam

E9'un iskeleti hazır (3. hafta planı M4, hedef 29 Kasım). Kod, C10'un dışa aktarmasını
(klasör ya da `.zip`) okuyor ve araştırmanın beş ölçütünü hesaplıyor: tercih oranı, kabul
oranı, değişiklik sayısı, kaçıncı çiftte kabul ve öğrenme eğrisi. Ardından özet CSV ve tek
bir grafik yazıyor. "Tüm kartlar" ile "yalnızca model" ayrı raporlanıyor.

**Şu an yalnız sahte veriyle denendi. Sahte dışa aktarma gerçek kullanıcı verisi değildir;
sayıları tezde sonuç olarak kullanılmaz.** C10 (api #19, 5 Aralık) birleşti; gerçek test verisiyle
alınan zip bu kodla hatasız okundu (biçim denemesi, sayılar sonuç değildir). Kod çalışma verisiyle
(7–14 Aralık) koşulacak.

**Pilot protokolüne göre istatistik (12 Aralık).** Pilot çalışma protokolü ve katılımcı rehberi
5 ekip üyesiyle 13–16 Aralık pilotunu tanımlıyor ve analiz planını çalışmadan önce sabitliyor.
Protokolün istediği ama iskelette olmayan ölçütler eklendi: öğrenenin seçilenler içindeki payı için
%95 güven aralığı ve %50'ye karşı binom testi (toplu ve kişi kişi), kişi düzeyinde işaret testi ve
sol/sağ kontrolü (yöntemden bağımsız soldaki kartın seçilme payı). Birincil ölçüt "yalnızca model"
bölümündeki paydır. Hepsi standart kütüphaneyle hesaplanıyor; yeni bağımlılık yok.

**Biçim C10'un planlanan sütunlarına göre (2 Aralık, M9).** İskelet ilk yazıldığında dosya ve
sütun adları `api/db/001_schema.sql` tablolarından seçilmişti. 1 Aralık kararıyla C10, "DolabımAI
C# API Uçları" belgesinin 5. bölümüne uyuyor. Kimlik sütunu `user_id` yerine katılımcı kodu
`participant_code` (K1, K2…) oluyor ve `participants.csv`'ye `is_team`, `is_persona` ekleniyor.
4. hafta planındaki sütun tablosuna göre yalnız eşleme dosyası
([analysis/export_format.json](../analysis/export_format.json)) değişti; hesaplama kodu aynı kaldı.
**Gerçek C10 zip'iyle henüz doğrulanmadı.** Zip gelince bu not ve eşlemedeki `_note` güncellenecek.

## İşleyiş

```mermaid
flowchart LR
    A["C10 dışa aktarması<br/>(klasör ya da .zip)"] --> B["export.py<br/>export_format.json ile okuma"]
    B --> C["Liste id'leri koda çevrilir<br/>persona hesapları çıkarılır"]
    C --> D["metrics.py"]
    D --> E["Tüm kartlar"]
    D --> F["Yalnızca model<br/>(pick_mode = model)"]
    E --> G["report.py<br/>E9-ozet.csv + E9-ogrenme-egrisi.png<br/>+ E9-katilimci-egrileri.png"]
    F --> G
```

| Dosya | Görev |
| --- | --- |
| [analysis/export_format.json](../analysis/export_format.json) | Dosya ve sütun adları (iç ad → CSV sütunu); biçim değişirse değişen tek dosya |
| [analysis/export.py](../analysis/export.py) | Klasör/.zip okuma, liste tablolarının çevrimi, ekip ve persona hesaplarının çıkarılması, ana parça ve aksesuar değişikliklerinin sayımı |
| [analysis/metrics.py](../analysis/metrics.py) | Beş ölçüt, dilimler (kaçıncı karar) ve haftalar; binom testi, güven aralığı, işaret testi, sol kart payı |
| [analysis/report.py](../analysis/report.py) | Rapor, özet CSV, ortalama eğri ve katılımcı başına eğri grafikleri, komut satırı (`--only persona` dahil) |
| [analysis/fake.py](../analysis/fake.py) | Sahte dışa aktarma üreteci (tohumlu) |
| [analysis/analysis_settings.json](../analysis/analysis_settings.json) | Kayan pencere (10), dilim boyu (10), güven düzeyi (0,95) ve binom testinin karşılaştırma payı (0,5) |
| [tests/test_analysis.py](../tests/test_analysis.py) | Elle hesaplanmış küçük dışa aktarmalarla testler |

## Okunan tablolar

| Dosya | Kullanılan sütunlar | Neden |
| --- | --- | --- |
| `participants.csv` | `participant_code`, `is_team`, `is_persona` | Persona hesapları (E8 elle testi) ana analize girmez; ekip hesapları girer (katılımcılar ekip üyeleri), `--exclude-team` ile ayrılabilir |
| `comparison_sessions.csv` | `id`, `participant_code`, `created_at` | Karşılaştırmayı katılımcıya bağlar |
| `comparisons.csv` | `id`, `session_id`, `sequence_no`, `result_id`, `learned_pick_mode_id`, `created_at`, `rule_outfit`, `learned_outfit`, `left_method_id` (+ diğer sütunlar okunur, kullanılmaz) | Sonuç, çift sırası, seçilme biçimi, zaman; iki kombin tek kart için; soldaki yöntem sol/sağ kontrolü için |
| `outfit_changes.csv` | `comparison_id`, `category_id` (+ diğerleri) | Değişiklik sayısı; aksesuar ayrı sayılır |
| `result_statuses.csv` | `result_key`, `selected`, `acceptance`, `in_preference_analysis`, `in_acceptance_analysis` | Hangi sonucun hangi orana girdiği veriden okunur |
| `learned_pick_modes.csv`, `methods.csv`, `categories.csv` | `id`, `value` | Liste id'lerinin koda çevrilmesi |

C10 bunlardan fazla sütun yazıyor (ör. `age_at_start`, `type`, `is_deleted`, oturumda il, ilçe,
vakit, hava); okuyucu fazla sütunu yok sayar, eksik sütunda dosya ve sütun adıyla hata verir.
`model_predictions`, `label_changes` ve `subtypes`, `colors`, `tones`, `label_fields`,
`label_change_stages` zip'te var, ama beş ölçütün hiçbiri bunları kullanmıyor; okunmuyorlar
(model doğruluğu analizi çalışmadan sonra ayrı yapılacak).

Tezin katılımcı tablosu için iki ayrıntı **isteğe bağlı** okunur (`export_format.json` → `details`):
`participants.csv`'den `age_at_start`, `type`, `is_deleted`; `clothes.csv`'den `participant_code`,
`approved_at`, `deleted_at`. Dolaptaki parça sayısı, dışa aktarma anında `approved_at` dolu ve
`deleted_at` boş satırlardır (durum id'si dışa aktarılmadığı için zaman damgalarına bakılır; seçilen
yorum). Dosya ya da sütun yoksa hata verilmez, hücre boş kalır; böylece eski dışa aktarmalar okunmaya
devam eder.

## Ölçütler

| Ölçüt | Tanım | Kaynak |
| --- | --- | --- |
| Tercih oranı (ana) | Tercih analizine giren karşılaştırmalarda kural / öğrenen / ikisi de seçilmedi payı. `_SECILDI`, `_TEMIZ`, `_DEGISIKLIKLE`, `_RED` ve HICBIRI girer. Ek olarak "kart seçildiğinde öğrenenin payı" (HICBIRI paydada yok) | Proje Planı, Geliştirme Planı 3. bölüm |
| Kabul oranı | Yönteme göre temiz / değişiklikle / red payı ve temiz + değişiklikle oranı. Yalnız kural ya da öğrenen kartı seçilip son kararı verilenler. **HICBIRI girmez (T-45)** | Geliştirme Planı, ek karar |
| Değişiklik sayısı | Kabul edilen (temiz ya da değişiklikle) karşılaştırmalarda değişen ana parça sayısı, yönteme göre ortalama ve dağılım. Aynı parçanın art arda değişmesi (26 → 27 → 28) bir parça sayılır; değiştirme sayısı (satır sayısı) ayrıca raporlanır. Aksesuar sayılmaz | Proje Planı |
| Kaçıncı çiftte kabul | Oturumda ilk kabulün `sequence_no`'su; önceki çiftler İkisi de olmaz. Kabulsüz oturumlar ayrı sayılır | Proje Planı |
| Öğrenme eğrisi | Her katılımcının kendi tercih sırasında son 10 karardaki öğrenen/kural/hiçbiri payı; sıra başına katılımcı ortalaması. Kesişme: öğrenenin sonuna kadar önde kaldığı ilk sıra | Proje Planı; E10 ile aynı tanım |
| Katılımcı başına | Her katılımcının tercih kararı sayısı, öğrenen/kural payı, son 10 karardaki öğrenen payı ve **kendi eğrisinin kesişme noktası**; ayrıca katılımcı başına küçük panelli grafik | 4. hafta planı M8: "öğrenen yöntem tutarlı bir zevki kaç kararda yakalıyor?" persona başına cevaplanır; aynı tablo gerçek katılımcılar için de çıkar |
| Dilimler, haftalar | Tercih oranı katılımcının 1–10, 11–20… kararına ve ISO haftasına göre | Proje Planı ("seçim sayısına ve haftaya göre") |
| Tek kart oranı (izleme) | Bütün kartlarda iki kombinin ana parça kümesi aynı olanların payı; BEKLIYOR ve TEPKISIZ dahil | Geliştirme Planı riskler: "tek kart (AYNI) oranı yüksek çıkabilir" |
| Öğrenen payı testi (birincil) | Kart seçilen kararlarda öğrenenin payı (HICBIRI paydada yok); %95 Clopper–Pearson güven aralığı ve %50'ye karşı iki yönlü kesin binom testi. Toplu ve katılımcı başına; birincil olan "yalnızca model" bölümü. Toplu test aynı kişinin kararlarının birbirine benzediğini hesaba katmaz, tanımlayıcı sunulur | Pilot protokolü (12 Ara), araştırma sorusu ve analiz planı |
| Kişi düzeyi işaret testi | Öğrenen payı eşiğin (%50) üstünde olan katılımcı sayısı / payı eşikten farklı katılımcı sayısı; binom testi, "üstte" olasılığı eşik ne olursa olsun 0,5. 5 kişinin 5'i aynı yönde: p = 0,0625 | Pilot protokolü, sınırlılıklar |
| Sol/sağ kontrolü | Yöntemden bağımsız soldaki kartın seçilme payı; aynı güven aralığı ve binom testi, karşılaştırma payı ayardan bağımsız %50. %50'den belirgin sapma sınırlılık olarak yazılır | Pilot protokolü, ölçüt tablosu ("kontrol") |

AYNI_, TEPKISIZ ve BEKLIYOR hiçbir ölçüte girmez. "Yalnızca model", öğrenen kartın modelle
seçildiği karşılaştırmalardır (`learned_pick_mode = model`); keşif ve soğuk başlangıç dışarıda.

## Belirsizlikte seçilen yorumlar

| Konu | Seçilen yorum | Gerekçe |
| --- | --- | --- |
| Dosya ve sütun adları | 4. hafta planındaki C10 sütun tablosu; eşleme dosyasında | İlk sürüm `001_schema.sql`'e göreydi; 1 Aralık kararıyla C10 5. bölüme uyuyor ve yalnız eşleme değişiyor |
| Listede olmayan katılımcı | Oturumdaki katılımcı kodu `participants.csv`'de yoksa (ya da karşılaştırmanın oturumu yoksa) okuma hata verir | Bilinmeyen kod sessizce "gerçek" sayılırsa ekip ya da persona hesabı ana analize sızar; dışa aktarma tutarsızsa erken görülmeli |
| Sonuç bayrakları | Dışa aktarılan `result_statuses` tablosundan okunur | Kodda ikinci bir liste tutulmaz; C# ve analiz aynı tabloya bakar |
| HICBIRI ve kabul | Liste tablosu "kabul oranına girer" dese bile girmez | DB belgesinin eski hâli `true` diyordu; genel plan kararı (T-45) geçerli |
| Değişiklik sayısının kapsamı | Yalnız kabul edilen kartlar; red hariç | Ölçüt "kabulden önce kaç ana parça değişti" diye tanımlı |
| Aynı parça iki kez değişirse | Değişen parça yeri (kategori) bir kez sayılır; değiştirme sayısı ayrı bir satır | C7 (api #15) her değiştirmeyi ayrı `outfit_changes` satırı yazıyor; ölçüt parça sayısını soruyor. Kombinde her ana yerde bir parça olduğu için yer = parça |
| Aksesuar değişikliğinin ayırt edilmesi | Kategorisi `aksesuar` olan satırlar | C7 aynı ayrımı yöntem (`ortak_kural`) üzerinden yapıyor; E5'te aksesuar değiştirme yalnız `ortak_kural` ile olduğundan ikisi aynı sonucu verir |
| Kaçıncı çift, tek kart | Tek kartla (AYNI_) biten oturumda kabul sayılmaz | AYNI_ analize girmez; o oturumda tercih kararı varsa "kabulsüz" sayılır |
| Öğrenme eğrisinin x ekseni | Katılımcının kaçıncı tercih kararı (zaman sırası) | E10'un sentetik grafiğiyle karşılaştırılabilsin |
| Kişi başına kesişme | Ortalama eğriyle aynı tanım, katılımcının kendi eğrisinde. Karar sayısı her satırda yanında yazılır | Tanımlar arasında fark olmasın; kesişmenin kaç karar önce geldiği okunabilsin |
| Ekip hesapları | Varsayılan olarak **dahil**; `--exclude-team` ile çıkarılır (`--include-team` eski komutlar için duruyor, varsayılanla aynı) | 6 Aralık kararı: kullanıcı çalışmasında her ekip üyesi kendi hesabıyla katılımcıdır, persona hesabı ayrıdır (kişi başına iki hesap). 3. hafta planındaki "ekip ana analize girmez" kuralının yerini aldı; eski varsayılanla gerçek test zip'inde 0 karar çıkıyordu |
| Persona hesapları | `is_persona` sütunuyla; varsayılan olarak çıkarılır, `--include-persona` ile dahil, `--only persona` ile yalnız onlar (M8'in ayrı persona raporu; ekip ve persona seçenekleriyle birlikte verilemez) | Persona testi (E8) elle yapılan destekleyici kanıttır; gerçek kullanıcı tercihine karışmamalı. C# ayarlarında ekip ve persona e-posta listeleri ayrı (`Study.TeamEmails`, `Study.PersonaEmails`) |
| `completed_at`, `selected_at` | Okunmaz; sıra `created_at`, "kaçıncı çift" `sequence_no` ile | TEPKISIZ kartta `completed_at` boş kalıyor (C# yalnız sonucu değiştiriyor); her kartta dolu olan sütunlar kullanılır. Süre ölçütü eklenirse bu ayrıca ele alınmalı |
| Hesabını silen katılımcı | Kararları analize girer | C9 (api #16) karşılaştırma satırlarına dokunmuyor; uygulamadaki silme onayı (frontend #13) kararların "kimliksiz araştırma verisi" olarak saklandığını söylüyor. Silinen hesabın ekip/persona işareti C10'da korunmalı (e-posta silmede boşalıyor) |
| Dizi sütunları | `{1,2}` ve `[1,2]` biçimleri okunur; yalnız `rule_outfit` ve `learned_outfit` tek kart için kullanılır | Beş ölçüt kombin içeriğine bakmıyor |
| Güven aralığı yöntemi | Clopper–Pearson (kesin) | Az veride (kişi başına ~63 model kartı) normal yaklaşıma dayanan aralık güvenilmez; binom testiyle aynı dağılıma dayanır. Protokol yöntemi belirtmiyor (seçilen yorum) |
| İki yönlü p değeri | Olasılığı gözlenenden büyük olmayan bütün sonuçların toplamı (scipy `binomtest` ile aynı); %50'de iki kuyruğun toplamı | Protokol "%50'ye karşı binom testi" diyor, yönü belirtmiyor; öğrenen daha az da seçilebileceği için iki yönlü (seçilen yorum). Değerler scipy 1.18.1 ile bir kez karşılaştırıldı, scipy bağımlılık değil |
| Binom testinin paydası | Yalnız kural ya da öğrenen kartının seçildiği kararlar; HICBIRI girmez | Protokol "öğrenen kartın seçilenler içindeki payı" diyor |
| İşaret testinde eşitlik | Payı tam %50 olan ya da hiç kart seçmemiş katılımcı sayılmaz | İşaret testinin olağan kuralı; eşitlik yön bilgisi taşımaz |
| Sol/sağ kontrolünün kapsamı | Kart seçilen, iki kartın göründüğü kararlar: HICBIRI, tek kart ve `left_method_id` boş kayıt girmez | Tek kartta sol/sağ yok; HICBIRI'de seçilen taraf yok. Protokol "toplu" diyor; kişi başına sol/sağ çıkmıyor |
| Tek kart nasıl belirlenir | Sonuç koduna değil iki kombine bakılır (küme eşitliği, sıra önemsiz) | C# `ComparisonRules.IsSingleCard` ile aynı tanım; AYNI_ yalnız son kararı verilmiş tek kartları gösterir, TEPKISIZ ya da BEKLIYOR kalan tek kartları kaçırır |

## Sahte dışa aktarma

`python -m analysis.fake` 5 katılımcı (K1–K5), 1 ekip (K6) ve 1 persona (K7) hesabı için 7 günlük sahte veri yazar
(tohum 42). Sonuçlar kurgu olasılıklarla üretilir: öğrenen kartın seçilme olasılığı karar
biriktikçe artar, soğuk başlangıç 10 karar, keşif %10. Klasöre `SAHTE_VERI.txt` bırakılır;
rapor bunu görünce özet CSV'nin ilk satırına ve grafiğe "SAHTE VERİ" yazar. Üretilen
dosyalar `data/` altında kalır; `data/` Git dışındadır.

Sahte veride çıkan sayılar yalnız kodun çalıştığını gösterir; hiçbir anlam taşımaz.

## Doğrulama

Bütün paket: **402 test geçti, 1 atlandı.** Bunların **56'sı E9** testidir; beklenen değerler
elle hesaplanmış küçük dışa aktarmalardır.

| Alan | Doğrulanan davranış |
| --- | --- |
| Okuma | Liste id'leri koda çevriliyor; `.zip` ve klasör; eksik sütun dosya ve sütun adıyla hata veriyor |
| C10 biçimi (M9) | Eşlemenin okuduğu her sütun C10'un yazacağı sütunlar içinde; C10 sırasıyla ve fazla sütunlarla yazılmış zip (alt klasörde, okunmayan dosyalarla) okunuyor; K-kodlarıyla ekip ve persona ayrılıyor; bilinmeyen katılımcı ve bilinmeyen oturum hata veriyor; sahte veri K1–K7 kullanıyor |
| Ekip ve persona hesapları | Varsayılan olarak çıkıyor; her biri ayrı ayrı istenince dahil |
| Tercih | `_SECILDI` ve HICBIRI giriyor; AYNI_, TEPKISIZ, BEKLIYOR girmiyor |
| Tez tabloları | Yaş, tür ve onaylı ve silinmemiş parça sayısı okunuyor; ayrıntı yoksa hata değil boş hücre; karşılaştırması olmayan hesap tabloya girmiyor; oranlar "%61,9 (26/42)" biçiminde, p değeri "p < 0,001"; öğrenme eğrisindeki çizgi soğuk başlangıç ayarından; komut tablolar ve ana grafiği yazıyor |
| T-45 | HICBIRI kabul oranında yok; liste tablosu aksini söylese de |
| Değişiklik | Aksesuar ve red sayılmıyor; aynı parçanın iki kez değişmesi bir parça, iki değiştirme |
| Kaçıncı çift | HB, HB, OT → 3; kabulsüz oturumlar ayrı |
| Öğrenme eğrisi | Kayan pencere katılımcı başına, sonra ortalama; kesişme noktası |
| Katılımcı başına (M8) | Elle hesaplanmış iki katılımcı (K K O O O → kesişme 4; O K O K → kesişme yok); TEPKISIZ ve AYNI_ karar sayılmıyor; K2 < K10 sıralaması; `--only persona` ve `--only team` yalnız o hesapları tutuyor, `--include-*` ile birlikte hata; komut yalnız persona raporu ve katılımcı grafiği yazıyor |
| Tek kart | İki kombinden belirleniyor (TEPKISIZ tek kart sayılıyor, sıra önemsiz); JSON dizileri; boş girdide oran yok |
| Binom testi ve güven aralığı | 7/10 → p = 352/1024, GA %34,75–%93,33; 0/10 ve 10/10 sınırları (1 − 0,025^(1/10)); 200/400 → p = 1; %25'e karşı asimetrik p (Binom(2; 0,25)); güven düzeyi değişince aralık genişliyor/daralıyor; deneme yoksa boş; hatalı girdi hata veriyor |
| Öğrenen payı, işaret testi, sol/sağ | Paydada HICBIRI, AYNI_, TEPKISIZ yok; kişi başına test; işaret testinde eşit pay ve kart seçmeyen katılımcı atılıyor; 5/5 → p = 0,0625; sol kart payı yöntemden bağımsız, HICBIRI ve tek kart dışarıda; boş `left_method_id` okunuyor; "yalnızca model" bölümünde birincil test; eşik değişse de işaret testi ve sol/sağ kontrolü 0,5'e karşı; tercih kararı yoksa komut "veri yok" yazıyor; ayarlar doğrulanıyor (bool, NaN dahil) |
| Sahte veri ve rapor | Aynı tohum aynı dosyaları üretiyor; bütün sonuç kodları, ekip ve persona hesabı, tekrarlanan değiştirme var; rapor iki bölümde bütün ölçütleri içeriyor; komut grafik ve özet yazıyor |

Testlerin davranışı yakaladığı, kod altı yerden bilerek bozularak denendi (aksesuarın değişiklik
sayılması, ekip hesabı seçeneğinin yok sayılması, persona hesaplarının çıkarılmaması, değiştirme
satırlarının parça diye sayılması, tek kartın sonuç kodundan okunması, kombinlerin sıralı
karşılaştırılması); altısı da testleri kırdı.
12 Aralık eklemeleri de aynı yolla denendi (sol/sağ kontrolüne tek kartın girmesi, işaret testinde
eşitliğin atılmaması, HICBIRI'nin binom paydasına girmesi, tek yönlü p değeri); dördü de testleri kırdı.

```bash
python -m analysis.fake
python -m analysis.report --input data/analysis/sahte_export
python -m analysis.report --input data/analysis/sahte_export --only persona   # M8: yalnız persona
python -m unittest tests.test_analysis -v
```

## Sınırlılıklar

- Ekip ve persona ayrımı C#'taki e-posta listelerine dayanır. Silinen hesabın e-postası boşaldığı
  için C10 onu `gercek` sayar: silinen ekip hesabı yine ana analize girer (sonuç değişmez), ama
  silinen persona hesabı ana analize karışır. Persona hesapları çalışma bitene kadar silinmemeli.
- Test verisi (testc5 vb.) çalışma başlamadan veritabanından silinecek; silinmezse ekip hesabı
  sayıldığı için artık ana analize girer.
- Binom testi kararları birbirinden bağımsız sayar; aynı kişinin kararları birbirine benzediği için
  toplu p değeri olduğundan küçük çıkabilir. Bu yüzden toplu test tanımlayıcı sunulur; kişiler arası
  genelleme için kişi düzeyi işaret testi kullanılır. 5 katılımcıyla işaret testinin en küçük p değeri
  0,0625'tir: beşi de aynı yönde olsa %5 düzeyinde anlamlı çıkamaz.
- Sonuçlar "5 kişinin X'inde öğrenen %50'nin üstüne çıktı" biçiminde yazılır; genellenmiş bir
  cümle kurulmaz (pilot protokolü, yorum kuralı).
- Öğrenme eğrisinin sağ ucunda daha az katılımcı bulunur; grafik bunu dipnotta söylüyor.
- Kişi başına kesişme son bir iki kararda çıkarsa zayıf kanıttır (öğrenen yalnız en sonda önde);
  bu yüzden karar sayısıyla birlikte okunur. Katılımcı başına 10'dan az tercih kararı varsa eğri
  soğuk başlangıcı geçmez; çalışmada katılımcı başına 25–30 tamamlanmış karar hedeflenmeli.

## Sonraki işler

- C10 doğrulandı (5 Aralık): dosya ve sütun adları eşlemeyle birebir; C#'ın CSV biçimi (tırnaklı
  `{1,2,3}`, `…000000Z` zamanları, nokta ondalık) okunuyor; gerçek test zip'i hatasız okundu.
  Çalışma verisiyle rapor:

  ```bash
  curl -H "X-Admin-Key: <anahtar>" http://<IP>:5076/api/admin/export -o data/analysis/export.zip
  python -m analysis.report --input data/analysis/export.zip            # ana analiz (persona hariç)
  ```
- 7 Aralık: dondurma; çalışma bitince (14 Aralık) gerçek veriyle rapor ve tez grafikleri.
