# NetSense AI v0.1.0 Preview

Download `NetSense-AI-v0.1.0.zip`, extract it, and run `start-windows.cmd` on Windows or `bash start-linux.sh` on Linux. The ZIP includes the prebuilt dashboard. Install 64-bit Python 3.12 first. Internet access is required for the first launch to install Python dependencies.

NetSense runs on your machine and opens at `http://127.0.0.1:8000`. The quick-start guide in the ZIP covers startup, data locations, and updates. The accompanying SHA-256 file can be compared with the output from `sha256sum` on Linux or `Get-FileHash -Algorithm SHA256` on Windows.

This preview passes automated backend and distribution tests on Ubuntu and Windows. Physical Wi-Fi testing, 48-hour reliability runs, and field ML alert validation remain pending. The source is available under the MIT license.
