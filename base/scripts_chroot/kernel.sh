set -e
mkdir -pv /boot
cd /sources
config=/patches/kernel-configs
sha256sum -c "$config/linux.sha256"
read -r _ archive < "$config/linux.sha256"
tar xf "$archive"
cd "${archive%.tar.xz}"
version=${PWD##*/linux-}

make mrproper
cp "$config/config-$version-lfs-12.4-bochs-drm.config" .config

make olddefconfig
make
make modules_install

cp -v arch/x86/boot/bzImage "/boot/vmlinuz-$version-lfs-12.4"
cp -v System.map "/boot/System.map-$version"
cp -v .config "/boot/config-$version-lfs-12.4"
