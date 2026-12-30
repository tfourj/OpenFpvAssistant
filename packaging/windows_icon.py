"""Makes the Windows icon: windows_icon.py OUTPUT.ico"""

import os
import sys

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "openfpvassistant", "web", "icon.png")
# The empty border that macOS wants around an icon of 512 pixels. On Windows it only makes the icon look small.
BORDER = 50
# The taskbar and the desktop use the ones in between when the screen is scaled.
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def make(target):
    from PIL import Image

    with Image.open(SOURCE) as image:
        inside = image.crop((BORDER, BORDER, image.width - BORDER, image.height - BORDER))
        inside.save(target, sizes=[(size, size) for size in SIZES])


if __name__ == "__main__":
    make(sys.argv[1])
