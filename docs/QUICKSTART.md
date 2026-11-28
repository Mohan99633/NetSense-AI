# Start the NetSense AI preview

1. Install 64-bit Python 3.12 on your Windows or Linux x86-64 computer. On Linux, also install your distribution's Python 3.12 virtual environment package if it is separate.
2. Extract the release ZIP into a folder you can write to. On Windows, double-click `start-windows.cmd`. On Linux, open a terminal in the extracted folder and run `bash start-linux.sh`.
3. The first launch uses the internet to install Python dependencies. The dashboard opens in your browser at `http://127.0.0.1:8000`. You can also open the URL manually. Keep the terminal open while you use NetSense. Press Ctrl+C to stop it.

## Keep your data

Release data is saved in `%LOCALAPPDATA%\NetSenseAI` on Windows and `${XDG_DATA_HOME:-$HOME/.local/share}/netsense-ai` on Linux. Extract an update into a new folder and use the new launcher. The same user data directory is used automatically. A new ZIP creates its own Python environment on first launch.

To keep using a database from a source checkout, stop that app first and set `NETSENSE_DATA` to the absolute path of the existing directory containing `netsense.sqlite3`. Use the environment setting each time you start the release. Before upgrading, you can back up the database with `python scripts/backup.py /path/to/netsense.sqlite3 netsense-backup.sqlite3`.

## Solve a startup problem

- **Python is missing or the version is wrong.** Install Python 3.12 from [python.org](https://www.python.org/downloads/) or your Linux package manager. Make it available to your launcher.
- **The install failed.** Check internet connectivity and that the extracted folder is writable, then run the launcher again.
- **Port 8000 is occupied.** Stop the local service using that port before starting NetSense.
- **The browser did not open.** Visit `http://127.0.0.1:8000` after the terminal says the app is ready.

The core app runs locally without an AI provider or an account. Wi-Fi availability depends on the adapter and operating system. Physical Wi-Fi testing, 48-hour reliability runs, and field ML alert validation remain outstanding. [Project documentation](https://github.com/Mohan99633/NetSense-AI)
