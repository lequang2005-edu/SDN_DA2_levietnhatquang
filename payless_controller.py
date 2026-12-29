import csv
import os
import sys
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types, ipv4
from ryu.lib import hub


class PayLessPaperController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    # Tham số thuật toán PayLess (giám sát TỔNG trên liên kết s0 - s1)
    T_MIN = 500.0                  # ms (0.5 s)
    T_MAX = 3000.0                 # ms (3.0 s)
    T_START = 3000.0               # ms (chu kỳ khởi tạo ban đầu)
    ALPHA = 10
    BETA = 10.0
    DELTA_1 = 300 * 1000000 / (8 * 1024 * 1024)    # 300 Mbps -> ~35.76 MiB/s
    DELTA_2 = 300 * 1000000 / (8 * 1024 * 1024)    # 300 Mbps -> ~35.76 MiB/s

    IDLE_TIMEOUT = 5               # s (chỉ áp dụng cho flow chuyển tiếp L2/IPv4)
    SW0_DPID = 1                   # dpid của switch s0
    SW0_SW1_PORT = 1               # Cổng của s0 nối sang s1 (s0-eth1)
    LOG_INTERVAL = 0.5             # Chu kỳ ghi nhận và hiển thị (giây)
    POLL_TICK = 0.05               # Bước kiểm tra lịch poll để đổi Ts ngay (giây)

    # Cấu hình thời gian mô phỏng: 10s trước + 120s ghi nhận + 10s sau = 140s
    PRE_RUN = 10.0
    SIM_DURATION = 120.0
    POST_RUN = 10.0
    RECORD_START = PRE_RUN                       # 10.0s
    RECORD_END = PRE_RUN + SIM_DURATION          # 130.0s
    TOTAL_DURATION = RECORD_END + POST_RUN       # 140.0s
    RESET_AFTER = TOTAL_DURATION + 5.0           # 145.0s

    def __init__(self, *args, **kwargs):
        super(PayLessPaperController, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}

        # Trạng thái giám sát TỔNG trên cổng s0-eth1 (không tách từng cặp IP)
        self.tau = self.T_START
        self.current_mbps = 0.0
        self.last_total_bytes = None
        self.last_stat_time = None
        self.use_port_duration = None
        self.last_req_time = 0.0
        self.next_poll_time = 0.0

        # Bộ đệm lưu kết quả trong RAM (xuất CSV khi nhấn Ctrl+C dừng Ryu)
        self.start_time = None
        self.utilization_records = []   # (t_shifted_s, total_mbps, poll_interval_t_sec)
        self.overhead_count = 0
        self._reset_tau_on_record_start = False
        self._logged_record_end = False
        self._logged_total_end = False

        # 2 luồng nền: 1 luồng poll tổng cổng s0-s1 theo self.tau, 1 luồng ghi/in mỗi 0.5s
        self.poll_thread = hub.spawn(self._poll_loop)
        self.monitor_thread = hub.spawn(self._monitor_loop)
        print(
            f"*** [PayLess Controller - Aggregate s0-s1] Đã khởi động! "
            f"DELTA_1={self.DELTA_1:.2f} MiB/s | DELTA_2={self.DELTA_2:.2f} MiB/s | "
            f"T_START={self.T_START:.0f}ms. Đang chờ Switch kết nối...",
            flush=True
        )

    def _rel_time(self):
        if self.start_time is None:
            return None
        return time.time() - self.start_time

    def _reset_run_state(self, now):
        """Khởi tạo sạch toàn bộ biến trạng thái cho một lần chạy mới"""
        self.start_time = now
        self.utilization_records.clear()
        self.overhead_count = 0
        self.tau = self.T_START
        self.current_mbps = 0.0
        self.last_total_bytes = None
        self.last_stat_time = None
        self.use_port_duration = None
        self.last_req_time = now
        self.next_poll_time = now      # Gửi ngay 1 request để lấy mốc counter ban đầu
        self._reset_tau_on_record_start = False
        self._logged_record_end = False
        self._logged_total_end = False

    def _poll_loop(self):
        """Một vòng lặp duy nhất gửi OFPPortStatsRequest cho cổng s0-s1 theo self.tau"""
        try:
            while True:
                hub.sleep(self.POLL_TICK)
                if self.start_time is None or self.SW0_DPID not in self.datapaths:
                    continue

                now = time.time()
                if now >= self.next_poll_time:
                    dp = self.datapaths[self.SW0_DPID]
                    parser = dp.ofproto_parser
                    self.last_req_time = now
                    self.next_poll_time = now + (self.tau / 1000.0)
                    dp.send_msg(parser.OFPPortStatsRequest(dp, port_no=self.SW0_SW1_PORT))
                    self.overhead_count += 1
        except KeyboardInterrupt:
            pass

    def _monitor_loop(self):
        """Ghi nhận và hiển thị mỗi 0.5s trong cửa sổ [10.0s, 130.0s], dịch mốc về [0s, 120s]"""
        try:
            while True:
                hub.sleep(self.LOG_INTERVAL)
                if self.start_time is None:
                    continue

                raw_t = self._rel_time()

                if self.RECORD_START <= raw_t <= self.RECORD_END:
                    # Khi bắt đầu ghi nhận (t_shifted=0s), đưa tau về T_START nhưng giữ nguyên counter
                    # để không tạo khoảng mù ngay đầu cửa sổ
                    if not self._reset_tau_on_record_start:
                        self._reset_tau_on_record_start = True
                        self.tau = self.T_START
                        self.next_poll_time = self.last_req_time + (self.T_START / 1000.0)

                    t_shifted = raw_t - self.RECORD_START
                    total_mbps = round(self.current_mbps, 2)
                    current_t_sec = round(self.tau / 1000.0, 2)

                    self.utilization_records.append((t_shifted, total_mbps, current_t_sec))

                    print(
                        f"[t={t_shifted:6.2f}s] s0-s1: {total_mbps:6.2f} Mbps | "
                        f"Polls: {self.overhead_count:3d} | Poll Interval T: {current_t_sec:.1f}s",
                        flush=True
                    )
                elif raw_t > self.RECORD_END and not self._logged_record_end:
                    self._logged_record_end = True
                    print(
                        f"*** [Done Window] Đã ghi đủ {int(self.SIM_DURATION)}s "
                        f"(raw_t={raw_t:.1f}s). Đang chờ thêm {int(self.POST_RUN)}s chạy sau...",
                        flush=True
                    )
                elif raw_t >= self.TOTAL_DURATION and not self._logged_total_end:
                    self._logged_total_end = True
                    print(
                        f"*** [Finish] Đã hết {int(self.TOTAL_DURATION)}s mô phỏng. "
                        f"Nhấn Ctrl+C để xuất CSV!",
                        flush=True
                    )
        except KeyboardInterrupt:
            pass

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        self.datapaths[datapath.id] = datapath

        if datapath.id == self.SW0_DPID:
            self.last_total_bytes = None
            self.last_stat_time = None
            self.use_port_duration = None

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions, idle_timeout=0)
        print(f"*** [Switch Connected] dpid={datapath.id}", flush=True)

    def add_flow(self, datapath, priority, match, actions, idle_timeout=5):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        flow_mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            idle_timeout=idle_timeout,
            match=match,
            instructions=inst
        )
        datapath.send_msg(flow_mod)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match["in_port"]
        dpid = datapath.id

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        dst = eth.dst
        src = eth.src
        self.mac_to_port.setdefault(dpid, {})
        self.mac_to_port[dpid][src] = in_port

        out_port = self.mac_to_port[dpid].get(dst, ofproto.OFPP_FLOOD)
        actions = [parser.OFPActionOutput(out_port)]

        ip_pkt = pkt.get_protocol(ipv4.ipv4)

        # Kích hoạt bộ đếm thời gian khi có lưu lượng IPv4 không phải ICMP đi qua s0-s1
        if ip_pkt and dpid == self.SW0_DPID:
            is_trunk_traffic = (
                in_port == self.SW0_SW1_PORT
                or out_port == self.SW0_SW1_PORT
                or out_port == ofproto.OFPP_FLOOD
            )
            if is_trunk_traffic and ip_pkt.proto != 1:
                now = time.time()
                if self.start_time is None or (now - self.start_time) > self.RESET_AFTER:
                    self._reset_run_state(now)
                    print(
                        f"*** [Start] Đã bắt được lưu lượng iperf3! "
                        f"Chờ {int(self.PRE_RUN)}s -> Ghi {int(self.SIM_DURATION)}s "
                        f"({int(self.RECORD_START)}s..{int(self.RECORD_END)}s) -> "
                        f"Đuôi {int(self.POST_RUN)}s (Tổng {int(self.TOTAL_DURATION)}s)...",
                        flush=True
                    )

        # Vẫn cài flow bình thường để chuyển tiếp gói tin giữa các host
        if out_port != ofproto.OFPP_FLOOD:
            if ip_pkt:
                if dpid == self.SW0_DPID and ip_pkt.proto == 1:
                    pass  # Chỉ forward ICMP bằng PacketOut, không cài flow chiếm bảng s0
                else:
                    match = parser.OFPMatch(
                        eth_type=ether_types.ETH_TYPE_IP,
                        ipv4_src=ip_pkt.src,
                        ipv4_dst=ip_pkt.dst
                    )
                    self.add_flow(datapath, 10, match, actions, idle_timeout=self.IDLE_TIMEOUT)
            else:
                match = parser.OFPMatch(in_port=in_port, eth_dst=dst, eth_src=src)
                self.add_flow(datapath, 1, match, actions, idle_timeout=self.IDLE_TIMEOUT)

        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data
        )
        datapath.send_msg(out)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply_handler(self, ev):
        """Tính TỔNG lưu lượng (rx + tx) trên s0-eth1 và đổi tau ngay khi chạm ngưỡng"""
        if ev.msg.datapath.id != self.SW0_DPID:
            return

        now = time.time()
        for stat in ev.msg.body:
            if stat.port_no != self.SW0_SW1_PORT:
                continue

            total_bytes = stat.rx_bytes + stat.tx_bytes
            port_duration = stat.duration_sec + stat.duration_nsec * 1e-9

            # Thống nhất một mốc thời gian (ưu tiên duration của switch nếu có hỗ trợ)
            if self.use_port_duration is None:
                self.use_port_duration = port_duration > 0.0
            stat_time = port_duration if self.use_port_duration else now

            if self.last_total_bytes is None or self.last_stat_time is None:
                self.last_total_bytes = total_bytes
                self.last_stat_time = stat_time
                return

            dt = stat_time - self.last_stat_time
            if dt <= 0.05:
                return

            diff_bytes = max(total_bytes - self.last_total_bytes, 0)
            bytes_per_sec = diff_bytes / dt
            mib_per_sec = bytes_per_sec / (1024 * 1024)
            mbps = (bytes_per_sec * 8.0) / 1e6

            old_tau = self.tau
            if mib_per_sec >= self.DELTA_2:
                new_tau = round(max(old_tau / self.BETA, self.T_MIN), 2)
            elif mib_per_sec < self.DELTA_1:
                new_tau = round(min(old_tau * self.ALPHA, self.T_MAX), 2)
            else:
                new_tau = old_tau

            self.tau = new_tau
            self.last_total_bytes = total_bytes
            self.last_stat_time = stat_time
            self.current_mbps = mbps

            # Cập nhật lại lịch poll kế tiếp ngay theo chu kỳ mới
            self.next_poll_time = self.last_req_time + (new_tau / 1000.0)
            return

    def close(self):
        """Xuất dữ liệu tổng ra CSV khi nhấn Ctrl+C; không ghi đè file cũ nếu rỗng"""
        out_dir = os.path.dirname(os.path.abspath(__file__))
        util_path = os.path.join(out_dir, "payless_utilization.csv")

        if not self.utilization_records:
            print(
                f"\n*** [Cảnh báo] Không có mẫu nào được ghi nhận "
                f"(start_time={self.start_time}, polls={self.overhead_count}). "
                f"KHÔNG ghi đè file CSV cũ!",
                flush=True
            )
            return

        with open(util_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time_sec", "utilization_mbps", "poll_interval_t_sec"])
            writer.writerows(self.utilization_records)

        print(
            f"\n*** Đã lưu {len(self.utilization_records)} dòng vào {util_path} "
            f"(Tổng bản tin OFPPortStatsRequest: {self.overhead_count})",
            flush=True
        )
