#!/usr/bin/python
import time
from functools import partial
from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel


class PayLessTreeTopo(Topo):
    def build(self):
        # 7 Switch theo cấu trúc cây 3 tầng (s0 -> s6)
        s0 = self.addSwitch('s0', dpid='0000000000000001')
        s1 = self.addSwitch('s1', dpid='0000000000000002')
        s2 = self.addSwitch('s2', dpid='0000000000000003')
        s3 = self.addSwitch('s3', dpid='0000000000000004')
        s4 = self.addSwitch('s4', dpid='0000000000000005')
        s5 = self.addSwitch('s5', dpid='0000000000000006')
        s6 = self.addSwitch('s6', dpid='0000000000000007')

        # 8 Host (h1 -> h8)
        hosts = [self.addHost(f'h{i}', ip=f'10.0.0.{i}/24') for i in range(1, 9)]

        link_opts = dict(bw=1000, delay='1ms')
        #link_opts = dict(bw=100, delay='1ms', max_queue_size=1000, use_htb=True, r2q=100)
	
        # Nối các Switch
        self.addLink(s0, s1, **link_opts)
        self.addLink(s0, s2, **link_opts)
        self.addLink(s1, s3, **link_opts)
        self.addLink(s1, s4, **link_opts)
        self.addLink(s2, s5, **link_opts)
        self.addLink(s2, s6, **link_opts)

        # Nối Switch tầng 3 xuống các Host
        self.addLink(s3, hosts[0], **link_opts)  # h1
        self.addLink(s3, hosts[1], **link_opts)  # h2
        self.addLink(s4, hosts[2], **link_opts)  # h3
        self.addLink(s4, hosts[3], **link_opts)  # h4
        self.addLink(s5, hosts[4], **link_opts)  # h5
        self.addLink(s5, hosts[5], **link_opts)  # h6
        self.addLink(s6, hosts[6], **link_opts)  # h7
        self.addLink(s6, hosts[7], **link_opts)  # h8


def run_topo():
    topo = PayLessTreeTopo()
    ovs_switch = partial(OVSKernelSwitch, protocols='OpenFlow13')

    net = Mininet(
        topo=topo,
        switch=ovs_switch,
        controller=lambda name: RemoteController(name, ip='127.0.0.1', port=6653),
        link=TCLink
    )
    net.start()

    print("*** Đang chờ Switch bắt tay OpenFlow 1.3 với Controller...")
    time.sleep(2)

    print("*** Kiểm tra kết nối toàn mạng (pingAll)...")
    net.pingAll()

    print("*** Mạng đã sẵn sàng! Bạn có thể chạy file payless_traffic.py ở terminal khác.")
    CLI(net)
    net.stop()


if __name__ == '__main__':
    setLogLevel('info')
    run_topo()
