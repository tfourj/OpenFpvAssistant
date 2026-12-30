# OpenDjiAssistant

An open source replacement for DJI Assistant 2, starting with the DJI Goggles 3. Not made or endorsed by DJI.

| Feature | State |
|---|---|
| List, compare and download firmware | Works |
| Show product, firmware module, serial number and activation status | Works, checked on a Goggles 3 and a Goggles N3 |
| Sign in to a DJI account | Built from the code, not tried with DJI yet |
| Install an update | Not included, [traced in part](docs/protocol.md#update) |
| Activate a Goggles N3 | [Traced from the code](docs/protocol.md#activation), not tried with DJI yet |

The app only sends the three read requests in `device.py` to a real device, except for two commands. `activate --blocks`
sends goggles your DJI user ID once, shows what they answer and stops. `activate` also sends the goggles' serial number,
firmware version and your user ID to DJI and writes DJI's reply to the goggles, after you type `activate`. **Start
Activation** in the app window does the same.

## Install

Needs Python 3.10 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/opendjiassistant
```

On Windows, use `.venv\Scripts\` instead of `.venv/bin/`. Only macOS has been tried so far.

The firmware commands need a file from the macOS version of DJI Assistant 2, version 2.1.43.0. If the app is not in
Applications, or you use Windows or Linux, copy `Contents/MacOS/DJIService` out of it and point to the copy:

```sh
export OPENDJI_SERVICE=path/to/DJIService
```

The app reads the value DJI's server checks requests with from that file. The value is never shown or saved, and it is
not in this repo. Firmware requests send no login or serial number.

## Use

```sh
opendjiassistant                                  # app window
opendjiassistant app --demo                       # app window with pretend goggles
opendjiassistant info                             # connected device
opendjiassistant sign-in                          # asks for your DJI email and password
opendjiassistant sign-out
opendjiassistant listen                           # what the device sends on its own
opendjiassistant activate                         # shows the goggles, then activates once you type activate
opendjiassistant activate --check                 # can the key and user ID be read, sends nothing
opendjiassistant activate --blocks                # send connected goggles your user ID, then stop
opendjiassistant activate --demo                  # activation on pretend goggles
opendjiassistant list
opendjiassistant compare 01.00.1600 01.00.1700
opendjiassistant download 01.00.1700
```

Close DJI Assistant 2 before connecting a device, since only one app can use the USB interface. If the device answers
nothing, the app resets its USB link once. Downloads go to
`~/Downloads`, and a module is kept only when its size and MD5 match DJI's config.

Signing in sends the email and password once to DJI's account server. Only the user ID is saved. Without a sign in here,
the app uses the account from DJI Assistant 2. If DJI asks for a captcha, sign in there instead.

## Test

```sh
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

See [docs/STRUCTURE.md](docs/STRUCTURE.md) for the files and [docs/protocol.md](docs/protocol.md) for the protocol.
