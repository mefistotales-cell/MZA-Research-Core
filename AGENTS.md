# Yapay zekâ ajanları için çalışma kuralları (MZA-Research-Core)

Bu depoda çalışan her yapay zekâ ajanı (Claude, Codex, Grok vb.) bu kurallara uyar. AgroEngine deposunun kuralları (`AGENTS.md`) temel alınmıştır; MZA modeline özgü kurallar 9–14. maddelerdedir.

## Dal ve birleştirme

1. **Ayrı görev dalı.** Her görev için güncel `main`'den `ai/<ajan>/<kısa-görev>` dalı açılır (ör. `ai/claude/mza-model-tokenizer`). İki ajan aynı dalda çalışmaz; başka ajanın açık dalına commit atılmaz.
2. **`main`'e doğrudan yükleme yok.** Değişiklik yalnız PR ile gelir; PR küçük ve tek konuludur.
3. **Kontroller yeşil olmadan birleştirme yok.** `MZA tests` iş akışı bitmiş ve yeşil olmalıdır. Birleştirmeyi yalnız editör (Mustafa) yapar.
4. **Force push ve dal silme.** `main`'e force push yapılmaz, `main` silinmez. Birleşen görev dalı silinir.
5. **Belgeler güncel tutulur.** Her PR ilgili belgeyi (`README.md`, `docs/`) günceller.

## Yayın ve kaynak

6. **Otomatik yayın kapalı.** Siteye, Cloudflare'a veya TarımPusula'ya yazan kod eklenmez. Her içerik editör onayından geçer.
7. **Kaynaksız sayı yok.** Ölçülen, tahmin edilen ve bilinmeyen değerler ayrı yazılır. Ölçülmemiş değer kesinmiş gibi yazılmaz.
8. **Karar destek, haber değil.** Öneri niteliğindeki çıktı altı soruyu (Türkiye'de neden uygulanmıyor, çiftçiye kazancı, yatırım maliyeti, sorumlu kurumlar, Çukurova'da deneme, başarısızlık ihtimali) yanıtlar; kanıt yoksa "kanıt gerekli" yazılır.

## MZA modeli (`mza_model/`)

9. **Kullanım kapsamı.** MZA modeli **ticari değildir, eğitim amaçlıdır** (kullanıcı kararı, 20 Aralık 2026). Kapsam değişirse (ör. ücretli hizmet) eğitim verisi ve ağırlık lisansları yeniden değerlendirilir; NC lisanslı veri ve ağırlık ticari sürüme taşınmaz.
10. **Altyapı ve atıf.** Eğitim hattı Lyra'nın (luka0x12/Lyra, Apache-2.0) kodudur. `mza_model/LICENSE` ve `mza_model/NOTICE` korunur. Lyra ağırlıkları (CC-BY-NC-4.0, yalnız İngilizce) kullanılmaz; MZA sıfırdan Türkçe eğitilir. Lyra kodundaki değişiklikler içe aktarma commit'inden ayrı commit'lerde yapılır.
11. **Lisans kapısı.** Eğitim verisine yalnız lisansı doğrulanmış kayıt girer: CC0, kamu malı, CC BY, ODC-By, Apache/MIT, "kaynak gösterilerek izinsiz yeniden kullanım" diyen kurumlar. NC kayıtlar `ticari_degil` işaretiyle girer. SA ve lisansı belirsiz kayıtlar ağırlığa girmez; yalnız RAG'da kaynak gösterilerek kullanılır. Açık erişim, eğitim izni demek değildir.
12. **Depoya konmayanlar.** Ham veri, derlem metni, ikili token dosyaları, checkpoint ve ağırlık (`*.bin`, `*.pt`, `*.safetensors`) depoya konmaz. Küçük tokenizer dosyaları (`*.model`, `*.vocab`, 2 MB altı) ve yeniden üretim için manifest konabilir.
13. **Donanım ve üretim koruması.**
    - AgroEngine üretim sunucusunda eğitim, model indirme ve paket kurulumu yapılmaz. Veri yalnız salt okunur anlık görüntüden (`research-readonly.duckdb`) türetilir.
    - Deneyler MZA laboratuvar sunucusunda (eski sunucu, `.github/workflows/mza-lab.yml`) ya da ayrı GPU makinesinde, sınırlı kaynakla (`systemd-run`, `MemoryMax`, `Nice`) çalışır.
    - Laboratuvar sırları (`MZA_LAB_*`) üretim sırlarından (`SERVER_*`) ayrıdır. Sunucu kimliği parmak iziyle doğrulanmadan bağlanılmaz.
    - Ücretli GPU kullanımı editör onayı ister.
14. **Değerlendirme dürüstlüğü.** Eğitim ve test verisi belge düzeyinde ayrılır. Skor, ölçüldüğü veri ve komutla birlikte yazılır. Ezber testi yapılır. Model çıktısı kanıt değildir.
