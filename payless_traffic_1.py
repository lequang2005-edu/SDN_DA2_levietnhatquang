#!/usr/bin/env python3
import subprocess
import time
from threading import Timer


def get_host_pid(host_name):
    out = subprocess.check_output(["pgrep", "-f", f"mininet:{host_name}$"]).decode().strip()
    return out.splitlines()[0]


def run_traffic():
    host_names = ['h1', 'h2', 'h3', 'h6', 'h7', 'h8']
    pids = {h: get_host_pid(h) for h in host_names}

    # Dọn các tiến trình iperf3 cũ (nếu có)
    subprocess.run(["killall", "-q", "iperf3"])
    time.sleep(0.5)

    # Bật iperf3 Server trên h6 (10.0.0.6), h7 (10.0.0.7), h8 (10.0.0.8)
    server_procs = []
    for srv in ['h6', 'h7', 'h8']:
        proc = subprocess.Popen(
            ["mnexec", "-a", pids[srv], "iperf3", "-s"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        server_procs.append(proc)
    time.sleep(1)

    # Lịch trình phát UDP 100 giây: (giây_bắt_đầu, client, ip_server, băng_thông_Mbps, thời_lượng_giây)
    traffic_schedule = [
        # Cặp (h1, h8) - 10Mbps: chạy 24s đầu, nghỉ 6s (24s -> 30s), chạy tiếp 70s đến hết 100s
        (0,  'h1', '10.0.0.8', 10, 24),  # T = 0s  -> 24s
        (30, 'h1', '10.0.0.8', 10, 70),  # T = 30s -> 100s

        # Cặp (h2, h7)
        (32, 'h2', '10.0.0.7', 20, 5),   # T = 32s -> 37s
        (43, 'h2', '10.0.0.7', 20, 5),   # T = 43s -> 48s
        (50, 'h2', '10.0.0.7', 50, 3),   # T = 50s -> 53s
        (55, 'h2', '10.0.0.7', 50, 3),   # T = 55s -> 58s
        (68, 'h2', '10.0.0.7', 50, 5),   # T = 68s -> 73s

        # Cặp (h3, h6)
        (34, 'h3', '10.0.0.6', 20, 11),  # T = 34s -> 45s
    ]

    def launch_client(client, server_ip, bw, duration):
        print(f"  -> Phát luồng {client} -> {server_ip} | {bw} Mbps trong {duration}s", flush=True)
        subprocess.Popen(
            [
                "mnexec", "-a", pids[client],
                "iperf3", "-c", server_ip,
                "-u", "-b", f"{bw}M",
                "-t", str(duration),
                "-l", "1400"
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

    print("*** [T=0s] Bắt đầu phát lưu lượng thí nghiệm (kéo dài 100 giây)...", flush=True)
    for start_t, client, srv_ip, bw, dur in traffic_schedule:
        Timer(start_t, launch_client, args=[client, srv_ip, bw, dur]).start()

    time.sleep(102)

    # Tắt các server iperf3 sau khi hoàn tất
    for proc in server_procs:
        proc.terminate()
    print("*** [T=100s] Hoàn thành phát lưu lượng!", flush=True)


if __name__ == '__main__':
    run_traffic()
