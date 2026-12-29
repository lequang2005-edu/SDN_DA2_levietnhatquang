from mininet.topo import Topo

class CustomTopo(Topo):
    def build(self, num_switches=4, hosts_per_switch=2):
        switches = []
        host_count = 1

        # Tạo các Switch và gắn Host tương ứng
        for s in range(1, num_switches + 1):
            sw = self.addSwitch(f's{s}')
            switches.append(sw)

            for _ in range(hosts_per_switch):
                host_name = f'h{host_count}'
                host_ip = f'10.0.0.{host_count}/24'
                host = self.addHost(host_name, ip=host_ip)
                
                # Nối Host vào Switch hiện tại
                self.addLink(host, sw)
                host_count += 1

        # Nối chuỗi liên kết giữa các Switch (s1-s2, s2-s3, s3-s4)
        for i in range(num_switches - 1):
            self.addLink(switches[i], switches[i+1])

topos = {'customtopo': (lambda: CustomTopo())}
