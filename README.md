# Kubernetes + Prometheus/Grafana POC — Ansible only

Builds the POC from the SAVWIPL proposal on **any 3 Ubuntu VMs** (in-house lab
first, client VMs later). Ansible only, no cloud APIs: give Ansible the IPs and
it does the rest.

```
 your laptop ──SSH──► master  (control plane: kubeadm, etcd, API server)
  (Ansible)      ├──► worker1 (pods + PersistentVolumes on /opt/local-path-provisioner)
                 └──► worker2 (pods + PersistentVolumes on /opt/local-path-provisioner)
```

| Layer | What | Installed by |
|---|---|---|
| Container runtime | containerd (**not Docker**; `crictl ps` instead of `docker ps`) | `01-kubernetes.yml` |
| Kubernetes | kubeadm v1.35, 1 control plane + N workers | `01-kubernetes.yml` |
| Network (CNI) | Calico v3.32.1, metrics on :9091 | `01-kubernetes.yml` |
| Storage | local-path-provisioner v0.0.38 → default StorageClass `local-path` | `02-storage.yml` |
| Monitoring | kube-prometheus-stack chart 94.7.1 via Helm v3.22.2 (Prometheus, Alertmanager, Grafana, node-exporter, kube-state-metrics) | `03-monitoring.yml` |

| Apps | podinfo sample app, and a real Node.js + MongoDB reservation app, both exposing `/metrics` | `04-sample-app.yml`, `05-fullstack-app.yml` |
| Dashboards | 3-section overview (machines, Kubernetes, application) + one per app | `04`, `05`, `06-overview-dashboard.yml` |

Every version is pinned in `inventory/group_vars/all.yml`.

**Full documentation:** [docs/POC-END-TO-END.md](docs/POC-END-TO-END.md): architecture,
every step, test results, and the log of problems found and fixed.

---

## 1. What you need

**VMs** (Ubuntu 22.04 or newer; tested on 26.04; same network, static IPs, internet access):

| Node | Lab minimum | Proposal sizing (client) |
|---|---|---|
| master | 2 vCPU / 4 GB / 40 GB | 4 vCPU / 8 GB / 100 GB |
| worker × 2 | 2 vCPU / 8 GB / 40 GB (4 GB / 20 GB with `-e @inventory/lab-small-vms.yml`) | 8 vCPU / 16 GB / 100 GB + **100 GB data disk** |

A user that can SSH in with your key and `sudo` without a password.

**Your laptop (the Ansible controller):**

```bash
ansible --version                                   # ansible-core >= 2.15
ansible-galaxy collection install -r requirements.yml
python3 -c "import netaddr"                          # if missing: sudo apt install python3-netaddr
```

**Ports between the VMs** (open everything between them if you can; the full
list is for a strict client firewall):

| Port | Why |
|---|---|
| 6443 | Kubernetes API (workers → master) |
| 2379-2380 | etcd (master only) |
| 10250 | kubelet (master → all) |
| 10257, 10259, 2381, 10249 | control-plane / etcd / kube-proxy metrics (Prometheus) |
| 9100, 9091 | node-exporter, Calico metrics (Prometheus) |
| 179/tcp, IP-in-IP (protocol 4) | Calico BGP + pod traffic between nodes |
| 30000-32767 | NodePorts: Grafana 32000, Prometheus 30090, Alertmanager 30903, website 30400, podinfo 30898 (from your laptop) |

---

## 2. Configure

```bash
cd k8s-monitoring-ansible
cp inventory/hosts.ini.example inventory/hosts.ini
vi inventory/hosts.ini          # put your 3 VM IPs, SSH user and key
ansible all -m ping             # every node must answer "pong"
```

- **Data disk:** if a worker has a spare **empty** disk (check with `lsblk`),
  add `storage_data_disk=/dev/sdb` to that host's line. It gets formatted and
  mounted at `/opt/local-path-provisioner`. The playbook refuses to touch a disk
  that has partitions, another filesystem, or is mounted elsewhere. Without it,
  volumes go on the root disk (fine for the lab).
- **Several NICs on a VM:** add `node_ip=<the LAN IP>` for that host.
- **Network clash:** pods use `192.168.0.0/16` and services `10.96.0.0/12`.
  If the VMs (or the plant network) are in those ranges, change
  `pod_network_cidr` / `service_cidr` in `group_vars/all.yml` **before step 3**.
  The pre-flight check catches VM IPs inside them.

---

## 3. Build and test, one layer at a time

### Step 1: Kubernetes

```bash
ansible-playbook 01-kubernetes.yml
ansible-playbook verify-cluster.yml
```

`verify-cluster.yml` checks: [1] all nodes Ready, [2] all system pods Running,
[3] cluster DNS works, [4] a pod on worker2 reaches a pod on worker1 (Calico),
[5] storage (skipped until step 2).

By hand, on the master:

```bash
kubectl get nodes -o wide        # 3 nodes Ready: master = control-plane, others = worker
kubectl get pods -A              # calico-*, coredns, etcd, kube-* all Running
```

### Step 2: Storage

```bash
ansible-playbook 02-storage.yml
ansible-playbook verify-cluster.yml      # now [5] runs: PVC data survives a pod being deleted
kubectl get storageclass                 # local-path (default)
```

### Step 3: Prometheus + Grafana

```bash
ansible-playbook 03-monitoring.yml -e grafana_admin_password='ChooseAStrongOne'
ansible-playbook verify-monitoring.yml
```

`verify-monitoring.yml` checks that the PVCs are Bound, that Prometheus,
Alertmanager and Grafana are healthy, that **all 14 expected components are
scraped** (including etcd, the scheduler, the controller-manager, kube-proxy and
Calico, which `01-kubernetes.yml` prepared for) and that **no target is DOWN**.

Then open from your laptop (any node IP works):

- Grafana: `http://<node-ip>:32000` (user `admin`). Dashboards → *Kubernetes / Compute Resources*, *Node Exporter*, etc.
- Prometheus: `http://<node-ip>:30090` → Status → Targets
- Alertmanager: `http://<node-ip>:30903`

**Keeping the password out of the command line** (recommended for the client):

```bash
ansible-vault create secrets.yml          # encrypted file; put inside:
#   grafana_admin_password: "..."
ansible-playbook 03-monitoring.yml -e @secrets.yml --ask-vault-pass
```

### Step 4: Application monitoring (sample app + ServiceMonitor + dashboard)

```bash
ansible-playbook 03-monitoring.yml -e grafana_admin_password='...'   # once: enables Grafana dashboard folders
ansible-playbook 04-sample-app.yml
ansible-playbook verify-sample-app.yml -e grafana_admin_password='...'
```

How application monitoring works:

```
loadgen ──HTTP──► podinfo (2 pods) ──cache──► Redis (+ redis_exporter sidecar)
                     │ /metrics                     │ :9121/metrics
               ServiceMonitor "podinfo"      ServiceMonitor "redis"
                     └──────────────► Prometheus ◄──┘ ──► Grafana dashboard + alerts
```

1. **The app exposes metrics in Prometheus format.** [podinfo](https://github.com/stefanprodan/podinfo)
   serves `/metrics` with `http_requests_total` and `http_request_duration_seconds`
   (labels: `method`, `path`, `status`).
2. **A ServiceMonitor tells Prometheus to scrape it.** It selects the app's Service by
   label, then names the port and path. The Prometheus Operator turns that into scrape
   config; nobody edits `prometheus.yml`. Redis gets its own ServiceMonitor on the
   exporter port.
3. **A PrometheusRule adds the app alerts:** `AppDown`, `AppHighErrorRate` (> 5% 5xx),
   `AppHighLatency` (p95 > 500 ms), `AppDatabaseDown`.
4. **An application dashboard,** *Sample App (podinfo): Application Health*, appears in
   Grafana's **SAVWIPL POC** folder. It's a ConfigMap labelled `grafana_dashboard: "1"`
   and has four sections: at a glance; traffic and errors; latency; pods; Redis.

The same pattern applies to any application: expose `/metrics`, label its Service, and
add a ServiceMonitor.

App UI: `http://<node-ip>:30898`.

**Making things go wrong for the demo** (run on the master):

| Make it... | Command | Expected |
|---|---|---|
| Return errors | `kubectl -n sample-app set env deploy/loadgen ERROR_PERCENT=20` | Error panel climbs; `AppHighErrorRate` after ~5 min |
| Respond slowly | `kubectl -n sample-app set env deploy/loadgen SLOW_PERCENT=30` | p95 ~1 s; `AppHighLatency` after ~10 min |
| Back to normal | `kubectl -n sample-app set env deploy/loadgen ERROR_PERCENT=0 SLOW_PERCENT=0` | Alerts resolve |
| Go down | `kubectl -n sample-app scale deploy/podinfo --replicas=0` | Availability 0%; `AppDown` after ~2 min |
| Lose its database | `kubectl -n sample-app scale deploy/redis --replicas=0` | Redis DOWN; `AppDatabaseDown` after ~2 min |
| Crash a pod | `kubectl -n sample-app exec deploy/loadgen -- curl -s http://podinfo:9898/panic` | Restart count rises |

Restore with `--replicas=2` for podinfo and `--replicas=1` for Redis, or re-run
`04-sample-app.yml`.

### Step 5: A real application (Node.js + MongoDB reservation app)

```bash
ansible-playbook 05-fullstack-app.yml
```

Deploys [FullStack-Application](https://github.com/pratikraundale12/FullStack-Application)
with `/metrics` added via prom-client, MongoDB with an exporter, ServiceMonitors,
5 alert rules and the *Reservation App: Application Health* dashboard. Website:
`http://<node-ip>:30400`. Details and demo commands:
[docs/POC-END-TO-END.md](docs/POC-END-TO-END.md) sections 9 and 15.

### Step 6: The overview dashboard

```bash
ansible-playbook 06-overview-dashboard.yml
ansible-playbook verify-dashboards.yml     # runs every query of every custom dashboard
```

One page in three sections: **1. Machines (VMs)**, **2. Kubernetes cluster**,
**3. Application**. It's generated by `tools/gen_poc_overview_dashboard.py`;
edit that, regenerate the JSON, and re-run step 6.

### All at once (after each step has passed on its own)

```bash
ansible-playbook site.yml -e grafana_admin_password='...'
# small 4 GB lab VMs:
ansible-playbook site.yml -e @inventory/lab-small-vms.yml -e grafana_admin_password='...'
```

Every playbook is safe to re-run (tested): nodes already joined are skipped,
Calico is only re-applied on a version change, Helm only runs again when the
chart version or values change, and Grafana only restarts when its password changes.

---

## 4. Start over from zero

To prove it works on fresh VMs without re-creating them:

```bash
ansible-playbook reset.yml -e confirm_reset=yes                     # keeps volume data
ansible-playbook reset.yml -e confirm_reset=yes -e wipe_volumes=yes # also deletes volume data
ansible-playbook site.yml -e grafana_admin_password='...'
```

---

## 5. Design notes

**Why kubeadm config binds metrics to 0.0.0.0.** By default kubeadm listens on
127.0.0.1 for etcd/scheduler/controller-manager metrics, and kube-proxy does
the same. Prometheus runs in a pod and can't reach those, so the control-plane
targets show DOWN. Changing it after `kubeadm init` means editing static-pod
manifests by hand, so it's set at init time. See
`roles/master/templates/kubeadm-config.yaml.j2`.

**Storage: local-path, and its limits.** Each PVC is a directory on the node
where its pod first runs, and the PV is pinned to that node. It's simple, needs
nothing extra, and fits a time-boxed POC. The trade-offs:
- There is **no replication**. If a worker's disk dies, the volumes on it are lost.
- A pod with a volume can't move to another node. If that node is down, the pod stays Pending.
- Sizes in PVCs are not enforced as quotas.

For production, look at Longhorn (replicated block storage) or an NFS/Ceph
provisioner. This is listed out of scope in the proposal.

**Control-plane taint stays on.** Normal pods run only on the workers. Set
`untaint_master: true` to also use the master (then the master also gets the
volume directory prepared).

**Secrets.** The kubeadm join token is created fresh each run, valid for 1
hour, and hidden from output. The Grafana password goes into a Kubernetes
Secret over stdin; it's never written to the values file. Set
`hide_secrets: false` temporarily to debug a failing join.

---

## 6. Troubleshooting

| Symptom | Look at |
|---|---|
| Pre-flight fails | The message says exactly what. Usually RAM, OS, or `node_ip`. |
| Nodes stay `NotReady` | `kubectl -n kube-system get pods -l k8s-app=calico-node -o wide`; check that VMs allow IP-in-IP / port 179 between them |
| Worker join fails | Re-run with `-e hide_secrets=false`; check that the worker reaches `master:6443` |
| PVC stuck `Pending` | Normal until a pod uses it (`WaitForFirstConsumer`). If a pod is waiting too: `kubectl -n local-path-storage logs deploy/local-path-provisioner` |
| Helm step times out | `kubectl -n monitoring get pods,pvc` and `kubectl -n monitoring describe pod <pod>` |
| Target DOWN/MISSING in Prometheus | Firewall between nodes (port table above); new targets need ~1 min |
| Dashboard panel "No data" | `ansible-playbook verify-dashboards.yml` names the panel |

---

## 7. Next phases (not built yet)

1. Alert receivers: e-mail (SMTP relay) / MS Teams webhook in Alertmanager.
2. Blackbox exporter: website reachability, response time and SSL expiry from outside.
3. Client delivery: offline package/image bundle if the plant VMs have no internet.
4. The client's own application: `/metrics`, ServiceMonitor and dashboard, like step 5.
