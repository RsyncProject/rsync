#!/usr/bin/env bash
set -u

# OpenSSH writes host-key acceptance at info level and prefixes it with "Warning:".
# Normalise only that message for loopback VM connections, preserving OpenSSH's CRLF.
transport="$(dirname -- "$0")/ssh-real"
command -v sed >/dev/null || exit 127
coproc FILTER {
    LC_ALL=C sed -u -E "s/^Warning: Permanently added '(\[127\.0\.0\.1\]:[0-9]+)' \(([A-Za-z0-9_-]+)\) to the list of known hosts\.(\r?)$/VM SSH accepted the host key for \1 (\2).\3/" >&2
}
filter_pid=$!
coproc_fd=${FILTER[1]}
exec {stderr_fd}>&"$coproc_fd"
# An asynchronous command would otherwise read from /dev/null.
"$transport" "$@" <&0 2>&"$stderr_fd" &
ssh_pid=$!
exec {coproc_fd}>&-
exec {stderr_fd}>&-

trap '
    trap - INT TERM HUP
    kill -TERM "$ssh_pid" 2>/dev/null || :
    wait "$ssh_pid" 2>/dev/null || :
    wait "$filter_pid" 2>/dev/null || :
    exit 143
' INT TERM HUP

wait "$ssh_pid"
ssh_status=$?
wait "$filter_pid"
filter_status=$?
trap - INT TERM HUP
if (( ssh_status != 0 )); then
    exit "$ssh_status"
fi
exit "$filter_status"
