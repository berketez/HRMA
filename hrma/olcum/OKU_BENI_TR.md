# HRMA ölçümü: Windows'ta nasıl koşulur

Bu ölçüm HRMA'nın senin bilgisayarında doğru ve ne kadar hızlı çalıştığını gösterir. İnternet istemez, HRMA'nın ayarlarına ve projelerine dokunmaz.

**Hazırlık**
1. HRMA'yı kur ve bir kez aç, sonra kapat.
2. Dizüstüyse şarja tak. Oyun, tarayıcı gibi ağır programları kapat.

**Ölçüm**
1. Başlat menüsünde **HRMA → HRMA Measurement** kısayoluna tıkla. (Kısayol yoksa: `%LOCALAPPDATA%\HRMA\app\hrma_olcum.bat` dosyasına çift tıkla.)
2. Siyah bir pencere açılır ve dokuz hesabı sırayla koşar. Bu sırada bilgisayarı kullanma. Süre bilgisayara göre değişir; pencere hangi hesapta olduğunu yazar.
3. Bitince `Belgeler\HRMA\olcum` klasörü açılır.

**Gönderilecek dosya**
Klasördeki `hrma_olcum_windows_….json` dosyasını Berke'ye gönder. Aynı adlı `.txt` dosyası senin okuman içindir.

Dosyada şunlar var: işlemci, bellek ve ekran kartı adı, Windows sürümü, HRMA sürümü, her hesabın süresi ve sonucu. Kullanıcı adın, bilgisayar adın ve dosya yolların **yok**.

**Bir satır "HATA" ya da "ATLANDI" diyorsa**
Sorun değil, dosyayı yine gönder: neden satırın altında yazar ve bize gereken odur. Pencere hiç açılmadan kapanıyorsa ekran görüntüsü yeter.

**Berke için:** iki dosyayı yan yana görmek: `python -m hrma.olcum --karsilastir mac.json windows.json`
