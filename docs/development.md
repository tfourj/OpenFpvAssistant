<img src="../src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="72">

# Development

See [STRUCTURE.md](STRUCTURE.md) for the files and [protocol.md](protocol.md) for the protocol.

## Run from source

You need Python 3.10 or newer and Node.js 24.

```sh
cd ui && npm ci && npm run build && cd ..
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/openfpvassistant
```

On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.

Build the page again after a change in `ui`. To see changes right away instead, start the app and the page on their own,
then open the link the app prints with port 5173 instead of 8765:

```sh
.venv/bin/openfpvassistant app --demo --port 8765 --no-browser
cd ui && npm run dev
```

## Test

```sh
cd ui && npm test && cd ..
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

## Build

`.github/workflows/build.yml` builds the app for macOS on Apple Silicon, Windows and Linux. Start it under **Actions**,
or push a tag like `v1.0.0` to also get a draft release. A tag like `v1.1.0-rc1` makes it a beta. The
tag has to match `__version__` in `src/openfpvassistant/__init__.py`. Write what is new in the draft before you publish it.

Every pull request is built too. Download the app from **Artifacts** on the run's page, where it is kept for 14 days. Apps
built without a tag show **test build** next to their version and do not look for updates when they start.

To build on your own system:

```sh
cd ui && npm ci && npm run build && cd ..
.venv/bin/pip install -e '.[package]'
.venv/bin/pyinstaller packaging/app.spec          # on Linux, install 'pywebview[pyside6]' first
packaging/make_dmg.sh dist OpenFpvAssistant.dmg   # only on macOS
packaging/make_setup.sh dist setup.exe            # only on Windows, in Git Bash with Inno Setup 6
```
