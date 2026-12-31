<img src="../src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="72">

# Usage

## Command line

The commands need the app [run from source](development.md#run-from-source).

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
nothing, the app resets its USB link once. Downloads go to `firmware` in the [app's folder](#logs), or to another one
with `--folder`. Each product has its own folder there, such as
`zv300/zv300-01.00.1500`. Versions that were saved before without the `zv300` folder are still found and stay where they
are. A module is kept only when its size and MD5 match DJI's config.

A download that is cancelled or loses its connection goes on where it stopped. After a lost connection, the app tries
again on its own a few times. The app window downloads two versions at once. Choose one to four under **Downloads** in
**Settings**.

## USB access on Linux

Linux only lets you open the device without root once a udev rule allows it. The app asks once a device is
connected: choose **Allow**, and the system may ask for your password. To do it yourself instead, run this and reconnect
the device:

```sh
sudo tee /etc/udev/rules.d/70-dji-usb.rules <<'EOF'
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="2ca3", TAG+="uaccess"
SUBSYSTEM=="tty", ATTRS{idVendor}=="2ca3", TAG+="uaccess"
EOF
sudo udevadm control --reload
```

## USB driver on Windows

The app works with the driver that DJI Assistant 2 (Consumer Drones Series) installs and with WinUSB, which comes with
Windows. It uses the one the device has. To use only one of them, choose it under **USB driver** in **Settings**.

If you have DJI Assistant 2 installed, there is nothing to do. Otherwise, choose WinUSB for one interface of the device
with [Zadig](https://zadig.akeo.ie/), interface 4 for the Goggles 3 and N3:

1. Choose **Show steps** next to **USB driver** in **Settings**, then **Download Zadig** and **Open Zadig**.
2. Pick **BULK Interface (Interface 4)** in the list. Leave the other interfaces alone. If it is not there, choose
   **Options > List All Devices**.
3. Choose **WinUSB** on the right of the arrow, then **Replace Driver** or **Install Driver**.
4. Reconnect the device.

To go back, open the interface in **Device Manager** under **Universal Serial Bus devices** and choose **Driver > Roll Back
Driver**.

The app gets Zadig from its [releases on GitHub](https://github.com/pbatard/libwdi/releases), looks for a newer one
before it opens it, and only opens it if its signature is valid. It is saved in `zadig` in the [app's folder](#logs).

## What is sent to the device

The app only sends the read requests in `src/openfpvassistant/device.py` to a real device, except for three commands.
`activate --blocks` sends the device your DJI user ID once, shows what it answers and stops. `activate` also sends the
serial number, firmware version and your user ID to DJI and writes DJI's reply to the device, after you type `activate`.
An O4 Air Unit is then restarted. **Start Activation** in the app window does the same. `update` sends a downloaded
version to a Goggles 3, Goggles N3, O4 Air Unit or O4 Air Unit Pro after you type `send` and installs it only after you
type `install`. **Download & Install** in the app window does the same and downloads the version first if needed. If
an installation fails, the device should still start its old version, as updates go to a second slot.

## Files from DJI Assistant 2

Firmware, sign in and activation need two files from DJI Assistant 2 (Consumer Drones Series) 2.1.43.0 for macOS, also on
Windows and Linux. If it is not in Applications, the app window asks for them. It can take them out of the installer on
DJI's server or a `.pkg` you already have, and keeps only those two. To use a copy from somewhere else, point to
`DJIService`, with `libDJIGlsService.dylib` in the same folder.

```sh
export OPENFPV_SERVICE=path/to/DJIService
```

The app reads the values DJI's servers check requests with from those files. The values are never shown, and they are
not in this repo. Firmware requests send no login or serial number.

## Connected devices

The app window looks every 1.5 seconds for DJI devices on USB, without opening them. It only sends a device its read
requests once after it is connected, and up to two more times if it does not answer yet. Turn this off in **Settings** to only
search with **Refresh**.

If the wrong device or none is found, turn on **Choose device manually** in **Settings**. **Choose device** on the start
page then lists all DJI devices on USB. The chosen one is used until it is disconnected.

## Version list

The app window keeps DJI's version list for 6 hours, and the configs it has read, in `cache` in the [app's
folder](#logs). **Recheck firmware** asks DJI for them anew. Versions that DJI removed from its list are shown too, but
cannot be downloaded.

Downloaded versions also show their [anti-rollback level](protocol.md#anti-rollback), such as **Rollback: 1**. A
level above 0 is red. With a device connected, the app compares it with the installed one. Versions the device would
refuse cannot be installed, and the app asks before it installs one that raises the level.

## Firmware from another computer

DJI may remove a version, but one you have saved can still be installed. To copy it to another computer:

1. Open the version under **Firmware browser** and choose **Show in Finder**, or the same button on your system.
2. Copy all files in that folder. Every version has its own folder and one file that ends in `.cfg.sig`.
3. On the other computer, choose **Import files** on the start page and select all files of that version.

The app only saves a version if its files match the config in it. It cannot check DJI's signature on that config, which
the device does before it installs anything, so only import files from people you trust. A device still refuses versions
below its [anti-rollback level](protocol.md#anti-rollback).

## DJI account

Signing in sends the email and password once to DJI's account server. Only the user ID and a shortened email such as
`pi•••@example.com` are saved. Without a sign in here, the app uses the account from DJI Assistant 2. With both,
choose one from the account menu in the app window. If DJI asks for a captcha, solve it in the app window. It comes
from DJI and Google, and only Google's kind is supported.

## Web requests

Under **Web requests** in **Settings**, choose what DJI and GitHub can see. The commands use the same choices.

- **User agent** goes with every request. By default it is the one of Chrome on a Mac. Only the check for app updates and
  new Zadig versions says `OpenFpvAssistant`.
- **Proxy** hides your IP address from them. Only HTTP proxies without a password work, not SOCKS. If the proxy cannot be
  reached, the request fails instead of going around it. Without one, the system's proxy is used, except for activation.
- **New device ID for each sign in** sends DJI another random ID each time. DJI may ask for a captcha more often.

The captcha page uses none of these. DJI still gets your account when you sign in, and the serial number and user ID when
you activate a device.

## App updates

The app window asks GitHub for a newer version when it starts and offers to open its page. Nothing is downloaded or
installed. Turn this off in **Settings**, or include beta versions such as `v1.1.0-rc1`. GitHub gets no account or
device data. The choices are saved in `settings.json` in the [app's folder](#logs).

## Logs

**Logs** in the app window lists USB messages, requests and errors since the app was started. They leave out
passwords, serial numbers, user IDs and keys, so they can be added to a bug report. They are also saved in `log.txt`,
which survives a crash. Older entries are in `log.txt.old`, and each file stays below 2 MB:

| System | App's folder |
|---|---|
| macOS | `~/Library/Application Support/OpenFpvAssistant` |
| Windows | `%APPDATA%\OpenFpvAssistant` |
| Linux | `~/.config/OpenFpvAssistant` |
