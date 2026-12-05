#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo 'usage: unpack-android-artifact.sh <artifact-directory>' >&2
    exit 2
fi
case "$1" in
    /*) ;;
    *) echo 'Expected an absolute artifact directory' >&2; exit 2 ;;
esac

set -- "$1"/*
if [ "$#" -ne 1 ] || [ ! -f "$1" ] || [ -L "$1" ]; then
    echo 'Expected exactly one downloaded Android archive' >&2
    exit 1
fi
archive=$1
members=$(LC_ALL=C unzip -Z -1 "$archive")
binary=$(printf '%s\n' "$members" | LC_ALL=C awk '
    /^rsync-[A-Za-z0-9.+-]+-android-x86_64$/ { binary = $0; next }
    /^rsync-[A-Za-z0-9.+-]+-android-x86_64[.]sha256$/ { checksum = $0; next }
    END {
        if (NR != 2 || !binary || checksum != binary ".sha256")
            exit 1
        print binary
    }
') || {
    echo 'Expected one x86-64 Android binary and its checksum in the archive' >&2
    exit 1
}

# Stream the expected members into a new directory without extracting archive paths.
umask 077
mkdir dist
(
    ulimit -f 131072
    unzip -p "$archive" "$binary" >"dist/$binary"
)
(
    ulimit -f 2
    unzip -p "$archive" "$binary.sha256" >"dist/$binary.sha256"
)
