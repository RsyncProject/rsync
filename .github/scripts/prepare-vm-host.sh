#!/bin/sh
set -eu

case "${1-}" in
    minimal|recommended) mode=$1; shift ;;
    *) echo 'usage: prepare-vm-host.sh {minimal|recommended} {base|autotools}' >&2; exit 2 ;;
esac
if [ "$#" -ne 1 ]; then
    echo 'usage: prepare-vm-host.sh {minimal|recommended} {base|autotools}' >&2
    exit 2
fi

case "${1-}" in
    base) set -- qemu-utils qemu-system-x86 ovmf ;;
    autotools) set -- autoconf automake qemu-utils qemu-system-x86 ovmf ;;
    *) echo 'unknown VM host package set' >&2; exit 2 ;;
esac

sh .github/scripts/ubuntu-apt.sh update -q
if [ "$mode" = minimal ]; then
    set -- -q -o Acquire::Retries=3 --no-install-recommends "$@"
fi
sh .github/scripts/ubuntu-apt.sh install -y "$@"

real_ssh=$(command -v ssh)
case "$real_ssh" in
    /*) ;;
    *) real_ssh="$PWD/$real_ssh" ;;
esac
bin="${RUNNER_TEMP:?}/rsync-vm-bin"
mkdir "$bin"
ln -s "$real_ssh" "$bin/ssh-real"
install -m 0755 .github/scripts/vm-ssh.sh "$bin/ssh"
printf '%s\n' "$bin" >>"${GITHUB_PATH:?}"
