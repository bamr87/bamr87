"""Collectors: what the exporter samples on the machine. Stdlib only, no root.

  host        cpu, load, memory, swap, temperatures, mounts, NIC counters, uptime, failed systemd units
  gpu         every DRM card from sysfs (busy, VRAM, GTT, power, fan, clocks, temperatures) and, from
              /proc/*/fdinfo, each of our processes' VRAM, GTT and engine time per GPU
  containers  per container from cgroup v2 and /proc (podman or docker): cpu, memory, VRAM, pids, its netns
              traffic, log lines and error lines
  apps        each matched container's application, through its own status endpoint (config [[apps]])
  net         interfaces, the rootless netns, ICMP latency, tcp/udp, listeners vs the firewall, connections and
              loopback services by throughput
  journal     the journal at warning and worse, last N lines and counts per priority
  steam       the Steam client and the games it is running
"""
