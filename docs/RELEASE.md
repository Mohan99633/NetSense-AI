# Release checks

1. Perform the documented setup in a clean checkout. Start one server with the intended data directory. Confirm the dashboard loads and GET `/api/v1/health` reports collection.
2. Run the backend suite with coverage, the frontend unit tests, the production build, and the Chromium workflows. Run Ruff, MyPy and dependency audits. The CI workflow also runs backend checks on Windows.
3. Verify the platform matrix on each operating system you intend to support. Retain redacted evidence for missing measurements, AP changes, link transitions and resume after sleep. [Validation matrix](HARDWARE_VALIDATION.md)
4. Exercise cancellation, a local service interruption and recovery, report export, database backup and restart. When shipping optional integrations, verify the actual tool versions alongside the core checks. [Optional tools](OPTIONAL_TOOLS.md)
5. Record the tested revision, outcomes, benchmark scope and outstanding exceptions before publishing. [Implementation status](../IMPLEMENTATION_STATUS.md)
