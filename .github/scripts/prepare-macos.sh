#!/bin/sh
set -eu

set --
for formula in automake openssl xxhash zstd lz4 libidn2; do
    prefix=$(brew --prefix "$formula")
    if [ ! -L "$prefix" ] || [ ! -d "$prefix" ]; then
        set -- "$@" "$formula"
    fi
done
if [ "$#" -gt 0 ]; then
    brew install "$@"
fi
