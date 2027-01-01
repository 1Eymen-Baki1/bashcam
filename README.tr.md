<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
  <img src="docs/brand/logo.svg" alt="bashcam" height="92">
</picture>

**Bash betiklerin için araç kamerası.**<br>
Betiği bir kez kaydet, sonra tarayıcıda geri sar.

[English](README.md)

</div>

![bashcam, kendi yayınını silen bir betiği geri sarıyor](docs/demo.gif)

Demodaki betik `Deployed 3 files` yazıp 0 koduyla bitti. Oysa az önce yüklediği sürümü silmişti.
bashcam doğrudan bunu yapan satırda açılır, `$previous_version` değişkeninin boş olduğunu gösterir ve onu boş bırakan komuta götürür.

## Kurulum

Python 3.9+ ve Bash 5.0+ gerekir (Linux, macOS veya WSL). Başka bağımlılığı yoktur.

```sh
uv tool install git+https://github.com/1Eymen-Baki1/bashcam
# veya
pipx install git+https://github.com/1Eymen-Baki1/bashcam
```

macOS ile gelen Bash 3.2 yeterli değildir; önce `brew install bash` çalıştır.

## Kullanım

```sh
bashcam deploy.sh staging   # çalıştırır, deploy.bashcam.html dosyasını yazar
bashcam --open yedek.sh     # bitince kaydı tarayıcıda açar
```

- <kbd>←</kbd> <kbd>→</kbd> ile komut komut ileri ve geri git.
- <kbd>N</kbd> ile sonraki soruna atla.
- Bir değişkene tıkla: onu en son değiştiren komuta gidersin.

Kayıt tek bir HTML dosyasıdır. İnternetsiz çalışır ve dışarıdan hiçbir şey yüklemez.

## Neleri gösterir?

- Betiği bitiren hatalı komutu
- Hata verdiği hâlde kimsenin kontrol etmediği komutları
- Ortasında hata olup yine de 0 dönen pipeline'ları
- Boş değişkenle çalışan komutları (`rm`, `mv` gibi tehlikeli olanlar en üstte)

## Paylaşmadan önce

Kayıtta betiğin, değişkenleri ve çıktısı bulunur. Adı `TOKEN`, `PASSWORD`, `SECRET` gibi olan değişkenlerin değerleri gizlenir. Adından anlaşılmayan bir gizli değer **gizlenmez**, bu yüzden dosyayı paylaşmadan önce kontrol et.

Sınırlar ve çalışma şekli için [İngilizce README](README.md) dosyasına bak.
