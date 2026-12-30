<div align="center">

<img src="src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="140">

# OpenFpvAssistant

An open source alternative to DJI's Assistant app, DJI Assistant 2, for FPV goggles.

| Start page | Device and firmware | Activation |
|:---:|:---:|:---:|
| <img src="docs/images/home.png" alt="Start page with a connected device and the firmware browser"> | <img src="docs/images/device.png" alt="Device details and firmware versions"> | <img src="docs/images/activation.png" alt="Activation dialog"> |

</div>

> [!NOTE]
> **Not affiliated with DJI.** This project is not made, endorsed or supported by DJI. DJI and its product names are
> trademarks of their owner and are used here only to say what the app works with.

## Features

| Feature | State |
|---|---|
| List, compare and download firmware | ✅ Works |
| Show product, firmware, serial number and activation status | ✅ Works |
| Sign in to a DJI account | ✅ Works, with Google's captcha when DJI asks for it |
| Activate a device | ✅ Works on a Goggles N3<br>❓ Not tried on a Goggles 3, O4 Air Unit or O4 Air Unit Pro<br>See [how it works](docs/protocol.md#activation) |
| Install an update | ✅ Works on a Goggles N3, tried once from 01.00.0100 to 01.00.0900<br>❓ Not tried on a Goggles 3, O4 Air Unit or O4 Air Unit Pro<br>See [how it works](docs/protocol.md#update) |

## Compatibility

✅ Works | ❌ Not supported | ❓ Not tested

| Device | Device info | Firmware list | Activation | Update |
|---|---|---|---|---|
| DJI Goggles 3 | ✅ | ✅ | ❓ | ❓ |
| DJI Goggles N3 | ✅ | ✅ | ✅ | ✅ |
| DJI O4 Air Unit | ❓ | ✅ | ❓ | ❓ |
| DJI O4 Air Unit Pro | ❓ | ✅ | ❓ | ❓ |
| Other DJI devices | ❓ | ❓ | ❌ | ❌ |

| System | State |
|---|---|
| macOS | ✅ |
| Windows, Linux | ❓ |

The app only sends the read requests in `device.py` to a real device, except for three commands. `activate --blocks`
sends the device your DJI user ID once, shows what it answers and stops. `activate` also sends the serial number,
firmware version and your user ID to DJI and writes DJI's reply to the device, after you type `activate`. An O4 Air Unit
is then restarted. **Start Activation** in the app window does the same. `update` sends a downloaded version to a
Goggles 3, Goggles N3, O4 Air Unit or O4 Air Unit Pro after you type `send` and installs it only after you type `install`. **Download &
Install** in the app window does the same and downloads the version first if needed. A failed installation can leave the device unusable.

## Install

Download the app for macOS on Apple Silicon, Windows or Linux from [Releases](../../releases). It is not signed by Apple
or Microsoft, so the system warns on the first start. On macOS, allow it under **System Settings > Privacy & Security**.

To run it from source instead, you need Python 3.10 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/openfpvassistant
```

On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.

Firmware, sign in and activation need two files from the macOS version of DJI Assistant 2, version 2.1.43.0, also on
Windows and Linux. If it is not in Applications, the app window asks for them. It can take them out of the installer on
DJI's server or a `.pkg` you already have, and keeps only those two. To use a copy from somewhere else, point to
`DJIService`, with `libDJIGlsService.dylib` in the same folder.

```sh
export OPENFPV_SERVICE=path/to/DJIService
```

The app reads the values DJI's servers check requests with from those files. The values are never shown, and they are
not in this repo. Firmware requests send no login or serial number.

## Use

```sh
openfpvassistant                                  # app window
openfpvassistant app --demo                       # app window with a pretend device
openfpvassistant app --browser                    # in your browser instead
openfpvassistant info                             # connected device
openfpvassistant sign-in                          # asks for your DJI email and password
openfpvassistant sign-out
openfpvassistant listen                           # what the device sends on its own
openfpvassistant activate                         # shows the device, then activates once you type activate
openfpvassistant activate --check                 # can the key and user ID be read, sends nothing
openfpvassistant activate --blocks                # send the device your user ID, then stop
openfpvassistant activate --demo                  # activation on a pretend device
openfpvassistant update FOLDER                    # send the version in this folder, then install it once you confirm
openfpvassistant update --demo                    # update on a pretend device
openfpvassistant list
openfpvassistant compare 01.00.1600 01.00.1700
openfpvassistant download 01.00.1700
```

`--demo` can name the device to pretend: `zv300`, `zv902`, `za530` or `za5305`.

Close DJI Assistant 2 before connecting a device, since only one app can use the USB interface. If the device answers
nothing, the app resets its USB link once. Downloads go to `firmware` in the folder listed below, or to another one with
`--folder`. A module is kept only when its size and MD5 match DJI's config.

The app window keeps DJI's version list for 6 hours, and the configs it has read, in `cache` in the same place.
**Check again** asks DJI for them anew. Versions that DJI removed from its list are shown too, but cannot be downloaded.

Signing in sends the email and password once to DJI's account server. Only the user ID and a shortened email such as
`pi•••@example.com` are saved. Without a sign in here, the app uses the account from DJI Assistant 2. With both,
choose one from the account menu in the app window. If DJI asks for a captcha, solve it in the app window. It comes
from DJI and Google, and only Google's kind is supported.

**Logs** in the app window lists USB messages, requests and errors since the app was started. They leave out
passwords, serial numbers, user IDs and keys, so they can be added to a bug report. They are also saved in `log.txt`,
which survives a crash. Older entries are in `log.txt.old`, and each file stays below 2 MB:

| System | Folder |
|---|---|
| macOS | `~/Library/Application Support/OpenFpvAssistant` |
| Windows | `%APPDATA%\OpenFpvAssistant` |
| Linux | `~/.config/OpenFpvAssistant` |

## Build

`.github/workflows/build.yml` builds the app for macOS on Apple Silicon, Windows and Linux. Start it under **Actions**,
or push a tag like `v1.0.0` to also get a draft release. To build on your own system:

```sh
.venv/bin/pip install -e '.[package]'
.venv/bin/pyinstaller packaging/app.spec          # on Linux, install 'pywebview[pyside6]' first
packaging/make_dmg.sh dist OpenFpvAssistant.dmg   # only on macOS
```

## Legal

This is not legal advice, and laws differ between countries.

- The protocol was worked out by studying DJI Assistant 2 so that other software can work with the goggles. Some
  countries allow this for interoperability, such as the EU under Article 6 of Directive 2009/24/EC, with conditions.
- DJI's terms may still forbid it. Using this app could affect your DJI account or warranty.
- This repo has no DJI code, firmware, keys or logos. The app reads what it needs from your own copy of DJI Assistant 2.
- Downloaded firmware belongs to DJI. Do not share it.
- Activation goes through DJI's own server with your account. The app does not bypass it.
- Use it only with devices and accounts that are yours, at your own risk. There is no warranty, see [LICENSE](LICENSE).
- The builds contain other open source software, such as libusb and, on Linux, Qt. Its licences are in
  `THIRD-PARTY-LICENSES.txt` in each build.

## Test

```sh
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

See [docs/STRUCTURE.md](docs/STRUCTURE.md) for the files and [docs/protocol.md](docs/protocol.md) for the protocol.

## License

[MIT](LICENSE)
