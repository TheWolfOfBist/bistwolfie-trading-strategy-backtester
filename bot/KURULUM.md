# IFVG Bot: kurulum ve kullanım (MetaTrader 5, demo hesap)

Bu bot, "IFVG Stratejisi ama 2026 sürüm" videosunun **test ettiğimiz kurallarını** birebir uygular
(`research/scalp/PREREGISTRATION_IFVG.md`). 2015-2026 testinde maliyet sonrası güvenilir bir avantaj
bulunmadı (GBPUSD +0,02R, EURUSD -0,03R, altın -0,08R, NAS100 -0,05R). Amaç para kazanmak değil:
kuralları canlıda izlemek ve kendi trade'lerinle karşılaştırmak. Yatırım tavsiyesi değildir.

**Bot varsayılan olarak sadece demo hesapta işlem açar.** Gerçek hesapta panel ve sinyaller çalışır ama emir gönderilmez.

## 1. Kurulum (5 dakika)
1. MetaTrader 5'i aç, bir **demo hesap** aç (Dosya > Hesap Aç, broker'ının demo sunucusu).
2. Dosya > Veri Klasörünü Aç > `MQL5/Experts` klasörüne `IFVG_Bot.mq5` dosyasını kopyala.
3. MT5'te Gezgin (Ctrl+N) > Uzman Danışmanlar > sağ tık > Yenile. `IFVG_Bot` görünür.
   (Görünmezse dosyaya çift tıkla, MetaEditor'da F7 ile derle.)
4. **GBPUSD** grafiğini aç (zaman dilimi önemli değil; bot kendi 15 dakikalık mumlarını kullanır).
5. `IFVG_Bot`'u grafiğe sürükle. "Algo Trading'e izin ver" kutusunu işaretle, üst çubuktaki **Algo Trading**
   düğmesi yeşil olsun.

## 2. Ayarlar (Girdiler sekmesi)
| Ayar | Varsayılan | Anlamı |
|---|---|---|
| InpRiskPct | 0.5 | İşlem başına bakiyenin %0,5'i riske edilir |
| InpTargetR / InpBreakevenR | 2 / 1 | Hedef 2R, +1R'de stop girişe çekilir |
| InpIFVGCount / InpUseEMA | 2 / true | Videonun 2026 hali: ikinci IFVG + EMA50 onayı |
| InpMaxTradesPerDay | 1 | Günde en fazla 1 işlem |
| InpMaxDailyLossPct | 2 | Günlük kayıp %2'ye ulaşırsa bot o gün durur |
| InpCostPips | 1.3 | Bundan dar stoplu sinyaller atlanır (2 x maliyet) |
| InpAllowRealAccount | false | **Gerçek hesapta işlem kapalı.** Değiştirme. |
| InpTesterNYOffset | 7 | Sadece Strateji Test Cihazı için: sunucu saati = New York + 7 |

Saatler New York saatidir: sweep 02:00-11:00, son giriş 12:00, tüm pozisyonlar 16:00'da kapanır.
Bot broker'ın sunucu saatini ve ABD yaz saatini kendisi hesaplar.

## 3. Panel
Grafiğin sol üstünde: durum, New York saati, PDH/PDL/PWH/PWL seviyeleri, bugün hangi seviyenin alındığı ve kaç
IFVG oluştuğu, son sinyal, açık pozisyon (R cinsinden), anlık ve günlük kâr/zarar, tüm bot işlemlerinin sayısı,
kazanma oranı ve toplamı. **STOP BOT** düğmesi yeni işlemleri durdurur (açık pozisyon SL/TP'siyle kalır).
Seviyeler grafikte noktalı çizgi, girişler ok olarak çizilir. MT5'in kendi Geçmiş sekmesi ve telefon uygulaması da
aynı işlemleri gösterir.

## 4. Telegram bildirimleri (isteğe bağlı)
1. Telegram'da **@BotFather**'a `/newbot` yaz, bir isim ver, sana bir **token** verir.
2. Yeni botuna bir mesaj at, sonra **@userinfobot**'a yazıp kendi **chat id**'ni öğren.
3. MT5: Araçlar > Seçenekler > Uzman Danışmanlar > "WebRequest'e izin ver" kutusunu işaretle ve listeye
   `https://api.telegram.org` ekle.
4. Botun Girdiler sekmesinde `InpTelegramToken` ve `InpTelegramChatId` alanlarını **kendin** doldur.
   Token'ı kimseyle paylaşma, sohbete yazma.

Bildirimler: giriş, breakeven, kapanış (+/- R), atlanan sinyaller ve nedeni, günlük kayıp limiti.

## 5. İşlem kaydı
Her kapanan işlem `MQL5/Files/IFVG_trades.csv` dosyasına yazılır (New York saatiyle giriş/çıkış, yön, lot, fiyatlar,
risk, kâr, R). İleride web paneli bu dosyadan beslenecek.

## 6. Önce geçmişte dene (Strateji Test Cihazı)
Görünüm > Strateji Test Cihazı (Ctrl+R): Uzman `IFVG_Bot`, sembol GBPUSD, dönem M15, model "1 dakika OHLC"
ya da "Her tik", tarih 2023-2026. Broker'ının sunucu saati New York + 7 değilse `InpTesterNYOffset`'i ayarla
(çoğu broker GMT+2/+3'tür, bu da NY + 7 demektir).

## 7. Bilinen farklar (backtest ile canlı arasında)
- Backtest sabit maliyet kullandı; canlıda gerçek spread ve kayma (slippage) var.
- Backtest'te breakeven bir sonraki dakikadan geçerliydi; bot fiyat +1R'yi görünce hemen taşır.
- Bot, sinyali sadece mum kapanır kapanmaz değerlendirir; o an kapalıysa (bilgisayar uykuda) o sinyal kaçar.
