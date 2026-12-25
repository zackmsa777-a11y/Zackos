#!/usr/bin/env python3
"""Build the offline musl desktops from pinned x86_64 packages."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
MIRROR = "https://dl-cdn.alpinelinux.org/alpine/v3.25"
CACHE = Path(os.environ.get("ZACKOS_MUSL_DESKTOP_CACHE",
                            Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) /
                            "zackos/musl-desktop/v3.25")).resolve()
LAYERS = ("common", "plasma")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def packages(layer):
    for line in (HERE / "desktop" / f"{layer}.sha256").read_text().splitlines():
        checksum, name = line.split()
        yield name, checksum


def fetch(item):
    name, checksum = item
    path = CACHE / name
    if path.exists():
        if digest(path) != checksum:
            raise ValueError(f"Checksum failed for {path}")
        return
    if os.environ.get("ZACKOS_OFFLINE") == "1":
        raise FileNotFoundError(f"Missing {path}. Run musl/build-desktop.py --fetch first.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        subprocess.run(["curl", "--proto", "=https", "-fsSL", "--retry", "3",
                        f"{MIRROR}/{name}", "-o", temp.name], check=True)
        if digest(Path(temp.name)) != checksum:
            raise ValueError(f"Checksum failed for {name}")
        os.link(temp.name, path)


def members(layer):
    # An APK has separate gzip streams for its signature, metadata and files.
    # We need the files only. Package scripts assume an Alpine installation.
    for name, _ in packages(layer):
        with gzip.open(CACHE / name) as data, tarfile.open(
                fileobj=data, mode="r|", ignore_zeros=True) as archive:
            for entry in archive:
                if entry.isdir() or entry.name.startswith("."):
                    continue
                path = PurePosixPath(entry.name)
                if (path.parts[0] not in ("bin", "sbin", "usr", "etc", "var", "lib")
                        or ".." in path.parts or not (entry.isfile() or entry.issym() or entry.islnk())):
                    raise ValueError(f"Unexpected file in {name}: {path}")
                yield archive, entry


def build_oxwm(stage):
    with tempfile.TemporaryDirectory() as work:
        sysroot = Path(work)
        for archive, entry in members("oxwm-dev"):
            if entry.name.startswith(("usr/include/", "usr/lib/", "usr/share/pkgconfig/")):
                archive.extract(entry, sysroot, filter="data")
        env = dict(os.environ, PKG_CONFIG_PATH="", PKG_CONFIG_SYSROOT_DIR=work,
                   PKG_CONFIG_LIBDIR=f"{work}/usr/lib/pkgconfig:{work}/usr/share/pkgconfig",
                   PKG_CONFIG_ALLOW_SYSTEM_CFLAGS="1", PKG_CONFIG_ALLOW_SYSTEM_LIBS="1")
        subprocess.run([HERE.parent / "oxwm/package.sh", sysroot / "build", "--musl"], env=env, check=True)
        program = sysroot / "build/oxwm"
        subprocess.run([stage / "libc.so", "--library-path", sysroot / "usr/lib", program,
                        "--validate", HERE.parent / "desktop/oxwm/config.lua"], check=True)
        subprocess.run(["install", "-m755", program, stage / "oxwm"], check=True)


def write_layer(layer, path):
    print(f"Packing musl {layer}...", flush=True)
    with path.open("wb") as output, gzip.GzipFile(filename="", fileobj=output, mode="wb",
            mtime=0, compresslevel=3) as compressed, tarfile.open(fileobj=compressed, mode="w|") as result:
        for archive, entry in members(layer):
            # The installer sets ownership and permissions for the few privileged helpers.
            entry.uid = entry.gid = entry.mtime = 0
            entry.uname = entry.gname = ""
            entry.pax_headers = {}
            entry.mode &= 0o777
            result.addfile(entry, archive.extractfile(entry) if entry.isfile() else None)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fetch", action="store_true", help="populate or verify the local cache only")
    cli.add_argument("installer", nargs="?", type=Path, help="staged zackinstaller directory")
    cli.add_argument("output", nargs="?", type=Path, help="musl directory on the ISO")
    args = cli.parse_args()
    if not args.fetch and not (args.installer and args.output):
        cli.error("specify both directories or use --fetch")
    inputs = dict(item for group in (*LAYERS, "oxwm-dev") for item in packages(group))
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(fetch, inputs.items()))
    if args.fetch:
        return
    stage = args.installer.resolve() / "musl"
    build_oxwm(stage)
    args.output.mkdir(parents=True, exist_ok=True)
    checks = [f"{digest(stage / 'oxwm')}  oxwm\n"]
    for layer in LAYERS:
        path = args.output / f"{layer}.tar.gz"
        write_layer(layer, path)
        checks.append(f"{digest(path)}  {path.name}\n")
    (stage / "desktop.sha256").write_text("".join(checks))


if __name__ == "__main__":
    main()
