#!/bin/sh
set -eu

case "${1-}" in
    retry|update-first) mode=$1; shift ;;
    *) echo 'usage: prepare-vm-host.sh {retry|update-first} {base|autotools}' >&2; exit 2 ;;
esac
if [ "$#" -ne 1 ]; then
    echo 'usage: prepare-vm-host.sh {retry|update-first} {base|autotools}' >&2
    exit 2
fi

case "${1-}" in
    base) set -- qemu-utils qemu-system-x86 ovmf ;;
    autotools) set -- autoconf automake qemu-utils qemu-system-x86 ovmf ;;
    *) echo 'unknown VM host package set' >&2; exit 2 ;;
esac

if [ "$mode" = update-first ]; then
    sh .github/scripts/ubuntu-apt.sh update
    exec sh .github/scripts/ubuntu-apt.sh install -y "$@"
fi

if sh .github/scripts/ubuntu-apt.sh install -y -q -o Acquire::Retries=3 --no-install-recommends "$@"; then
    exit 0
fi
sh .github/scripts/ubuntu-apt.sh update -q
exec sh .github/scripts/ubuntu-apt.sh install -y -q -o Acquire::Retries=3 --no-install-recommends "$@"
