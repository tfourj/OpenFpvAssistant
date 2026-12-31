<img src="../src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="72">

# Structure

| Path | Contents |
|---|---|
| `src/openfpvassistant/duml.py` | Packs and finds DUML packets |
| `src/openfpvassistant/transport.py` | Finds and opens devices over USB bulk or serial |
| `src/openfpvassistant/udev.py` | Checks on Linux whether the user may open DJI devices and adds the udev rule |
| `src/openfpvassistant/zadig.py` | Downloads, checks and opens Zadig on Windows |
| `src/openfpvassistant/windriver.py` | Finds the device's driver on Windows and picks how to open it |
| `src/openfpvassistant/usb0.py` | Opens devices through the Windows driver from DJI Assistant 2 |
| `src/openfpvassistant/rndis.py` | USB network interface of the goggles, without a driver |
| `src/openfpvassistant/tcp.py` | Small TCP client for that interface |
| `src/openfpvassistant/ftp.py` | Uploads a file over FTP, not used by updates |
| `src/openfpvassistant/update.py` | Sends a version as packets and installs it, on goggles, Air Units or pretend ones |
| `src/openfpvassistant/device.py` | Read requests and their replies |
| `src/openfpvassistant/activation.py` | Activation messages and server request |
| `src/openfpvassistant/activator.py` | Runs an activation, or only its first part |
| `src/openfpvassistant/connected.py` | Activates or updates connected goggles |
| `src/openfpvassistant/activation_server.py` | Posts an activation request to DJI or a test server |
| `src/openfpvassistant/account.py` | Keeps the DJI user ID, or reads it from Assistant's settings |
| `src/openfpvassistant/login.py` | Signs in to a DJI account |
| `src/openfpvassistant/aes.py` | AES decryption for those settings |
| `src/openfpvassistant/signing.py` | Reads the signing values from an installed DJI Assistant 2 |
| `src/openfpvassistant/assistant.py` | Finds the files needed from DJI Assistant 2, or takes them out of its installer |
| `src/openfpvassistant/firmware.py` | Version list, signed config and checked downloads |
| `src/openfpvassistant/log.py` | Recent messages, requests and errors for the Logs view and the saved log file |
| `src/openfpvassistant/cache.py` | Keeps DJI's version lists and configs for the app window |
| `src/openfpvassistant/known.py` | Built-in versions, merged with DJI's list in the app window |
| `src/openfpvassistant/about.py` | Version and commit shown in the app |
| `src/openfpvassistant/settings.py` | Keeps the choices from the settings page |
| `src/openfpvassistant/outgoing.py` | Sends all web requests of the app |
| `src/openfpvassistant/releases.py` | Looks for a newer version of the app on GitHub |
| `src/openfpvassistant/server.py` | Local server behind the app window |
| `src/openfpvassistant/window.py` | Opens the app window |
| `src/openfpvassistant/web/index.html` | Page shown in the app window, built from `ui/` and not in this repo |
| `ui/src/main.tsx`, `ui/src/App.tsx` | Start and frame of the page |
| `ui/src/pages/` | Start page, device and firmware page, settings |
| `ui/src/dialogs/` | Dialogs, such as sign in, activation and update |
| `ui/src/components/` | Parts that several pages use |
| `ui/src/state/` | What the page knows and does, such as finding devices and following downloads |
| `ui/src/lib/` | Requests to the app, their types and small helpers |
| `ui/src/styles.css` | Look of the page |
| `ui/src/test/` | Tests of the page |
| `ui/vite.config.ts` | Builds the page into one file |
| `src/openfpvassistant/web/icon.svg` | App icon, drawn for this project |
| `src/openfpvassistant/web/icon.png` | The same icon as the window uses it |
| `src/openfpvassistant/cli.py` | Commands |
| `src/openfpvassistant/simulator.py` | Pretend devices and activation server for tests and `--demo` |
| `packaging/` | Builds and checks the app for macOS, Windows and Linux |
| `.github/workflows/build.yml` | Builds all three on GitHub |
| `.github/release-notes.md` | Start of the notes for each release |
| `docs/usage.md` | Commands, what is sent and what is saved |
| `docs/development.md` | Running from source, tests and builds |
| `docs/protocol.md` | What was traced in DJI Assistant 2 |
| `docs/images/` | Screenshots in the README, taken with `--demo` |
| `tests/` | Tests, run without a device or network |
