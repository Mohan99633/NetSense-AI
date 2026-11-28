# NetSense AI

**[Download the latest release](https://github.com/Mohan99633/NetSense-AI/releases)**

NetSense AI is a local-first network diagnostics and software testing workspace for Linux and Windows. It combines interface monitoring, bounded protocol checks, evidence-based troubleshooting, and repeatable wireless experiments in one dashboard. The core works without an account or paid service.

Network symptoms often have several plausible causes. A slow response can come from the resolver, local link, gateway, or application. NetSense records these observations separately, preserves unavailable states, and points to checks that can narrow down a diagnosis.

![NetSense AI running on the Linux cloud host](docs/dashboard.png)

## Download and run

Download the ZIP for your platform and extract it.

| Platform | Download | Start |
|---|---|---|
| Windows x64 | `NetSense-AI-v0.2.0-windows-x64.zip` | Double-click `start-windows.cmd` |
| Linux x64 | `NetSense-AI-v0.2.0-linux-x64.zip` | Run `bash start-linux.sh` in the extracted folder |

The portable downloads include Python, dependencies, and the dashboard. After extraction they start offline without an account or administrator access. NetSense opens at `http://127.0.0.1:8000`. Keep the launcher window open while using the app.

Start with **Overview** to see live metrics. Use **Troubleshoot** to run guided checks or **Review last 15 minutes** to inspect recent incidents. The smaller ZIP without a platform suffix still requires Python 3.12 and internet for first launch. See the [quick-start guide](docs/QUICKSTART.md) for upgrades and troubleshooting, and the [contribution guide](CONTRIBUTING.md) to participate. [MIT license](LICENSE)

## Develop from source

Install Python 3.11+ and Node.js 22.12+ (Node 24 was used for validation). No elevated privileges are needed for the core app.

**Linux**

```bash
./scripts/setup.sh
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

**Windows PowerShell**

```powershell
.\scripts\setup.ps1
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. FastAPI serves the compiled dashboard and API from the same origin. SQLite initializes on startup. For frontend development, keep FastAPI on port 8000 and run `npm --prefix frontend run dev` to use Vite on port 5173. Rebuild with `npm --prefix frontend run build` before restarting the production server. Run one server process per database.

Optional tools are `ip`, `iw`, `nmcli`, `ping`, and `iperf3` on Linux, plus PowerShell, `netsh`, `ping`, and `iperf3` on Windows. To enable app protocol checks and an at-most-once-per-30-second HEAD probe, set `NETSENSE_TEST_URL` to a service you operate or have permission to test, such as a separately running `http://127.0.0.1:9000/health`. To enable throughput checks, start your own iPerf3 server with `iperf3 -s -B 127.0.0.1`. Those two-second TCP and UDP checks are loopback-only and capped at 10 Mbps. See [.env.example](.env.example) for process configuration.

## Workflows

- **Overview** shows the selected interface, health and coverage, live readings, historical charts, and current findings.
- **Guided Troubleshooting** records a baseline and repeats the same checks after one change. It shows observed metrics and marks cross-context or unavailable comparisons inconclusive.
- **Incident Replay** opens the last 15 minutes from Overview and offers 15-, 30-, and 60-minute presets. Its summary links service changes, connection events, and collection gaps to their timeline evidence. The loaded window can be exported as redacted JSON or labeled for field evaluation.
- **Wi-Fi Analyzer** shows the connected link and, where NetworkManager or Windows netsh supplies them, nearby BSSs, channel counts, and estimates for 2.4 GHz overlap.
- **Network Testing** runs single checks or suites, records progress, supports cancellation and limited retries, and exports JSON, CSV, and HTML. Settings support scheduled interface and gateway checks.
- **AI Diagnostics** explains threshold and baseline deviations, offers live Isolation Forest training, and evaluates a separate labeled synthetic dataset.
- **Network Simulator** compares normal and degraded seeded scenarios. **Virtual Devices** shows simulated IoT heartbeats, faults, recovery, and telemetry.
- **NetSense Assistant** answers from the latest sample and completed checks. The optional local Ollama provider expects a running service on loopback with `llama3.2` installed. Gemini is optional and requires `NETSENSE_GEMINI_API_KEY`, HTTPS access to its API, and explicit consent for each question. Only an allowlisted metric name and numeric value leave the machine.
- **Reports and Settings** cover prior test runs, incidents, sampling frequency, thresholds, interface choice, retention, and model warm-up.

## Architecture and technology

```mermaid
flowchart LR
    OS[OS adapters and counters] --> Monitor[Async monitor]
    Monitor --> Evidence[Statistics, health and diagnoses]
    Evidence --> DB[(SQLite WAL)]
    Monitor --> WS[WebSocket]
    Tests[Bounded diagnostic engine] --> DB
    Sim[SimPy and virtual devices] -->|Simulated source| DB
    DB --> API[FastAPI REST]
    API --> UI[React and Recharts]
    WS --> UI
```

Python, FastAPI, Pydantic, SQLAlchemy, SQLite, psutil, dnspython, HTTPX, SimPy, NumPy, pandas, and scikit-learn power the backend. React, TypeScript, Vite, Tailwind CSS, Recharts, and Lucide power the dashboard. The Linux Python 3.12 lock pins the resolved environment. Other Python and OS combinations use the pinned direct requirements and resolve their own platform-specific transitive dependencies.

## API and storage

The raw OpenAPI schema is available offline at `/openapi.json`. The default interactive `/docs` uses FastAPI’s CDN assets. Example requests from a local shell:

```bash
curl http://127.0.0.1:8000/api/v1/health
curl 'http://127.0.0.1:8000/api/v1/network/history?limit=60&bucket_seconds=60'
curl -H 'Content-Type: application/json' -d '{"checks":["interface","gateway"]}' \
  http://127.0.0.1:8000/api/v1/tests/run
curl -H 'Content-Type: application/json' -d '{"seed":42,"interruption":true}' \
  http://127.0.0.1:8000/api/v1/simulations
```

Poll `/api/v1/tests/runs/{id}` for results and use `/api/v1/reports/{id}/{json|csv|html}` to download reports. Live measurements stream over `/ws/v1/metrics`. The SQLite file defaults to `data/netsense.sqlite3`. Back up committed data, including WAL state, with `python scripts/backup.py data/netsense.sqlite3 netsense-backup.sqlite3`.

Replay events returned by `GET /api/v1/replay` and its redacted download include a stable `type` field. Service changes use `service_failed` and `service_recovered`. Connection changes use `link_up`, `link_down`, `link_unknown`, `interface_changed`, and `access_point_changed`. Collection gaps use `collection_resumed`, while findings and tests use `finding_started` and `test_result` respectively.

## Measurement and ML methodology

Counter rates use elapsed monotonic time and counter differences. Changes in interface and reset counters break the rate series. Latency is the time of an observed gateway ICMP reply, jitter is the mean absolute difference between valid reply timings, and packet loss uses supported outcomes from up to ten recent probes. Local iPerf3 results measure loopback and are kept separate from network path throughput.

Health is a heuristic. The starting weights, editable in Settings, are latency 20%, loss 25%, stability 20%, DNS 10%, signal 15%, and throughput 10%. Scoring interpolates between the documented anchors, redistributes available weights, and requires latency, loss, and stability. Coverage is the sum of the original weights with observations. The anchors and limits are in [ARCHITECTURE.md](ARCHITECTURE.md).

The deterministic detector compares each metric with recent same-interface observations using a median and median absolute deviation. Live Isolation Forest training requires a configurable baseline of at least 60 observations on two varying features. Missing features are handled through median imputation and robust scaling. The active baseline snapshot is projected to numeric training columns, versioned, and reconstructed locally on restart with a compatible scikit-learn version. Evaluation fits on earlier synthetic normal data and reports precision, recall, F1, false-positive rate, confusion matrix, and inference time on a later holdout plus labeled perturbations. The synthetic result gauges controlled scenarios. A live model flag becomes a finding only after three consecutive flags with corroborating degradation. The policy limits repeat alerts to once per five minutes per active interface/model scope. Field evaluation trains on earlier healthy windows and reports alerts per healthy observed hour on later labeled sessions. See the [hardware validation guide](docs/HARDWARE_VALIDATION.md).

The SimPy simulator uses finite AP queues, stochastic client packet arrivals, serialization and propagation delays, a simplified log-distance path-loss formula, explicit drop/interference assumptions, and a fixed run horizon. The comparison reports queued or in-flight packets separately from modeled drops. The scenario is an educational queue model. IEEE 802.11 PHY/MAC timing and physical IoT behavior are outside its fidelity.

## Validation and measured performance

```bash
.venv/bin/python -m pytest backend/tests --cov=backend.app
.venv/bin/python -m ruff check backend scripts benchmarks
.venv/bin/python -m mypy backend/app --ignore-missing-imports
npm --prefix frontend test
npm --prefix frontend run build
cd frontend
npx playwright install chromium
NETSENSE_PYTHON=.venv/bin/python npm run e2e
```

Playwright starts Uvicorn from the repository root. If setting `NETSENSE_PYTHON`, use an absolute path or a path relative to the repository root such as `.venv/bin/python`. Activate the environment before running the tests to use its `python`. In a managed cloud container, `NETSENSE_CHROMIUM` can select the installed Chromium executable. Set `NETSENSE_LIVE_TEST=1` to include the opt-in interface check.

Results and methodology for this Linux cloud host are in [benchmarks/cloud-linux.json](benchmarks/cloud-linux.json) and [the case study](docs/CASE_STUDY.md). Reproduce with `.venv/bin/python -m benchmarks.measure`.

## Security, privacy, and limitations

The server is designed for single-user loopback access. The browser cannot submit arbitrary network destinations. Authorized endpoint checks use the one operator-configured HTTP(S) service and never follow redirects. Wi-Fi results come from operating system facilities. Stored network identifiers can be sensitive. The assistant defaults to local rules, and loopback Ollama and external Gemini are opt-in per request. See [SECURITY.md](SECURITY.md).

The Linux cloud host exposes Ethernet counters. Its kernel denies ICMP sockets to the application user. Physical Wi-Fi, roaming, sleep/resume and Windows hardware require testing on hosts that expose those capabilities. Windows adapters have parser fixtures. The local TCP and UDP iPerf3 checks ran against a real loopback server.

## Optional tools and release evidence

The Network Testing page includes an authorized DNS resolver check and a configurable HTTP reliability watch with outage and recovery timing. Model evaluation and simulation support cancellation. Optional integrations include a native ns-3 802.11a reference experiment, MQTT publication of simulated device heartbeats, and an offline Scapy capture summary. Build and usage instructions are in [the optional tools guide](docs/OPTIONAL_TOOLS.md).

In a controlled four-minute Linux loopback run, NetSense persisted 118 measurements. The service returned HTTP 503 during one independently labeled issue window. The rule engine flagged that window. The model alert policy detected zero of one issue windows and emitted zero alerts across 0.0192 healthy holdout hours. This sample is too short to estimate field accuracy. [Measured result](benchmarks/controlled-loopback.json)

Use `python -m scripts.soak_report` to check a standalone backup for monitoring coverage, unexpected gaps, and service recovery. The report omits network identifiers. [48-hour validation procedure](docs/HARDWARE_VALIDATION.md#run-for-48-hours-on-each-platform)

For reproduction and remaining platform checks, see [implementation status](IMPLEMENTATION_STATUS.md), [the hardware validation matrix](docs/HARDWARE_VALIDATION.md), and [release checks](docs/RELEASE.md).
