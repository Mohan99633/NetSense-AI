# Start the NetSense AI preview

1. Choose the Windows x64 or Linux x64 ZIP from GitHub Releases. Extract the whole archive.
2. On Windows, double-click `start-windows.cmd`. On Linux, open a terminal in the extracted folder and run `bash start-linux.sh`.
3. The dashboard opens at `http://127.0.0.1:8000`. Keep the launcher window open while you use NetSense. Press Ctrl+C to stop it.
4. Start on **Overview**. Choose **Troubleshoot** for guided checks or **Review last 15 minutes** for recent incidents.

The ZIP for your platform includes everything NetSense needs to launch offline. The smaller ZIP without a platform suffix requires 64-bit Python 3.12 and installs dependencies online on first start.

## Keep your data

Release data is saved in `%LOCALAPPDATA%\NetSenseAI` on Windows and `${XDG_DATA_HOME:-$HOME/.local/share}/netsense-ai` on Linux. Extract an update into a new folder and use the new launcher. The same user data directory is used automatically. Each portable ZIP has its own bundled runtime.

To keep using a database from a source checkout, stop that app first and set `NETSENSE_DATA` to the absolute path of the existing directory containing `netsense.sqlite3`. Use the environment setting each time you start the release. Before upgrading, you can back up the database with `python scripts/backup.py /path/to/netsense.sqlite3 netsense-backup.sqlite3`.

## Solve a startup problem

- **The smaller ZIP asks for Python.** Choose the portable ZIP for your platform or install Python 3.12 from [python.org](https://www.python.org/downloads/) or your Linux package manager. Make it available to your launcher.
- **The launcher cannot find the runtime.** Extract the entire platform ZIP into one folder before running it.
- **Port 8000 is occupied.** Stop the local service using that port before starting NetSense.
- **The browser did not open.** Visit `http://127.0.0.1:8000` after the terminal says the app is ready.

The core app runs locally without an AI provider or an account. Wi-Fi availability depends on the adapter and operating system. Physical Wi-Fi testing, 48-hour reliability runs, and field ML alert validation remain outstanding. [Project documentation](https://github.com/Mohan99633/NetSense-AI)
