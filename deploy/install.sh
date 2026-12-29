#!/usr/bin/env bash
# Set up a fresh Debian 12 x86_64 VM. Safe to run again; also how changes under
# deploy/ reach the VM (the automatic deploy never installs them).
# Usage, from a checkout you have reviewed: sudo bash deploy/install.sh
set -euo pipefail
umask 022

# Build-time tools, pinned. To update, change version and checksum together:
# https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt and https://pypi.org/project/uv/#files
NODE_VERSION=22.24.0
NODE_SHA256=d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2
UV_VERSION=0.14.0
UV_SHA256=db600d1278ae358b79cad74f956e1e147a9d234303dbf67c2749bb9f0446bb66
UV_URL=https://files.pythonhosted.org/packages/82/2e/71128f4d8235d7d82560f0c9ab305f26880a2122e4402f464dff7aae14f1/uv-0.14.0-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl

src=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# Tools must not pick up configuration files from the checkout.
cd /

die() {
	echo "install: $*" >&2
	exit 1
}

[[ $EUID -eq 0 ]] || die "run with sudo"
[[ $(uname -m) == x86_64 ]] || die "x86_64 only"
# shellcheck source=/dev/null
[[ $(. /etc/os-release && echo "$ID $VERSION_ID") == "debian 12" ]] || die "Debian 12 only"

# Config first, so nothing half-configured gets started.
install -d -m 0755 /etc/spt
for name in app backup secrets; do
	[[ -e /etc/spt/$name.env ]] || install -m 0600 "$src/config/$name.env.example" "/etc/spt/$name.env"
done
chmod 0644 /etc/spt/app.env /etc/spt/backup.env
domain=$(sed -n 's/^SERVICE_DOMAIN=//p' /etc/spt/app.env)
bucket=$(sed -n 's/^BACKUP_BUCKET=//p' /etc/spt/backup.env)
if [[ ! $domain =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ || -z $bucket ]]; then
	die "set SERVICE_DOMAIN in /etc/spt/app.env and BACKUP_BUCKET in /etc/spt/backup.env, then run again"
fi

# 2 GB swap: 1 GB of memory is not enough for the frontend build.
if [[ ! -e /swapfile ]]; then
	fallocate -l 2G /swapfile.new
	chmod 0600 /swapfile.new
	mkswap /swapfile.new
	mv /swapfile.new /swapfile
fi
grep -qx /swapfile <<<"$(swapon --show=NAME --noheadings)" || swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >>/etc/fstab

export DEBIAN_FRONTEND=noninteractive
# Right after boot another apt run may hold the lock.
echo 'DPkg::Lock::Timeout "300";' >/etc/apt/apt.conf.d/51spt-lock-timeout
apt-get update
apt-get install -y ca-certificates curl gnupg git python3 sqlite3 xz-utils unzip nftables unattended-upgrades \
	debian-keyring debian-archive-keyring apt-transport-https

# Caddy from its official repository (https://caddyserver.com/docs/install).
keyring=/usr/share/keyrings/caddy-stable-archive-keyring.gpg
if [[ ! -s $keyring ]]; then
	curl --proto '=https' --tlsv1.2 -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key |
		gpg --dearmor --yes -o "$keyring.new"
	mv "$keyring.new" "$keyring"
fi
chmod 0644 "$keyring"
echo "deb [signed-by=$keyring] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main" \
	>/etc/apt/sources.list.d/caddy-stable.list
apt-get update
# Keep our Caddyfile when the package is upgraded.
apt-get install -y -o Dpkg::Options::=--force-confold caddy

# Accounts without a login shell. spt-db is the group that may open the database.
getent group spt-db >/dev/null || groupadd --system spt-db
for user in spt-app spt-build spt-backup; do
	id "$user" &>/dev/null ||
		useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$user"
done
usermod -aG spt-db spt-app
usermod -aG spt-db spt-backup

chown root:spt-app /etc/spt/secrets.env
chmod 0640 /etc/spt/secrets.env

install -d -m 0755 /opt/spt /opt/spt/releases
install -d -m 0700 /var/lib/spt-deploy
install -d -m 0750 -o spt-build -g spt-build /var/lib/spt-build
install -d -m 0700 -o spt-app -g spt-app /var/lib/spt-predeploy
install -d -m 2770 -o spt-app -g spt-db /var/lib/spt
# SQLite gives its -wal and -shm files the mode of this file.
[[ -e /var/lib/spt/app.db ]] || runuser -u spt-app -- install -m 0660 -g spt-db /dev/null /var/lib/spt/app.db

# Node 22 (official binaries) and uv (official wheel on PyPI), checked against the pins.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fetch() { # url sha256 file
	curl --proto '=https' --tlsv1.2 -fsSL -o "$3" "$1"
	echo "$2  $3" | sha256sum --check --quiet || die "checksum mismatch: $1"
}
if [[ ! -x /opt/spt/node-v$NODE_VERSION/bin/node ]]; then
	fetch "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz" "$NODE_SHA256" "$tmp/node.tar.xz"
	mkdir "$tmp/node"
	tar -xJf "$tmp/node.tar.xz" -C "$tmp/node" --strip-components=1 --no-same-owner
	rm -rf "/opt/spt/node-v$NODE_VERSION"
	mv "$tmp/node" "/opt/spt/node-v$NODE_VERSION"
fi
ln -sfn "/opt/spt/node-v$NODE_VERSION" /opt/spt/node
if [[ $(/usr/local/bin/uv --version 2>/dev/null) != "uv $UV_VERSION"* ]]; then
	fetch "$UV_URL" "$UV_SHA256" "$tmp/uv.whl"
	unzip -q -j "$tmp/uv.whl" "uv-$UV_VERSION.data/scripts/uv" -d "$tmp/uv"
	install -m 0755 "$tmp/uv/uv" /usr/local/bin/uv
fi
UV_PYTHON_INSTALL_DIR=/opt/spt/python /usr/local/bin/uv python install --no-bin 3.14
chmod -R a+rX /opt/spt/python

# Root-owned copies of everything that runs with privileges.
install -d -m 0755 /usr/local/lib/spt /etc/systemd/system/caddy.service.d
install -m 0644 "$src"/lib/*.py /usr/local/lib/spt/
install -m 0644 "$src"/systemd/*.service "$src"/systemd/*.timer /etc/systemd/system/
install -m 0644 "$src/config/metadata.nft" /etc/spt/metadata.nft
install -m 0644 "$src/config/unattended-upgrades" /etc/apt/apt.conf.d/52spt-unattended-upgrades
install -m 0644 "$src/config/caddy-override.conf" /etc/systemd/system/caddy.service.d/spt.conf
install -m 0644 "$src/Caddyfile" /etc/caddy/Caddyfile

# Placeholder release until the first deploy.
if [[ ! -L /opt/spt/current ]]; then
	install -d -m 0755 /opt/spt/releases/none /opt/spt/releases/none/frontend /opt/spt/releases/none/frontend/build
	echo 'Not deployed yet.' >/opt/spt/releases/none/frontend/build/index.html
	printf 'header {\n\tX-Content-Type-Options nosniff\n}\n' >/opt/spt/releases/none/headers.caddy
	ln -s /opt/spt/releases/none /opt/spt/current
fi

systemctl daemon-reload
systemctl enable spt-firewall.service
systemctl restart spt-firewall.service
systemctl enable caddy.service spt-api.service
systemctl restart caddy.service
systemctl try-restart spt-api.service
systemctl enable --now unattended-upgrades.service spt-job.timer spt-backup.timer spt-deploy.timer

echo "install: done. The first deploy starts within 5 minutes: journalctl -fu spt-deploy"
