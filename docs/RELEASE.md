# Release checks

1. Perform the documented setup in a clean checkout. Start one server with the intended data directory. Confirm the dashboard loads and GET `/api/v1/health` reports collection.
2. Run the backend suite with coverage, the frontend unit tests, the production build, and the Chromium workflows. Run Ruff, MyPy and dependency audits. The CI workflow also runs backend checks on Windows.
3. Verify the platform matrix on each operating system you intend to support. Retain redacted evidence for missing measurements, AP changes, link transitions and resume after sleep. [Validation matrix](HARDWARE_VALIDATION.md)
4. Exercise cancellation, a local service interruption and recovery, report export, database backup and restart. When shipping optional integrations, verify the actual tool versions alongside the core checks. [Optional tools](OPTIONAL_TOOLS.md)
5. Record the tested revision, outcomes, benchmark scope and outstanding exceptions before publishing. [Implementation status](../IMPLEMENTATION_STATUS.md)

## Publish a preview

Merge the release changes to `main` and wait for its ZIP checks on Ubuntu and Windows. Keep the frontend package version, backend OpenAPI version, and preview release notes aligned. Create a matching version tag, such as `v0.1.0`, on the validated commit and push that tag. GitHub Actions builds the ZIP and checksum from the tag, runs both distribution checks, and publishes a prerelease after they pass.

Verify the public ZIP and checksum on the release page after publication. A failed tagged run leaves the version unpublished. Fix the cause and use a new version tag if the fix changes the source.

Starting with v0.2.0, the release workflow builds a portable ZIP on each target OS from the verified dashboard archive. Each ZIP embeds the managed Python runtime and native wheels for that platform, including their license notices. Both portable smoke tests run with the Python package index disabled and verify startup from an extracted copy and persistence across an update.
