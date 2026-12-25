#!/usr/bin/env bash
# MZA model laboratuvarı kurulumu: eski sunucu (4 CPU / 8 GB RAM, GPU beklenmez).
# Üretim (AgroEngine) sunucusu için DEĞİLDİR. Üretim artık yeni sunucudadır (20.12.2026);
# eski sunucudaki AgroEngine kalıntısı 'sifirla-uygula' ile kaldırılır.
#
# Kullanım (depo kökünden):
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh kontrol         # yalnız okur
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh sifirla-liste   # silinecekleri listeler, silmez
#   sudo MZA_SIFIRLA_ONAY=<hostname> bash mza_model/kurulum/eski_sunucu_kur.sh sifirla-uygula
#        # eski AgroEngine'i kaldırır; onay = sunucunun hostname'i. Üretim işareti varsa
#        # (≥12 GB bellek, etkin döngü/köprü, son 12 saatte yazılmış hazine) çalışmaz.
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh kur       # kullanıcı, klasör, sanal ortam, paketler
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh olc       # CPU eğitim hızı ölçümü (eğitim değil)
#
# Ne yapar:
#   kontrol: işletim sistemi, CPU, bellek, swap, disk, GPU, Python. Hiçbir şey yazmaz.
#   sifirla: agroengine-* systemd birimleri, cloudflared birimi, agroengine-searxng kapsayıcısı,
#            /opt/agroengine, /var/lib/agroengine, /etc/agroengine (sırlar dahil), agroengine
#            kullanıcısı. İşletim sistemi, SSH, güvenlik duvarı ve diğer kullanıcılar DEĞİŞMEZ.
#   kur:     'mza' sistem kullanıcısı (giriş kabuğu yok), /srv/mza-lab, python3-venv,
#            /srv/mza-lab/venv içinde CPU PyTorch + mza_model/requirements.txt, kodun kopyası.
#            Servis, zamanlayıcı, port, güvenlik duvarı DEĞİŞMEZ. Eğitim BAŞLATMAZ.
#   olc:     mza kullanıcısıyla, sunucunun bütün belleği (MemoryMax = toplam - 400 MB) ve bütün çekirdekleriyle
#            tools/cpu_olcum.py: baby ve small ön ayarlarında token/sn ve tepe bellek.
#   veri:        AgroEngine hazinesi ve belgeleri (lisans kapılı) + FineWeb-2 Türkçe + MZA tokenizer
#                → $LAB/veri/pretrain (arka planda, mza-veri); AgroEngine derlemi 2 kez, önce alan metni
#   egit-baslat: deneme ön eğitimi, 20M token; MZA_PRESET=baby (öntanım) | small
#                (arka planda, mza-egitim; --resume ile sürer)
#   egit-devam:  small'ı yeni veri karışımıyla 20M token daha sürdürür (checkpoints/small-v2; kaynak korunur)
#   sft-veri:    SFT verisi (AgroEngine şablonları + Türkçe talimat setleri) → sft-bin (düşük öncelik, 900 MB)
#   sft-egit:    ince ayar; temel small-v2 varsa o, yoksa small; ön eğitim sürerken başlamaz
#   egit-durum:  birimler, son günlük satırları, checkpoint'ler (salt okur)
#   egit-durdur: SIGINT ile durdurur; interrupt.pt kaydedilir
#   ornek:       son checkpoint'te doğrulama kaybı ve örnek Türkçe metin (eğitimi durdurmaz; 1 çekirdek, 1,2 GB)
# Her adım tekrar çalıştırılabilir.
set -euo pipefail

ADIM="${1:-kontrol}"
LAB="${MZA_LAB:-/srv/mza-lab}"
KULLANICI="${MZA_KULLANICI:-mza}"
KOK="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
say() { printf '\n== %s\n' "$*"; }

kontrol() {
  say "Sistem"
  hostname; (lsb_release -ds 2>/dev/null || grep PRETTY_NAME /etc/os-release); uname -r; uptime
  say "CPU"
  echo "nproc=$(nproc)"
  lscpu | grep -E '^(Architecture|Model name|CPU\(s\)|Thread|Core|Socket|Flags)' | sed 's/^Flags:.*/Flags: (avx2: '"$(grep -qw avx2 /proc/cpuinfo && echo var || echo yok)"', avx512f: '"$(grep -qw avx512f /proc/cpuinfo && echo var || echo yok)"', amx: '"$(grep -qw amx_bf16 /proc/cpuinfo && echo var || echo yok)"')/'
  say "Bellek ve swap"
  free -m; swapon --show || true
  say "Disk"
  df -hT / "$(dirname "$LAB")" 2>/dev/null | sort -u
  say "GPU"
  if command -v lspci >/dev/null; then lspci | grep -iE 'vga|3d|nvidia|amd/ati' || echo "lspci: GPU görünmüyor"; else echo "lspci yok"; fi
  if command -v nvidia-smi >/dev/null; then nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv; else echo "nvidia-smi yok"; fi
  say "Python"
  python3 --version || true
  say "Çalışan AgroEngine birimleri (varsa; bu sunucu üretim olmamalı)"
  systemctl list-units --no-legend 'agroengine*' 2>/dev/null || true
  say "Mevcut laboratuvar"
  ls -ld "$LAB" 2>/dev/null || echo "$LAB yok"
}

SIFIRLA_YOLLAR=(/opt/agroengine /var/lib/agroengine /etc/agroengine /etc/cloudflared)

# Üretim koruması (20.12.2026): canlı AgroEngine sunucusu bir kez yanlışlıkla bu iş akışına
# hedef olarak yazıldı. Silme adımı, aşağıdaki işaretlerden biri varsa HİÇBİR KOŞULDA çalışmaz.
uretim_isaretleri() {
  local isaret=()
  local bellek_mb; bellek_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  [ "$bellek_mb" -ge 12000 ] && isaret+=("bellek ${bellek_mb} MB (eski sunucu ~8 GB; üretim 24 GB)")
  systemctl is-active --quiet agroengine-cycle.timer 2>/dev/null && isaret+=("agroengine-cycle.timer etkin")
  systemctl is-active --quiet agroengine-cycle.service 2>/dev/null && isaret+=("agroengine-cycle.service çalışıyor")
  systemctl is-active --quiet agroengine-mza-read.service 2>/dev/null && isaret+=("agroengine-mza-read.service çalışıyor")
  if [ -f /var/lib/agroengine/research.duckdb ] && \
     [ -n "$(find /var/lib/agroengine/research.duckdb -mmin -720 2>/dev/null)" ]; then
    isaret+=("research.duckdb son 12 saatte yazılmış")
  fi
  printf '%s\n' "${isaret[@]}"
}

sifirla_birimler() {
  { systemctl list-unit-files --no-legend 'agroengine*' 2>/dev/null; systemctl list-unit-files --no-legend 'cloudflared*' 2>/dev/null; } \
    | awk '{print $1}' | sort -u
}

sifirla_liste() {
  say "Sunucu"
  echo "hostname=$(hostname)"; free -m | head -2
  say "Üretim işaretleri"
  isaretler="$(uretim_isaretleri)"
  if [ -n "$isaretler" ]; then
    echo "$isaretler" | sed 's/^/  ÜRETİM İŞARETİ: /'
    echo "  → sifirla-uygula bu sunucuda ÇALIŞMAZ."
  else
    echo "  yok"
  fi
  say "Kaldırılacak systemd birimleri"
  sifirla_birimler || true
  ls /etc/systemd/system/agroengine-* /etc/systemd/system/cloudflared* 2>/dev/null || true
  say "Kaldırılacak Docker kapsayıcısı"
  if command -v docker >/dev/null; then docker ps -a --filter name=agroengine --format '{{.Names}} {{.Status}}' || true; else echo "docker yok"; fi
  say "Silinecek klasörler (boyut)"
  for y in "${SIFIRLA_YOLLAR[@]}"; do [ -e "$y" ] && du -sh "$y" 2>/dev/null || echo "$y yok"; done
  say "Silinecek kullanıcı"
  id agroengine 2>/dev/null || echo "agroengine kullanıcısı yok"
  say "Son değişen veri dosyaları (/var/lib/agroengine, ilk 15)"
  find /var/lib/agroengine -type f -printf '%TY-%Tm-%Td %TH:%TM %10s %p\n' 2>/dev/null | sort -r | head -15 || true
  echo
  echo "Bu yalnız listedir; hiçbir şey silinmedi. Silmek için: sifirla-uygula"
}

sifirla_uygula() {
  [ "$(id -u)" = 0 ] || { echo "sifirla-uygula root ister (sudo)"; exit 1; }
  isaretler="$(uretim_isaretleri)"
  if [ -n "$isaretler" ]; then
    # Bellek işareti hiçbir onayla aşılamaz (üretim 24 GB). Diğer işaretler (etkin döngü, yakın yazım)
    # eski bir AgroEngine kurulumunda da görülür; yalnız MZA_ESKI_AGROENGINE=evet onayıyla aşılır
    # (editör kararı, 21.12.2026: eski sunucu 313531-87824, verisi aktarılmış).
    if echo "$isaretler" | grep -q '^bellek ' || [ "${MZA_ESKI_AGROENGINE:-}" != evet ]; then
      echo "DURDURULDU: bu sunucu üretim gibi görünüyor; hiçbir şey silinmedi."
      echo "$isaretler" | sed 's/^/  - /'
      exit 3
    fi
    echo "UYARI: üretim işaretleri eski AgroEngine onayıyla (MZA_ESKI_AGROENGINE=evet) aşıldı:"
    echo "$isaretler" | sed 's/^/  - /'
  fi
  if [ -z "${MZA_SIFIRLA_ONAY:-}" ] || [ "${MZA_SIFIRLA_ONAY}" != "$(hostname)" ]; then
    echo "DURDURULDU: onay olarak bu sunucunun adı (hostname) verilmeli. Beklenen: $(hostname). Hiçbir şey silinmedi."
    exit 4
  fi
  sifirla_liste
  say "Birimler durduruluyor ve kaldırılıyor"
  for b in $(sifirla_birimler); do
    systemctl disable --now "$b" 2>/dev/null || true
    echo "durdu: $b"
  done
  rm -f /etc/systemd/system/agroengine-* /etc/systemd/system/cloudflared.service
  systemctl daemon-reload
  systemctl reset-failed 2>/dev/null || true
  say "Docker kapsayıcısı"
  if command -v docker >/dev/null; then
    for c in $(docker ps -a --filter name=agroengine --format '{{.Names}}'); do docker rm -f "$c"; done
  fi
  say "Klasörler"
  for y in "${SIFIRLA_YOLLAR[@]}"; do [ -e "$y" ] && { rm -rf --one-file-system "$y"; echo "silindi: $y"; }; done
  say "Kullanıcı"
  if id agroengine >/dev/null 2>&1; then userdel agroengine && echo "silindi: agroengine"; fi
  say "Sonuç"
  sifirla_birimler | grep . && echo "UYARI: kalan birim var" || echo "agroengine/cloudflared birimi kalmadı"
  df -h /
}

# --- MZA deneme eğitimi (21.12.2026) --------------------------------------------------------------
# Uzun işler geçici systemd birimi olarak çalışır (SSH koparsa da sürer); günlük $LAB/ciktilar altında.
VERI_BIRIM=mza-veri
EGITIM_BIRIM=mza-egitim
VERI_TOKEN="${MZA_VERI_TOKEN:-25000000}"
EGITIM_TOKEN="${MZA_EGITIM_TOKEN:-20000000}"

bellek_siniri() { echo "$(( $(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo) - 400 ))M"; }

birim_calisiyor() { systemctl is-active --quiet "$1" 2>/dev/null; }

arka_plan() {  # arka_plan <birim> <günlük> <komut...>
  local birim="$1" gunluk="$2"; shift 2
  systemctl reset-failed "$birim" 2>/dev/null || true
  systemd-run --unit="$birim" --collect --uid="$KULLANICI" --gid="$KULLANICI" \
    --working-directory="$LAB/mza_model" \
    -p MemoryMax="$(bellek_siniri)" -p Nice=5 -p KillSignal=SIGINT -p TimeoutStopSec=600 \
    -p StandardOutput="append:$gunluk" -p StandardError="append:$gunluk" \
    --setenv=PYTHONUNBUFFERED=1 --setenv=OMP_NUM_THREADS="$(nproc)" "$@"
  echo "başlatıldı: $birim (günlük: $gunluk)"
}

veri() {
  [ -x "$LAB/venv/bin/python" ] || { echo "Önce: kur"; exit 1; }
  if birim_calisiyor "$VERI_BIRIM"; then echo "$VERI_BIRIM zaten çalışıyor"; exit 0; fi
  # Eğitim veriyi memmap ile okur; çalışırken train_ids.bin değişirse eğitim bozulur.
  if birim_calisiyor "$EGITIM_BIRIM"; then echo "eğitim çalışıyor; veri yeniden hazırlanamaz (önce bitsin ya da egit-durdur)"; exit 1; fi
  # Her klasör ayrı verilir: install -d ara klasörleri root'a ait bırakır (21.12.2026: veri/agroengine
  # root'a ait kaldı, mza kullanıcısı arşivi yazamadı → curl 23).
  install -d -o "$KULLANICI" -g "$KULLANICI" "$LAB/veri" "$LAB/veri/derlem" "$LAB/veri/pretrain" \
    "$LAB/ciktilar" "$LAB/veri/agroengine" "$LAB/veri/agroengine/kod"
  # AgroEngine (herkese açık depo): data dalındaki hazine kopyası ve Türkçe belgeler. Salt okunur kullanılır.
  local ae="https://raw.githubusercontent.com/mefistotales-cell/AgroEngine-Continuous-Intelligence/data/archive/research.duckdb"
  local kod="https://codeload.github.com/mefistotales-cell/AgroEngine-Continuous-Intelligence/tar.gz/main"
  arka_plan "$VERI_BIRIM" "$LAB/ciktilar/veri.log" /bin/bash -c \
    "set -euo pipefail; cd '$LAB/mza_model'; echo '[veri] AgroEngine hazinesi ve belgeleri'; \
     curl -fsSL --retry 3 --max-filesize 100000000 -o '$LAB/veri/agroengine/research.duckdb' '$ae'; \
     curl -fsSL --retry 3 '$kod' | tar -xz -C '$LAB/veri/agroengine/kod' --strip-components=1 \
       --wildcards '*/docs/*' '*/MODULES.md' '*/README.md' '*/ROADMAP.md' '*/config/agrovoc_concepts.json'; \
     '$LAB/venv/bin/python' tools/agroengine_derlem.py --arsiv '$LAB/veri/agroengine/research.duckdb' \
       --agroengine-kok '$LAB/veri/agroengine/kod' --out '$LAB/veri/derlem'; \
     echo '[veri] FineWeb-2 Türkçe örneklemi'; \
     '$LAB/venv/bin/python' tokenizer/prepare_corpus.py --out '$LAB/veri/derlem'; \
     echo '[veri] tokenleştirme'; \
     '$LAB/venv/bin/python' tools/veri_hazirla.py --derlem '$LAB/veri/derlem' --out '$LAB/veri/pretrain' \
       --token-butcesi $VERI_TOKEN; echo VERI_TAMAM"
}

egit_baslat() {
  [ -f "$LAB/veri/pretrain/meta.json" ] || { echo "Önce: veri (meta.json yok)"; exit 1; }
  if birim_calisiyor "$VERI_BIRIM"; then echo "veri hazırlığı sürüyor; bitmesini bekleyin"; exit 1; fi
  if birim_calisiyor "$EGITIM_BIRIM"; then echo "$EGITIM_BIRIM zaten çalışıyor"; exit 0; fi
  # Ön ayar (MZA_PRESET): adım başına 16.384 token; ölçülen hızlar (olc, 21.12.2026, fp32):
  #   baby  (44,6M):  batch 2 x birikim 8,  ~185 token/sn, tepe 3,0 GB → 20M token ≈ 30 saat
  #   small (110,9M): batch 1 x birikim 16, ~70 token/sn,  tepe 3,3 GB → 20M token ≈ 80 saat
  local preset="${MZA_PRESET:-baby}" batch accum
  case "$preset" in
    baby) batch=2; accum=8 ;;
    small) batch=1; accum=16 ;;
    *) echo "MZA_PRESET: baby | small"; exit 2 ;;
  esac
  install -d -o "$KULLANICI" -g "$KULLANICI" "$LAB/checkpoints" "$LAB/checkpoints/$preset"
  arka_plan "$EGITIM_BIRIM" "$LAB/ciktilar/egitim-$preset.log" "$LAB/venv/bin/python" train.py \
    --data-dir "$LAB/veri/pretrain" --ckpt-dir "$LAB/checkpoints/$preset" --preset "$preset" \
    --block-size 1024 --batch-size "$batch" --accum-steps "$accum" --tokens "$EGITIM_TOKEN" --lr 6e-4 \
    --eval-every 50 --eval-batches 4 --log-every 5 --no-compile --resume \
    --sample-prompt "Buğdayda azotlu gübreleme"
}

egit_devam() {
  # small'ı yeni veri karışımıyla sürdürür (ön eğitimin devamı). Kaynak checkpoint değişmez:
  # checkpoints/small/final.pt → checkpoints/small-v2/last.pt; eski doğrulama kümesinde ölçülen best_val
  # yeni kümeyle karşılaştırılamayacağı için sıfırlanır. train.py --resume adım 1220'den 2441'e sürer.
  # Tepe lr 3e-4: kosinüs takviminin ortasından başlarken lr ~1,65e-4 olur (6e-4 ile ~3,3e-4'e sıçrardı).
  local kaynak="$LAB/checkpoints/small/final.pt" hedef="$LAB/checkpoints/small-v2"
  [ -f "$LAB/veri/pretrain/meta.json" ] || { echo "Önce: veri (meta.json yok)"; exit 1; }
  [ -f "$kaynak" ] || { echo "kaynak checkpoint yok: $kaynak"; exit 1; }
  if birim_calisiyor "$VERI_BIRIM"; then echo "veri hazırlığı sürüyor; bitmesini bekleyin"; exit 1; fi
  if birim_calisiyor "$EGITIM_BIRIM"; then echo "$EGITIM_BIRIM zaten çalışıyor"; exit 0; fi
  install -d -o "$KULLANICI" -g "$KULLANICI" "$LAB/checkpoints" "$hedef"
  if [ ! -f "$hedef/last.pt" ]; then
    runuser -u "$KULLANICI" -- "$LAB/venv/bin/python" -c 'import sys, torch
ck = torch.load(sys.argv[1], map_location="cpu", weights_only=False)
ck["best_val"] = float("inf"); ck["devam_kaynagi"] = sys.argv[1]
torch.save(ck, sys.argv[2]); print("devam başlangıcı: adım", ck["step"])' "$kaynak" "$hedef/last.pt"
  fi
  arka_plan "$EGITIM_BIRIM" "$LAB/ciktilar/egitim-small-v2.log" "$LAB/venv/bin/python" train.py \
    --data-dir "$LAB/veri/pretrain" --ckpt-dir "$hedef" --preset small \
    --block-size 1024 --batch-size 1 --accum-steps 16 --tokens "$(( EGITIM_TOKEN * 2 ))" --lr 3e-4 \
    --eval-every 50 --eval-batches 4 --log-every 5 --no-compile --resume \
    --sample-prompt "Buğdayda azotlu gübreleme"
}

# --- MZA ince ayar (SFT) ----------------------------------------------------------------------------
SFT_VERI_BIRIM=mza-sft-veri
INGILIZCE_SFT="tulu3 dailydialog sciq openorca python18k"  # Lyra'nın İngilizce kaynakları: MZA'da kapalı

sft_veri() {
  # AgroEngine şablonları + Türkçe talimat setleri → $LAB/veri/sft/mza_sft.jsonl → Lyra sft_data.py → sft-bin.
  # Ön eğitim sürerken de çalışabilir: ayrı klasörlere yazar, en düşük öncelik, 900 MB bellek sınırı.
  [ -f "$LAB/veri/agroengine/research.duckdb" ] || { echo "Önce: veri (AgroEngine arşivi yok)"; exit 1; }
  [ -f "$LAB/veri/pretrain/tok.model" ] || { echo "Önce: veri (tok.model yok)"; exit 1; }
  if birim_calisiyor "$SFT_VERI_BIRIM"; then echo "$SFT_VERI_BIRIM zaten çalışıyor"; exit 0; fi
  install -d -o "$KULLANICI" -g "$KULLANICI" "$LAB/veri/sft" "$LAB/veri/sft-bin" "$LAB/ciktilar"
  # Kod kopyasına yalnız SFT'nin dosyaları eklenir/güncellenir; çalışan ön eğitimin kullandığı train.py,
  # model.py ve data.py'ye dokunulmaz (kur adımı eğitim sürerken kopyayı hiç değiştirmez).
  cp -a "$KOK/mza_model/tools/." "$LAB/mza_model/tools/"
  cp -a "$KOK/mza_model/tokenizer/." "$LAB/mza_model/tokenizer/"
  cp -a "$KOK/mza_model/instruct.py" "$KOK/mza_model/sft_data.py" "$LAB/mza_model/"
  chown -R "$KULLANICI:$KULLANICI" "$LAB/mza_model"
  systemctl reset-failed "$SFT_VERI_BIRIM" 2>/dev/null || true
  systemd-run --unit="$SFT_VERI_BIRIM" --collect --uid="$KULLANICI" --gid="$KULLANICI" \
    --working-directory="$LAB/mza_model" -p MemoryMax=900M -p Nice=19 -p CPUWeight=10 -p IOWeight=10 \
    -p StandardOutput="append:$LAB/ciktilar/sft-veri.log" -p StandardError="append:$LAB/ciktilar/sft-veri.log" \
    --setenv=PYTHONUNBUFFERED=1 --setenv=OMP_NUM_THREADS=1 /bin/bash -c \
    "set -euo pipefail; '$LAB/venv/bin/python' tools/sft_veri.py --arsiv '$LAB/veri/agroengine/research.duckdb' \
       --agroengine-kok '$LAB/veri/agroengine/kod' --seri '$LAB/veri/derlem/agroengine_seri.txt' --out '$LAB/veri/sft'; \
     '$LAB/venv/bin/python' sft_data.py --out '$LAB/veri/sft-bin' --pretrain-dir '$LAB/veri/pretrain' \
       --lyra '$LAB/veri/sft/mza_sft.jsonl' --block-size 1024 --disable $INGILIZCE_SFT --weight lyra=1; \
     echo SFT_VERI_TAMAM"
  echo "başlatıldı: $SFT_VERI_BIRIM (günlük: $LAB/ciktilar/sft-veri.log)"
}

sft_egit() {
  # small-v2 (devam eğitimi) varsa onu, yoksa small'ı temel alır; 3 dönem, lr 5e-5 (Lyra öntanımı).
  [ -f "$LAB/veri/sft-bin/meta.json" ] || { echo "Önce: sft-veri (sft-bin yok)"; exit 1; }
  if birim_calisiyor "$EGITIM_BIRIM"; then echo "ön eğitim çalışıyor; SFT bellek yetmez (önce bitsin)"; exit 1; fi
  if birim_calisiyor "$SFT_VERI_BIRIM"; then echo "SFT verisi hazırlanıyor; bitmesini bekleyin"; exit 1; fi
  local taban
  for taban in small-v2 small; do [ -f "$LAB/checkpoints/$taban/best.pt" ] && break; done
  [ -f "$LAB/checkpoints/$taban/best.pt" ] || { echo "temel checkpoint yok"; exit 1; }
  install -d -o "$KULLANICI" -g "$KULLANICI" "$LAB/checkpoints/$taban-sft"
  echo "temel: $LAB/checkpoints/$taban/best.pt"
  arka_plan "$EGITIM_BIRIM" "$LAB/ciktilar/egitim-$taban-sft.log" "$LAB/venv/bin/python" instruct.py \
    --data-dir "$LAB/veri/sft-bin" --base "$LAB/checkpoints/$taban/best.pt" --ckpt-dir "$LAB/checkpoints/$taban-sft" \
    --micro-tokens 1024 --accum-steps 8 --lr 5e-5 --epochs 3 --eval-every 100 --log-every 5 --no-compile --resume
}

egit_durum() {
  for b in "$VERI_BIRIM" "$EGITIM_BIRIM" "$SFT_VERI_BIRIM"; do
    printf '%s: %s\n' "$b" "$(systemctl is-active "$b" 2>/dev/null || true)"
  done
  free -m; uptime
  say "Süreçler (mza) ve G/Ç"
  ps -o pid,stat,etime,time,%cpu,%mem,rss,args -u "$KULLANICI" 2>/dev/null | cut -c1-160 | head -6 || true
  vmstat 2 3 2>/dev/null | tail -3 || true
  for p in $(pgrep -u "$KULLANICI" -f train.py 2>/dev/null); do
    echo "train.py $p: $(grep -E '^(VmSwap|VmRSS)' /proc/$p/status 2>/dev/null | tr -s ' ' | tr '\n' ' ')"
  done
  if [ -f "$LAB/veri/pretrain/meta.json" ]; then
    say "Veri (meta.json)"; head -c 900 "$LAB/veri/pretrain/meta.json"; echo
  fi
  for g in veri sft-veri egitim-baby egitim-small egitim-small-v2 egitim-small-sft egitim-small-v2-sft; do
    [ -f "$LAB/ciktilar/$g.log" ] && { say "Son satırlar: $g.log"; tail -n 15 "$LAB/ciktilar/$g.log"; }
  done
  say "Sistem günlüğü (biten birimler, son satırlar)"
  for b in "$VERI_BIRIM" "$SFT_VERI_BIRIM"; do
    journalctl -u "$b" -n 4 --no-pager -o cat 2>/dev/null | sed "s/^/  $b: /" || true
  done
  [ -f "$LAB/veri/sft/mza_sft_manifest.json" ] && { say "SFT verisi (manifest)"; head -c 700 "$LAB/veri/sft/mza_sft_manifest.json"; echo; }
  say "Checkpoint'ler"; ls -lh "$LAB"/checkpoints/*/ 2>/dev/null || echo "yok"
  df -h / | tail -1
}

ornek() {  # eğitim sürerken checkpoint değerlendirmesi: tek çekirdek, en düşük öncelik, ayrı bellek sınırı
  # Araç, iş akışının bu çalıştırmada gönderdiği koddan ($KOK) çalışır; eğitimin kullandığı $LAB kopyası
  # eğitim sürerken değiştirilmez.
  local preset="${MZA_PRESET:-baby}" ck
  ck="$LAB/checkpoints/$preset/best.pt"; [ -f "$ck" ] || ck="$LAB/checkpoints/$preset/last.pt"
  [ -f "$ck" ] || { echo "checkpoint yok: $LAB/checkpoints/$preset"; exit 1; }
  systemd-run --quiet --wait --collect --pipe --uid="$KULLANICI" --gid="$KULLANICI" \
    --working-directory="$KOK/mza_model" -p MemoryMax=1200M -p Nice=19 -p CPUWeight=10 -p IOWeight=10 \
    --setenv=OMP_NUM_THREADS=1 "$LAB/venv/bin/python" tools/ornek_uret.py --ckpt "$ck" \
    --data-dir "$LAB/veri/pretrain" --threads 1 --json "$LAB/ciktilar/ornek-$preset-$(date -u +%Y%m%dT%H%M%SZ).json" \
    || echo "örnek üretimi başarısız (bellek sınırı olabilir); eğitim etkilenmez"
}

egit_durdur() {
  if birim_calisiyor "$EGITIM_BIRIM"; then
    systemctl stop "$EGITIM_BIRIM" && echo "durduruldu (SIGINT; interrupt.pt kaydedilir, --resume ile sürer)"
  else
    echo "$EGITIM_BIRIM çalışmıyor"
  fi
}

kur() {
  [ "$(id -u)" = 0 ] || { echo "kur adımı root ister (sudo)"; exit 1; }
  if birim_calisiyor mza-egitim || birim_calisiyor mza-veri; then
    echo "mza-egitim / mza-veri çalışıyor; kod kopyası değiştirilmedi (önce egit-durdur)."; exit 1
  fi
  if systemctl list-units --no-legend 'agroengine-cycle*' 2>/dev/null | grep -q .; then
    echo "UYARI: bu sunucuda agroengine-cycle var. Eski kurulumsa önce: sifirla-liste, sifirla-uygula. Durduruldu."
    exit 1
  fi
  say "Paketler (python3-venv, git)"
  apt-get -y -q update
  apt-get -y -q install python3-venv python3-pip git
  say "Kullanıcı ve klasör"
  id "$KULLANICI" >/dev/null 2>&1 || useradd --system --home-dir "$LAB" --shell /usr/sbin/nologin "$KULLANICI"
  install -d -o "$KULLANICI" -g "$KULLANICI" -m 750 "$LAB" "$LAB/veri" "$LAB/ciktilar" "$LAB/checkpoints"
  say "Kod kopyası ($KOK/mza_model → $LAB/mza_model)"
  rm -rf "$LAB/mza_model.yeni"
  cp -a "$KOK/mza_model" "$LAB/mza_model.yeni"
  # İş akışı KOD_SURUMU'nu (commit) yazar; elle çalıştırmada git'ten okunur.
  [ -s "$LAB/mza_model.yeni/KOD_SURUMU" ] || \
    (cd "$KOK" && git rev-parse HEAD 2>/dev/null || echo bilinmiyor) > "$LAB/mza_model.yeni/KOD_SURUMU"
  rm -rf "$LAB/mza_model"; mv "$LAB/mza_model.yeni" "$LAB/mza_model"
  chown -R "$KULLANICI:$KULLANICI" "$LAB/mza_model"
  say "Sanal ortam"
  [ -x "$LAB/venv/bin/python" ] || runuser -u "$KULLANICI" -- python3 -m venv "$LAB/venv"
  runuser -u "$KULLANICI" -- "$LAB/venv/bin/pip" install -q --disable-pip-version-check --upgrade pip
  runuser -u "$KULLANICI" -- "$LAB/venv/bin/pip" install -q --disable-pip-version-check \
    --index-url https://download.pytorch.org/whl/cpu torch
  runuser -u "$KULLANICI" -- "$LAB/venv/bin/pip" install -q --disable-pip-version-check \
    -r "$LAB/mza_model/requirements.txt"
  say "Doğrulama"
  runuser -u "$KULLANICI" -- "$LAB/venv/bin/python" -c \
    'import torch, sentencepiece, numpy; print("torch", torch.__version__, "cuda", torch.cuda.is_available(), "threads", torch.get_num_threads()); print("sentencepiece", sentencepiece.__version__)'
  du -sh "$LAB/venv"
  echo "Kurulum bitti. Eğitim başlatılmadı."
}

olc() {
  [ -x "$LAB/venv/bin/python" ] || { echo "Önce: kur"; exit 1; }
  # Sunucunun bütün belleği kullanılır; işletim sistemine ~400 MB bırakılır (MemoryMax), takas açık kalır.
  # Ölçülen (20.12.2026, bulut konteyneri): baby batch 4 → tepe 4,2 GB. 4 GB'lık makinede batch küçültülür.
  # Yarım kalmış önceki ölçüm (SSH koparsa systemd birimi sürer) CPU'yu meşgul etmesin.
  if pkill -u "$KULLANICI" -f tools/cpu_olcum.py 2>/dev/null; then echo "önceki ölçüm süreci durduruldu"; sleep 2; fi
  toplam_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  sinir_mb=$(( toplam_mb - 400 ))
  if [ "$toplam_mb" -ge 7500 ]; then plan="baby:4 small:2"; else plan="baby:2 baby:1 small:1"; fi
  echo "toplam bellek ${toplam_mb} MB → MemoryMax ${sinir_mb}M; çekirdek $(nproc); plan: $plan"
  for preset_batch in $plan; do
    preset="${preset_batch%%:*}"; batch="${preset_batch##*:}"
    say "CPU ölçümü: $preset (batch $batch)"
    systemd-run --quiet --wait --collect --pipe \
      -p MemoryMax="${sinir_mb}M" -p Nice=10 -p CPUWeight=100 \
      --uid="$KULLANICI" --gid="$KULLANICI" --working-directory="$LAB/mza_model" \
      "$LAB/venv/bin/python" tools/cpu_olcum.py --preset "$preset" --batch "$batch" --vocab 32768 --adim 2 --isinma 1 \
      --threads "$(nproc)" --json "$LAB/ciktilar/cpu_olcum_${preset}_b${batch}.json" \
      || echo "ölçüm başarısız (bellek sınırı olabilir): $preset batch $batch"
  done
  echo "Sonuçlar: $LAB/ciktilar/cpu_olcum_*.json"
}

case "$ADIM" in
  kontrol) kontrol ;;
  sifirla-liste) sifirla_liste ;;
  sifirla-uygula) sifirla_uygula ;;
  kur) kur ;;
  olc) olc ;;
  veri) veri ;;
  egit-baslat) egit_baslat ;;
  egit-devam) egit_devam ;;
  sft-veri) sft_veri ;;
  sft-egit) sft_egit ;;
  egit-durum) egit_durum ;;
  egit-durdur) egit_durdur ;;
  ornek) ornek ;;
  *) echo "adım: kontrol | sifirla-liste | sifirla-uygula | kur | olc | veri | egit-baslat | egit-devam | sft-veri | sft-egit | egit-durum | egit-durdur | ornek"; exit 2 ;;
esac
