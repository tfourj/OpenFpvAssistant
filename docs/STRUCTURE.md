# Structure

| Path | Contents |
|---|---|
| `src/opendjiassistant/duml.py` | Packs and finds DUML packets |
| `src/opendjiassistant/transport.py` | Finds and opens devices over USB bulk or serial |
| `src/opendjiassistant/device.py` | Read requests and their replies |
| `src/opendjiassistant/activation.py` | Activation messages and server request |
| `src/opendjiassistant/activator.py` | Runs an activation, or only its first part |
| `src/opendjiassistant/connected.py` | Checks connected goggles, then activates them |
| `src/opendjiassistant/activation_server.py` | Posts an activation request to DJI or a test server |
| `src/opendjiassistant/account.py` | Keeps the DJI user ID, or reads it from Assistant's settings |
| `src/opendjiassistant/login.py` | Signs in to a DJI account |
| `src/opendjiassistant/aes.py` | AES decryption for those settings |
| `src/opendjiassistant/signing.py` | Reads the signing values from an installed DJI Assistant 2 |
| `src/opendjiassistant/firmware.py` | Version list, signed config and checked downloads |
| `src/opendjiassistant/server.py` | Local server behind the app window |
| `src/opendjiassistant/web/index.html` | App window |
| `src/opendjiassistant/cli.py` | Commands |
| `src/opendjiassistant/simulator.py` | Pretend goggles and activation server for tests and `--demo` |
| `docs/protocol.md` | What was traced in DJI Assistant 2 |
| `tests/` | Tests, run without a device or network |
