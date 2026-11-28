# Hardware validation

NetSense reports which measurements it has observed on the current host. Open **Measurement readiness** on Overview after two monitor samples. Record the platform, adapter type, tools, and any unavailable capability with the result.

Use an authorized service if you need DNS, TCP, HTTP or TLS coverage. Work from the machine's local dashboard, especially during disconnect testing. Only change connectivity when it is safe to interrupt that machine.

| Scenario | What to do | What to verify in Incident Replay |
|---|---|---|
| Ethernet | Start monitoring on a wired link. Observe a normal baseline. Where interruption is safe, unplug and reconnect locally. | Link or selected-interface changes appear around the operator's recorded time. Unavailable probes remain missing. |
| Wi-Fi | Observe a connected wireless adapter with OS Wi-Fi capabilities enabled. Run a guided baseline and repeat the same checks after changing position. | Signal and gateway measurements appear when supported. Comparison marks unavailable results inconclusive. |
| Sleep and resume | Record the sleep and resume times. Resume the host and wait for sampling. | The replay marks a measurement gap. The charts do not interpolate over the gap or blame it on Wi-Fi. |
| Adapter change | Switch from Wi-Fi to Ethernet or the reverse using OS controls. | Replay records the selected interface change. Traffic lines break at the switch. The first new-interface counter sample has no rate. |
| Roaming | Use a network you control with two access points. Move between them without changing the selected interface. | A change appears if both access-point identifiers were observed. The downloaded replay omits them. |

Repeat the matrix on physical Windows and Linux systems. For exports, retain the redacted replay and independent notes about when each action occurred. An observed change around a recorded time supports a diagnosis but does not establish its cause.

## Label sessions for model evaluation

1. Use Incident Replay to load and label a non-overlapping healthy session of at least 60 samples with usable variation in two model features.
2. Record separate later healthy and issue sessions on the same interface. Label the issue from direct observation, independently of the model. Keep windows narrow and end them before a different condition begins.
3. Select the sessions and run evaluation. NetSense sorts them by time regardless of selection order. It fits on earlier healthy sessions and scores later sessions without updating the live model.
4. Record the number of healthy observed hours with false alerts per hour and the number of issue sessions detected. Time outside sessions and gaps between samples are excluded. A zero rate measured over a short exposure provides limited evidence.

Manual labels live in the local database. They refer to retained samples. Removing a label leaves its measurements intact.

## Validation performed in the cloud

The cloud instance exposed a live Linux Ethernet interface and rolling traffic counters. Chromium exercised readiness, the guided suite, before/after comparison, redacted replay, and saving a label on measured cloud samples. Controlled fixtures exercise interface differences, observed roaming, sampling gaps, and chronological evaluation. Physical Windows hardware, Wi-Fi roaming, and sleep/resume were unavailable. No real-world anomaly alert rate has been established.

The controlled loopback outage benchmark additionally measured real HTTP failure and recovery against a locally owned service. Across 118 samples the application-error rule flagged the single issue window. The model alert policy missed that window. This controlled test covers a single host and service. [Recorded results](../benchmarks/controlled-loopback.json)

## Run the Windows and Linux release checks

Use one physical Windows device and one physical Linux device, or one dual-boot machine. Use a fresh NetSense install and a separate database for each operating system. Record the NetSense revision, OS build, adapter model and driver, connection type, and start and end times in UTC. For each row in the hardware matrix, record **Pass**, **Fail**, or **Unavailable**, the observed behavior, and the redacted replay filename. Repeat any failed case after the fix. Two authorized access points are required to validate roaming.

For an application outage, configure `NETSENSE_TEST_URL` for a service you control. Keep the host connected throughout the scenario. Observe a 2xx response, hold a controlled HTTP 503 response for at least 90 seconds, then return to 2xx. Record the times from the service independently. Incident Replay should show the unsuccessful HTTP response followed by recovery, with no link-down event during the incident. Export the window, and verify that the event details contain the HTTP statuses and omit the endpoint address.

### Run for 48 hours on each platform

1. Start NetSense with the authorized service configured and set its sampling interval to 10 seconds in Settings. Confirm live samples and service responses, then record the UTC start. Keep the same service and interval throughout the run.
2. Record any intentional maintenance windows in UTC. Observe the monitor over 48 elapsed hours, recording process exits and startup errors. Keep the service running during normal collection. Stop the validation clock at the planned UTC end.
3. Back up the database and run the read-only report from the repository root. The CLI uses only live measurement rows. Each sample covers up to 1.5 times the configured interval, ending sooner at the report or maintenance boundary. Report windows include their start and exclude their end. Repeated cached probes count once. A probe gap greater than 80 seconds at a 10-second sample interval leaves the intervening service state unknown. An outage without an observed recovery remains in the count.
4. Require at least 99% coverage outside planned maintenance and zero unhandled crashes. Restore the backup into a separate data directory as `netsense.sqlite3`, start NetSense against it, and confirm that it loads the expected recent replay. Keep the original database separate from the restore test.

Create the backup and JSON report on Linux:

```bash
.venv/bin/python scripts/backup.py data/netsense.sqlite3 field-backup.sqlite3
.venv/bin/python -m scripts.soak_report field-backup.sqlite3 \
  --start 2026-11-28T08:00:00Z --end 2026-11-30T08:00:00Z > soak-report.json
```

On Windows, use the same arguments with `.\.venv\Scripts\python.exe`. Replace the example start and end with the measured window. Add `--maintenance START END` once per known maintenance period. The CLI checks SQLite integrity first and opens the standalone backup without writing to it. Share only the redacted report and replay. The backup itself can contain device and network identifiers.

### Record model results

On each platform, use one healthy baseline with at least 60 scorable samples and later non-overlapping windows from the same interface. Three 50-minute healthy windows leave room for gaps while targeting at least two scored healthy hours. Label at least three later incidents from the operator or service log independently of NetSense, including the HTTP 503 case. Keep each labeled window under one hour and use at most 12 labels in one evaluation.

Record the scored healthy hours, rule findings and misses, experimental model alerts and misses, and false model alerts per observed healthy hour. Publish these numbers with the tested platform and adapter. If a run misses the data minimum, record the shortfall and collect more observations before making an accuracy claim.
