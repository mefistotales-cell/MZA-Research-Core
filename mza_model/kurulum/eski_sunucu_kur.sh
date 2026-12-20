#!/usr/bin/env bash
# MZA model laboratuvarı kurulumu: eski sunucu (4 CPU / 8 GB RAM, GPU beklenmez).
# Üretim (AgroEngine) sunucusu için DEĞİLDİR; /opt/agroengine ve /var/lib/agroengine'e dokunmaz.
#
# Kullanım (depo kökünden):
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh kontrol   # yalnız okur
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh kur       # kullanıcı, klasör, sanal ortam, paketler
#   sudo bash mza_model/kurulum/eski_sunucu_kur.sh olc       # CPU eğitim hızı ölçümü (eğitim değil)
#
# Ne yapar:
#   kontrol: işletim sistemi, CPU, bellek, swap, disk, GPU, Python. Hiçbir şey yazmaz.
#   kur:     'mza' sistem kullanıcısı (giriş kabuğu yok), /srv/mza-lab, python3-venv,
#            /srv/mza-lab/venv içinde CPU PyTorch + mza_model/requirements.txt, kodun kopyası.
#            Servis, zamanlayıcı, port, güvenlik duvarı DEĞİŞMEZ. Eğitim BAŞLATMAZ.
#   olc:     mza kullanıcısıyla, systemd-run sınırları altında (MemoryMax=6500M, Nice=19)
#            tools/cpu_olcum.py: baby ve small ön ayarlarında token/sn ve tepe bellek.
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

kur() {
  [ "$(id -u)" = 0 ] || { echo "kur adımı root ister (sudo)"; exit 1; }
  if systemctl list-units --no-legend 'agroengine-cycle*' 2>/dev/null | grep -q .; then
    echo "UYARI: bu sunucuda agroengine-cycle var; bu betik üretim sunucusu için değildir. Durduruldu."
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
  # Ölçülen (20.12.2026, 4 vCPU bulut konteyneri): baby, batch 4 → tepe 4,2 GB.
  # 8 GB makinede small için batch 2 kullanılır.
  for preset_batch in baby:4 small:2; do
    preset="${preset_batch%%:*}"; batch="${preset_batch##*:}"
    say "CPU ölçümü: $preset (batch $batch)"
    systemd-run --quiet --wait --collect --pipe \
      -p MemoryMax=6500M -p Nice=19 -p CPUWeight=20 -p IOWeight=20 \
      --uid="$KULLANICI" --gid="$KULLANICI" --working-directory="$LAB/mza_model" \
      "$LAB/venv/bin/python" tools/cpu_olcum.py --preset "$preset" --batch "$batch" --vocab 32768 --adim 4 \
      --json "$LAB/ciktilar/cpu_olcum_${preset}.json"
  done
  echo "Sonuçlar: $LAB/ciktilar/cpu_olcum_*.json"
}

case "$ADIM" in
  kontrol) kontrol ;;
  kur) kur ;;
  olc) olc ;;
  *) echo "adım: kontrol | kur | olc"; exit 2 ;;
esac
