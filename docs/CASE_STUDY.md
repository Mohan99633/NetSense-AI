# Engineering case study

## Uneven access to the same network measurements

Linux and Windows surface Wi-Fi information through different interfaces and units. Windows may report signal as a vendor or OS percentage. Linux can provide dBm through iw. The adapters keep these values separate so a percentage never becomes a fabricated dBm value. The cloud host presents an Ethernet interface, making it useful for verifying live counters and unavailable wireless states.

## Using multiple sources of evidence

Gateway reachability, DNS and HTTP cover different layers of one path. Probe replies give more evidence than an open TCP port alone. Gateway silence can also reflect ICMP filtering, which remains an alternative explanation in the diagnosis. The health score refuses to draw a conclusion when essential observations are missing. The same separation applies to passive AP counts and airtime occupancy.

## Working with a limited baseline

Statistical checks remain available while the detector collects observations. Isolation Forest handles multi-feature deviations and records what it was trained on. A high synthetic false-positive rate is a reason to keep its output as evidence for investigation. The synthetic evaluation does not establish production classification accuracy.

## Benchmarks

Run `python -m benchmarks.measure` on a prepared environment. The checked-in JSON records an in-process health request sample, process RSS before model training, wall and parent process CPU timings for short monitoring cycles, and synthetic model metrics. The measurements include local SQLite writes but exclude browser memory, network transit, external endpoint probes, and CPU consumed by OS child processes. Results depend on machine load and available adapters.

## What a controlled outage revealed

To test service-level failures independently of link failures, the validation harness kept a real loopback link up and made a local HTTP server return 503 during a known window. NetSense still measured a reachable host. A reachable server can return an application error, so the diagnostic engine records the HTTP status, time, and a verification step against service logs.

In the final 118-sample run, the rule engine identified the issue window. The model alert policy missed it. A link-level anomaly model has limited evidence for a service failure on a stable interface. The replay and report distinguish these outcomes. Reproduce the experiment with `.venv/bin/python -m benchmarks.controlled_link`. [Recorded results](../benchmarks/controlled-loopback.json)
