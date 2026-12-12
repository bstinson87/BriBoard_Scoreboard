#!/bin/bash
# Fresh install of the scoreboard on a Pi.
#   git clone https://github.com/Bstinson87/BriBoard_Scoreboard.git ~/Scoreboard
#   cd ~/Scoreboard && bash install.sh
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"

echo "== 1/6 System packages"
sudo apt-get update
sudo apt-get install -y python3-dev python3-venv python3-pip python3-pil git libcairo2 cython3 cmake build-essential \
    fonts-noto-color-emoji i2c-tools

# Small Pis (1 GB) run out of memory compiling the driver unless there is swap.
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
SWAP_MB=$(awk '/SwapTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 2000 ] && [ "$SWAP_MB" -lt 1500 ] && [ ! -f /swapfile ]; then
    echo "   adding 2 GB of swap for the build"
    sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
    grep -q "^/swapfile" /etc/fstab || echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
fi
JOBS=1; [ "$MEM_MB" -ge 3000 ] && JOBS=2

echo "== 2/6 Matrix driver (builds from source, takes a few minutes on a Pi 3)"
if [ ! -d "$HOME/rpi-rgb-led-matrix" ]; then
    git clone https://github.com/hzeller/rpi-rgb-led-matrix.git "$HOME/rpi-rgb-led-matrix"
fi

echo "== 3/6 Python environment"
python3 -m venv --system-site-packages venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt

echo "== 4/6 Installing the matrix driver into the environment (a few minutes on a Pi 3)"
venv/bin/pip install cython setuptools
if ! CMAKE_BUILD_PARALLEL_LEVEL=$JOBS venv/bin/pip install -v "$HOME/rpi-rgb-led-matrix" > "$HOME/rgb_build.log" 2>&1; then
    echo
    echo "The matrix driver failed to build. Last lines of the log (~/rgb_build.log):"
    tail -40 "$HOME/rgb_build.log"
    exit 1
fi
venv/bin/python3 -c "import rgbmatrix; print('rgbmatrix ok')"

echo "== 5/6 Pi settings (sound off - it fights the panel driver; one CPU core reserved)"
CFG=/boot/firmware/config.txt; CMD=/boot/firmware/cmdline.txt
[ -f "$CFG" ] || { CFG=/boot/config.txt; CMD=/boot/cmdline.txt; }
grep -q "^dtparam=audio=off" "$CFG" || echo "dtparam=audio=off" | sudo tee -a "$CFG" >/dev/null
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf >/dev/null
grep -q "isolcpus=3" "$CMD" || sudo sed -i '1 s/$/ isolcpus=3/' "$CMD"

echo "== 6/6 Service"
[ -f config_local.py ] || cp config_local.py.example config_local.py
sed "s|@DIR@|$DIR|g" scoreboard.service | sudo tee /etc/systemd/system/scoreboard.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable NetworkManager-wait-online.service 2>/dev/null || true
sudo systemctl enable scoreboard.service

echo
echo "Install finished. Next:"
echo "  1. Edit config_local.py (panel count, Yahoo/ESPN leagues, favourite teams) - NOT config.py"
echo "  2. venv/bin/python3 check_install.py"
echo "  3. sudo reboot"
