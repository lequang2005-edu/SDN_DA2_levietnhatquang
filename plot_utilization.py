#!/usr/bin/env python3
import argparse
import csv
import math
import os
import matplotlib.pyplot as plt


def calc_ylim(max_u):
    """Giữ khung 0..80 (bước 10) cho mức <= 80 Mbps; tự nâng thang khi băng thông cao hơn."""
    if max_u <= 80.0:
        return 80, 10
    if max_u <= 100.0:
        step = 20
    elif max_u <= 250.0:
        step = 50
    elif max_u <= 1000.0:
        step = 100
    else:
        step = 200
    y_max = int(math.ceil((max_u * 1.1) / step)) * step
    return y_max, step


def load_csv(csv_in):
    rows = []
    with open(csv_in, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        has_poll = reader.fieldnames is not None and "poll_interval_t_sec" in reader.fieldnames
        for row in reader:
            raw_t = (row.get("time_sec") or "").strip()
            raw_u = (row.get("utilization_mbps") or "").strip()
            if not raw_t or not raw_u:
                continue
            t = float(raw_t)
            u = float(raw_u)
            raw_p = (row.get("poll_interval_t_sec") or "").strip() if has_poll else ""
            p = float(raw_p) if raw_p else None
            rows.append((t, u, p))
    rows.sort(key=lambda x: x[0])
    return rows


def format_list(name, values, per_line=10):
    """Định dạng danh sách số thành chuỗi Python, làm tròn 2 chữ số thập phân."""
    items = [f"{v:.2f}" if v is not None else "None" for v in values]
    lines = [f"{name} = ["]
    for i in range(0, len(items), per_line):
        chunk = ", ".join(items[i:i + per_line])
        suffix = "," if i + per_line < len(items) else ""
        lines.append(f"    {chunk}{suffix}")
    lines.append("]")
    return "\n".join(lines)


def export_txt(series, txt_path):
    """Ghi 3 chuỗi dữ liệu (t, mbps, poll_t) ra file text."""
    t_list = [t for t, _, _ in series]
    mbps_list = [u for _, u, _ in series]
    has_poll = any(p is not None for _, _, p in series)

    blocks = [
        format_list("t", t_list),
        format_list("mbps", mbps_list),
    ]
    if has_poll:
        poll_list = [p for _, _, p in series]
        blocks.append(format_list("poll_t", poll_list))

    txt_dir = os.path.dirname(os.path.abspath(txt_path))
    if txt_dir:
        os.makedirs(txt_dir, exist_ok=True)

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(blocks) + "\n")

    return len(blocks), len(series)


def main():
    parser = argparse.ArgumentParser(
        description="Vẽ biểu đồ Link Utilization và xuất dữ liệu text cho kịch bản 60s/120s"
    )
    parser.add_argument(
        "duration",
        nargs="?",
        choices=["auto", "60", "120"],
        default="auto",
        help="Khung thời gian: auto (mặc định), 60 hoặc 120"
    )
    parser.add_argument(
        "-i", "--csv",
        default="/home/sdn/project/payless_utilization.csv",
        help="Đường dẫn file CSV đầu vào"
    )
    parser.add_argument(
        "-o", "--out",
        default=None,
        help="Đường dẫn file ảnh đầu ra (tự đặt tên theo khung 60s/120s nếu bỏ trống)"
    )
    parser.add_argument(
        "-t", "--txt",
        default=None,
        help="Đường dẫn file text đầu ra (tự đặt tên theo khung 60s/120s nếu bỏ trống)"
    )
    args = parser.parse_args()

    if not os.path.exists(args.csv):
        print(f"Không tìm thấy file CSV: {args.csv}")
        return

    raw_series = load_csv(args.csv)
    if not raw_series:
        print("Không có dữ liệu hợp lệ trong file CSV! Hãy chạy thực nghiệm và nhấn Ctrl+C ở Ryu trước.")
        return

    # 1. Tự nhận diện bản 60s hay 120s nếu không chỉ định
    if args.duration == "auto":
        max_t = max(t for t, _, _ in raw_series)
        duration = 60 if max_t <= 65.0 else 120
    else:
        duration = int(args.duration)

    # 2. Lọc dữ liệu đúng khung [0, duration]
    series = [(t, u, p) for t, u, p in raw_series if 0.0 <= t <= float(duration)]
    if not series:
        print(f"Không có dữ liệu trong khoảng [0, {duration}s]!")
        return

    out_dir = os.path.dirname(os.path.abspath(args.csv))

    # 3. Xuất file text gồm 3 chuỗi (t, mbps, poll_t), làm tròn 2 số thập phân
    txt_path = args.txt or os.path.join(out_dir, f"payless_data_{duration}s.txt")
    num_lists, num_rows = export_txt(series, txt_path)
    if num_lists == 3:
        print(f"Đã xuất 3 chuỗi dữ liệu ({num_rows} mẫu) thành công: {txt_path}")
    else:
        print(
            f"Đã xuất {num_lists} chuỗi dữ liệu ({num_rows} mẫu; "
            f"CSV không có cột poll_interval_t_sec): {txt_path}"
        )

    # 4. Nội suy giữ bậc thang (bước 0.1s): range(601) cho 60s, range(1201) cho 120s
    time_grid = [i / 10.0 for i in range(duration * 10 + 1)]
    total_utilization = []

    idx = 0
    current_val = 0.0
    n = len(series)

    for t in time_grid:
        while idx < n and series[idx][0] <= t:
            current_val = series[idx][1]
            idx += 1
        total_utilization.append(current_val)

    # 5. Tự chỉnh kích thước ảnh, trục X và trục Y
    max_u = max(total_utilization)
    y_max, y_step = calc_ylim(max_u)
    fig_width = 7.5 if duration == 60 else 9.5

    plt.figure(figsize=(fig_width, 4.8), dpi=300)
    plt.step(
        time_grid,
        total_utilization,
        where="post",
        color="green",
        linestyle="-",
        linewidth=1.5,
        label="PayLess"
    )

    plt.xlim(0, duration)
    plt.ylim(0, y_max)
    plt.xticks(range(0, duration + 1, 10))
    plt.yticks(range(0, y_max + 1, y_step))

    plt.xlabel("Time (second)", fontsize=12)
    plt.ylabel("Link Utilization (Mbps)", fontsize=12)
    plt.tick_params(direction="in", top=True, right=True, labelsize=11)
    plt.legend(loc="upper right", frameon=False, fontsize=11)

    plt.tight_layout()
    img_path = args.out or os.path.join(out_dir, f"payless_utilization_{duration}s.png")
    plt.savefig(img_path)
    plt.close()
    print(f"Đã xuất biểu đồ ({duration}s, max={max_u:.2f} Mbps) thành công: {img_path}")


if __name__ == "__main__":
    main()
