<div align="center">

<img src="src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="140">

# OpenFpvAssistant

An open source alternative to [DJI Assistant 2 (Consumer Drones Series)](https://www.dji.com/downloads/softwares/dji-assistant-2-consumer-drones-series)
for FPV goggles and air units. It does not replace the older FPV Series app.

| Start page | Device and firmware |
|:---:|:---:|
| <img src="docs/images/home.png" alt="Start page with a connected device and the firmware browser"> | <img src="docs/images/device.png" alt="Device details and firmware versions"> |
| **Activation** | **Settings** |
| <img src="docs/images/activation.png" alt="Activation dialog"> | <img src="docs/images/settings.png" alt="Settings with device, account and storage"> |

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
| Tell about new versions of the app | ✅ Works, also for beta versions |
| Install an update | ✅ Works on a Goggles N3, tried between 01.00.0100, 01.00.0900 and 01.00.1000, also back to an older version<br>❓ Not tried on a Goggles 3, O4 Air Unit or O4 Air Unit Pro<br>See [how it works](docs/protocol.md#update) |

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
| Windows | ✅ |
| Linux | ✅ Connecting and downloading on Ubuntu 26.04<br>❓ Installing an update |

## Install

Download the file for your system from [Releases](../../releases/latest). The app is not signed by Apple or Microsoft, so
the system warns on the first start.

| System | File | How to install |
|---|---|---|
| macOS, Apple Silicon | `macos-arm64.dmg` | Open it and drag the app to **Applications**. Start it, then allow it under **System Settings > Privacy & Security** |
| Windows | `windows-x64-setup.exe` | Start it and choose **Install**. If Windows warns, choose **More info > Run anyway**. Without DJI Assistant 2, choose a [USB driver](docs/usage.md#usb-driver-on-windows) once |
| Windows, portable | `windows-x64-portable.zip` | Extract it and start `OpenFpvAssistant.exe`. Settings are saved in `%APPDATA%`, as with the installer |
| Linux | `linux-x64.tar.gz` | Extract it and start `OpenFpvAssistant` in the folder. Allow [USB access](docs/usage.md#usb-access-on-linux) once |

To update on Windows, start the new installer. It asks to close the app if it is open. Uninstalling keeps your settings and downloads.

On the first start, the app may ask for two files from DJI Assistant 2 (Consumer Drones Series). Choose **Get from DJI** to
download them from DJI's server.

## Use

1. Close DJI Assistant 2, since only one app can use the device.
2. Connect the device over USB and turn it on.
3. Select it once it shows up in the app to see its details, activate it or install a firmware version.

Activation needs a DJI account. It sends the serial number, firmware version and your DJI user ID to DJI.

> [!WARNING]
> A failed update can leave the device unusable. Keep it connected and powered until the update is done.

If something fails, open **Logs** and add them to your bug report. Passwords, serial numbers, user IDs and keys are left
out.

## More

- [Usage](docs/usage.md): command line, what is sent to the device and DJI, saved files
- [Development](docs/development.md): run from source, test and build
- [Protocol](docs/protocol.md): how activation and updates work
- [Structure](docs/STRUCTURE.md): files in this repo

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

## License

[MIT](LICENSE)
