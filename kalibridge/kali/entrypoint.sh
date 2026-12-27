#!/bin/bash
# PID 1's child in the Kali container: keeps it alive and keeps apt packages persistent.
#
# /root, /opt/python and /workspace are volumes; the rest is the container's own layer. That
# layer survives stop/start/restart but not re-creation (image rebuild, changed .env). The
# list of manually installed packages is therefore kept on the /root volume and reinstalled
# when a new container comes up without them.
set -u
STATE=/root/.kalibridge
LIST=$STATE/apt-manual.txt
# Lives in the container layer: present means this container already has its packages.
RESTORED=/var/lib/kalibridge-restored

log() { printf '%s [entrypoint] %s\n' "$(date -Is)" "$*"; }

save_packages() {
    [ -e "$RESTORED" ] || return 0   # never overwrite the list before it has been restored
    mkdir -p "$STATE"
    apt-mark showmanual > "$LIST.tmp" && mv "$LIST.tmp" "$LIST"
}

restore_packages() {
    [ -e "$RESTORED" ] && return 0
    if [ -s "$LIST" ]; then
        local missing
        missing=$(comm -23 <(sort -u "$LIST") <(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | awk '$1=="ii"{print $2}' | sort -u))
        if [ -n "$missing" ]; then
            log "restoring packages:" $missing
            apt-get update -q
            # One at a time if the batch fails, so one vanished package cannot block the rest.
            if ! apt-get install -y -q $missing; then
                local p; for p in $missing; do apt-get install -y -q "$p" || log "could not restore $p"; done
            fi
        fi
    fi
    touch "$RESTORED"
    save_packages
    log "packages ready"
}

if [ "${1:-}" = save-packages ]; then save_packages; exit; fi

mkdir -p /run/kalibridge /workspace "$STATE"
rm -rf /run/kalibridge/*
export DEBIAN_FRONTEND=noninteractive
restore_packages &
touch /run/kalibridge/ready
log "Kali is up: $(. /etc/os-release; echo "$PRETTY_NAME"), kernel $(uname -r)"

trap 'log "shutting down"; exit 0' TERM INT
while :; do sleep infinity & wait $!; done
