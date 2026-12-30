"""Versions known without asking DJI, which has removed some of them from its list."""

from . import firmware

# The updater module of each version, 2805 on goggles and 0802 on an Air Unit. Read from DJI's configs on 2026-12-30.
# The Goggles 3 versions before 01.00.0900 are from OpenDJI, and 01.00.0100 of the Goggles N3 is from a real one.
MODULES = {
    "zv902": {
        "01.00.0029": "10.00.10.46",
        "01.00.0100": "10.00.10.52",
        "01.00.0200": "10.00.20.69",
        "01.00.0300": "10.00.30.16",
        "01.00.0900": "10.00.42.40",
        "01.00.1000": "10.00.50.34",
        "01.00.1300": "10.00.59.40",
        "01.00.1400": "10.00.62.24",
        "01.00.1500": "10.00.62.25",
        "01.00.1600": "10.00.67.17",
        "01.00.1700": "10.00.69.07",
    },
    "zv300": {
        "01.00.0100": "10.00.34.34",
        "01.00.0200": "10.00.37.48",
        "01.00.0300": "10.00.38.24",
        "01.00.0400": "10.00.38.27",
        "01.00.0500": "10.00.38.37",
        "01.00.0600": "10.00.50.35",
        "01.00.0900": "10.00.59.41",
        "01.00.1000": "10.00.62.24",
        "01.00.1100": "10.00.62.25",
        "01.00.1300": "10.00.67.15",
        "01.00.1500": "10.00.69.07",
    },
    "za530": {
        "01.00.0100": "10.00.11.75",
        "01.00.0200": "10.00.12.45",
        "01.00.0300": "10.00.14.45",
        "01.00.0400": "10.00.17.07",
        "01.00.0500": "10.00.18.08",
    },
    "za5305": {
        "01.00.0100": "10.00.11.75",
        "01.00.0200": "10.00.12.46",
        "01.00.0300": "10.00.14.46",
        "01.00.0400": "10.00.16.04",
        "01.00.0500": "10.00.16.11",
        "01.00.0600": "10.00.16.20",
        "01.00.0700": "10.00.17.06",
        "01.00.0800": "10.00.17.24",
    },
}


def merge(product, releases, saved=()):
    """Add the known and saved versions that DJI's list does not have. DJI's own entries stay as they are."""
    listed = {release.version for release in releases}
    missing = [firmware.Release(version, "", "") for version in {*MODULES.get(product, {}), *saved} - listed]
    return sorted([*releases, *missing], key=lambda r: firmware.version_key(r.version), reverse=True)


def find_version(product, module):
    """Return the version with this updater module, None if it is not known."""
    return next((version for version, known in MODULES.get(product, {}).items() if known == module), None)
