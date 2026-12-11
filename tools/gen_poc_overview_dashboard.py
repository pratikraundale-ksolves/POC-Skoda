#!/usr/bin/env python3
"""Build the "SAVWIPL POC: Overview" Grafana dashboard.

One page, three sections, written for people new to monitoring:
  1. Machines (VMs)        data: node-exporter
  2. Kubernetes cluster    data: kube-state-metrics, kubelet/cAdvisor, control-plane targets
  3. Application           data: backend /metrics (prom-client), mongodb_exporter

Usage:
  python3 tools/gen_poc_overview_dashboard.py OUT.json [QUERIES.json]
QUERIES.json (optional) holds every PromQL query as a rules file so that
`promtool check rules QUERIES.json` can syntax-check them.
"""
import json
import sys

APP_NS = "fullstack-app"
NS = f'namespace="{APP_NS}"'

GREEN, ORANGE, RED, BLUE = "green", "orange", "red", "blue"
# One colour rule everywhere: below 70% green, 70-85% orange, above 85% red.
PCT_STEPS = [{"color": GREEN, "value": None}, {"color": ORANGE, "value": 70}, {"color": RED, "value": 85}]
PCTU_STEPS = [{"color": GREEN, "value": None}, {"color": ORANGE, "value": 0.70}, {"color": RED, "value": 0.85}]
ZERO_GOOD = [{"color": GREEN, "value": None}, {"color": RED, "value": 1}]
ZERO_GOOD_WARN = [{"color": GREEN, "value": None}, {"color": ORANGE, "value": 1}]
INFO = [{"color": BLUE, "value": None}]
UP_DOWN = [{"type": "value", "options": {"0": {"text": "DOWN", "color": RED, "index": 0},
                                         "1": {"text": "UP", "color": GREEN, "index": 1}}},
           {"type": "special", "options": {"match": "null", "result": {"text": "NO DATA", "color": RED, "index": 2}}}]
UP_STEPS = [{"color": RED, "value": None}, {"color": GREEN, "value": 1}]

DS = {"type": "prometheus", "uid": "${datasource}"}
panels, queries = [], []
_id = 0


def nid():
    global _id
    _id += 1
    return _id


def tgt(expr, legend="", ref="A", instant=False, table=False):
    queries.append(expr)
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}
    if instant or table:
        t["instant"] = True
        t["range"] = False
    if table:
        t["format"] = "table"
    return t


def row(title, y):
    panels.append({"type": "row", "title": title, "id": nid(), "collapsed": False,
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "panels": []})


def text(content, x, y, w=24, h=3):
    panels.append({"type": "text", "title": "", "id": nid(), "gridPos": {"h": h, "w": w, "x": x, "y": y},
                   "options": {"mode": "markdown", "content": content}})


def stat(title, targets, unit, x, y, w=4, h=4, steps=INFO, desc="", mappings=None, decimals=None,
         text_mode="value", minv=None, maxv=None):
    if isinstance(targets, str):
        targets = [tgt(targets, instant=True)]
    p = {"type": "stat", "title": title, "description": desc, "id": nid(), "datasource": DS,
         "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
         "fieldConfig": {"defaults": {"unit": unit, "mappings": mappings or [],
                                      "thresholds": {"mode": "absolute", "steps": steps},
                                      "color": {"mode": "thresholds"}}, "overrides": []},
         "options": {"colorMode": "background", "graphMode": "none", "justifyMode": "center",
                     "textMode": text_mode, "wideLayout": True, "showPercentChange": False,
                     "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                     "orientation": "auto"}}
    d = p["fieldConfig"]["defaults"]
    if decimals is not None:
        d["decimals"] = decimals
    if minv is not None:
        d["min"] = minv
    if maxv is not None:
        d["max"] = maxv
    panels.append(p)


def gauge(title, expr, x, y, w=3, h=5, desc=""):
    panels.append({"type": "gauge", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": [tgt(expr, instant=True)],
                   "fieldConfig": {"defaults": {"unit": "percentunit", "min": 0, "max": 1, "decimals": 0,
                                                "thresholds": {"mode": "absolute", "steps": PCTU_STEPS},
                                                "color": {"mode": "thresholds"}}, "overrides": []},
                   "options": {"showThresholdMarkers": True, "showThresholdLabels": False,
                               "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}})


def bargauge(title, expr, legend, unit, x, y, w=12, h=7, desc="", steps=INFO, maxv=None):
    d = {"unit": unit, "min": 0, "thresholds": {"mode": "absolute", "steps": steps}, "color": {"mode": "thresholds"}}
    if maxv is not None:
        d["max"] = maxv
    panels.append({"type": "bargauge", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": [tgt(expr, legend, instant=True)],
                   "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                               "valueMode": "color", "namePlacement": "left", "sizing": "auto",
                               "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}})


def ts(title, targets, unit, x, y, w=8, h=7, desc="", steps=None, maxv=None, stack=False):
    d = {"unit": unit, "min": 0, "custom": {"lineWidth": 2, "fillOpacity": 15 if stack else 8, "showPoints": "never",
                                             "spanNulls": True, "stacking": {"mode": "normal" if stack else "none"},
                                             "thresholdsStyle": {"mode": "dashed" if steps else "off"}},
         "color": {"mode": "palette-classic"}}
    if steps:
        d["thresholds"] = {"mode": "absolute", "steps": steps}
    if maxv is not None:
        d["max"] = maxv
    panels.append({"type": "timeseries", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
                   "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                               "tooltip": {"mode": "multi", "sort": "desc"}}})


def table(title, targets, x, y, w, h, desc="", rename=None, order=None, hide=(), columns=None, sort=None,
          no_value="Nothing to show: all good"):
    """targets: instant table queries merged on their shared label columns."""
    overrides = []
    for name, cfg in (columns or {}).items():
        props = []
        for k, v in cfg.items():
            props.append({"id": k, "value": v})
        overrides.append({"matcher": {"id": "byName", "options": name}, "properties": props})
    excl = {"Time": True}
    excl.update({h_: True for h_ in hide})
    panels.append({"type": "table", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
                   "transformations": [{"id": "merge", "options": {}},
                                       {"id": "organize", "options": {"excludeByName": excl,
                                                                      "renameByName": rename or {},
                                                                      "indexByName": order or {}}}],
                   "fieldConfig": {"defaults": {"noValue": no_value, "custom": {"align": "center",
                                                                               "cellOptions": {"type": "auto"}}},
                                   "overrides": overrides},
                   "options": {"showHeader": True, "cellHeight": "md", "footer": {"show": False},
                               "sortBy": sort or []}})


# ---------------------------------------------------------------- helpers
# node-exporter labels its series with instance="<ip>:9100"; Kubernetes knows
# the machine as node="ip-172-31-...". Translate so every panel shows the
# machine's name.
def by_node(expr):
    return ("max by (node) (label_replace(" + expr + ', "internal_ip", "$1", "instance", "([^:]+):.*")'
            " * on (internal_ip) group_left (node) max by (internal_ip, node) (kube_node_info))")


NODE = 'job="node-exporter"'
CPU_PCT = f'(1 - avg by (instance) (rate(node_cpu_seconds_total{{{NODE}, mode="idle"}}[$__rate_interval]))) * 100'
MEM_PCT = f'(1 - node_memory_MemAvailable_bytes{{{NODE}}} / node_memory_MemTotal_bytes{{{NODE}}}) * 100'
ROOTFS = f'{NODE}, mountpoint="/", fstype!~"tmpfs|overlay|squashfs"'
DISK_PCT = f'max by (instance) ((1 - node_filesystem_avail_bytes{{{ROOTFS}}} / node_filesystem_size_bytes{{{ROOTFS}}}) * 100)'
DISK_FREE = f'max by (instance) (node_filesystem_avail_bytes{{{ROOTFS}}})'
CORES = f'count by (instance) (node_cpu_seconds_total{{{NODE}, mode="idle"}})'
LOAD = f'max by (instance) (node_load1{{{NODE}}}) / {CORES}'
UPTIME = f'time() - node_boot_time_seconds{{{NODE}}}'
NIC = f'{NODE}, device!~"lo|cali.*|veth.*|tunl.*|vxlan.*|flannel.*|cni.*|docker.*|kube-ipvs.*"'
CTR = 'container!="", image!=""'

REQ = f"http_request_duration_seconds_count{{{NS}}}"
ERR_5XX = (f'(sum(rate(http_request_duration_seconds_count{{{NS}, status_code=~"5.."}}[$__rate_interval])) or vector(0))'
           f' / sum(rate({REQ}[$__rate_interval]))')

# ================================================================ header
y = 0
text(
    "### How to read this dashboard\n"
    "**Green** = healthy  ·  **Orange** = needs attention  ·  **Red** = problem, act now.  "
    "Hover the **ⓘ** on any panel for a plain-language explanation.\n\n"
    "**1. Machines (VMs)**: are the servers alive, and do they have enough CPU, memory and disk?  ·  "
    "**2. Kubernetes cluster**: is the platform that runs our containers healthy?  ·  "
    f"**3. Application**: is the reservation app (namespace `{APP_NS}`) working for users?",
    0, y, h=3)
y += 3

# ================================================================ 1. MACHINES
row("1. Machines (VMs)", y)
y += 1
stat("Machines online", f'count(up{{{NODE}}} == 1) or vector(0)', "none", 0, y, steps=INFO,
     desc="How many servers are switched on and reporting their health right now.")
stat("Machines offline", f'count(kube_node_info) - (count(up{{{NODE}}} == 1) or vector(0))', "none", 4, y,
     steps=ZERO_GOOD, desc="Servers that stopped reporting. Should be 0. Anything else means a server is down or unreachable.")
stat("Average CPU usage", f'avg({CPU_PCT})', "percent", 8, y, steps=PCT_STEPS, decimals=0,
     desc="How busy the processors are, averaged over all servers. Above 85% for a long time means the servers are overloaded.")
stat("Average memory usage", f'avg({MEM_PCT})', "percent", 12, y, steps=PCT_STEPS, decimals=0,
     desc="How much RAM is in use, averaged over all servers. Near 100% the server starts killing programs.")
stat("Fullest disk", f'max({DISK_PCT})', "percent", 16, y, steps=PCT_STEPS, decimals=0,
     desc="The main disk (/) of the server that is most full. At 100% nothing can be written and services fail.")
stat("Most recent reboot", f'min({UPTIME})', "dtdurations", 20, y, steps=INFO,
     desc="Time since the most recently restarted server came up. A small value means a server rebooted recently.")
y += 4

pct_cell = {"unit": "percent", "min": 0, "max": 100, "decimals": 0,
            "thresholds": {"mode": "absolute", "steps": PCT_STEPS},
            "custom.cellOptions": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}}
table("Machine details (one row per server)",
      [tgt(f'{by_node(f"up{{{NODE}}}")} or (max by (node) (kube_node_info) * 0)', ref="A", table=True),
       tgt('max by (node, role) (kube_node_role) or on (node) label_replace(max by (node) (kube_node_info), "role", "worker", "node", ".*")',
           ref="B", table=True),
       tgt(by_node(CPU_PCT), ref="C", table=True),
       tgt(by_node(MEM_PCT), ref="D", table=True),
       tgt(by_node(DISK_PCT), ref="E", table=True),
       tgt(by_node(LOAD), ref="F", table=True),
       tgt(by_node(CORES), ref="G", table=True),
       tgt(by_node(f"node_memory_MemTotal_bytes{{{NODE}}}"), ref="H", table=True),
       tgt(by_node(DISK_FREE), ref="I", table=True),
       tgt(by_node(UPTIME), ref="J", table=True)],
      0, y, 24, 6,
      desc="Each server's health at a glance. Status comes from node-exporter. CPU, memory and disk bars turn orange above 70% and red above 85%. "
           "Load per core: 1.0 means the CPUs are exactly fully busy; above 1 work is queuing.",
      rename={"node": "Machine", "role": "Role", "Value #A": "Status", "Value #C": "CPU", "Value #D": "Memory",
              "Value #E": "Disk (/)", "Value #F": "Load per core", "Value #G": "CPU cores",
              "Value #H": "RAM total", "Value #I": "Disk free", "Value #J": "Up for"},
      order={"node": 0, "role": 1, "Value #A": 2, "Value #C": 3, "Value #D": 4, "Value #E": 5, "Value #F": 6,
             "Value #G": 7, "Value #H": 8, "Value #I": 9, "Value #J": 10},
      hide=["Value #B"],
      columns={"Status": {"mappings": UP_DOWN, "custom.cellOptions": {"type": "color-background", "mode": "basic"}},
               "CPU": pct_cell, "Memory": pct_cell, "Disk (/)": pct_cell,
               "Load per core": {"decimals": 2, "thresholds": {"mode": "absolute", "steps": [
                   {"color": GREEN, "value": None}, {"color": ORANGE, "value": 0.8}, {"color": RED, "value": 1.5}]},
                   "custom.cellOptions": {"type": "color-text"}},
               "RAM total": {"unit": "bytes", "decimals": 1}, "Disk free": {"unit": "bytes", "decimals": 1},
               "Up for": {"unit": "dtdurations"}},
      sort=[{"displayName": "Machine", "desc": False}], no_value="No machines reporting")
y += 6

ts("CPU usage per machine", [tgt(by_node(CPU_PCT), "{{node}}")], "percent", 0, y, steps=PCT_STEPS, maxv=100,
   desc="Processor load over time. Dashed lines = 70% and 85% warning levels.")
ts("Memory usage per machine", [tgt(by_node(MEM_PCT), "{{node}}")], "percent", 8, y, steps=PCT_STEPS, maxv=100,
   desc="RAM in use over time. A line that only ever goes up can mean a memory leak.")
ts("Disk usage per machine (/)", [tgt(by_node(DISK_PCT), "{{node}}")], "percent", 16, y, steps=PCT_STEPS, maxv=100,
   desc="Main disk fill level over time. A steady climb tells you when it will be full.")
y += 7
ts("Network traffic per machine",
   [tgt(by_node(f'sum by (instance) (rate(node_network_receive_bytes_total{{{NIC}}}[$__rate_interval]))'), "{{node}} in", "A"),
    tgt(by_node(f'sum by (instance) (rate(node_network_transmit_bytes_total{{{NIC}}}[$__rate_interval]))'), "{{node}} out", "B")],
   "Bps", 0, y, w=12, desc="Data received (in) and sent (out) by each server's network card. Container-internal interfaces are excluded.")
ts("Disk activity per machine",
   [tgt(by_node(f'sum by (instance) (rate(node_disk_read_bytes_total{{{NODE}}}[$__rate_interval]))'), "{{node}} read", "A"),
    tgt(by_node(f'sum by (instance) (rate(node_disk_written_bytes_total{{{NODE}}}[$__rate_interval]))'), "{{node}} write", "B")],
   "Bps", 12, y, w=12, desc="How much data each server reads from and writes to its disks.")
y += 7

# ================================================================ 2. KUBERNETES
row("2. Kubernetes cluster", y)
y += 1
stat("Nodes ready",
     'sum(kube_node_status_condition{condition="Ready", status="true"}) / count(kube_node_info)', "percentunit", 0, y,
     steps=[{"color": RED, "value": None}, {"color": ORANGE, "value": 0.5}, {"color": GREEN, "value": 1}], decimals=0,
     desc="Share of servers that Kubernetes can place containers on. Should be 100%.")
stat("Pods running", 'sum(kube_pod_status_phase{phase="Running"})', "none", 4, y, steps=INFO,
     desc="Pods (groups of containers) currently running across the whole cluster.")
stat("Pods with problems",
     '(sum(kube_pod_status_phase{phase=~"Pending|Failed|Unknown"}) or vector(0))'
     ' + (count(kube_pod_container_status_waiting_reason{reason=~"CrashLoopBackOff|ImagePullBackOff|ErrImagePull|CreateContainerConfigError|CreateContainerError"} == 1) or vector(0))',
     "none", 8, y, steps=ZERO_GOOD,
     desc="Pods that cannot start, keep crashing, or are stuck. Should be 0. See the 'Pods that need attention' table below for names.")
stat("Deployments not fully up",
     'count(kube_deployment_status_replicas_available != kube_deployment_spec_replicas) or vector(0)', "none", 12, y,
     steps=ZERO_GOOD_WARN, desc="Applications running fewer copies than they should. Should be 0.")
stat("Container restarts (last 1 h)", 'round(sum(increase(kube_pod_container_status_restarts_total[1h]))) or vector(0)',
     "none", 16, y, steps=[{"color": GREEN, "value": None}, {"color": ORANGE, "value": 1}, {"color": RED, "value": 10}],
     desc="How many times containers crashed and were restarted in the last hour. Should be 0 or close to it.")
stat("Alerts firing (whole cluster)",
     'count(ALERTS{alertstate="firing", alertname!~"Watchdog|InfoInhibitor"}) or vector(0)', "none", 20, y,
     steps=ZERO_GOOD_WARN, desc="Prometheus alerts currently active. Watchdog (an always-on test alert) is not counted. Details: Alertmanager.")
y += 4

stat("Control-plane components (the 'brain' of Kubernetes)",
     [tgt('max(up{job="apiserver"})', "API server", "A", instant=True),
      tgt('max(up{job="kube-etcd"})', "etcd (database)", "B", instant=True),
      tgt('max(up{job="kube-scheduler"})', "Scheduler", "C", instant=True),
      tgt('max(up{job="kube-controller-manager"})', "Controller manager", "D", instant=True),
      tgt('max(up{job="coredns"})', "CoreDNS", "E", instant=True),
      tgt('min(up{job="kubelet", metrics_path="/metrics"})', "Kubelets (all nodes)", "F", instant=True)],
     "none", 0, y, w=12, h=5, steps=UP_STEPS, mappings=UP_DOWN, text_mode="value_and_name",
     desc="API server: receives every command. etcd: stores the cluster state. Scheduler: decides where pods run. "
          "Controller manager: keeps the desired number of pods. CoreDNS: name lookups between services. Kubelet: the agent on each server. All should be UP.")
gauge("Cluster CPU in use", f'sum(rate(container_cpu_usage_seconds_total{{{CTR}}}[$__rate_interval])) / sum(kube_node_status_allocatable{{resource="cpu"}})',
      12, y, desc="CPU actually used by all containers, out of the total the cluster can give them.")
gauge("Cluster memory in use", f'sum(container_memory_working_set_bytes{{{CTR}}}) / sum(kube_node_status_allocatable{{resource="memory"}})',
      15, y, desc="Memory actually used by all containers, out of the total the cluster can give them.")
gauge("CPU reserved by pods", 'sum(kube_pod_container_resource_requests{resource="cpu"}) / sum(kube_node_status_allocatable{resource="cpu"})',
      18, y, desc="CPU that pods have booked in advance (requests). Near 100% means new pods cannot be scheduled.")
gauge("Memory reserved by pods", 'sum(kube_pod_container_resource_requests{resource="memory"}) / sum(kube_node_status_allocatable{resource="memory"})',
      21, y, desc="Memory that pods have booked in advance (requests). Near 100% means new pods cannot be scheduled.")
y += 5

table("Pods that need attention",
      [tgt('sum by (namespace, pod, reason) (kube_pod_container_status_waiting_reason{reason=~"CrashLoopBackOff|ImagePullBackOff|ErrImagePull|CreateContainerConfigError|CreateContainerError"} == 1)'
           ' or sum by (namespace, pod, reason) (label_replace(kube_pod_status_phase{phase=~"Pending|Failed|Unknown"} == 1, "reason", "$1", "phase", "(.*)"))',
           ref="A", table=True)],
      0, y, 12, 8,
      desc="Pods that are crashing, cannot download their image, or are stuck. CrashLoopBackOff = the container keeps crashing; "
           "ImagePullBackOff = image cannot be downloaded; Pending = waiting for a server with free resources.",
      rename={"namespace": "Namespace", "pod": "Pod", "reason": "Problem"}, order={"namespace": 0, "pod": 1, "reason": 2},
      hide=["Value"], columns={"Problem": {"custom.cellOptions": {"type": "color-text"}, "color": {"mode": "fixed", "fixedColor": RED}}},
      sort=[{"displayName": "Namespace", "desc": False}])
table("Restarts in the last hour",
      [tgt('sort_desc(round(sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[1h]))) > 0)', ref="A", table=True)],
      12, y, 12, 8, desc="Pods whose containers restarted in the last hour, most restarts first.",
      rename={"namespace": "Namespace", "pod": "Pod", "Value": "Restarts"}, order={"namespace": 0, "pod": 1, "Value": 2},
      columns={"Restarts": {"thresholds": {"mode": "absolute", "steps": [{"color": ORANGE, "value": None}, {"color": RED, "value": 5}]},
                            "custom.cellOptions": {"type": "color-background", "mode": "basic"}}},
      sort=[{"displayName": "Restarts", "desc": True}], no_value="No restarts in the last hour")
y += 8

bargauge("CPU used per namespace", f'sort_desc(sum by (namespace) (rate(container_cpu_usage_seconds_total{{{CTR}}}[5m])))',
         "{{namespace}}", "cores", 0, y, desc="Which group of applications (namespace) uses the most processor time. 1 = one full CPU core.")
bargauge("Memory used per namespace", f'sort_desc(sum by (namespace) (container_memory_working_set_bytes{{{CTR}}}))',
         "{{namespace}}", "bytes", 12, y, desc="Which group of applications (namespace) uses the most memory.")
y += 7

# ================================================================ 3. APPLICATION
row(f"3. Application: reservation app ({APP_NS})", y)
y += 1


def deploy_up(name):
    return f'clamp_max(sum(kube_deployment_status_replicas_available{{{NS}, deployment="{name}"}}), 1) or vector(0)'


stat("Website (frontend)", deploy_up("frontend"), "none", 0, y, steps=UP_STEPS, mappings=UP_DOWN,
     desc="UP when at least one copy of the website (nginx + React) is running.")
stat("API (backend)", deploy_up("backend"), "none", 4, y, steps=UP_STEPS, mappings=UP_DOWN,
     desc="UP when at least one copy of the Node.js backend is running and passing its health check.")
stat("Database (MongoDB)",
     f'(max(mongodb_up{{{NS}}}) * min(mongodb_connection_up{{{NS}}})) or vector(0)', "none", 8, y,
     steps=UP_STEPS, mappings=UP_DOWN,
     desc="UP only when MongoDB is running AND every backend copy is connected to it.")
stat("Requests per second", f'sum(rate({REQ}[$__rate_interval])) or vector(0)', "reqps", 12, y, steps=INFO, decimals=1,
     desc="How many requests the backend is handling each second (page loads and bookings).")
stat("Error rate (server errors)", ERR_5XX, "percentunit", 16, y, decimals=1,
     steps=[{"color": GREEN, "value": None}, {"color": ORANGE, "value": 0.01}, {"color": RED, "value": 0.05}],
     desc="Share of requests that failed because of a server problem (HTTP 5xx). Should be close to 0%. Alert at 5%.")
stat("Response time (95% of requests)",
     f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{{NS}}}[$__rate_interval])))', "s", 20, y,
     steps=[{"color": GREEN, "value": None}, {"color": ORANGE, "value": 0.25}, {"color": RED, "value": 0.5}],
     desc="95 out of 100 requests are answered faster than this. Under 0.25 s feels instant to users. Alert at 0.5 s.")
y += 4
stat("Bookings saved (last 1 h)", f'round(sum(increase(reservations_created_total{{{NS}}}[1h]))) or vector(0)', "none", 0, y,
     steps=INFO, desc="Table reservations successfully saved to the database in the last hour.")
stat("Bookings rejected (last 1 h)", f'round(sum(increase(reservations_rejected_total{{{NS}}}[1h]))) or vector(0)', "none", 4, y,
     steps=INFO, desc="Booking forms rejected because they were incomplete or invalid (user input errors, not system errors).")
stat("Backend copies ready",
     f'sum(kube_deployment_status_replicas_available{{{NS}, deployment="backend"}}) / sum(kube_deployment_spec_replicas{{{NS}, deployment="backend"}})',
     "percentunit", 8, y, decimals=0,
     steps=[{"color": RED, "value": None}, {"color": ORANGE, "value": 0.5}, {"color": GREEN, "value": 1}],
     desc="Share of the backend copies that are running and healthy. 100% = full capacity.")
stat("App restarts (last 1 h)", f'round(sum(increase(kube_pod_container_status_restarts_total{{{NS}}}[1h]))) or vector(0)', "none", 12, y,
     steps=[{"color": GREEN, "value": None}, {"color": ORANGE, "value": 1}, {"color": RED, "value": 5}],
     desc="How many times the app's containers crashed and restarted in the last hour.")
stat("App alerts firing", f'count(ALERTS{{alertstate="firing", {NS}}}) or vector(0)', "none", 16, y, steps=ZERO_GOOD,
     desc="Alerts currently active for this application (app down, high errors, slow responses, database down).")
stat("Average response time",
     f'sum(rate(http_request_duration_seconds_sum{{{NS}}}[$__rate_interval])) / sum(rate({REQ}[$__rate_interval]))', "s", 20, y,
     steps=[{"color": GREEN, "value": None}, {"color": ORANGE, "value": 0.25}, {"color": RED, "value": 0.5}],
     desc="Average time the backend takes to answer one request.")
y += 4

ts("Requests per second by result",
   [tgt(f'sum by (status_code) (rate({REQ}[$__rate_interval]))', "HTTP {{status_code}}")], "reqps", 0, y, stack=True,
   desc="2xx = success, 4xx = the user sent something wrong (e.g. rejected booking), 5xx = server error.")
ts("Response time",
   [tgt(f'histogram_quantile({q}, sum by (le) (rate(http_request_duration_seconds_bucket{{{NS}}}[$__rate_interval])))', label, ref)
    for q, label, ref in ((0.5, "typical (50%)", "A"), (0.95, "slow (95%)", "B"), (0.99, "slowest (99%)", "C"))],
   "s", 8, y, steps=[{"color": GREEN, "value": None}, {"color": RED, "value": 0.5}],
   desc="How long users wait. 'typical' = half of requests are faster; 'slow' = 95% are faster. Dashed line = 0.5 s alert level.")
ts("Errors per second",
   [tgt(f'sum(rate(http_request_duration_seconds_count{{{NS}, status_code=~"5.."}}[$__rate_interval])) or vector(0)', "server errors (5xx)", "A"),
    tgt(f'sum(rate(http_request_duration_seconds_count{{{NS}, status_code=~"4.."}}[$__rate_interval])) or vector(0)', "rejected requests (4xx)", "B")],
   "reqps", 16, y, desc="Server errors (5xx) are our problem. Rejected requests (4xx) are mostly invalid booking forms.")
y += 7
ts("App CPU per pod", [tgt(f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{NS}, {CTR}}}[$__rate_interval]))', "{{pod}}")],
   "cores", 0, y, w=12, desc="Processor time used by each part of the app. A Node.js backend copy tops out at about 1 core.")
ts("App memory per pod", [tgt(f'sum by (pod) (container_memory_working_set_bytes{{{NS}, {CTR}}})', "{{pod}}")],
   "bytes", 12, y, w=12, desc="Memory used by each part of the app. The backend is stopped and restarted if it passes 256 MiB.")
y += 7

dash = {
    "uid": "savwipl-poc-overview",
    "title": "SAVWIPL POC: Overview (Machines · Kubernetes · Application)",
    "description": "One-page health view in three sections: machines (VMs), Kubernetes cluster, and the reservation application.",
    "tags": ["savwipl-poc", "overview"],
    "editable": True, "graphTooltip": 1, "schemaVersion": 41, "version": 1,
    "time": {"from": "now-1h", "to": "now"}, "refresh": "30s", "timezone": "browser",
    "links": [{"title": "Application details", "type": "link", "icon": "dashboard", "targetBlank": False,
               "url": "/d/savwipl-poc-reservation-app"}],
    "annotations": {"list": [{"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"}, "enable": True,
                              "hide": True, "iconColor": "rgba(0, 211, 255, 1)", "name": "Annotations & Alerts",
                              "type": "dashboard"}]},
    "templating": {"list": [{"name": "datasource", "label": "Data source", "type": "datasource", "query": "prometheus",
                             "current": {"text": "Prometheus", "value": "prometheus"}, "hide": 0}]},
    "panels": panels,
}

with open(sys.argv[1], "w") as f:
    json.dump(dash, f, indent=1)
if len(sys.argv) > 2:
    rules = [{"record": f"q:{i}", "expr": q.replace("$__rate_interval", "2m")} for i, q in enumerate(queries)]
    with open(sys.argv[2], "w") as f:
        json.dump({"groups": [{"name": "dashboard-queries", "rules": rules}]}, f)
print(f"{len(panels)} panels, {len(queries)} queries")
