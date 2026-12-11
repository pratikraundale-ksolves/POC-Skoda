# Prometheus Monitoring POC on Kubernetes: End-to-End Document

| | |
|---|---|
| **Client** | Skoda Auto Volkswagen India Private Limited (SAVWIPL), Pune plant |
| **Prepared by** | Ksolves DevOps team |
| **Status** | In-house build tested on AWS; client rollout not started |
| **Last updated** | 2026-12-11 |
| **Repository** | `k8s-monitoring-ansible` (this repo) |

This document describes the whole POC: what it is, how it's built, how to run it,
how it was tested, and every problem found along the way and how it was fixed.
It is written so that someone new to Kubernetes and Prometheus can follow it.
It is updated whenever the code changes; section 13 lists every fix.

---

## Contents

1. [Goal and scope](#1-goal-and-scope)
2. [Architecture](#2-architecture)
3. [Components and versions](#3-components-and-versions)
4. [Repository layout](#4-repository-layout)
5. [Prerequisites](#5-prerequisites)
6. [Deployment, step by step](#6-deployment-step-by-step)
7. [Storage layer](#7-storage-layer)
8. [Monitoring stack](#8-monitoring-stack)
9. [Application monitoring](#9-application-monitoring)
10. [Grafana dashboards](#10-grafana-dashboards)
11. [Alerts](#11-alerts)
12. [Testing and results](#12-testing-and-results)
13. [Problems found and fixed](#13-problems-found-and-fixed)
14. [Known limitations and open items](#14-known-limitations-and-open-items)
15. [Operations guide](#15-operations-guide)
16. [Moving to the client environment](#16-moving-to-the-client-environment)
17. [Glossary](#17-glossary)
18. [Appendix A: Ansible reference](#appendix-a-ansible-reference)
19. [Appendix B: Monitoring how-to and reference](#appendix-b-monitoring-how-to-and-reference)

---

## 1. Goal and scope

SAVWIPL wants to evaluate **Prometheus + Grafana** as the monitoring solution for
applications on Kubernetes. The POC proves three monitoring scenarios on a
3-VM Kubernetes cluster:

| Scenario | Question it answers |
|---|---|
| **System / machines** | Are the servers alive, and do they have enough CPU, memory and disk? |
| **Kubernetes cluster** | Is the platform that runs the containers healthy? |
| **Application** | Is the application working for its users (traffic, errors, speed, database)? |

**Approach:** build and test in-house first, then repeat on the client's VMs with
the same Ansible code. Everything is installed by **Ansible only** (no cloud
APIs), so it works on any 3 Ubuntu VMs: AWS, Proxmox, or the plant.

**In scope:** 1-master + 2-worker Kubernetes cluster, storage layer, Prometheus,
Grafana, Alertmanager, a sample app and a real Node.js app with metrics, custom
dashboards, alert rules, automated verification.

**Out of scope (per the proposal):** production rollout, high availability,
long-term metric storage, logs/tracing, OT/PLC systems.

---

## 2. Architecture

```
                         ┌────────────── your laptop (Ansible controller) ──────────────┐
                         │ ansible-playbook site.yml   ─── SSH ───►  all 3 VMs          │
                         └───────────────────────────────────────────────────────────────┘

 ┌──────────── master (control plane) ───────────┐
 │ API server · etcd · scheduler · controller-mgr │      Kubernetes v1.35 (kubeadm)
 │ CoreDNS · Calico · node-exporter               │      containerd · Calico CNI
 └────────────────────────────────────────────────┘
 ┌──────────── worker1 ──────────────┐ ┌──────────── worker2 ──────────────┐
 │ Prometheus · Grafana · Alertmgr   │ │ apps: reservation app, podinfo    │
 │ apps · node-exporter · Calico     │ │ MongoDB · Redis · node-exporter   │
 │ local-path volumes                │ │ local-path volumes                │
 └───────────────────────────────────┘ └───────────────────────────────────┘
   (pods are placed by Kubernetes; the split above is only an example)

 Data flow:
   node-exporter ─┐
   kube-state-metrics ─┤
   kubelet / control plane ─┼──► Prometheus ──► Grafana dashboards (port 32000)
   app /metrics (ServiceMonitor) ─┤        └──► alert rules ──► Alertmanager (port 30903)
   MongoDB / Redis exporters ─┘
```

**How metrics reach a dashboard** (the key idea of the POC):

1. Every component publishes its numbers on an HTTP page called `/metrics`.
2. A **ServiceMonitor** (a small Kubernetes object) tells Prometheus which pages to read.
3. Prometheus reads them every 15–30 s and stores them for 15 days.
4. **Grafana** asks Prometheus questions (PromQL queries) and draws the answers.
5. **Alert rules** are questions checked continuously; when one is true for long
   enough, Alertmanager sends a notification.

---

## 3. Components and versions

All versions are pinned in `inventory/group_vars/all.yml`, so every build is identical.

| Layer | Component | Version | Installed by |
|---|---|---|---|
| OS | Ubuntu | 22.04 / 24.04 / 26.04 (tested on 26.04.1) | given |
| Container runtime | containerd (**not Docker**) | from Docker's apt repo (2.4.x) | `01-kubernetes.yml` |
| Kubernetes | kubeadm, kubelet, kubectl | v1.35 (tested v1.35.12) | `01-kubernetes.yml` |
| Pod network | Calico | v3.32.1 | `01-kubernetes.yml` |
| Storage | local-path-provisioner | v0.0.38 | `02-storage.yml` |
| Package manager | Helm | v3.22.2 | `03-monitoring.yml` |
| Monitoring | kube-prometheus-stack chart (Prometheus, Grafana, Alertmanager, node-exporter, kube-state-metrics, Prometheus Operator) | 94.7.1 | `03-monitoring.yml` |
| Sample app | podinfo + Redis + redis_exporter | 7.0.0 / 8.12.1 / v1.99.0 | `04-sample-app.yml` |
| Real app | FullStack-Application (React + Node/Express + MongoDB) + mongodb_exporter | repo commit `3cc093e`, Node 22.24, MongoDB 7.0.50, exporter 0.55.0 | `05-fullstack-app.yml` |
| Load testing | k6 | 1.8.3 | `stress-test.yaml` (manual) |

---

## 4. Repository layout

```
k8s-monitoring-ansible/
├── site.yml                     # runs steps 01 → 06 in order
├── 01-kubernetes.yml            # pre-flight checks, containerd, kubeadm, Calico, join workers
├── 02-storage.yml               # data disk (optional) + local-path StorageClass
├── 03-monitoring.yml            # Helm + kube-prometheus-stack
├── 04-sample-app.yml            # podinfo + Redis + load generator + dashboard + alerts
├── 05-fullstack-app.yml         # reservation app + MongoDB + /metrics + dashboard + alerts
├── 06-overview-dashboard.yml    # the 3-section overview dashboard
├── verify-cluster.yml           # tests: nodes, pods, DNS, cross-node network, storage
├── verify-monitoring.yml        # tests: PVCs, health, every expected scrape job UP
├── verify-sample-app.yml        # tests: podinfo/Redis scraped, traffic, rules, dashboard
├── verify-dashboards.yml        # tests: every query of every custom dashboard returns data
├── reset.yml                    # wipes Kubernetes from all nodes (asks for confirmation)
├── requirements.yml             # Ansible collections needed on the laptop
├── ansible.cfg · .ansible-lint · .gitignore
├── inventory/
│   ├── hosts.ini.example        # copy to hosts.ini and put your VM IPs in it
│   ├── ec2-poc.ini.example      # for adding steps 05/06 to an existing cluster
│   ├── lab-small-vms.yml        # settings profile for 4 GB lab VMs
│   └── group_vars/all.yml       # every setting and version
├── roles/
│   ├── preflight/               # refuses to start on wrong OS, low RAM, IP clashes...
│   ├── common/                  # swap off, kernel modules, sysctl, containerd
│   ├── kubernetes/              # kubelet/kubeadm/kubectl packages
│   ├── master/                  # kubeadm init (metrics exposed), Calico, join token
│   ├── worker/                  # kubeadm join
│   ├── storage_node/            # format + mount an optional data disk (safely)
│   ├── local_path/              # local-path-provisioner as default StorageClass
│   ├── monitoring/              # Helm, Grafana secret, chart values, Calico scraping
│   ├── sample_app/              # podinfo demo app
│   ├── fullstack_app/           # reservation app (code changes in files/backend-overlay)
│   └── poc_overview_dashboard/  # overview dashboard ConfigMap
├── tools/gen_poc_overview_dashboard.py   # builds the overview dashboard JSON
└── docs/
    ├── POC-END-TO-END.md        # this document (also as POC-END-TO-END.docx)
    └── Kubernetes_Alerting_Common_Scenarios_Prometheus_POC.docx   # alerts explained by scenario
```

---

## 5. Prerequisites

### 5.1 VMs

| Node | Lab minimum (tested) | Proposal sizing (client) |
|---|---|---|
| master | 2 vCPU / 4 GB RAM / 20 GB disk | 4 vCPU / 8 GB / 100 GB |
| worker × 2 | 2 vCPU / 4 GB RAM / 20 GB disk **with `lab-small-vms.yml`** | 8 vCPU / 16 GB / 100 GB + 100 GB data disk |

- Ubuntu 22.04 or newer, same network, internet access (or an offline mirror, see section 16).
- One user that can SSH in with a key and run `sudo` without a password.
- With 4 GB workers, pass `-e @inventory/lab-small-vms.yml`. It lowers the pre-flight
  RAM check and shrinks Prometheus's disk to fit a 20 GB disk. Do **not** use it at the client.

### 5.2 Network

Open everything between the 3 VMs if possible. For a strict firewall:

| Port | Purpose |
|---|---|
| 6443/tcp | Kubernetes API (workers → master) |
| 2379-2380/tcp | etcd (master only) |
| 10250/tcp | kubelet (master → all nodes) |
| 10257, 10259, 2381, 10249/tcp | control-plane, etcd and kube-proxy metrics (Prometheus) |
| 9100, 9091/tcp | node-exporter, Calico metrics (Prometheus) |
| 179/tcp + IP protocol 4 (IP-in-IP) | Calico routing and pod traffic between nodes |
| 30000-32767/tcp | NodePorts: Grafana 32000, Prometheus 30090, Alertmanager 30903, website 30400, podinfo 30898 (from users' machines) |
| 22/tcp | SSH from the Ansible laptop |

### 5.3 Ansible laptop

```bash
ansible --version                                   # ansible-core 2.15 or newer
ansible-galaxy collection install -r requirements.yml
python3 -c "import netaddr"                          # if missing: sudo apt install python3-netaddr
```

---

## 6. Deployment, step by step

### 6.1 Configure

```bash
git clone <repo-url> && cd k8s-monitoring-ansible
cp inventory/hosts.ini.example inventory/hosts.ini
vi inventory/hosts.ini        # VM IPs, SSH user, key; node_ip=<private IP> if the VM has several
ansible all -m ping           # every VM must answer
```

`hosts.ini` is in `.gitignore`: real IPs are never committed.

### 6.2 Run

Each step can be run and checked on its own (recommended the first time):

| Step | Command | Check | What it does |
|---|---|---|---|
| 1 | `ansible-playbook 01-kubernetes.yml` | `ansible-playbook verify-cluster.yml` | Pre-flight checks; swap off, kernel settings; containerd; kubeadm init with metrics exposed; Calico; workers join |
| 2 | `ansible-playbook 02-storage.yml` | `verify-cluster.yml` (storage test now runs) | Optional data disk; local-path default StorageClass |
| 3 | `ansible-playbook 03-monitoring.yml -e grafana_admin_password='...'` | `ansible-playbook verify-monitoring.yml` | Helm; Prometheus/Grafana/Alertmanager on persistent volumes; NodePorts; Calico metrics |
| 4 | `ansible-playbook 04-sample-app.yml` | `ansible-playbook verify-sample-app.yml -e grafana_admin_password='...'` | podinfo + Redis + load generator + ServiceMonitors + alerts + dashboard |
| 5 | `ansible-playbook 05-fullstack-app.yml` | `ansible-playbook verify-dashboards.yml` | Reservation app + MongoDB + /metrics + dashboard + alerts |
| 6 | `ansible-playbook 06-overview-dashboard.yml` | `ansible-playbook verify-dashboards.yml` | The 3-section overview dashboard |

Or everything at once:

```bash
ansible-playbook site.yml -e grafana_admin_password='...'                  # client-sized VMs
ansible-playbook site.yml -e @inventory/lab-small-vms.yml -e grafana_admin_password='...'   # 4 GB lab VMs
```

Then run all four `verify-*.yml` playbooks.

**Keeping the password off the command line** (recommended at the client):

```bash
ansible-vault create secrets.yml        # inside: grafana_admin_password: "..."
ansible-playbook site.yml -e @secrets.yml --ask-vault-pass
```

### 6.3 What the pre-flight check refuses

The first play stops **before changing anything** if: there isn't exactly 1 master
and at least 1 worker; the OS is not Ubuntu 22.04+; CPU or RAM is too low;
`node_ip` is not an address of that VM; two VMs share a machine ID (cloned VMs);
or a VM's IP falls inside the pod (`192.168.0.0/16`) or service (`10.96.0.0/12`)
network. Each failure message says what to fix.

### 6.4 Re-running

Every playbook is safe to run again. Joined nodes are skipped, Calico is only
re-applied when its version changes, Helm only runs when the chart version or
values change, and Grafana only restarts when its password really changes.
This was tested; see section 12.

---

## 7. Storage layer

**What:** local-path-provisioner, set as the **default StorageClass** `local-path`.
When an app asks for a volume (a PVC), a directory is created on the node where the
pod runs, under `/opt/local-path-provisioner`.

**Optional data disk:** add `storage_data_disk=/dev/sdb` to a worker in `hosts.ini`.
The disk is formatted (ext4), mounted by UUID at `/opt/local-path-provisioner`, and
added to `/etc/fstab`. For safety, the playbook **refuses** a disk that has
partitions, another filesystem, or is mounted elsewhere.

**Who uses it:** Prometheus (metrics history), Grafana (settings), Alertmanager
(silences), MongoDB (bookings), Redis.

**Limits (fine for a POC, not for production):**
- No replication: if a worker's disk dies, its volumes are lost.
- A volume is tied to one node; if that node is down, the pod waits for it.
- Sizes are not enforced as quotas.

Production options: Longhorn, NFS, or Ceph (out of scope in the proposal).

---

## 8. Monitoring stack

Installed with Helm (`kube-prometheus-stack` 94.7.1). Settings in
`roles/monitoring/templates/kps-values.yaml.j2`.

| Item | Setting |
|---|---|
| Prometheus | NodePort **30090**, retention 15 days / 18 GB (lab profile: 7 days / 5 GB), 20 Gi volume (lab: 6 Gi), picks up **all** ServiceMonitors and rules in the cluster |
| Grafana | NodePort **32000**, user `admin`, password from a Kubernetes Secret (never in a file), 5 Gi volume, dashboards loaded from ConfigMaps by the sidecar, folder support on |
| Alertmanager | NodePort **30903**, 2 Gi volume |
| Control plane | kubeadm is configured so etcd, scheduler, controller-manager and kube-proxy metrics are reachable (they are hidden by default, which leaves those targets DOWN) |
| Calico | Felix metrics enabled on port 9091 and scraped |

**What gets monitored (expected scrape jobs, checked by `verify-monitoring.yml`):**
apiserver, kubelet, kube-etcd, kube-scheduler, kube-controller-manager, kube-proxy,
coredns, kube-state-metrics, node-exporter, calico-felix-metrics, Grafana, Prometheus,
Alertmanager, Prometheus Operator. Plus the app jobs added in steps 4–5.

---

## 9. Application monitoring

This is the pattern the POC proves, and the one to reuse for the client's applications:

```
 1. the app publishes /metrics   ──►  2. its Service has a label   ──►  3. a ServiceMonitor selects that label
                                                                              │
 6. Grafana dashboard  ◄── 5. Prometheus stores it  ◄── 4. the Operator configures the scrape
```

### 9.1 Sample app (step 4): podinfo

podinfo already publishes metrics. Deployed with Redis (with an exporter
sidecar) and a load generator that can inject errors and slowness for demos.

### 9.2 Real app (step 5): restaurant reservation app

The user's [FullStack-Application](https://github.com/pratikraundale12/FullStack-Application)
(React frontend, Node/Express backend, MongoDB). The GitHub repo is **not modified**:
pods clone it at a fixed commit and our changes are laid over it at start-up.
No image registry is needed. For production, build proper images in CI.

| Pod | Role |
|---|---|
| frontend | React site served by nginx (NodePort **30400**); `/api/` is passed to the backend |
| backend ×2 | Node/Express API, `/metrics` and `/healthz` added (NodePort 30401 for raw metrics) |
| mongodb | MongoDB 7.0 on a 2 Gi volume + mongodb_exporter sidecar |
| loadgen | steady traffic: page hits and bookings (10% invalid) |

**Changes to the app** (`roles/fullstack_app/files/backend-overlay/`):

| File | Change |
|---|---|
| `metrics.js` (new) | prom-client: request rate/errors/duration (`http_request_duration_seconds`), `reservations_created_total`, `reservations_rejected_total`, `mongodb_connection_up`, Node.js runtime metrics |
| `app.js` | times every request; adds `/metrics` and `/healthz` |
| `controller/reservation.js` | counts saved and rejected bookings |
| `middlewares/error.js` | **bug fix**: an undefined variable turned invalid forms into a crash (500) instead of a 400 |
| `database/dbConnection.js` | **bug fix**: retries MongoDB every 5 s (before: gave up after the first failure) |
| frontend `Reservation.jsx` (patched at build) | **bug fix**: posted to `http://localhost:4000/reservation/send`, which doesn't exist; now `/api/v1/reservation/send` |

**Two ServiceMonitors:** `backend` (port `http`, `/metrics`) and `mongodb`
(exporter port `metrics`). Both set `scrapeTimeout: 10s` (see section 13, item 5).

---

## 10. Grafana dashboards

### 10.1 The three custom dashboards

| Dashboard | For | Sections |
|---|---|---|
| **SAVWIPL POC: Overview (Machines · Kubernetes · Application)** | Everyone; the main screen | 1. Machines (VMs) · 2. Kubernetes cluster · 3. Application |
| **Reservation App: Application Health** | App team | At a glance · Bookings · Traffic and errors · Latency · Node.js runtime · MongoDB |
| **Sample App (podinfo): Application Health** | Demo | At a glance · Traffic and errors · Latency · Pods · Redis |

Open: `http://<any-node-ip>:32000` → Dashboards → folder **SAVWIPL POC**.
Direct links: `/d/savwipl-poc-overview`, `/d/savwipl-poc-reservation-app`, `/d/savwipl-poc-sample-app`.
The chart also installs about 29 standard dashboards (nodes, pods, etcd, API server...).

### 10.2 The overview dashboard, section by section

A short "how to read" note at the top: **green** = healthy, **orange** = needs
attention, **red** = act now. Every panel has an ⓘ with a plain-language explanation.
One colour rule everywhere: below 70% green, 70–85% orange, above 85% red.

| Section | Contents |
|---|---|
| **1. Machines (VMs)** | Tiles: machines online/offline, average CPU, average memory, fullest disk, most recent reboot. A **table, one row per server**: name, role, UP/DOWN, CPU/memory/disk bars, load per core, cores, RAM, free disk, uptime. Graphs: CPU, memory, disk, network, disk activity per machine. |
| **2. Kubernetes cluster** | Tiles: nodes ready, pods running, pods with problems, deployments not fully up, restarts (1 h), alerts firing. **Control-plane status**: API server, etcd, scheduler, controller manager, CoreDNS, kubelets (UP/DOWN). Gauges: cluster CPU/memory used and reserved. Tables: pods that need attention, restarts in the last hour. Bars: CPU/memory per namespace. |
| **3. Application** | Tiles: website, API, database UP/DOWN, requests/s, error rate, response time; bookings saved/rejected, backend copies ready, app restarts, app alerts, average response time. Graphs: requests by result, response time (typical/slow/slowest), errors, CPU and memory per pod. |

### 10.3 How the dashboards are built and installed

Dashboards are **code**, not clicks:

```
tools/gen_poc_overview_dashboard.py  →  dashboard JSON  →  Ansible puts it in a ConfigMap
labelled grafana_dashboard: "1"  →  Grafana's sidecar loads it within ~1 minute
```

**To change the overview dashboard:**

```bash
vi tools/gen_poc_overview_dashboard.py
python3 tools/gen_poc_overview_dashboard.py roles/poc_overview_dashboard/files/poc-overview-dashboard.json
ansible-playbook 06-overview-dashboard.yml
ansible-playbook verify-dashboards.yml
```

Changes made in the Grafana UI are **overwritten** on the next deploy. To keep one,
export the dashboard JSON from Grafana and move the change into the generator.

---

## 11. Alerts

### 11.1 Custom application alerts (PrometheusRule objects)

| Alert | Fires when | Severity |
|---|---|---|
| ReservationAppDown | 0 backend pods ready for 2 min | critical |
| ReservationAppHighErrorRate | > 5% of requests are 5xx for 5 min | warning |
| ReservationAppHighLatency | p95 response time > 500 ms for 10 min | warning |
| ReservationDatabaseDown | mongodb_exporter reports MongoDB down for 2 min | critical |
| ReservationAppLostDatabase | a backend pod has no MongoDB connection for 2 min | critical |
| AppDown / AppHighErrorRate / AppHighLatency / AppDatabaseDown | same ideas for podinfo + Redis | |

### 11.2 Built-in alerts

The chart adds 155 standard rules (Prometheus holds 164 in total with our 9):
nodes (CPU, memory, disk filling, NotReady), workloads (CrashLoopBackOff, replicas
mismatch, PVC filling), control plane (API server, etcd, scheduler, certificates) and
the monitoring itself (TargetDown, Watchdog). The separate document *Kubernetes
Alerting: Common Scenarios (Prometheus POC)* explains them by scenario.

### 11.3 Notifications

**Not configured yet.** Alerts are visible in Prometheus, Alertmanager and on the
dashboards. E-mail (SMTP relay) or MS Teams (webhook) receivers are the next item;
see section 14.

---

## 12. Testing and results

### 12.1 Test environment

3 × AWS EC2 **t2.medium** (2 vCPU, 4 GB RAM, 20 GB disk), Ubuntu 26.04.1,
ap-south-1, same subnet: 1 master + 2 workers. Run with `-e @inventory/lab-small-vms.yml`.

### 12.2 Static checks (no VMs needed)

| Check | Result |
|---|---|
| `ansible-playbook --syntax-check` on all 12 playbooks | PASS |
| `ansible-lint` with the strictest ("production") profile | PASS, 0 findings |
| `kubeadm config validate` on the generated kubeadm config | PASS |
| `helm template` with our values against chart 94.7.1 | PASS |
| `promtool check rules` on all alert rules and all dashboard queries | PASS |
| `promtool test rules`: unit tests for the sample-app alerts (6 cases) | PASS |
| Secret scan (passwords, keys, IPs) before Git | PASS after fixes (section 13) |

### 12.3 Tests on the AWS VMs (2026-12-11)

| # | Test | Result |
|---|---|---|
| T1 | `01-kubernetes.yml` on fresh VMs | **PASS**: 0 failures; 3 nodes Ready, v1.35.12, containerd 2.4.3 |
| T2 | `02-storage.yml` + `verify-cluster.yml` | **PASS 5/5**: nodes Ready, system pods Running, DNS, pod on worker2 → pod on worker1, volume data survives pod deletion |
| T3 | `03-monitoring.yml` + `verify-monitoring.yml` | **PASS**: all 14 expected jobs present, 31 targets UP, 0 DOWN; 3 volumes Bound; Grafana/Prometheus/Alertmanager reachable from the laptop |
| T4 | `04-sample-app.yml` + `verify-sample-app.yml` | **PASS 5/5**: targets UP, traffic flowing, Redis UP, 4 alert rules loaded, dashboard in the *SAVWIPL POC* folder |
| T5 | `05-fullstack-app.yml`, `06-overview-dashboard.yml` | **PASS**: 0 failures |
| T6 | `verify-dashboards.yml`: every query of the 3 custom dashboards | **PASS**: 109 queries; 107 return data, 2 empty as expected when healthy (firing alerts / problem pods) |
| T7 | Re-run `site.yml` (safe to re-run?) | Run 2: 0 failures, but **5 tasks reported changes and Grafana and Calico restarted** → 4 bugs fixed (section 13, items 14–17). Run 3: 3 changes, expected (applying those fixes). **Run 4: PASS, `changed=0` on all 3 nodes** |
| T8 | Failure tests: pod kill, database down, app down, worker down | Pending |
| T9 | Reboot test: worker, then master | Pending |
| T10 | Full rebuild: `reset.yml` then `site.yml` | Pending |

### 12.4 Earlier tests on the shared EC2 cluster (steps 05/06 only)

Before the dedicated test VMs were available, steps 05 and 06 were deployed on an
existing 3-node cluster (Kubernetes 1.29, its own kube-prometheus-stack). They worked there
after the fixes in section 13 (items 5–8). Results of a load test on that cluster:

| Phase (k6, up to 800 virtual users) | Requests/s | p95 response | Errors |
|---|---|---|---|
| Normal (curl load generator) | ~3 | ~5 ms | 0% |
| 6 curl generators | ~183 | ~5 ms | 0% |
| k6 warm-up | ~610 | ~5 ms | 0% |
| k6 heavy | **~3,200 (maximum)** | 33 ms | 0% |
| k6 beyond capacity | ~3,000 (flat) | ~220 ms | 0% |
| k6 after ~10 min at 800 users | not measured (metrics lost) | – | **backend pods restarted 12×** |

**Finding:** 2 backend pods on 2-vCPU nodes top out at about **3,000 requests/s**
(Node.js uses one core per process). Beyond that, response time grows rather than
errors. After about 10 minutes of overload the backend pods were restarted
repeatedly. The cause was **not confirmed**; likely the `/healthz` check timing
out (blocked event loop) or the 256 MiB memory limit (section 14).

---

## 13. Problems found and fixed

Every problem found during building and testing, newest last. All are fixed in the code.

| # | Where | Problem | Fix |
|---|---|---|---|
| 1 | `02-storage.yml` | `hosts:` used a variable from group_vars, which doesn't exist at that point → "untaint_master is undefined" | Target `k8s_cluster`; the role skips the master itself unless `untaint_master` |
| 2 | README | Vault instructions used `group_vars/vault.yml`, which would never be loaded | Use `ansible-vault create secrets.yml` + `-e @secrets.yml` |
| 3 | Reservation app (user code) | Frontend posted to a URL that doesn't exist; `error.js` used an undefined variable (500 instead of 400); no MongoDB reconnect | Patched at deploy time (section 9.2); the user's repo is unchanged |
| 4 | `fullstack_app` role | File-pattern lookup for the code overlay failed ("unable to find") | List the 5 files explicitly |
| 5 | `fullstack_app` ServiceMonitors | On a cluster whose Prometheus uses a **1 s** scrape timeout, mongodb_exporter always reported MongoDB down | `scrapeTimeout: 10s` on both ServiceMonitors + exporter `--mongodb.global-conn-pool` |
| 6 | Reservation dashboard | "Database" tile took the **minimum** of an old DOWN series and the live UP series → showed DOWN | Use `max(mongodb_up)` (the alert already did) |
| 7 | Reservation dashboard | Error-rate panels were empty when there were no errors at all | `(... or vector(0))` so they show 0% |
| 8 | Overview dashboard | "Load per core" was empty: the two sides of the division had different labels | Aggregate `node_load1` by instance first |
| 9 | `verify-sample-app.yml` | Used `query` as a variable name; it's a reserved Ansible name | Renamed `rps_query` |
| 10 | `site.yml` | Step 05 (reservation app) was missing; steps unnamed | All 6 steps, named |
| 11 | `.gitignore` | `inventory/ec2-poc.ini` (real host name and key path) would have been committed | Ignore `inventory/*.ini`, `*.pem`, `secrets.yml`; commit `.example` files only |
| 12 | `03-monitoring.yml` | Printed URLs with the VM's **private** IP (not reachable from a laptop) | Use `public_host` when set |
| 13 | `verify-monitoring.yml` | Only checked "nothing DOWN", so a job that **never appeared** (Calico, at first) passed silently | Requires all 14 expected jobs present, retries while targets are discovered |
| 14 | `01-kubernetes.yml` | Worker-label task always reported "changed" (`'labeled'` matches `'not labeled'`) | Check for `'not labeled'` |
| 15 | `roles/master` | Calico manifest re-applied every run, wiping our 2 settings → **calico-node restarted on every node at every run** | Apply only when Calico is missing or at another version |
| 16 | `roles/monitoring` | Grafana secret written with `stringData` always reported "configured" → **Grafana restarted at every run** | Write base64 `data` |
| 17 | `roles/monitoring` | Calico ServiceMonitor always "configured" (API adds `action: replace`) | Spell out `action: replace` |

---

## 14. Known limitations and open items

| Item | Status / plan |
|---|---|
| **Alert notifications** (e-mail / MS Teams) | Not configured. Needs SMTP relay or Teams webhook details from the client. |
| **External website check** (blackbox exporter: reachability, response time, SSL expiry) | Not installed. Promised by the proposal; next item. |
| Backend restarts under sustained overload (section 12.4) | Cause not confirmed. Next: check pod events (`OOMKilled` vs liveness failure); raise the memory limit and/or the probe timeout. |
| Storage has no replication (local-path) | Accepted for the POC; production needs Longhorn/NFS/Ceph. |
| Single control-plane node | Accepted for the POC; production needs 3 masters. |
| App runs from source (git clone + npm at start-up) | POC shortcut; production should build images in CI and push to a registry. |
| Lab VMs are 4 GB | Fine for tests with `lab-small-vms.yml`; client VMs must follow the proposal sizing. |
| Client application not yet assessed | Unknown whether it is containerized and whether it exposes `/metrics` (questions for kick-off). |
| Proposal document | Contains leftovers from other proposals (NUCFDC heading, placeholder header, BFSI section) and contradicts itself on Kubernetes vs VMs. Fix before sending. |
| Security hardening | Dashboards are plain HTTP on NodePorts; Prometheus/Alertmanager have no login. Fine for a lab, not for the plant (Appendix B.7). |
| Shared EC2 cluster (not ours) | Kubernetes 1.29 (end of life), MetalLB crash-looping, kube-proxy metrics off, Prometheus/Grafana without volumes, Grafana password shared in chat (**rotate it**). |

---

## 15. Operations guide

### 15.1 Access

| What | URL |
|---|---|
| Grafana | `http://<node-ip>:32000` (user `admin`) |
| Prometheus | `http://<node-ip>:30090` → Status → Targets |
| Alertmanager | `http://<node-ip>:30903` |
| Reservation website | `http://<node-ip>:30400` |
| Reservation raw metrics | `http://<node-ip>:30401/metrics` |
| podinfo | `http://<node-ip>:30898` |

Any node IP works (NodePort). Grafana password: what was passed as `grafana_admin_password`.

### 15.2 Demo: make things go wrong (run on the master)

| To show | Command | Expected (dashboard / alert) |
|---|---|---|
| Database down | `kubectl -n fullstack-app scale deploy/mongodb --replicas=0` | Database tile DOWN, 5xx errors rise; ReservationDatabaseDown and ReservationAppLostDatabase after ~2 min |
| App down | `kubectl -n fullstack-app scale deploy/backend --replicas=0` | API DOWN, availability 0%; ReservationAppDown after ~2 min |
| Bad user input | `kubectl -n fullstack-app set env deploy/loadgen INVALID_PERCENT=50` | Rejected bookings and 4xx rise (not an outage) |
| Errors (podinfo) | `kubectl -n sample-app set env deploy/loadgen ERROR_PERCENT=20` | AppHighErrorRate after ~5 min |
| Slowness (podinfo) | `kubectl -n sample-app set env deploy/loadgen SLOW_PERCENT=30` | p95 ~1 s; AppHighLatency after ~10 min |
| Crash a pod | `kubectl -n sample-app exec deploy/loadgen -- curl -s http://podinfo:9898/panic` | Restart count rises; pod listed under "Restarts in the last hour" |
| Overload | `kubectl apply -f roles/fullstack_app/files/stress-test.yaml` | Requests/s flattens at capacity, response time climbs (stops by itself after ~20 min) |

Restore: scale back (`backend` 2, `mongodb` 1, `podinfo` 2, `redis` 1), set the env values back to 0/10, or simply re-run the playbook.

### 15.3 Start over

```bash
ansible-playbook reset.yml -e confirm_reset=yes                     # keeps volume data
ansible-playbook reset.yml -e confirm_reset=yes -e wipe_volumes=yes # deletes it too
ansible-playbook site.yml -e grafana_admin_password='...'
```

### 15.4 Troubleshooting

| Symptom | Look at |
|---|---|
| Pre-flight fails | The message says what (RAM, OS, `node_ip`, IP clash) |
| Nodes stay NotReady | `kubectl -n kube-system get pods -l k8s-app=calico-node -o wide`; firewall must allow IP-in-IP and port 179 |
| Worker join fails | Re-run with `-e hide_secrets=false`; worker must reach `master:6443` |
| PVC Pending | Normal until a pod uses it; else `kubectl -n local-path-storage logs deploy/local-path-provisioner` |
| Helm step times out | `kubectl -n monitoring get pods,pvc`; `kubectl -n monitoring describe pod <pod>` |
| Target DOWN or MISSING in `verify-monitoring` | Firewall (section 5.2); new targets need ~1 min |
| Dashboard panel "No data" | `ansible-playbook verify-dashboards.yml` names the panel; run its query in Prometheus |
| A "Database DOWN" while MongoDB is fine | Scrape timeout too short (section 13, item 5) |

---

## 16. Moving to the client environment

1. **Confirm VMs** match the proposal sizing; **no** `lab-small-vms.yml`.
2. **Confirm OS** (roles assume Ubuntu with `apt`).
3. **Check network ranges:** if the plant uses `192.168.x.x` or `10.96.x.x`, change
   `pod_network_cidr` / `service_cidr` in `group_vars/all.yml` first (pre-flight also checks).
4. **Multiple NICs:** set `node_ip=` per host.
5. **Firewall:** send the port list in section 5.2 to the client network team.
6. **No internet at the plant?** Prepare an offline bundle (apt packages, container images,
   Helm chart, Calico manifest) or a local mirror. Not built yet.
7. **Passwords:** use `ansible-vault` (section 6.2).
8. **Alert receivers:** get the SMTP relay or MS Teams webhook.
9. **Their application:** expose `/metrics` (client library or exporter), label its
   Service, add a ServiceMonitor and dashboard, exactly like step 5. If it isn't on
   Kubernetes, Prometheus scrapes it as a static target instead.
10. Run all `verify-*.yml` playbooks and hand over this document.

---

## 17. Glossary

| Term | Meaning |
|---|---|
| **Node** | A server (VM) in the Kubernetes cluster. The **master** runs the control plane; **workers** run the apps. |
| **Pod** | The smallest unit Kubernetes runs: one or more containers together. |
| **Deployment** | Keeps a given number of copies (replicas) of a pod running. |
| **Service** | A stable name and address in front of a group of pods. |
| **NodePort** | A port (30000–32767) open on every node that forwards to a Service; how users reach Grafana etc. |
| **Namespace** | A folder for Kubernetes objects (e.g. `monitoring`, `fullstack-app`). |
| **PVC / PV** | A request for disk space / the disk space given. Keeps data when pods restart. |
| **StorageClass** | Tells Kubernetes how to create volumes (here: `local-path`). |
| **CNI (Calico)** | The plug-in that gives pods IP addresses and connects them across nodes. |
| **containerd** | The program that actually runs containers (replaces Docker in Kubernetes). |
| **kubeadm** | The official tool used to create the cluster. |
| **Helm / chart** | Package manager for Kubernetes / a package of manifests (here kube-prometheus-stack). |
| **Prometheus** | Collects and stores metrics (numbers over time). |
| **Exporter** | A small program that publishes metrics for something that doesn't do it itself (node-exporter for VMs, mongodb_exporter for MongoDB). |
| **/metrics** | The HTTP page where an app or exporter publishes its metrics in Prometheus format. |
| **ServiceMonitor** | Kubernetes object telling Prometheus which Services' `/metrics` to read. |
| **PrometheusRule** | Kubernetes object holding alert rules. |
| **PromQL** | Prometheus's query language, used by dashboards and alerts. |
| **Alertmanager** | Receives firing alerts and sends notifications (e-mail, Teams...). |
| **Grafana** | Draws dashboards from Prometheus data. |
| **p95** | 95th percentile: 95% of requests are faster than this value. |
| **RED** | Rate, Errors, Duration: the three basic signals of a service's health. |
| **Idempotent** | Safe to run again: a second run changes nothing if nothing needs changing. |

---

## Appendix A: Ansible reference

### A.1 What each role does, task by task

| Role (used by) | Tasks, in order |
|---|---|
| **preflight** (01) | Exactly 1 master and ≥1 worker in the inventory · Ubuntu 22.04+ · enough vCPU/RAM · `node_ip` is really on the VM · no two VMs share a machine UUID (cloned VMs) · pod/service networks don't contain any node IP. Changes nothing. |
| **common** (01, all nodes) | Set hostname to the inventory name · add every node to `/etc/hosts` · swap off now and in `/etc/fstab` · load kernel modules `overlay`, `br_netfilter` (now and at boot) · sysctl: IP forwarding + bridged traffic through iptables · add Docker's apt repo (where `containerd.io` is published) · install containerd · write `/etc/containerd/config.toml` from containerd's default with `SystemdCgroup = true` (fails safely if that switch ever disappears) · restart containerd only if the config changed |
| **kubernetes** (01, all nodes) | Add the pkgs.k8s.io repo for `k8s_version` · install kubelet, kubeadm, kubectl · `apt-mark hold` them (no accidental upgrades) · set `--node-ip` for kubelet · restart kubelet only if that changed · enable kubelet |
| **master** (01) | Skip init if `/etc/kubernetes/admin.conf` exists · write `/etc/kubernetes/kubeadm-config.yaml` (pod/service CIDRs, node IP, systemd cgroups, **metrics of etcd/scheduler/controller-manager/kube-proxy reachable**) · `kubeadm init` · copy kubeconfig for the SSH user · install Calico only if missing or at another version · set Calico IP detection to the kubelet's IP and turn on its metrics · optionally untaint the master · create a fresh join command (token valid 1 h, hidden from output) |
| **worker** (01) | Skip if already joined · `kubeadm join` with the master's command + `--node-name` |
| *(01, last play)* | Label workers `node-role.kubernetes.io/worker` · wait until all nodes are Ready · print the node list |
| **storage_node** (02, workers) | Skip the master unless `untaint_master` · if `storage_data_disk` is set: inspect it, **refuse** if it has partitions / another filesystem / another mount, make ext4 (never reformats), mount by UUID at `local_path_dir` with `nofail` · create the volume directory |
| **local_path** (02, 05) | Apply local-path-provisioner `local_path_version` · make `local-path` the default StorageClass · wait for it |
| **monitoring** (03) | Assert a Grafana password (≥ 8 chars) was given and a StorageClass exists · install Helm `helm_version` if missing · create the namespace · write the `grafana-admin` Secret (stdin, never on disk) · render `/etc/k8s-poc/kps-values.yaml` · `helm upgrade --install` **only if** chart version, values or release state differ · restart Grafana only if the password changed · add the Calico metrics Service + ServiceMonitor · print status and URLs |
| **sample_app** (04) | Check the ServiceMonitor CRD exists · apply podinfo, Redis (+ exporter), load generator, ServiceMonitors, PrometheusRule · restart loadgen if its script changed · apply the dashboard ConfigMap · wait for rollouts |
| **fullstack_app** (05) | Check the CRD · fingerprint the code-overlay files (backend restarts only when they change) · apply frontend, backend, MongoDB (+ exporter), loadgen, ServiceMonitors, PrometheusRule · apply the dashboard ConfigMap · wait for rollouts (first start ≈ 2–5 min: git clone + npm install/build) |
| **poc_overview_dashboard** (06) | Apply the overview dashboard ConfigMap |
| **reset.yml** | Requires `-e confirm_reset=yes` · `kubeadm reset -f` · remove CNI/kubeconfig leftovers · flush iptables · with `-e wipe_volumes=yes` also delete volume data |

### A.2 Settings (`inventory/group_vars/all.yml`)

| Setting | Default | Meaning |
|---|---|---|
| `k8s_version` | `v1.35` | Kubernetes package channel |
| `pod_network_cidr` / `service_cidr` | `192.168.0.0/16` / `10.96.0.0/12` | Internal networks; must not overlap VM/plant networks |
| `calico_version` | `v3.32.1` | Calico manifest version |
| `untaint_master` | `false` | `true` = normal pods may also run on the master |
| `set_hostname` | `true` | Rename each VM to its inventory name |
| `node_ip` | VM's default IPv4 | IP the node registers with; set per host on multi-NIC VMs |
| `hide_secrets` | `true` | Hide join token / password in output (set `false` only to debug) |
| `preflight_min_vcpus` / `_mem_mb_master` / `_mem_mb_worker` | 2 / 3500 / 7000 | Pre-flight limits |
| `local_path_version` / `local_path_dir` | `v0.0.38` / `/opt/local-path-provisioner` | Storage provisioner and where volumes live |
| `storage_class` | `local-path` | StorageClass used by all volumes |
| `storage_data_disk` / `storage_fs_type` | `""` / `ext4` | Optional empty data disk per host, and its filesystem |
| `helm_version` / `kps_chart_version` / `kps_release` | `v3.22.2` / `94.7.1` / `kps` | Helm, chart and release name |
| `monitoring_namespace` | `monitoring` | Namespace of the monitoring stack |
| `prometheus_retention` / `prometheus_retention_size` | `15d` / `18GB` | How long / how much history to keep (size must stay below the volume) |
| `prometheus_storage_size` / `alertmanager_storage_size` / `grafana_storage_size` | `20Gi` / `2Gi` / `5Gi` | Volume sizes |
| `prometheus_nodeport` / `alertmanager_nodeport` / `grafana_nodeport` | 30090 / 30903 / 32000 | Ports users open |
| `grafana_admin_user` / `grafana_admin_password` | `admin` / *(pass at run time)* | Grafana login; password never stored in the repo |
| `sample_app_namespace`, `podinfo_*`, `redis_*`, `loadgen_image` | see file | Step 4 sample app |
| `grafana_folder` | `SAVWIPL POC` | Grafana folder for our dashboards |
| `fullstack_*`, `node_image`, `mongo_*` (in `roles/fullstack_app/defaults/main.yml`) | see file | Step 5 app: repo, commit, replicas, ports 30400/30401, images, volume size |

`inventory/lab-small-vms.yml` overrides 4 of these for 4 GB lab VMs.

### A.3 Per-host options in `hosts.ini`

| Option | Example | Use |
|---|---|---|
| `ansible_host` | `203.0.113.10` | Address Ansible connects to |
| `node_ip` | `10.0.0.10` | Private IP Kubernetes uses (set when the VM has several NICs, or a public + private IP) |
| `public_host` | `203.0.113.10` | Address printed in the URLs (when users reach the VM by another IP) |
| `storage_data_disk` | `/dev/sdb` | Empty disk to format and use for volumes |

### A.4 Useful ways to run

```bash
ansible-playbook site.yml --list-tasks                 # see what would run
ansible-playbook 01-kubernetes.yml --limit worker2     # one host only (master must be in the play for join: use with care)
ansible-playbook 03-monitoring.yml -e grafana_admin_password='...' -e prometheus_retention=30d   # override a setting
ansible-playbook site.yml --check                      # dry run (many kubectl steps can't predict changes)
ansible-playbook site.yml -v                           # more output when debugging
ansible-lint                                           # code checks (needs requirements.yml collections)
```

### A.5 `ansible.cfg`

Inventory `inventory/hosts.ini`, roles in `roles/`, 10 parallel hosts, YAML output,
SSH pipelining on. `host_key_checking = False` is a lab convenience; for the client
VMs, turn it back on after the first connection.

---

## Appendix B: Monitoring how-to and reference

### B.1 Dashboards that come with the chart (29)

Folder *General* in Grafana: Alertmanager / Overview · CoreDNS · etcd · Grafana Overview ·
Prometheus / Overview · Kubernetes / API server · Kubelet · Controller Manager · Scheduler ·
Proxy · Persistent Volumes · Compute Resources (Cluster, Multi-Cluster, Namespace (Pods),
Namespace (Workloads), Node (Pods), Nodes Overview, Pod, Workload) · Networking (Cluster,
Namespace (Pods), Namespace (Workload), Pod, Workload) · Node Exporter / Nodes ·
USE Method / Cluster · USE Method / Node · Node Exporter / AIX · Node Exporter / MacOS
(the last two don't apply here).

Folder *SAVWIPL POC*: our 3 custom dashboards (section 10).

### B.2 Monitor a new application (the pattern to reuse at the client)

1. The app publishes `/metrics` (a Prometheus client library: prom-client for Node.js,
   micrometer for Java, prometheus_client for Python; or an exporter such as the JMX exporter).
2. Its Service carries a label and names the port:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-app
  namespace: my-team
  labels: {app.kubernetes.io/name: my-app}     # the ServiceMonitor selects this
spec:
  selector: {app.kubernetes.io/name: my-app}
  ports:
    - {name: http, port: 8080, targetPort: 8080}
```

3. Add a ServiceMonitor (any namespace: Prometheus here picks up all of them):

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: my-app
  namespace: my-team
spec:
  selector:
    matchLabels: {app.kubernetes.io/name: my-app}
  endpoints:
    - port: http
      path: /metrics
      interval: 15s
      scrapeTimeout: 10s
```

4. Check Prometheus → Status → Targets: `my-app` should be UP within ~1 minute.

### B.3 Add an alert rule

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: my-app
  namespace: my-team
  labels: {release: kps}          # not required on this stack (it loads all rules); harmless
spec:
  groups:
    - name: my-app
      rules:
        - alert: MyAppDown
          expr: sum(kube_deployment_status_replicas_available{namespace="my-team", deployment="my-app"}) == 0
          for: 2m
          labels: {severity: critical}
          annotations:
            summary: "my-app has no running pods"
```

Test new rules before applying: `promtool check rules file.yml`. Check Prometheus →
Alerts: the rule should appear as *inactive*.

### B.4 Add a dashboard

Build it in Grafana, then **Share → Export → Save to file**, put the JSON in a
ConfigMap labelled `grafana_dashboard: "1"` (see any `dashboard-configmap.yaml.j2`) and
apply it through a role. Dashboards only created in the UI are lost if Grafana's
volume is lost and can't be repeated at the client.

### B.5 Useful PromQL queries (paste into Prometheus or Grafana → Explore)

| Question | Query |
|---|---|
| Which targets are down? | `up == 0` |
| CPU % per machine | `(1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100` |
| Memory % per machine | `(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100` |
| Root disk % per machine | `(1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}) * 100` |
| Pods not running | `sum by (namespace, pod, phase) (kube_pod_status_phase{phase!~"Running|Succeeded"}) > 0` |
| Crash-looping containers | `kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"} == 1` |
| Restarts in the last hour | `increase(kube_pod_container_status_restarts_total[1h]) > 0` |
| Requests/s of the reservation app | `sum(rate(http_request_duration_seconds_count{namespace="fullstack-app"}[5m]))` |
| p95 response time | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{namespace="fullstack-app"}[5m])))` |
| Firing alerts | `ALERTS{alertstate="firing"}` |

### B.6 Common changes

| Change | How |
|---|---|
| Keep metrics longer | Raise `prometheus_retention`, `prometheus_retention_size` **and** `prometheus_storage_size`; re-run `03-monitoring.yml`. local-path does not resize existing volumes: for a bigger volume, delete the Prometheus PVC first (history is lost). |
| Change the Grafana password | `ansible-playbook 03-monitoring.yml -e grafana_admin_password='new'` (Grafana restarts once) |
| Upgrade the chart | Change `kps_chart_version`, read the chart's upgrade notes (CRD changes), run in the lab first, then `03-monitoring.yml` |
| Upgrade Kubernetes | Not automated. Follow kubeadm's upgrade procedure one minor version at a time, then update `k8s_version` |
| Silence an alert during maintenance | Alertmanager UI (port 30903) → New Silence |

### B.7 Security notes (POC vs production)

| Topic | POC | Production |
|---|---|---|
| Access to Grafana/Prometheus/Alertmanager | NodePorts, plain HTTP | Ingress with TLS; restrict by firewall/VPN |
| Prometheus and Alertmanager login | none | put behind authentication (reverse proxy / SSO) |
| Grafana login | local `admin` user | SSO / LDAP, named users and roles |
| Secrets | password passed at run time or via ansible-vault | vault / secrets manager |
| SSH host keys | not checked (`host_key_checking = False`) | checked |
| Cloud firewall (AWS lab) | open NodePorts only to known IPs | same |

### B.8 Backup

Not set up in the POC. What would be lost with a worker's disk: Prometheus history,
Grafana settings made in the UI, Alertmanager silences, MongoDB bookings. Dashboards,
alert rules and all configuration are **not** at risk: they live in this repository and
are re-created by the playbooks. Production: snapshot the volumes, or use replicated
storage and a database backup.
