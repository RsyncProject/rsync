The mixed-version tests run old rsync releases against the current one. build.sh builds those releases from the commits in releases.txt:
```sh
old_versions/build.sh
```

Name the releases to build only some of them. The ordinary tests use four and skip their mixed-version cases when these are missing:
```sh
old_versions/build.sh 3.1.3 3.2.7 3.4.1 3.5.0
```

The script needs Linux, Autoconf, Perl and a clone with its full history. Each release is built with the host's compiler and libraries because a static binary built elsewhere can crash when its glibc loads the host's name service modules.

Build adjustments accommodate older Autoconf inputs and libc declarations. OpenSSL, IDN and _FORTIFY_SOURCE are disabled. The releases contain known defects so run them only in isolated test environments.

To add a release, list its commit in releases.txt and add a matching profile under testsuite/profiles.
