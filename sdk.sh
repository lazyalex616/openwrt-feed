#!/usr/bin/env bash
set -euo pipefail
base=https://downloads.openwrt.org/releases/25.12.7/targets/x86/64
fetch() {
    curl --retry 4 -fsSL "$base/$1" -o "$1"
    echo "$2  $1" | sha256sum -c -
}
fetch openwrt-sdk-25.12.7-x86-64_gcc-14.3.0_musl.Linux-x86_64.tar.zst 361302a2b1b006e4391155ad604f14f394f6e2d7ce6e196a959c786158e5dde7
mkdir sdk
tar --zstd -xf openwrt-sdk-*.tar.zst --strip-components=1 -C sdk
if [[ ${1:-} == sign ]]; then exit 0; fi
fetch openwrt-25.12.7-x86-64-generic-ext4-combined.img.gz 968ef1e1c9aaa312048a13f175c9fe98de758b304fffa08cb9e61e182fca4821
gzip -dc openwrt-*.img.gz > base.img
cd sdk
for feed in base packages luci; do
    dir=feeds/$feed
    repo=$feed
    if [[ $feed == base ]]; then dir=feeds/base_root; repo=openwrt; fi
    ref=$(awk -v name="$feed" '$(NF-1)==name {split($NF,a,"^"); print a[2]}' feeds.conf.default)
    git init -q "$dir"
    git -C "$dir" fetch --depth 1 "https://github.com/openwrt/$repo.git" "$ref"
    git -C "$dir" checkout -q --detach "$ref"
    if [[ $feed == base ]]; then ln -s base_root/package feeds/base; fi
done
./scripts/feeds update -i base packages luci
