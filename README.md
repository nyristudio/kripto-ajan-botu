# Kripto Ajan Botu (Binance Testnet + Claude)

Beş ajandan oluşan bir kripto işlem botu. **Yalnızca Binance Testnet'te çalışır.** Sahte bakiye kullanır, gerçek para riske girmez.

## Ajanlar ve görevleri

| # | Ajan | Görevi |
|---|------|--------|
| 1 | **Haber Ajanı** | CoinDesk, Cointelegraph, Decrypt, Bitcoin Magazine, The Block ve CryptoSlate RSS akışlarını okur. Her coin için duygu puanı çıkarır ve şüpheli başlıkları işaretler. |
| 2 | **Trader Ajanı** | Fiyat göstergeleri (SMA, RSI, ATR) ve haber özetine bakarak AL / SAT / BEKLE önerir. Her alımda stop ve hedef vermek zorundadır. |
| 3 | **Risk Ajanı** | Önce koddaki sert kurallarla kontrol eder, ardından Claude ile ikinci bir görüş alır. İşlem boyutunu yalnızca küçültebilir. |
| 4 | **Yönetici** | Ajanları sırayla çalıştırır ve son kararı verir. Yalnızca işlem iptal edebilir, yeni işlem ekleyemez. |
| 5 | **Kırmızı Takım** | Diğer ajanların açıklarını arar: haberlere gizlenmiş talimatlar (prompt injection), uydurma fiyatlar, sorgulamadan verilen onaylar, aynı yöne yığılma. Ciddi bir açık bulursa işlemi **veto eder**. |

Her tur şu sırayla ilerler: Haber → Trader → Risk → Kırmızı Takım → Yönetici → İşlem.

## Değiştirilemeyen güvenlik kuralları (kodda)
- Kaldıraç ve açığa satış yoktur, yalnızca spot işlem yapılır.
- Tek bir işlem bakiyenin en fazla %10'unu kullanır. En fazla 3 pozisyon açık olabilir.
- Günlük kayıp %5'e ulaşırsa bot o gün yeni alım yapmaz.
- Stop-loss en fazla %3 uzakta olabilir. Risk/ödül oranı en az 1.5 olmalıdır.
- Stop-loss ve kâr-al seviyelerini yapay zekâ değil, kod kontrol eder.
- Proje klasöründe `STOP` adlı bir dosya oluşturursan bot anında durur.

## Kurulum
1. Python 3.10 veya daha yeni bir sürüm kur.
2. `pip install -r requirements.txt`
3. Testnet anahtarı almak için https://testnet.binance.vision adresine gir, GitHub ile giriş yap ve "Generate HMAC_SHA256 Key" seçeneğine tıkla.
4. Claude API anahtarını https://console.anthropic.com adresinden al. Bu anahtarın kullanımı ücretlidir.
5. `.env.example` dosyasını `.env` adıyla kopyala ve anahtarlarını içine yaz.

## Çalıştırma
```bash
python main.py --mock --once   # Anahtar gerekmez, sahte verilerle bir tur dener
python main.py --once          # Testnet'te tek bir tur çalışır
python main.py                 # Testnet'te 15 dakikada bir sürekli çalışır
```
Bütün kararlar `logs/` klasörüne JSONL formatında kaydedilir. Açık pozisyonlar `state.json` dosyasında tutulur.

## Ücretsiz mod (API anahtarı gerekmez)
`ANTHROPIC_API_KEY` tanımlı değilse ajanlar yapay zekâ yerine `rules.py` içindeki kurallarla çalışır:
- Haber ajanı başlıklardaki olumlu ve olumsuz kelimeleri sayar.
- Trader ortalamalara, RSI değerine ve haber puanına bakar.
- Risk ajanı RSI'ın uç değerlerde olduğu durumları reddeder.
- Kırmızı takım haberlerle çelişen kararları veto eder.
- Yönetici piyasanın genel havasına bakar.

Bu modun hiçbir maliyeti yoktur. Daha sonra anahtar eklenirse bot kendiliğinden Claude ile çalışmaya geçer.

## Bulutta çalıştırma (bilgisayar gerekmez)
`.github/workflows/sinyal.yml` dosyası, GitHub Actions üzerinde botu her saat başı çalıştırır. Her turun sonunda `signals.jsonl` ve `rapor.md` dosyaları depoya kaydedilir. İlk sinyalden 24 saat sonra yeni sinyal üretimi durur, rapor ise son sinyaller de puanlanana kadar güncellenmeye devam eder.

## Canlı takip modu (bulutta varsayılan)
`live.py` dosyası ajanları kesintisiz çalıştırır:
- Binance'te son 24 saatin işlem hacmine göre en likit **20 coini** kendisi seçer.
- **5 dakikada bir** bu 20 coini tarar. Fırsat görürse sanal kaldıraçlı pozisyonu hemen açar. Aynı anda en fazla 5 pozisyon açık olabilir.
- Açık pozisyonları **her dakika** 1 dakikalık gerçek mumlarla izler. Pozisyonu hedefte, stop'ta ya da 4 saat dolunca kapatır.
- Giriş ve çıkış saatleriyle fiyatlarını raporun "Canlı işlem günlüğü" bölümüne yazar. Bu kayıtları Binance grafiğinde aynı saate bakarak kontrol edebilirsin.

GitHub Actions'ta her çalışma 57 dakika sürer ve bir sonraki çalışma sırada bekler. Sonuçlar 10 dakikada bir depoya kaydedilir. **Gerçek işlem açılmaz.**
Not: Gizli depolarda GitHub Actions ayda 2000 dakika ücretsizdir ve kesintisiz bir gün yaklaşık 1450 dakika harcar.

## Pozisyon komitesi (hedef beklenmez)
Açık pozisyonların her biri her dakika `committee.py` içinde tartışılır:
- **Trader** son 5 ve 15 dakikanın momentumuna bakar.
- **Risk Ajanı** kârı korur: zirvedeki kârın %25'i geri verildiyse kapatmak ister. Teminatta %12'den fazla zarar varken trend de aleyhteyse zararı keser.
- **Kırmızı Takım** geri çekilmenin normal dakikalık oynama mı, yoksa gerçek bir dönüş mü olduğunu sorgular; haberler pozisyonun tersine dönerse kapatmayı destekler.
- **Yönetici** en az 2 kapat oyu varsa pozisyonu o anki fiyattan kapatır.

İlk hedefe ulaşmak pozisyonu kendiliğinden kapatmaz, kâr bu şekilde yönetilir. Sert stop ve 4 saat sınırı güvenlik için yerinde kalır. Bir pozisyon kapandığında bot boşalan parayla hemen yeni fırsat arar. Tartışmalar `tartisma.md` dosyasına yazılır.

## Kaldıraçlı sanal sinyaller
Sinyal modunda her AL/SAT sinyaline bir kaldıraç değeri eklenir. Trader bir kaldıraç önerir, Risk Ajanı ise bunu şu kurala göre sınırlar: stop'a değildiğinde **teminatın en fazla %20'si** kaybedilebilir (`MAX_MARGIN_LOSS_PCT`). Bulutta kaldıraç 15x-30x aralığında tutulur ve stop'a değildiğinde teminatın en fazla %30'u kaybedilir (`MIN_LEVERAGE`, `MAX_LEVERAGE`, `MAX_MARGIN_LOSS_PCT`). Para kullanımı için bir sınır yoktur: her onaylanan işlem, kasadaki boş paradan güven oranına göre pay alır. Kasada boş para kalmadığında yeni pozisyon açılmaz. Ayrıca stop'un her zaman tasfiye fiyatından önce gelmesi zorunludur.
Raporda, onaylanan sinyaller sanal 100$'lık bir hesapla kaldıraçlı açılmış gibi hesaplanır. Bu hesaba komisyon dahildir, fonlama ücreti dahil değildir. **Gerçek işlem açılmaz.**

## Sinyal modu: 24 saat izle, işlem açma, sonunda doğruluk raporu ver
Bu modda bot gerçek Binance fiyatlarını salt okunur şekilde izler. Binance anahtarı gerekmez, sadece `ANTHROPIC_API_KEY` yeterlidir. Saatte bir AL / SAT / BEKLE sinyali üretir ama **hiçbir işlem açmaz**. Pozisyon boyutu en fazla %20 olabilir (`SIGNAL_MAX_POSITION_PCT`).

```bash
python signals.py                 # 24 saat, saatte bir sinyal; süre dolunca rapor.md hazırlanır
python signals.py --every 30      # 30 dakikada bir sinyal
python report.py                  # Raporu istediğin zaman güncel haliyle tekrar üretir
python report.py --horizon 2      # Sinyalleri 2 saatlik pencereyle puanlar
```

Sinyaller şu kurallarla puanlanır (varsayılan pencere 4 saattir):
- **AL:** Fiyat önce hedefe ulaşırsa doğru, önce stop'a değerse yanlış sayılır. İkisi de olmazsa pencere sonunda fiyat yükseldiyse doğru kabul edilir.
- **SAT:** AL'ın tam tersi.
- **BEKLE:** Fiyat pencere boyunca ±%2'nin dışına çıkmadıysa doğru sayılır.

Rapor; genel isabet oranını, sinyal türüne ve coine göre isabeti, ayrıca **Risk Ajanı ile Kırmızı Takım'ın engellediği sinyallerin kaçının gerçekten yanlış çıktığını** gösterir.

Bilgisayar uyursa bot da durur. 24 saat boyunca bilgisayarı açık bırak ya da botu bir sunucuda çalıştır.

## Dürüst not
Bu bot bir öğrenme ve deneme aracıdır, para kazanacağını garanti etmez. Yapay zekâ ajanları da yanılabilir. Gerçek hesaba geçmeden önce testnet'te en az birkaç hafta çalıştır ve kayıtları incele. Bu yazılım yatırım tavsiyesi değildir.
