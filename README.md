# PrintEzy PrinterService

Windows-only standalone Python printer monitoring service for PrintEzy. It is independent from Electron and Flask, and can later be launched by Electron through `subprocess`, `child_process`, or any other process runner without changing the service core.

## Requirements

- Windows 10 or Windows 11
- Python 3.12+
- Installed Windows printer driver and Print Spooler service

## Installation

```powershell
cd E:\printer-service
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks virtual environment activation, run:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## Configuration

Settings are loaded from `.env` using `python-dotenv`.

```env
BACKEND_URL=http://127.0.0.1:5000
PRINTER_CHECK_INTERVAL=5
QUEUE_CHECK_INTERVAL=1
DEFAULT_PRINTER=
```

- `BACKEND_URL`: reserved for future Flask integration.
- `PRINTER_CHECK_INTERVAL`: printer status polling interval in seconds.
- `QUEUE_CHECK_INTERVAL`: queue polling interval in seconds.
- `DEFAULT_PRINTER`: optional exact Windows printer name. Leave blank to use the Windows default printer.

## Running

```powershell
python app.py
```

Stop the service with `Ctrl+C`. The main thread coordinates shutdown and both monitor threads exit gracefully.

## Project Structure

```text
printer-service/
  app.py
  backend.py
  config.py
  job_tracker.py
  logger.py
  hardware_monitor.py
  printer_manager.py
  printer_status_monitor.py
  queue_monitor.py
  utils.py
  requirements.txt
  .env
  logs/
    printer.log
  README.md
```

## How Printer Detection Works

`PrinterManager` combines three Windows information sources instead of trusting one field:

- Windows Print Spooler through `pywin32` and `win32print`
- WMI `Win32_Printer`
- WMI `Win32_PnPEntity` for USB / Plug and Play presence

The spooler is still used to read installed printers, the default printer, driver, port, attributes, queue, and jobs. WMI adds fields that many drivers expose more reliably:

- Printer name
- Windows default printer
- Driver name
- Port name
- Spooler status flags
- Printer attributes
- WMI `PrinterStatus`
- WMI `WorkOffline`
- WMI `ExtendedPrinterStatus`
- WMI `Availability`
- WMI `DetectedErrorState`
- Plug and Play USB presence
- Whether the printer is default

Relying only on `win32print.GetPrinter(...).Status` is unreliable. Many Windows drivers from vendors such as Samsung, HP, Canon, Brother, Epson, Xerox, and Ricoh can return `Status = 0` even when a USB printer is unplugged. In this service, `Status = 0` means "no spooler status flags were reported"; it is not treated as proof that the physical printer is ready.

For USB printers, `hardware_monitor.py` checks Plug and Play devices and marks the printer disconnected when the underlying USB printer device is missing. This catches the common case where a printer remains installed in Windows while the actual USB cable or device is absent.

The service selects `DEFAULT_PRINTER` from `.env` when configured. Otherwise it uses the Windows default printer. If no default exists, it falls back to the first detected printer.

## How Printer Status Monitoring Works

`PrinterStatusMonitor` runs on its own thread and polls the selected printer every `PRINTER_CHECK_INTERVAL` seconds. `PrinterManager` merges spooler, WMI, and USB information into a single `PrinterInfo` object:

- `name`
- `driver`
- `port`
- `installed`
- `connected`
- `default`
- `spooler_status`
- `wmi_status`
- `printer_status`
- `work_offline`
- `error_state`
- `availability`
- `detected_error`
- `usb_present`

The final state is chosen in this priority order:

- `NOT_INSTALLED`
- `DISCONNECTED`
- `OFFLINE`
- `PAPER_OUT`
- `PAPER_JAM`
- `PRINTING`
- `BUSY`
- `PAUSED`
- `ERROR`
- `READY`

The monitor only reports status changes, which avoids repeated duplicate messages while a printer remains in the same state.

## Diagnostics Mode

Run diagnostics to inspect raw fields returned by Windows and each printer driver:

```powershell
python app.py --diagnostics
```

Diagnostics prints JSON containing:

- `win32print.GetPrinter()` data for every installed printer
- Raw WMI `Win32_Printer` rows
- Raw WMI `Win32_PnPEntity` rows for USB and printer-like devices

Use this mode when validating different manufacturers because each driver can expose different combinations of spooler, WMI, and Plug and Play fields.

## How Queue Monitoring Works

`QueueMonitor` runs on a separate thread and polls the selected printer queue every `QUEUE_CHECK_INTERVAL` seconds using `win32print.EnumJobs`. It keeps the previous queue snapshot and compares it with the latest snapshot.

It detects:

- Queued
- Spooling
- Printing
- Completed
- Deleted
- Cancelled
- Error
- Removed from the queue

Each job is tracked by Windows `JobId`. `JobTracker` stores document name, owner, pages, submitted time, printer name, and current status. The queue monitor maintains a deduplication set so the same event for the same `JobId` is not reported more than once.

## Logging

Logs are written to:

```text
logs/printer.log
```

The logger records application start and stop, printer detections, status changes, queue changes, backend requests, and errors. Log files rotate at 5 MB with 5 backups.

## Backend Communication

`BackendClient.send_event(event_type, data)` currently prints JSON to the console:

```json
{
  "event": "JOB_CREATED",
  "printer": "HP LaserJet",
  "jobId": 45,
  "time": "2026-07-05T10:00:00+00:00"
}
```

Future Flask integration can be enabled in `backend.py` by uncommenting the `requests.post` line and adding a Flask route such as `/printer-events`.

## Testing Instructions

1. Open PowerShell on Windows 10/11.
2. Create and activate the virtual environment:

   ```powershell
   cd E:\printer-service
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

4. Confirm Windows has a default printer:

   ```powershell
   rundll32 printui.dll,PrintUIEntry /y /n "Your Printer Name"
   ```

   You can also set it from Windows Settings.

5. Run the service:

   ```powershell
   python app.py
   ```

6. Print from Notepad:

   - Open Notepad.
   - Type a few lines.
   - Press `Ctrl+P`.
   - Select the monitored printer.
   - Click Print.

7. Print a PDF:

   - Open any PDF in Edge, Adobe Reader, or another PDF viewer.
   - Print to the monitored printer.

8. Observe console events. Expected output includes messages like:

   ```text
   [INFO] Printer detected: HP LaserJet (default)
   [INFO] Job Created: JobId=45, Document=Untitled - Notepad
   [INFO] Job Started: JobId=45, Document=Untitled - Notepad
   [INFO] Job Completed: JobId=45, Document=Untitled - Notepad
   ```

9. Test error handling:

   - Pause the printer from Windows printer settings.
   - Disconnect or turn off a physical printer.
   - Cancel a queued job.

   The service should log warnings or errors and continue running.

## Electron Launch Compatibility

Electron can launch the service later without changing the Python code:

```javascript
const { spawn } = require("child_process");

const service = spawn("python", ["app.py"], {
  cwd: "E:\\printer-service",
  stdio: "pipe",
});
```

Keep the Python service as a separate process. Electron can read stdout JSON events now, and a future Flask backend can receive the same events over HTTP.
