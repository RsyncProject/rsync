#!/bin/sh
set -eu

PATH=$(command -p getconf PATH)
unset CDPATH
setup=$(cd "$(dirname "$0")" && pwd -P)/prepare-macos.sh
work=${1:?expected a temporary directory}/macos-setup
mkdir "$work"
cd "$work"
root=$(pwd -P)
mkdir bin keg
for formula in openssl@3 zstd lz4 libidn2; do ln -s keg "$formula"; done
cat >bin/uname <<'EOF'
#!/bin/sh
[ "$#" -eq 1 ] && [ "$1" = -m ] || exit 97
printf '%s\n' "$TEST_ARCH"
EOF
cat >bin/brew <<'EOF'
#!/bin/sh
case "$1" in
    --prefix)
        [ "$#" -eq 2 ] || exit 97
        [ "$2" != "$FAIL_FORMULA" ] || exit 29
        case "$2" in openssl) set -- "$1" openssl@3 ;; esac
        printf '%s/%s\n' "$BREW_ROOT" "$2" ;;
    fetch|install) printf '%s\n' "$*" >>"$BREW_ROOT/actions" ;;
    --cache) [ "$*" = '--cache --build-from-source xxhash' ] || exit 97
        printf '%s/xxhash.tar\n' "$BREW_ROOT" ;;
    *) exit 97 ;;
esac
EOF
chmod +x bin/brew bin/uname

clean() {
    env -i PATH="$root/bin:$PATH" LC_ALL=C HOME="$root" TMPDIR="$root" \
        RUNNER_TEMP="$root" GITHUB_ENV="$root/github-env" BREW_ROOT="$root" \
        TEST_ARCH="${arch-}" FAIL_FORMULA="${fail_formula-}" "$@" </dev/null
}
run_setup() {
    arch=$1 fail_formula=$2
    shift 2
    : >actions
    : >github-env
    clean sh "$@" "$setup"
}
expect() {
    file=$1
    shift
    for line do printf '%s\n' "$line"; done | diff -u - "$file"
}

printf '%s\n' 'ARM: install missing formulae'
run_setup arm64 '' >out 2>err || { cat err >&2; exit 1; }
expect out
expect err
expect actions 'install automake xxhash'
expect github-env "XXHASH_PREFIX=$root/xxhash"

printf '%s\n' 'ARM: propagate prefix lookup failure'
status=0
run_setup arm64 openssl >out || status=$?
[ "$status" -eq 29 ] || { printf 'expected lookup status 29, got %s\n' "$status" >&2; exit 1; }
expect out
expect actions
expect github-env

printf '%s\n' 'Intel: use installed formulae'
ln -s keg xxhash
ln -s keg automake
run_setup x86_64 ''
expect actions
expect github-env "XXHASH_PREFIX=$root/xxhash"

printf '%s\n' 'Intel: reject missing source archive'
rm xxhash automake
ln -s removed-keg xxhash
if run_setup x86_64 '' >out 2>err; then printf '%s\n' 'accepted missing archive' >&2; exit 1; fi
if ! grep -F "$root/xxhash.tar" err >/dev/null; then
    cat err >&2
    printf '%s\n' 'expected a diagnostic for the missing source archive' >&2
    exit 1
fi
expect actions 'fetch --build-from-source xxhash'
expect github-env

printf '%s\n' 'Intel: build source archive and link a consumer'
mkdir xxhash-test
printf '%s\n' 'xxHash test notice' >xxhash-test/LICENSE
printf '%s\n' 'int test_xxhash(void);' >xxhash-test/xxhash.h
printf '%s\n' '#include "xxhash.h"' 'int test_xxhash(void) { return 42; }' >xxhash-test/xxhash.c
clean tar --format=pax -cf xxhash.tar xxhash-test
run_setup x86_64 '' -x
expect actions 'fetch --build-from-source xxhash' 'install automake'
prefix=$(sed -n 's/^XXHASH_PREFIX=//p' github-env)
[ "$(dirname "$prefix")" = "$root" ]
expect github-env "XXHASH_PREFIX=$prefix"
cmp xxhash-test/LICENSE LICENSE.xxhash
printf '%s\n' '#include <xxhash.h>' 'int main(void) { return test_xxhash() != 42; }' >probe.c
set -x
clean cc -I "$prefix/include" probe.c "$prefix/lib/libxxhash.a" -o probe
clean ./probe
