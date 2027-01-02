# Support scripts

You do not need these scripts to run rsync and `make install` leaves them out.
To install `rrsync`, run `./configure` with `--with-rrsync`. Most of the others
describe their use at the top of the file or with `--help`.

## Copying files

- `atomic-rsync`: update a tree into a new directory and then swap it into place.
- `cvs2includes`: write `.cvsinclude` files so that `--cvs-exclude` keeps files
  which are checked in to CVS.
- `files-to-excludes`: turn a list of files into filter rules that copy just
  those files.
- `idmap`: make a `--usermap` or `--groupmap` value from a passwd or group file.
- `mnt-excl`: list the mount points below a directory as exclude rules.
- `rsync-no-vanished`: run rsync without the warnings and the exit code for
  files that vanished.
- `rsync-slash-strip`: run rsync with one trailing slash removed from each
  argument.

## File attributes

- `file-attr-restore`: set permissions, owners and groups from saved
  `find -ls` output.
- `git-set-file-times`: set the modified time of each file in a Git checkout to
  the time of its last commit.
- `munge-symlinks`: add or remove the prefix that `--munge-links` puts on
  symlinks.

## Servers and remote shells

- `deny-rsync`: refuse a connection with a message that the rsync client shows.
- `instant-rsyncd`: start a small daemon with one module for testing.
- `lsh` and `lsh.sh`: act as a remote shell for the local host.
- `nameconvert`: a sample program for the daemon's `name converter` setting.
- `rrsync`: limit an ssh key to one directory. See its
  [manpage](rrsync.1.md).

## Logs and debugging

- `json-rsync-version`: turn the output of `rsync --version` into JSON.
- `logfilter`: show the lines of a daemon log that belong to one module.
- `rsyncstats`: summarise a daemon's transfer log.
- `savetransfer.c`: save the data going to or from a program. Run `make` in this
  directory to build it.

## Building

- `install_deps_ubuntu.sh`: install the packages for building rsync on Debian
  or Ubuntu.
