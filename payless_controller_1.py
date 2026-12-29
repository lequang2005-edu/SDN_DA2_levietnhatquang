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

    # Tham số thực nghiệm theo Mục VI.A của bài báo PayLess
    T_MIN = 500.0                  # ms
    T_MAX = 5000.0                 # ms (5 s)
    ALPHA = 2
    BETA = 6.0
    DELTA_1 = 1 * 1024 * 1024      # 1 MB
    DELTA_2 = 1 * 1024 * 1024      # 1 MB
    IDLE_TIMEOUT = 7               # s (lớn hơn T_MAX để tránh xóa nhầm khi trễ nhịp)
    SW0_SW1_PORT = 1               # Cổng của s0 nối sang s1
    LOG_INTERVAL = 0.5             # Chu kỳ ghi nhận và hiển thị (giây)

    def __init__(self, *args, **kwargs):
        super(PayLessPaperController, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}

        # Bảng các luồng đang hoạt động trên nhánh s0 - s1: key = (dpid, src_ip, dst_ip)
        self.active_flows = {}

        # Bảng băm phân nhóm luồng theo chu kỳ tau (ms) và worker thread từng bucket
        self.buckets = {}
        self.bucket_workers = {}

        # Bộ đệm lưu kết quả trong RAM (xuất CSV khi dừng controller)
        self.start_time = None
        self.utilization_records = []   # (t_shifted_s, total_mbps, poll_interval_t_sec)
        self.flow_records = []          # (t_shifted_s, src_ip, dst_ip, mbps, tau_ms)
        self.overhead_count = 0

        # Luồng ghi nhận và hiển thị thông tin mỗi 0.5 giây
        self.monitor_thread = hub.spawn(self._monitor_loop)
        print("*** [PayLess Controller] Đã khởi động! Đang chờ Switch kết nối...", flush=True)

    def _rel_time(self):
        if self.start_time is None:
            return None
        return time.time() - self.start_time

    def _monitor_loop(self):
        """Ghi nhận và hiển thị mỗi 0.5s trong cửa sổ [20.0s, 80.0s], dịch mốc về [0s, 60s]"""
        try:
            while True:
                hub.sleep(self.LOG_INTERVAL)
                if self.start_time is None:
                    continue

                raw_t = self._rel_time()

                # Chỉ lấy cửa sổ dữ liệu từ giây 20.0 đến 80.0
                if 20.0 <= raw_t <= 80.0:
                    t_shifted = raw_t - 20.0
                    total_mbps = round(sum(info["current_mbps"] for info in self.active_flows.values()), 2)

                    if self.active_flows:
                        current_t_sec = round(min(info["tau"] for info in self.active_flows.values()) / 1000.0, 2)
                    else:
                        current_t_sec = round(self.T_MAX / 1000.0, 2)

                    self.utilization_records.append((t_shifted, total_mbps, current_t_sec))

                    print(
                        f"[t={t_shifted:6.2f}s] s0-s1: {total_mbps:6.2f} Mbps | Polls: {self.overhead_count:3d} | Poll Interval T: {current_t_sec:.1f}s",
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

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions, idle_timeout=0)
        print(f"*** [Switch Connected] dpid={datapath.id}", flush=True)

    def add_flow(self, datapath, priority, match, actions, idle_timeout=7):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        flow_mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            idle_timeout=idle_timeout,
            flags=ofproto.OFPFF_SEND_FLOW_REM,
            match=match,
            instructions=inst
        )
        datapath.send_msg(flow_mod)

    def _move_flow_to_bucket(self, flow_key, old_tau, new_tau):
        if old_tau is not None and old_tau in self.buckets:
            self.buckets[old_tau].discard(flow_key)

        self.buckets.setdefault(new_tau, set()).add(flow_key)

        if new_tau not in self.bucket_workers:
            self.bucket_workers[new_tau] = hub.spawn(self._bucket_worker, new_tau)

    def _bucket_worker(self, tau_ms):
        """Worker thread thức dậy mỗi tau ms để hỏi riêng các luồng nằm trong bucket này"""
        try:
            while True:
                hub.sleep(tau_ms / 1000.0)
                now = time.time()
                flows_in_bucket = list(self.buckets.get(tau_ms, []))
                if not flows_in_bucket:
                    continue

                ready_flows = []
                for flow_key in flows_in_bucket:
                    info = self.active_flows.get(flow_key)
                    if info and (now - info["last_poll_time"]) * 1000.0 >= tau_ms * 0.8:
                        info["pending_poll"] = True
                        info["last_poll_time"] = now
                        ready_flows.append(flow_key)

                if ready_flows and 1 in self.datapaths:
                    dp = self.datapaths[1]
                    parser = dp.ofproto_parser
                    for (_, src_ip, dst_ip) in ready_flows:
                        match = parser.OFPMatch(
                            eth_type=ether_types.ETH_TYPE_IP,
                            ipv4_src=src_ip,
                            ipv4_dst=dst_ip
                        )
                        dp.send_msg(parser.OFPFlowStatsRequest(dp, match=match))
                        self.overhead_count += 1
        except KeyboardInterrupt:
            pass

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

        # Đăng ký luồng giám sát trên s0 (dpid=1) ngay từ gói IPv4 đầu tiên (kể cả khi đang FLOOD)
        if ip_pkt and dpid == 1:
            is_trunk_traffic = (
                in_port == self.SW0_SW1_PORT
                or out_port == self.SW0_SW1_PORT
                or out_port == ofproto.OFPP_FLOOD
            )
            if is_trunk_traffic:
                flow_key = (dpid, ip_pkt.src, ip_pkt.dst)
                if flow_key not in self.active_flows:
                    if ip_pkt.proto != 1:
                        if self.start_time is None or (time.time() - self.start_time) > 105.0:
                            self.start_time = time.time()
                            self.utilization_records.clear()
                            self.flow_records.clear()
                            self.overhead_count = 0
                            print("*** [Start] Đã bắt được lưu lượng iperf3! Đang chờ 20s trước khi ghi bảng...", flush=True)

                    now = time.time()
                    self.active_flows[flow_key] = {
                        "tau": self.T_MIN,
                        "last_poll_time": now - (self.T_MIN / 1000.0),
                        "last_duration": 0.0,
                        "last_bytes": 0,
                        "current_mbps": 0.0,
                        "pending_poll": False
                    }
                    self._move_flow_to_bucket(flow_key, None, self.T_MIN)

        if out_port != ofproto.OFPP_FLOOD:
            if ip_pkt:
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

    @set_ev_cls(ofp_event.EventOFPFlowRemoved, MAIN_DISPATCHER)
    def _flow_removed_handler(self, ev):
        """Nhận thống kê cuối cùng qua FlowRemoved và xóa luồng khỏi bảng theo dõi"""
        msg = ev.msg
        ofproto = msg.datapath.ofproto
        dpid = msg.datapath.id

        if dpid == 1 and "ipv4_src" in msg.match and "ipv4_dst" in msg.match:
            src_ip = msg.match["ipv4_src"]
            dst_ip = msg.match["ipv4_dst"]
            flow_key = (dpid, src_ip, dst_ip)

            if flow_key in self.active_flows:
                info = self.active_flows[flow_key]
                flow_duration = msg.duration_sec + msg.duration_nsec * 1e-9

                if msg.reason == ofproto.OFPRR_IDLE_TIMEOUT:
                    active_duration = max(flow_duration - self.IDLE_TIMEOUT, info["last_duration"])
                else:
                    active_duration = flow_duration

                dt = max(active_duration - info["last_duration"], 0.001)
                diff_bytes = max(msg.byte_count - info["last_bytes"], 0)
                mbps = (diff_bytes * 8.0) / (dt * 1e6) if diff_bytes > 0 else 0.0

                raw_t = self._rel_time()
                if raw_t is not None and 20.0 <= raw_t <= 80.0:
                    self.flow_records.append((raw_t - 20.0, src_ip, dst_ip, round(mbps, 3), info["tau"]))

                if info["tau"] in self.buckets:
                    self.buckets[info["tau"]].discard(flow_key)
                del self.active_flows[flow_key]

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def _flow_stats_reply_handler(self, ev):
        """Tính chênh lệch số byte, cập nhật chu kỳ tau và chuyển bucket"""
        dpid = ev.msg.datapath.id
        if dpid != 1:
            return

        for stat in ev.msg.body:
            if stat.priority == 0 or "ipv4_src" not in stat.match:
                continue

            src_ip = stat.match["ipv4_src"]
            dst_ip = stat.match["ipv4_dst"]
            flow_key = (dpid, src_ip, dst_ip)

            if flow_key in self.active_flows and self.active_flows[flow_key]["pending_poll"]:
                info = self.active_flows[flow_key]
                info["pending_poll"] = False

                flow_duration = stat.duration_sec + stat.duration_nsec * 1e-9
                dt = flow_duration - info["last_duration"]
                if dt <= 0.05:
                    continue

                diff_bytes = max(stat.byte_count - info["last_bytes"], 0)
                mbps = (diff_bytes * 8.0) / (dt * 1e6)

                old_tau = info["tau"]
                new_tau = old_tau

                if diff_bytes < self.DELTA_1:
                    new_tau = round(min(old_tau * self.ALPHA, self.T_MAX), 2)
                elif diff_bytes > self.DELTA_2:
                    new_tau = round(max(old_tau / self.BETA, self.T_MIN), 2)

                info["tau"] = new_tau
                info["last_bytes"] = stat.byte_count
                info["last_duration"] = flow_duration
                info["current_mbps"] = mbps

                if new_tau != old_tau:
                    self._move_flow_to_bucket(flow_key, old_tau, new_tau)

                raw_t = self._rel_time()
                if raw_t is not None and 20.0 <= raw_t <= 80.0:
                    self.flow_records.append((raw_t - 20.0, src_ip, dst_ip, round(mbps, 3), new_tau))

    def close(self):
        """Xuất tự động dữ liệu đã thu thập ra file CSV khi nhấn Ctrl+C dừng Ryu"""
        out_dir = os.path.dirname(os.path.abspath(__file__))
        util_path = os.path.join(out_dir, "payless_utilization.csv")
        flow_path = os.path.join(out_dir, "payless_flows.csv")

        with open(util_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time_sec", "utilization_mbps", "poll_interval_t_sec"])
            writer.writerows(self.utilization_records)

        with open(flow_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time_sec", "src_ip", "dst_ip", "throughput_mbps", "tau_ms"])
            writer.writerows(self.flow_records)

        print(
            f"\n*** Đã lưu kết quả vào {util_path} và {flow_path} "
            f"(Tổng bản tin FlowStatsRequest: {self.overhead_count})",
            flush=True
        )
