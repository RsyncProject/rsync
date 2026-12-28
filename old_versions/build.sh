#!/bin/bash
# Build old releases from their pinned commits for the mixed-version tests
# Usage: build.sh [VERSION...]
# Without a version it builds everything in releases.txt
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")

if [ $# -ne 1 ]; then
    if [ $# -eq 0 ]; then
        mapfile -t versions < <(cut -d' ' -f1 "$here/releases.txt")
        set -- "${versions[@]}"
    fi
    printf '%s\n' "$@" | xargs -P "$(nproc)" -n 1 "$here/build.sh"
    exit
fi

version=$1
commit=$(awk -v version="$version" '$1 == version {print $2}' "$here/releases.txt")
if [ -z "$commit" ]; then
    echo "$version is not in releases.txt" >&2
    exit 2
fi

build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
git -c "safe.directory=$repo" -C "$repo" archive "$commit" | tar -x -C "$build"
cd "$build"

run() {
    if ! "$@" >> build.log 2>&1; then
        echo "rsync $version failed to build: $*" >&2
        tail -n 30 build.log >&2
        exit 1
    fi
}

# Modern headers already declare lseek64
if grep -q 'off64_t lseek64();' syscall.c; then
    perl -0pi -e 's/#if !SIZEOF_OFF64_T\n\tOFF_T lseek64\(\);\n#else\n\toff64_t lseek64\(\);\n#endif\n//' syscall.c
fi

# Old tags have no generated files and their libc replacements no longer compile
old_tree=
if [ ! -f configure ]; then
    old_tree=1
    sed -i 's#AC_LIBOBJ(lib/[a-zA-Z_]*)#:#g' configure.*
    autoheader >> build.log 2>&1 || true
    run autoconf
fi

args=(--disable-md2man --with-included-zlib=yes --with-included-popt=yes)
# Keep to the digests each release bundles rather than those of the host's OpenSSL
./configure --help > help.txt 2>> build.log
if grep -q -e --disable-openssl help.txt; then args+=(--disable-openssl); fi
if grep -q -e --disable-idn help.txt; then args+=(--disable-idn); fi
run ./configure "${args[@]}"

# Old configure tests miss the second gettimeofday argument
sed -i 's|/\* #undef HAVE_GETTIMEOFDAY_TZ \*/|#define HAVE_GETTIMEOFDAY_TZ 1|' config.h

if [ -n "$old_tree" ]; then
    if [ ! -f proto.h ] && [ -f mkproto.awk ]; then
        cat ./*.c lib/compat.c | awk -f mkproto.awk > proto.h
    fi
    if [ ! -f lib/addrinfo.h ]; then : > lib/addrinfo.h; fi
fi

# Keep the old declarations and the unchecked behaviour of the time
run make -j2 CFLAGS='-I. -I./popt -I./zlib -O2 -std=gnu11 -fcommon -DHAVE_CONFIG_H -Wno-error -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0 -Wno-incompatible-pointer-types -Wno-implicit-function-declaration -Wno-int-conversion'

install -m 755 rsync "$here/rsync_$version"
echo "Built rsync $version"
