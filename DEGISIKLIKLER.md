# Pardus Diagnostic Engine – yapılan düzeltmeler

## Kurulum
Çalıştırma: `python3 -m app.main` (CLI) / `python3 -m app.gui_main` (arayüz)
Test: `sudo apt install python3-pytest` sonra `pytest`
Bilgi tabanı kontrolü: `python3 tools/validate_kb.py`
Test için kasıtlı hata üretme: ` vlogger -p user.err -t apt "E: dpkg was interrupted, you must manually run 'dpkg --configure -a'" `
## Güvenlik
- Log metninden gelen değerler (unit, paket, yol, cihaz) komuta girmeden katı beyaz listeyle doğrulanıyor
  (`${SERVICE}` vb. artık gerçekten dolduruluyor; geçersiz değer komuta ASLA yazılmıyor).
- Tüm komut çalıştırma `app/repair/executor.py` içinde toplandı.
- Tanı komutları artık çalıştırılıyor ve çıktısı gösteriliyor; çalıştırmadan önce salt-okunur denetimden geçiyor
  (reboot, rm, yönlendirme, apt install, modprobe vb. reddedilir). Süre aşımında süreç grubu öldürülüyor.
- Yetkili komutların hepsi TEK pkexec penceresiyle çalışıyor (parola bir kez).
- Yapılan her onarım `~/.local/share/pardus-diagnostic-engine/repair.log` dosyasına yazılıyor.
- CLI onay sorusunun varsayılanı artık HAYIR ([e/H]).
- Otomatik `sudo reboot` kaldırıldı; yeniden başlatma yalnızca kullanıcı ayrıca onaylarsa yapılıyor.
- `unit` adı `systemctl`'e geçmeden doğrulanıyor (seçenek enjeksiyonu önlemi).

## Buglar
- Arama kutusu tarama sonuçlarını siliyordu -> ayrı sekmeler.
- `cpu_percent(interval=1)` arayüzü her 2 sn'de 1 sn donduruyordu -> bloklamayan hâle getirildi.
- "Failed to start GNOME Display Manager." gibi mesajlarda unit "GNOME" sanılıyordu (gerçek sorun `service_not_found` ile yutuluyordu).
- Kök neden kategoriyi değiştirip çözümü değiştirmiyordu ("Repair fonksiyonu bulunamadı") -> kural artık (kategori, çözüm) çiftini taşıyor.
- Aynı pattern birden çok kategoride olunca sonuç işletim sistemine bağlıydı -> sabit kategori önceliği.
- "oops" gibi kısa pattern başka kelimelerin içinde de eşleşiyordu -> kelime sınırı.
- `normalize_message` regex sırası düzeltildi (`xfs` -> `<HEX>s` hatası).
- Tek bir grubun analizi çökerse tüm tarama iptal oluyordu; `journalctl`/`systemctl` yoksa ya da zaman aşımı olursa program çöküyordu.
- `systemctl`/`journalctl` çıktıları `LC_ALL=C` ile alınıyor (Türkçe locale'de metin eşleşmesi bozulmasın).
- "Tümünü Onar" bilgi komutlarını "başarılı onarım" sayıyordu; aynı komut tekrar tekrar çalışıyordu -> yalnızca gerçek eylemler, tekrarsız.
- Onarım sonrası otomatik yeniden tarama (doğrulama); onarım sırasında pencere kapatılamıyor.

## Çalışmayan / riskli komutlar
- `gnome-extensions disable --all` (geçersiz) -> etkin eklentileri listeleyen bilgi komutu.
- `gnome-shell --replace` yalnızca X11'de; Wayland'de açıklayıcı mesaj.
- `su -c`, `sudo visudo` (GUI'de çalışmaz) -> `apt-get install -y sudo` / `sudo visudo -c`.
- `dhclient` yoksa NetworkManager yeniden başlatılıyor.
- `loginctl lock-sessions` (ekranı kilitliyordu!) kaldırıldı.
- `apt-get update` içeren "tanı" komutları (root olmadan hata veriyordu) salt-okunur karşılıklarıyla değiştirildi.
- `refresh_package_lists`: apt listeleri silinmeden önce yedekleniyor, güncelleme başarısızsa geri yükleniyor.
- `reinstall_package` / `install_required_package`: `apt-cache policy` her zaman 0 döndüğü için "paket yok" kontrolü çalışmıyordu -> `Candidate:` kontrolü.
- Aslında hiçbir şey onarmayan "onarım"lar (`run_filesystem_check/repair`, `install_kernel_module`, `install_gpu_firmware`)
  artık dürüstçe bilgi komutu; açıklamaları ne yaptıklarını söylüyor.

## Temizlik
- Kaldırıldı: kullanılmayan `RepairWorker`, `safe_apt_install`, `automatic_repair`, işlevsiz `os_related` mantığı, `main.py`/`workers.py` kopya kodu
  (ortak `app/core/pipeline.py`).
- Bilgi tabanı: aynı kategoride hiç eşleşmeyecek 12 kopya kayıt silindi (507 -> 495):
  desktop_048, kernel_060, network_015, packages_046, packages_049, permissions_033, permissions_043,
  permissions_048, storage_037, storage_047, systemd_044, systemd_060.
- Yeni senaryo eklerken `python3 tools/validate_kb.py` çalıştırın (kopya, eksik fonksiyon, geçersiz alan kontrolü).

## Bilerek DEĞİŞTİRMEDİKLERİM (sonraki adım)
- Pattern'lerin gerçek Pardus loglarıyla doğrulanması (bazıları gerçek `journalctl` çıktısında hiç geçmeyebilir;
  ör. "taskel package metadata stale", "random network disconnects").
- Güven skoru hâlâ sezgisel (`0.5 + uzunluk/100`).
- `journalctl -o json` ile ayrıştırma.
- `service_analyzer` hâlâ sadece alan kopyalıyor (davranışı bozmamak için dokunulmadı)