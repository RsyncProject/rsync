#!/bin/sh
set -eu

env_file=${GITHUB_ENV:?}
set --
for formula in automake openssl zstd lz4 libidn2; do
    prefix=$(brew --prefix "$formula")
    if [ ! -L "$prefix" ] || [ ! -d "$prefix" ]; then
        set -- "$@" "$formula"
    fi
done

xxhash_prefix=$(brew --prefix xxhash)
if [ ! -L "$xxhash_prefix" ] || [ ! -d "$xxhash_prefix" ]; then
    arch=$(uname -m)
    if [ "$arch" = x86_64 ]; then
        # The unbottled Intel formula builds CMake. rsync only needs the upstream library.
        xxhash_prefix=$(mktemp -d "${RUNNER_TEMP:?}/rsync-xxhash.XXXXXXXX")
        src="$xxhash_prefix/src"
        mkdir "$src" "$xxhash_prefix/include" "$xxhash_prefix/lib"
        brew fetch --build-from-source xxhash
        archive=$(brew --cache --build-from-source xxhash)
        tar -xf "$archive" -C "$src" --strip-components=1
        printf '%s\n' 'Building static xxHash for Intel macOS'
        cc -O3 -c "$src/xxhash.c" -o "$src/xxhash.o"
        ar rcs "$xxhash_prefix/lib/libxxhash.a" "$src/xxhash.o"
        cp "$src/xxhash.h" "$xxhash_prefix/include/"
        cp "$src/LICENSE" LICENSE.xxhash
    else
        set -- "$@" xxhash
    fi
fi

if [ "$#" -gt 0 ]; then
    brew install "$@"
fi
printf 'XXHASH_PREFIX=%s\n' "$xxhash_prefix" >>"$env_file"
