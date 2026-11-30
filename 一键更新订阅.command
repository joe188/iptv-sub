#!/bin/bash
cd "$(dirname "$0")" || exit 1
./sync-from-gui.sh
echo
echo "完成。如提示按任意键关闭，可直接关掉本窗口。"
read -r -n 1 -s || true
