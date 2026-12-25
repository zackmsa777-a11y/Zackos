# Base system

These are the original ZackOS scripts for [Linux From Scratch 12.4](https://www.linuxfromscratch.org/lfs/view/12.4/) and Beyond Linux From Scratch. The upstream book is available online. To change the desktop or create a current installer ISO, use the [image build guide](../docs/build.md).

| Path | Purpose |
| --- | --- |
| [`scripts/`](scripts/) | Host stages 05–10 and the chroot runner |
| [`scripts_chroot/`](scripts_chroot/) | Package builds and configuration inside the target root |
| [`patches/`](patches/) | Archived BLFS build batches and fixes |
| [`../system/kernel/`](../system/kernel/) | Kernel configuration shared with the ISO builder |

## Working layout

Use a dedicated Linux build machine. The host scripts assume a prepared target at `/app/lfs_build`, with the required source archives under `sources/`. They make system-level changes inside that target. Read the relevant LFS chapters before running a stage.

Stage `scripts/`, `scripts_chroot/` and `patches/` directly under the target root so the paths used by the chroot stay intact. Chapter 5 uses the original LFS 12.4 API headers. Chapter 10 builds the running kernel from [linux-6.18.71.tar.xz](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.71.tar.xz). Put that archive in `/app/lfs_build/sources/` as well.

When running chapter 10 from this checkout, the host script copies the configuration and `linux.sha256` into the target. When using a separate staged copy, put both files from `system/kernel/` in `/app/lfs_build/patches/kernel-configs/` first.

The v5.12 image uses a prebuilt base. Rebuilding LFS is optional for installer development.
