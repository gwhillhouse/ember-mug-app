"""Sign and notarize both verified Mac release downloads using the local Keychain."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import tempfile

APP = "Ember Mug.app"
BUNDLE_ID = "com.gwhillhouse.ember-mug"
ARCHES = {"Apple-Silicon": "arm64", "Intel": "x86_64"}


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def run(*args):
    subprocess.run(args, check=True)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_inputs(folder):
    checks = (folder / "SHA256SUMS.txt").read_text().splitlines()
    for platform in ARCHES:
        path = folder / f"Ember-Mug-{platform}.dmg"
        if f"{sha256(path)}  {path.name}" not in checks:
            raise ValueError(f"Checksum mismatch for {path.name}")


def identity_for(team):
    available = output("security", "find-identity", "-v", "-p", "codesigning")
    identities = re.findall(
        rf'\b([0-9A-Fa-f]{{40}}) "Developer ID Application: [^"]+ \({re.escape(team)}\)"',
        available,
    )
    if len(set(identities)) != 1:
        raise ValueError("Expected one valid Developer ID Application identity for this team in Keychain.")
    return identities[0]


@contextmanager
def mounted(dmg, point):
    point.mkdir(exist_ok=True)
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", point, dmg)
    try:
        yield point / APP
    finally:
        run("hdiutil", "detach", point)


def verify_app(app, version, arch):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if (info.get("CFBundleIdentifier"), info.get("CFBundleShortVersionString"),
            info.get("CFBundleExecutable")) != (BUNDLE_ID, version, "Ember Mug"):
        raise ValueError("Unexpected bundle ID, version or executable")
    run("codesign", "--verify", "--strict", "--deep", app)
    run("lipo", app / "Contents/MacOS/Ember Mug", "-verify_arch", arch)


def sign_app(app, identity):
    # PyInstaller stores its native extensions and Python framework here.
    # Sign nested code inside out. Never follow the bundle's symlink aliases.
    flags = ["codesign", "--force", "--options", "runtime", "--sign", identity]
    if identity != "-":
        flags.append("--timestamp")
    frameworks = app / "Contents/Frameworks"
    for path in sorted(frameworks.rglob("*"), key=lambda item: -len(item.parts)):
        if path.is_symlink():
            continue
        if path.is_dir() and path.suffix == ".framework":
            run(*flags, path)
        elif path.is_file() and "Mach-O" in output("file", "-b", path):
            run(*flags, path)
    run(*flags, "--identifier", BUNDLE_ID, app)
    run("codesign", "--verify", "--deep", "--strict", app)


def submit(dmg, profile):
    result = json.loads(output("xcrun", "notarytool", "submit", dmg,
                               "--keychain-profile", profile, "--wait", "--output-format", "json"))
    print(f"{dmg.name} submission {result['id']} — {result['status']}", flush=True)
    run("xcrun", "notarytool", "log", result["id"], "--keychain-profile", profile)
    if result["status"] != "Accepted":
        raise ValueError("Apple did not accept this submission. No downloads published.")
    run("xcrun", "stapler", "staple", dmg)
    run("xcrun", "stapler", "validate", dmg)
    run("spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv", dmg)


def package(source, dest, version, arch, identity, profile):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        image = work / "image"
        image.mkdir()
        app = image / APP
        run("hdiutil", "verify", source)
        with mounted(source, work / "mounted") as original:
            verify_app(original, version, arch)
            run("ditto", original, app)
            shutil.copyfile(original.parent / "License.txt", image / "License.txt")
        sign_app(app, identity)
        os.symlink("/Applications", image / "Applications")
        shutil.copyfile(Path(__file__).with_name("Install.txt"), image / "Install.txt")
        run("hdiutil", "create", "-quiet", "-volname", f"Ember Mug {version}",
            "-srcfolder", image, "-format", "UDZO", dest)
        if identity != "-":
            run("codesign", "--sign", identity, "--timestamp", "--identifier", BUNDLE_ID + ".dmg", dest)
            run("codesign", "--verify", "--strict", dest)
            submit(dest, profile)
        run("hdiutil", "verify", dest)
        with mounted(dest, work / "mounted") as final:
            verify_app(final, version, arch)
            if identity != "-":
                run("spctl", "--assess", "--type", "execute", "-vv", final)
                if arch == platform.machine():
                    run(final / "Contents/MacOS/Ember Mug", "--self-test")
            print(f"Verified {arch} image for {version}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Expected app version, e.g. 2.3.4")
    parser.add_argument("folder", type=Path, help="Verified download folder with both DMGs and SHA256SUMS.txt")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--team", help="Apple Developer team ID for the signing certificate")
    mode.add_argument("--check", action="store_true", help="Rehearse in temporary storage without Apple credentials")
    parser.add_argument("--profile", default="ember-notary", help="notarytool Keychain profile")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        parser.error("Expected a three-part version number")
    directory = args.folder.resolve()
    target = directory / f"notarized-{args.version}"
    if not args.check and target.exists():
        parser.error(f"Output already exists at {target}")
    check_inputs(directory)
    identity = "-"
    if not args.check:
        identity = identity_for(args.team)
        output("xcrun", "notarytool", "history", "--keychain-profile", args.profile, "--output-format", "json")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / "images"
        stage.mkdir()
        sums = []
        for platform, arch in ARCHES.items():
            name = f"Ember-Mug-{platform}.dmg"
            package(directory / name, stage / name, args.version, arch, identity, args.profile)
            sums.append(f"{sha256(stage / name)}  {name}\n")
        if args.check:
            print("Both packaging checks passed. No Apple submission or release changes.")
            return
        (stage / "SHA256SUMS.txt").write_text("".join(sums))
        stage.rename(target)
        print(f"Notarized downloads ready in {target}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
