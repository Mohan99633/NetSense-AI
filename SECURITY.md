# Security

Run the app on loopback with one trusted local user. Remote or shared deployment requires authentication, transport security, account isolation, and a separate threat model.

Set NETSENSE_TEST_URL only to a service you are authorized to check. Protocol checks use configured DNS or the selected service and preserve certificate validation. They leave redirects to the operator. The interface and ICMP diagnostics read local configuration. Nearby Wi-Fi reporting reads the OS-provided list and rate-limits refreshes. The optional resolver probe targets only the IP configured in NETSENSE_DNS_SERVER. Native subprocesses use fixed argument arrays and timeouts. Bounded iPerf3 transfers target only loopback.

The SQLite database and exports may contain interface names, network addresses, names of nearby Wi-Fi networks, and diagnostic context. Protect the data directory and backups using operating system permissions. CSV output protects formula-like cells and HTML reports escape untrusted fields. Packet payloads and wireless passwords are not collected. Optional Ollama receives a diagnosis only when selected and is accessed through loopback. Gemini requires a key in the backend process and explicit consent per request. Its prompt may contain only a known metric name and a numeric value. The browser question, endpoint identity, credentials, and raw test data are excluded from that prompt.

Run npm audit and pip-audit against the Linux dependency lock before release. Report vulnerabilities privately to the project maintainer.

Incident replay downloads contain measurement time, derived events, numeric values, status, and window-local interface aliases. Raw interface names, IP and DNS addresses, endpoint targets, Wi-Fi names, and access point identifiers are omitted. Timing and traffic measurements may still be sensitive.

Native ns-3 experiments run in the simulator process. MQTT publishing is opt-in, uses a fixed loopback broker and topic, and transmits only simulated heartbeats. The offline Scapy command reads an operator-selected local capture and emits aggregate frame counts.
