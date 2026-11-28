# Architecture

NetSense AI is a FastAPI application with a single server process and disposable computation workers. Its runtime coordinates an async monitor and one active diagnostic suite. Modules handle native adapters, endpoint checks, anomaly detection, deterministic simulation, and storage. Pure functions cover counter deltas, health, detection, and simulation so they can be tested with deterministic inputs.

## Persistence and concurrency

The versioned SQLite database uses WAL and transactional writes. A tagged records table indexes kind, source, and timestamp. Stable keys represent the active settings, active model snapshot, current virtual-device scenario, and each progressively updated diagnostic run. Individual measurements and simulation results get new IDs. Schema version 1 is initialized automatically. An unknown schema version stops startup.

Only live samples enter live history and model training. Simulation results have a separate record kind and source. The simulator runs with an explicit seed. Live status exposes its collection timestamp, and startup marks restored readings as historical until sampling succeeds. WebSocket queues hold one update to bound memory when a client falls behind.

The monitor applies the retention interval to metrics, incidents, test runs, Wi-Fi observations and simulation history. Current settings, the active model and the latest virtual-device scenario persist. Backup uses SQLite's online backup API. Model restoration rebuilds the estimator from a bounded JSON projection with schema and dependency versions. Loading the database does not deserialize pickle objects.

## Health score

| Metric | Weight | Best anchor | Worst anchor |
|---|---:|---:|---:|
| Gateway latency | 20% | 20 ms | 250 ms |
| Packet loss | 25% | 0% | 15% |
| Link stability | 20% | 100% | 60% |
| DNS time | 10% | 25 ms | 400 ms |
| Wi-Fi signal | 15% | −45 dBm | −88 dBm |
| Path throughput | 10% | 100 Mbps | 0 Mbps |

Available qualities are interpolated and clamped, then weighted and normalized by coverage. An available metric deducts its weighted deficit from its best quality. The essentials are gateway latency, loss, and observed link stability. Category thresholds are 90 Excellent, 75 Good, 60 Fair, 40 Poor, and 0 Critical. Current live loopback throughput is excluded from path throughput scoring.

## Execution boundaries

The API rate-limits requests, validates typed inputs, limits accepted request bodies, and requires a loopback Host. Browser web socket connections have a local origin check and subscriber cap. The default listener is loopback. Endpoint tests use a process-configured URL, and throughput uses one local port. Test runs are cancellable between and during supported I/O operations. Model operations and simulations use bounded inputs and run in cancellable child processes. Only the server process can publish a completed result to SQLite. A local anonymous pipe carries the worker result back to its parent. Background job status is bounded to sixteen in-memory records.


## Investigations, replay, and alerting

Guided investigations reference ordinary diagnostic runs and use the same local scheduling and test limits. The comparison is conservative when the sampled route, selected interface, service configuration, or thresholds differ between runs. Results remain subject to retention. Incident replay projects only allowed numeric and state fields from retained observations, with per-export interface labels. It infers collection gaps from sample timestamps and associates events with existing test timestamps. It does not interpret a sampling gap as a link failure.

The live model produces an exploratory score on each scorable sample. An alert requires three consecutive flags with independent degradation evidence, then stays active until the streak clears. A five-minute cooldown applies per active model and selected interface scope. Labeled field evaluation builds a separate model with an earlier healthy training segment and later holdouts. Labels reference disjoint retained windows. Collection gaps and time outside labeled sessions are excluded from the healthy-hour denominator.
