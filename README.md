# its-too-hot
> **Heads up:** this README was written by Claude and hasn't been completely validated. Some steps might be off. Still better than whatever he had here before.

Prometheus exporters, Grafana dashboards and a compose stack for keeping an eye on broadcast gear. Mostly temps, HVAC, power and whether things are up.

Everything runs out of one `compose.yml`, but you don't need all of it. Do the first two sections, then pick whatever components you actually have gear for.

You need Docker with the compose plugin and git. All commands run from the repo root.

## Get the repo
```bash
git clone https://github.com/nathan17x/its-too-hot.git
```
```bash
cd its-too-hot
```
The real `compose.yml` is gitignored since it has site addresses in it. Start from the template:
```bash
cp compose.template.yml compose.yml
```

## Prometheus + Grafana
This is the base. Every other component scrapes into Prometheus and shows up in Grafana.

1. Copy the configs
```bash
mkdir -p prometheus/config grafana/config
```
```bash
cp prometheus/config.template/prometheus.yml prometheus/config/prometheus.yml
```
```bash
cp grafana/config-template/template.ini grafana/config/custom.ini
```

2. The template has example jobs for every exporter. Open `prometheus/config/prometheus.yml` and delete the ones you aren't running yet, or they'll just sit there DOWN.

3. On Linux, give the containers write access to their data folders (Prometheus runs as uid 65534, Grafana as 472). Skip this on Mac.
```bash
mkdir -p prometheus/data grafana/data
```
```bash
sudo chown -R 65534:65534 prometheus/data
```
```bash
sudo chown -R 472:472 grafana/data
```

4. Start them
```bash
docker compose up -d prometheus grafana
```

5. Check it
- Prometheus: http://localhost:9998/targets
- Grafana: http://localhost:9999, login is admin/admin and it'll make you change it

6. In Grafana go to Connections > Data sources > Add > Prometheus and set the URL to `http://prometheus:9090`. Save & test.

Any time you change `prometheus.yml` later:
```bash
docker compose restart prometheus
```

## Loki + Alloy
Logs. Alloy picks up container logs from the Docker socket and listens for syslog on UDP 9987, then ships it all to Loki. Neither config is in the repo so you make them here.

1. Grab Loki's default single-node config
```bash
mkdir -p loki/config loki/data alloy/config
```
```bash
curl -o loki/config/loki-config.yaml https://raw.githubusercontent.com/grafana/loki/main/cmd/loki/loki-local-config.yaml
```

2. On Linux, Loki runs as uid 10001
```bash
sudo chown -R 10001:10001 loki/data
```

3. Write a basic Alloy config
```bash
cat > alloy/config/config.alloy <<'EOF'
discovery.docker "containers" {
  host = "unix:///var/run/docker.sock"
}

loki.source.docker "containers" {
  host       = "unix:///var/run/docker.sock"
  targets    = discovery.docker.containers.targets
  forward_to = [loki.write.local.receiver]
}

loki.source.syslog "network" {
  listener {
    address  = "0.0.0.0:9987"
    protocol = "udp"
    labels   = { job = "syslog" }
  }
  forward_to = [loki.write.local.receiver]
}

loki.write "local" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}
EOF
```

4. Start them
```bash
docker compose up -d loki alloy
```

5. Check it
- Alloy UI: http://localhost:9997, all components should be green
- In Grafana add a Loki data source with URL `http://loki:3100`, then try `{job="syslog"}` in Explore

6. Point your switches' syslog at this box on UDP 9987.

## Carel
Carel c.pCO HVAC controllers. Small Flask app that pulls `getvar.csv` off the controller and turns it into `hvac_*` metrics. One container handles every controller, the address goes in the URL.

1. Start it
```bash
docker compose up -d --build carel-exporter
```

2. Test against a controller (swap in its IP)
```bash
curl http://localhost:9902/metrics/x.x.x.x
```

3. Add a job per controller to `prometheus/config/prometheus.yml`, then restart Prometheus
```
- job_name: carel-exporter-streetside
  metrics_path: '/metrics/x.x.x.x'
  static_configs:
    - targets: [carel-exporter:9000]
      labels:
        instance: ac_streetside
```

## Cobalt
Cobalt 9905 UDX cards only for now. Deno app that talks to the card over websocket (same way Dashboard does) and serves metrics with Oak. Same deal as Carel, one container, address in the URL.

1. Start it
```bash
docker compose up -d --build cobalt-exporter
```

2. Test against a card
```bash
curl http://localhost:9903/metrics/x.x.x.x
```

3. Add a job per card, then restart Prometheus
```
- job_name: cobalt-exporter-udx-frame-1
  metrics_path: '/metrics/x.x.x.x'
  static_configs:
    - targets: [cobalt-exporter:9000]
      labels:
        instance: udx_frame_1
```

## Calrec
Pings the connect and assist addresses on both cores and tells you which core is live. `calrec_core_state` is 0 offline, 1 inactive, 2 active. `calrec_address_up` is per address.

1. Start it
```bash
docker compose up -d --build calrec-exporter
```

2. Test it, all four addresses are required
```bash
curl "http://localhost:9905/metrics?primary_connect=x.x.x.x&primary_assist=x.x.x.x&secondary_connect=x.x.x.x&secondary_assist=x.x.x.x"
```

3. Add the job, then restart Prometheus
```
- job_name: calrec-exporter
  metrics_path: /metrics
  params:
    primary_connect: ['x.x.x.x']
    primary_assist: ['x.x.x.x']
    secondary_connect: ['x.x.x.x']
    secondary_assist: ['x.x.x.x']
  static_configs:
    - targets: [calrec-exporter:9000]
      labels:
        instance: calrec
```

## SNMP
Stock `prom/snmp-exporter` with an `snmp.yml` generated against the MIBs I care about. Useful modules are `if_mib` for interface stats, `arista_sw`, `cisco_device` and `gvg` for the K-Frame. Community is `public`. To add more MIBs see the generator docs at https://github.com/prometheus/snmp_exporter.

1. Start it
```bash
docker compose up -d snmp-exporter
```

2. Test against a device
```bash
curl "http://localhost:9901/snmp?target=x.x.x.x&module=if_mib"
```

3. Add a job, then restart Prometheus. List as many devices as you want under `targets`
```
- job_name: snmp-exporter
  metrics_path: /snmp
  params:
    module: [if_mib]
  static_configs:
    - targets:
      - x.x.x.x
  relabel_configs:
    - source_labels: [__address__]
      target_label: __param_target
    - source_labels: [__param_target]
      target_label: instance
    - target_label: __address__
      replacement: snmp-exporter:9116
```

## gNMIc
Streaming interface stats off the Arista switches over gNMI. Make sure gNMI is turned on on the switch first (`management api gnmi`).

1. Copy the config
```bash
mkdir -p gnmic/config
```
```bash
cp gnmic/config-template/old.gnmic.yml gnmic/config/gnmic.yml
```

2. Open `gnmic/config/gnmic.yml` and put your switch addresses, ports and creds under `targets`.

3. Start it
```bash
docker compose up -d gnmic
```

4. Check it's getting data
```bash
curl http://localhost:9904/metrics
```

5. Add the job, then restart Prometheus
```
- job_name: gnmic
  static_configs:
    - targets: [gnmic:9000]
```

## vTelemetry + InfluxDB
Pulls `system.temperature` off a list of machines into InfluxDB using Arkona's vtelemetry2 image. This one doesn't go through Prometheus.

1. Open `compose.yml` and put your machine IPs in `MACHINES` under `vtelemetry`, comma separated. Change the InfluxDB user/password while you're there, and match `DB_USER`/`DB_PASSWORD` to it.

2. Start them
```bash
docker compose up -d influxdb vtelemetry
```

3. Check it's connecting
```bash
docker compose logs -f vtelemetry
```

4. In Grafana add an InfluxDB data source with URL `http://influxdb:8086` and the database name/creds from `compose.yml`.

## Ports
| Service | Port |
| --- | --- |
| Grafana | 9999 |
| Prometheus | 9998 |
| Alloy | 9997 |
| Loki | 9996 |
| snmp-exporter | 9901 |
| carel-exporter | 9902 |
| cobalt-exporter | 9903 |
| gnmic | 9904 |
| calrec-exporter | 9905 |
| InfluxDB | 8086 |
| Alloy syslog | 9987/udp |
| Alloy OTLP | 4317, 4318 |

## Dashboards
Exported Grafana dashboards live in `grafana/dashboards`. In Grafana go to Dashboards > New > Import and upload the json. They expect the data source names from the setup above, so you may need to pick them again on import.

## Updating
```bash
git pull
```
```bash
docker compose up -d --build
```
Your configs won't get touched since they're all gitignored.
