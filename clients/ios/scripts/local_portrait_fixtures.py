"""Seed two non-character fixtures in a Simulator's local Files provider."""

import argparse
from pathlib import Path
import platform
import plistlib
import struct
import subprocess
import tempfile
import zlib


def _png(color):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    row = b"\0" + bytes((*color, 255)) * 120 + b"\0" * (120 * 4)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 240, 120, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * 120))
            + chunk(b"IEND", b""))


def seed(device):
    def simctl(*arguments):
        return subprocess.run(["xcrun", "simctl", *arguments], check=True, text=True,
                              capture_output=True, timeout=150).stdout

    simctl("bootstatus", device, "-b")
    # Give Files a normal, registered local documents container. Writing
    # directly into File Provider Storage can enumerate entries without
    # granting the provider access to vend them.
    with tempfile.TemporaryDirectory(prefix="ios15-source-") as directory:
        app = Path(directory) / "IOS15Fixtures.app"
        app.mkdir()
        bundle_id = "org.uaetheria.ios15.fixtures"
        executable = "IOS15Fixtures"
        with (app / "Info.plist").open("wb") as output:
            plistlib.dump({
                "CFBundleExecutable": executable, "CFBundleIdentifier": bundle_id,
                "CFBundleDisplayName": "IOS-15 Fixtures", "CFBundleName": "IOS-15 Fixtures",
                "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
                "CFBundleShortVersionString": "1.0", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
                "MinimumOSVersion": "17.0", "UIDeviceFamily": [1],
                "UIFileSharingEnabled": True, "LSSupportsOpeningDocumentsInPlace": True,
            }, output)
        sdk = subprocess.check_output(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
                                      text=True, timeout=30).strip()
        subprocess.run([
            "xcrun", "--sdk", "iphonesimulator", "clang", "-target",
            f"{platform.machine()}-apple-ios17.0-simulator", "-isysroot", sdk, "-framework",
            "UIKit", "-lobjc", "-x", "objective-c", "-", "-o", str(app / executable),
        ], input='#import <UIKit/UIKit.h>\nint main(int argc, char **argv) {\n'
                 '    @autoreleasepool { return UIApplicationMain(argc, argv, nil, nil); }\n}\n',
           text=True, check=True, timeout=120)
        simctl("install", device, str(app))
    storage = Path(simctl("get_app_container", device, bundle_id, "data").strip()) / "Documents"
    fixtures = {
        "IOS-15 A/Portrait.png": _png((243, 13, 147)),
        "IOS-15 B/Portrait.png": _png((18, 165, 49)),
        "IOS-15 B/Invalid.png": b"invalid synthetic PNG\n",
    }
    for name, data in fixtures.items():
        path = storage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink() or (path.exists() and path.read_bytes() != data):
            raise ValueError(f"Use an isolated Simulator without conflicting fixture {name}")
        path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("simulator_id")
    seed(parser.parse_args().simulator_id)
