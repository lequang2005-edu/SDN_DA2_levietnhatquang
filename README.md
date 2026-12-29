# Mô phỏng PayLess trên SDN (Ryu + Mininet + iperf3)

Mã nguồn mô phỏng thuật toán giám sát thích ứng PayLess trên liên kết `s0 - s1` trong mạng cây 3 tầng OpenFlow 1.3 (7 switch `s0`–`s6`, 8 host `h1`–`h8`, liên kết `bw=1000` Mbps, `delay=1ms`, controller `127.0.0.1:6653`).

## Cấu trúc mã nguồn chính
- `payless_controller.py`: Ryu Controller triển khai thuật toán PayLess, xuất `payless_utilization.csv` và `payless_flows.csv` khi nhấn `Ctrl + C`.
- `payless_topo.py`: Dựng topo Mininet (`OVSKernelSwitch`, OpenFlow 1.3, `TCLink` `bw=1000`, `delay='1ms'`).
- `payless_traffic.py`: Kịch bản phát lưu lượng UDP bằng `iperf3` giữa các host qua `mnexec`.
- `plot_utilization.py`: Vẽ biểu đồ băng thông liên kết từ CSV (dùng `matplotlib`).
- `requirements.txt`: Danh sách gói Python cố định của môi trường ảo `ryu-env`.
- `setup.sh`: Cài đặt Mininet, Open vSwitch, `iperf3` và gói hệ thống trên Ubuntu 22.04.
- `Dockerfile`: Đóng gói riêng phần Ryu Controller (Python 3.9).

## Môi trường thực nghiệm gốc
- **Hệ điều hành:** Ubuntu 22.04.5 LTS (`x86_64`, Kernel `6.8.0-149-generic`)
- **Hệ thống (ngoài venv):** Python `3.10.12`, Mininet `2.3.1b4`, Open vSwitch `2.17.12`, iperf3 `3.9`, matplotlib `3.5.1`, Git `2.34.1`
- **Môi trường ảo `ryu-env`:** Python `3.9.25`, Ryu `4.34` (commit `d6cda4f427ff8de82b94c58aa826824a106014c2`), `eventlet==0.31.1`, `greenlet==3.2.5`, `setuptools==57.5.0`, `wheel==0.37.1`, `pbr==7.0.3`, `matplotlib==3.9.4`

## Cài đặt trên máy Ubuntu 22.04 mới
### 1. Cài công cụ hệ thống (Mininet, OVS, iperf3)
```bash
bash setup.sh
```

### 2. Cài Ryu Controller trong môi trường ảo Python 3.9
Ubuntu 22.04 mặc định dùng Python 3.10. Cần chuẩn bị sẵn `python3.9` (ví dụ qua `pyenv`), sau đó chạy:
```bash
python3.9 -m venv ~/ryu-env
source ~/ryu-env/bin/activate
pip install "setuptools==57.5.0" "wheel==0.37.1" "pbr==7.0.3"
pip install --no-build-isolation -r requirements.txt
ryu-manager --version
```

*(Tùy chọn với Docker — chỉ thay thế bước cài Ryu, chưa kiểm thử `docker build` trên máy ảo gốc):*
```bash
docker build -t payless-ryu .
docker run -it --rm -p 6653:6653 -v "$(pwd):/home/sdn/project" payless-ryu
```

## Thứ tự chạy mô phỏng (3 Terminal)
Mở 3 terminal từ file project
1. **Terminal 1 — Ryu Controller:**
   ```bash
   cd /home/sdn/project
   source ~/ryu-env/bin/activate
   ryu-manager payless_controller.py
   ```
2. **Terminal 2 — Mininet Topo:**
   ```bash
   source ~/ryu-env/bin/activate
   sudo mn -c && sudo killall iperf3 2>/dev/null || true
   sudo python3 /home/sdn/project/payless_topo.py
   ```
   Chờ `pingAll` xong, dừng ở dấu nhắc `mininet>` và Terminal 1 báo đủ 7 switch kết nối (`dpid=1` đến `dpid=7`).
3. **Terminal 3 — Phát lưu lượng `iperf3`:**
   ```bash
   source ~/ryu-env/bin/activate
   sudo python3 /home/sdn/project/payless_traffic.py
   ```
4. **Xuất CSV & vẽ biểu đồ:**
   Khi kịch bản lưu lượng chạy xong, quay lại Terminal 1 nhấn `Ctrl + C` đúng 1 lần để lưu `payless_utilization.csv` và `payless_flows.csv`, rồi vẽ biểu đồ (không cần `sudo`):
   ```bash
   python3 /home/sdn/project/plot_utilization.py
   ```

## Thể hiện kết quả
   Có filep ayless_data_120s.txt chứa data để chạy đồ thị collab. 
   
   t    ->    time_3
   
   mbps ->    utilization_mbps
