# Implementation status

The initial application runs from the existing checkout. Each phase below records what is implemented or verified on the Linux cloud host.

| Phase | Delivered and validated |
|---|---|
| 1. Foundation | FastAPI, typed inputs, React/TypeScript, versioned SQLite WAL schema, OS capability discovery, and locked Linux/Python 3.12 and npm dependencies. Linux setup script and production startup verified. |
| 2. Networking | Native route and connected Wi-Fi adapters, interface counters, sampled gateway, DNS and authorized HTTP status, history, aggregation, retention, and WebSocket streaming. Live Ethernet and fixture-based Windows parsing verified. |
| 3. Testing | Individual or grouped checks, progress, retries, scheduled local checks, cancellation, and JSON/CSV/HTML. Real loopback TCP/HTTP and functional downloads verified. Address-family skips, ICMP and iPerf3 result interpretation have focused tests. |
| 4. Diagnostics | Threshold and robust baseline rules, health and measurement coverage, local Isolation Forest with saved baseline, evidence-bearing findings, synthetic evaluation, and offline assistance. Training, restoration and inference verified in controlled fixtures. Ollama and explicitly consented Gemini paths require their respective services. |
| 5. Simulation | Seeded SimPy comparisons, per-AP queues, traffic loss/delay/interruption scenarios, and virtual IoT timelines. Reproducible metrics, accounting, recovery and source isolation verified. |
| 6. Dashboard | All eleven pages connected to the backend. Chromium covered the live stream, diagnostic suite, download, simulation topology, device recovery, assistant, and mobile settings persistence. |
| 7. Validation | Backend tests with coverage and optional live adapter check, Ruff, MyPy, Vitest, production build, Playwright, and package audits. Benchmark script and measured Linux results are in `benchmarks/`. |
| 8. Documentation | Setup scripts, architecture and limits, usage and API examples, CI definitions, technical case study, and actual dashboard capture. |

## Final validation on November 28, 2026

- A clean Linux installation from the source files built the dashboard. Uvicorn served the production bundle and SQLite WAL initialized. The live monitor observed the active interface and traffic counter rates.
- All 47 backend tests, 2 Vitest tests, and 4 Chromium workflows passed. Backend statement coverage was 88.08%, including computation workers. The TypeScript/Vite production build, Ruff and MyPy passed. npm audit and pip-audit reported zero known vulnerabilities in the tested dependency sets.
- A real loopback service returned HTTP 204, 503, and 204 during a reliability watch. NetSense recorded one outage and its recovery. The suite report matched the stored results after a SQLite backup and restore. On restart, any partial watch from an interrupted process remains available in the report.
- Raw synthetic model scoring reported F1 0.705 and a 38.75% sample false-positive rate. In a separate sustained-sequence synthetic run, the corroborated alert policy detected 6 of 7 scenarios and emitted 0 healthy alerts across 1.367 simulated hours. [Benchmark results](benchmarks/cloud-linux.json)

## Troubleshooting and dashboard upgrade

- The dashboard uses a warm paper background, a burgundy network health panel with a peach measurement coverage bar, and a navy panel for interface details. The screenshot shows live measurements from the running Linux application.
- Guided troubleshooting persists two runs, suggests one operator action, and reports status and measurement changes for comparable observations.
- Incident Replay correlates retained samples and test results and exports a redacted window. Measurement readiness and operator labels support a physical validation matrix and chronological field evaluation.
- Live Linux interface and traffic readiness, guided comparison, replay download, and label capture were exercised in Chromium. Physical validation steps are in [docs/HARDWARE_VALIDATION.md](docs/HARDWARE_VALIDATION.md).

## Release validation on the Linux cloud host

- Isolated compute workers support job status and cancellation for model training, synthetic and field evaluation, SimPy comparisons and native ns-3. A Chromium workflow cancelled and restarted a model evaluation.
- The HTTP reliability watch records progress, outage counts and observed recovery times. Cancellation preserves completed probes. The resolver reachability check received a real DNS response from a controlled loopback server.
- Both Linux and Windows nearby BSS parsers feed the channel analysis. Windows percentage readings have a dedicated chart scale. Fresh same-band BSS counts support an estimated overlap finding. Recent protocol tests and observed HTTP errors contribute diagnostic evidence.
- Real loopback iPerf3 measured 10.474 Mbps TCP and 10.075 Mbps UDP with a 10 Mbps sender target over two-second checks. The UDP receiver reported zero loss. This measures local transfer behavior.
- Two ns-3 stations delivered 36,864 of 36,864 transmitted UDP application bytes in a three-second simulated experiment. A real Mosquitto subscriber received two simulated device heartbeats after a QoS 1 publication. The offline Scapy command correctly counted a one-frame, 42-byte capture fixture.
- A separate four-minute controlled loopback run stored 118 measured samples. The rule engine flagged the HTTP 503 window. The model alert policy detected zero of one issue windows with zero alerts across 0.0192 healthy holdout hours. [Measured results](benchmarks/controlled-loopback.json)

## Real-world validation milestone

- A read-only reliability CLI summarizes live sample coverage, maintenance exclusions, unexpected gaps, service transitions and SQLite integrity from a standalone backup. Incident Replay now exports unsuccessful service responses and observed recovery without endpoint identifiers. The field results show rule and experimental model detections and misses.
- A 66.943-second cloud Linux pilot observed HTTP 204, 503 and 204 on one connected virtual Ethernet interface. The rule classified the 503 as a service error. The CLI counted one outage and one recovery, and the same events were available from a restored backup. Coverage was 97.303% because the measured window began 1.805 seconds before the first sample. [Redacted pilot report](benchmarks/field-linux-pilot.json)
- 50 backend, 2 frontend unit and 4 Chromium tests passed on Linux. Backend coverage was 88.17%. The production build, Ruff and MyPy passed. Physical Windows and Linux Wi-Fi checks, both 48-hour runs and the labeled field evaluation remain pending. [Field procedure](docs/HARDWARE_VALIDATION.md#run-the-windows-and-linux-release-checks)

## Incident at a glance

- Overview opens and loads the last 15 minutes of Incident Replay. Replay includes 15-, 30-, and 60-minute presets and retains custom windows. The summary reports the latest service and connection changes, sample count, and recorded collection gaps. Each recorded summary item focuses its timeline evidence and marks its time when chart data is available.
- Replay responses and redacted downloads include a stable event `type`. The API route, export filename and database schema are unchanged. Field labels continue to use the window returned by Replay.
- 51 backend, 2 frontend unit and 7 Chromium tests passed, with 88.18% backend coverage. The production build, Ruff and MyPy passed. The Chromium tests checked keyboard focus and chart markers at 1440 and 390 pixels, missing chart data, rapid range changes and live redacted exports. The rebuilt workspace server also opened a live 15-minute replay from Overview.

## GitHub release validation

- A fresh clone from `main` installed successfully on Linux, built the dashboard, and started SQLite monitoring. The local release checks passed with 51 backend tests, 2 frontend unit tests, 7 Chromium workflows, and 88.18% backend coverage. The dependency audits found zero known vulnerabilities.
- Hosted CI passed the Ubuntu and Windows backend suites and the frontend browser suite. The workflow uses Chrome supplied by the Ubuntu runner. [GitHub Actions run](https://github.com/Mohan99633/NetSense-AI/actions/runs/46132270517)

## Open-source preview

- The project uses the MIT license and includes contribution guidance and issue templates. The versioned release ZIP distributes the prebuilt dashboard, Windows and Linux launchers, and third-party notices. Python 3.12 is required, and first launch installs runtime dependencies.
- The local Linux package check verified a fresh install, loopback startup, an offline second launch with the existing environment, and settings persistence across extracted copies. GitHub Actions checks the exact ZIP on Ubuntu and Windows before publishing a versioned prerelease. [Quick-start guide](docs/QUICKSTART.md)

## External validation still outstanding

- Physical Windows and Linux Wi-Fi, roaming, sleep/resume and adapter handoffs require suitable hosts. The cloud kernel denies ICMP sockets to this user. That outcome is reported as unsupported.
- Multi-day reliability and representative independently labeled field sessions are still needed to characterize stability and model accuracy. Controlled service tests, benchmarks and simulations have narrower scopes.
- Live Ollama and Gemini success paths require an available model or authorized provider credentials. The core and local assistant work offline.

The reusable cloud install and startup instructions are saved in the environment draft. Publishing the cloud environment is a separate step.

## Portable preview downloads

Version 0.2.0 adds separate x64 Windows and Linux ZIPs with a relocatable Python runtime, runtime dependencies, and the prebuilt dashboard. The source workflow and smaller Python-required ZIP remain available. User data stays in the existing per-user directory across updates. The Linux portable ZIP passed checksum, first launch, restart, and data-persistence checks locally. The tagged GitHub workflow gates publication on backend and portable launch checks for both platforms.
