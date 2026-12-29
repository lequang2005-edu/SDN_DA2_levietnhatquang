#!/usr/bin/env bash
set -e

echo "=== 1. Cai dat Mininet, Open vSwitch, iperf3 va thu vien he thong (Ubuntu 22.04) ==="
sudo apt update
sudo apt install -y mininet openvswitch-switch openvswitch-common iperf3 \
  python3-matplotlib git gcc python3-dev libffi-dev libssl-dev \
  libxml2-dev libxslt1-dev zlib1g-dev

echo "=== 2. Phien ban sau khi cai dat ==="
/usr/bin/python3 --version
mn --version
ovs-vsctl --version | head -n 1
iperf3 -v | head -n 1
git --version

echo "=== Hoan tat phan he thong. Tiep theo hay tao moi truong ao Python 3.9 va cai requirements.txt (xem README.md) ==="
