#!/usr/bin/env python3
import subprocess
import sys
import time
from threading import Lock, Timer

# Hệ số tỉ lệ băng thông:
# - SCALE = 1.0 nếu đã đổi payless_topo.py sang bw=1000 (hoặc bỏ giới hạn bw)
# - SCALE = 0.1 nếu giữ nguyên bw=100 trong payless_topo.py (tổng 20..70 Mbps)
SCALE = 1.0

SERVER_HOSTS = ['h6', 'h7', 'h8']
CLIENT_HOSTS = ['h1', 'h2', 'h3']
SERVER_PORTS = [5201, 5202]

# Lịch trình phát UDP tổng 140s = 10s trước + 120s mô phỏng + 10s sau
traffic_schedule = [
    # h1 -> h8: luồng nền 200 Mbps (ngắt 5s ở 70->75s, tức t_shifted 60->65s)
    (0,   'h1', 'h8', '10.0.0.8', 200, 70),   # 0 -> 70s
    (75,  'h1', 'h8', '10.0.0.8', 200, 65),   # 75 -> 140s

    # h2 -> h7: các đợt đỉnh cao (300 - 350 Mbps), dịch +10s
    (38,  'h2', 'h7', '10.0.0.7', 350, 3),    # 38 -> 41s (cửa sổ: 28 -> 31s)
    (43,  'h2', 'h7', '10.0.0.7', 350, 3),    # 43 -> 46s (cửa sổ: 33 -> 36s)
    (55,  'h2', 'h7', '10.0.0.7', 300, 10),   # 55 -> 65s (cửa sổ: 45 -> 55s)
    (115, 'h2', 'h7', '10.0.0.7', 300, 10),   # 115 -> 125s (cửa sổ: 105 -> 115s)

    # h3 -> h6: các đợt tăng phụ (200 - 250 Mbps), dịch +10s
    (25,  'h3', 'h6', '10.0.0.6', 200, 3),    # 25 -> 28s (cửa sổ: 15 -> 18s)
    (55,  'h3', 'h6', '10.0.0.6', 200, 10),   # 55 -> 65s (cửa sổ: 45 -> 55s)
    (80,  'h3', 'h6', '10.0.0.6', 250, 10),   # 80 -> 90s (cửa sổ: 70 -> 80s)
    (95,  'h3', 'h6', '10.0.0.6', 200, 2),    # 95 -> 97s (cửa sổ: 85 -> 87s)
    (98,  'h3', 'h6', '10.0.0.6', 200, 2),    # 98 -> 100s (cửa sổ: 88 -> 90s)
    (101, 'h3', 'h6', '10.0.0.6', 200, 2),    # 101 -> 103s (cửa sổ: 91 -> 93s)
    (110, 'h3', 'h6', '10.0.0.6', 200, 15),   # 110 -> 125s (cửa sổ: 100 -> 115s)
]


def get_host_pid(host_name):
    try:
        out = subprocess.check_output(["pgrep", "-f", f"mininet:{host_name}$"]).decode().strip()
        return out.splitlines()[0]
    except subprocess.CalledProcessError:
        print(f"Lỗi: Không tìm thấy host '{host_name}'. Hãy chạy payless_topo.py trước!")
        sys.exit(1)


def format_bw(val):
    val = round(float(val), 2)
    return f"{int(val)}M" if val.is_integer() else f"{val:.2f}M"


def run_traffic():
    pids = {h: get_host_pid(h) for h in CLIENT_HOSTS + SERVER_HOSTS}

    subprocess.run(["killall", "-q", "iperf3"])
    time.sleep(0.5)

    server_procs = []
    for srv in SERVER_HOSTS:
        for port in SERVER_PORTS:
            proc = subprocess.Popen(
                ["mnexec", "-a", pids[srv], "iperf3", "-s", "-p", str(port)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            server_procs.append(proc)
    time.sleep(1)

    client_procs = []
    timers = []
    lock = Lock()

    def launch_client(start_t, client, srv_host, srv_ip, port, raw_bw, duration):
        bw_str = format_bw(raw_bw * SCALE)
        proc = subprocess.Popen(
            [
                "mnexec", "-a", pids[client],
                "iperf3", "-c", srv_ip,
                "-p", str(port),
                "-u", "-b", bw_str,
                "-t", str(duration),
                "-l", "1400"
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        with lock:
            print(f"  [T={start_t:3d}s -> {start_t + duration:3d}s] {client} -> {srv_host} ({srv_ip}:{port}) | {bw_str}bps")
            client_procs.append(proc)

    total_dur = max(st + dur for st, _, _, _, _, dur in traffic_schedule)
    print(f"*** [T=0s] Bắt đầu phát 140s (10s trước + 120s chính + 10s sau) | SCALE={SCALE}...")

    port_idx = {srv: 0 for srv in SERVER_HOSTS}
    try:
        for start_t, client, srv_host, srv_ip, raw_bw, dur in sorted(traffic_schedule, key=lambda x: (x[0], x[1])):
            port = SERVER_PORTS[port_idx[srv_host] % len(SERVER_PORTS)]
            port_idx[srv_host] += 1
            tmr = Timer(start_t, launch_client, args=[start_t, client, srv_host, srv_ip, port, raw_bw, dur])
            timers.append(tmr)
            tmr.start()

        time.sleep(total_dur + 2)
        with lock:
            procs_snapshot = list(client_procs)
        for proc in procs_snapshot:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
    except KeyboardInterrupt:
        print("\n*** Đã dừng sớm theo yêu cầu.")
    finally:
        for tmr in timers:
            tmr.cancel()
        for proc in server_procs:
            proc.terminate()
        subprocess.run(["killall", "-q", "iperf3"])

    print(f"*** [T={total_dur}s] Hoàn thành phát lưu lượng!")


if __name__ == '__main__':
    run_traffic()
