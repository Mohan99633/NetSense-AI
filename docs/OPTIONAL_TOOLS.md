# Optional local integrations

## ns-3 wireless reference

The dashboard can run a native ns-3.43 infrastructure Wi-Fi experiment alongside its SimPy comparison. The ns-3 model uses one 802.11a access point, static stations at the specified distance, YansWifiChannel and 512-byte UDP application packets. Client count, distance, packet rate, duration and seed come from the simulator form. Throughput is application bytes received divided by the configured traffic duration. The tool reports actual counts from simulated senders and the sink.

On a Linux host with a C++20 compiler and ns-3.43 development libraries, run from the repository root:

```bash
g++ -O2 -std=c++20 integrations/ns3_wifi.cc -o .venv/bin/netsense-ns3-wifi \
  -lns3-applications -lns3-internet -lns3-wifi -lns3-mobility -lns3-network -lns3-core
source .venv/bin/activate
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open Network Simulator and select **Run ns-3 reference**. All traffic remains inside the native simulator. The normal/degraded SimPy comparisons also run their own Isolation Forest on at least 120 seconds of independent normal replications. A scenario with too few usable observations reports the reason.

## MQTT device heartbeats

With a local Mosquitto broker listening on loopback port 1883, install the Mosquitto command-line clients and start NetSense with `NETSENSE_MQTT=1`. Simulate a device scenario in Virtual Devices, then select **Publish simulated heartbeats**. The broker acknowledges one QoS 1 message containing each device's most recent heartbeat. The fixed topic is `netsense/simulated/devices`. To observe a publication, start this subscriber before pressing the button:

```bash
mosquitto_sub -h 127.0.0.1 -t netsense/simulated/devices -C 1 -W 30
```

## Offline capture summary

To inspect an existing classic PCAP that you are authorized to analyze, install Scapy in the project virtual environment and run the local command. It reports the link type, frame count, total on-wire bytes, and truncated frame count. The report contains aggregate metadata only.

```bash
.venv/bin/python -m pip install scapy==2.7.0
.venv/bin/python scripts/pcap_summary.py recording.pcap
```

## DNS and reliability checks

Set `NETSENSE_DNS_SERVER` to an authorized resolver's IP to enable a single nonrecursive UDP DNS probe. Even a DNS refusal establishes that the server responded. Use the separate DNS resolution check to verify name resolution.

For a reliability watch, set `NETSENSE_TEST_URL` to an authorized HTTP(S) service. In Network Testing select **Service reliability watch** and choose the probe count and interval. The server sends one HEAD at a time, spaced by 2–60 seconds, up to 1,440 times. The running summary and service state transitions are saved after each probe. Completed reports include failure and recovery counts, time between the first observed failure and the next success, and whether the last outage was still open. Cancelling preserves the observed portion. The watch runs once per suite, regardless of the retry setting for other checks.

## Background jobs

The dashboard requests model training, evaluation and simulations with `?background=true`. A successful submission returns HTTP 202 and a job URL in the Location header. GET that URL to retrieve status and the completed result. POST an empty JSON object to its `/cancel` endpoint to stop the worker. The server keeps the 16 most recent job records in memory. Completed model snapshots and simulations are stored in SQLite. Existing API callers can still wait for the result directly.
