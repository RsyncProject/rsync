## NAME

rrsync - a script to set up restricted rsync users via ssh logins

## SYNOPSIS

```
rrsync [-ro|-wo] [-munge] [-absolute] [-no-del] [-no-lock] [-no-overwrite] [-log FILE] DIR
```

The single non-option argument specifies the restricted _DIR_ to use. It can be
relative to the user's home directory or an absolute path.

The online version of this manpage (that includes cross-linking of topics)
is available at <https://download.samba.org/pub/rsync/rrsync.1>.

## DESCRIPTION

A user's ssh login can be restricted to only allow the running of an rsync
transfer in one of two easy ways:

* forcing the running of the rrsync script
* forcing the running of an rsync daemon-over-ssh command.

Both of these setups use a feature of ssh that allows a command to be forced to
run instead of an interactive shell.  However, if the user's home shell is bash,
please see [BASH SECURITY ISSUE](#) for a potential issue.

To use the rrsync script, edit the user's `~/.ssh/authorized_keys` file and add
a prefix like one of the following (followed by a space) in front of each
ssh-key line that should be restricted:

> ```
> restrict,command="rrsync DIR"
> restrict,command="rrsync -ro DIR"
> restrict,command="rrsync -munge -no-del DIR"
> ```

The `restrict` option stops the key from being used for port, agent and X11
forwarding or to get a terminal.  Without it, the user can still forward ports
through your server.

Then, ensure that the rrsync script has your desired option restrictions. You
may want to copy the script to a local bin dir with a unique name if you want
to have multiple configurations. One or more rrsync options can be specified
prior to the _DIR_ if you want to further restrict the transfer.

To use an rsync daemon setup, edit the user's `~/.ssh/authorized_keys` file and
add a prefix like one of the following (followed by a space) in front of each
ssh-key line that should be restricted:

> ```
> restrict,command="rsync --server --daemon ."
> restrict,command="rsync --server --daemon --config=/PATH/TO/rsyncd.conf ."
> ```

Then, ensure that the rsyncd.conf file is created with one or more module names
with the appropriate path and option restrictions.  If rsync's
[`--config`](rsync.1#dopt) option is omitted, it defaults to `~/rsyncd.conf`.
See the [**rsyncd.conf**(5)](rsyncd.conf.5) manpage for details of how to
configure an rsync daemon.

When using rrsync, there can be just one restricted dir per authorized key.  A
daemon setup, on the other hand, allows multiple module names inside the config
file, each one with its own path setting.

The remainder of this manpage is dedicated to using the rrsync script.

## OPTIONS

0.  `-ro`

    Allow only reading from the DIR. Implies [`-no-del`](#opt) and
    [`-no-lock`](#opt).

0.  `-wo`

    Allow only writing to the DIR.

0.  `-munge`

    Enable rsync's [`--munge-links`](rsync.1#opt) on the server side.

0. `-absolute`

    Allow file-transfer arguments to name the restricted directory using its
    absolute server path. For example, with `rrsync -absolute /path/to/root`,
    the transfer arg `/path/to/root/dir1` is accepted as an alias for `dir1`.

0.  `-no-del`

    Disable rsync's `--delete*` and `--remove*` options.

0.  `-no-lock`

    Avoid the single-run lock check.  Without this option rrsync refuses to run
    while another rrsync has the same DIR locked, even if a different user
    started it.  Useful with [`-munge`](#opt).

0.  `-log FILE`

    Write the transfers and deletions of the server side to FILE. A relative
    FILE starts at the directory that rrsync was started in. If FILE exists,
    rrsync adds to it and keeps its permissions. A new file gets the mode 0600
    less the umask.

    FILE must be a regular file outside DIR. Its path must not go through DIR
    either, even if a `..` or a symlink leads out again. Make sure that the
    client cannot reach FILE through a hard link or a bind mount in DIR.
    Rrsync cannot detect all of these.

    If rrsync cannot open FILE safely, it refuses the transfer. If rsync cannot
    write to it later, it exits with an error. Files that were already
    transferred stay.

    You cannot use this option if DIR is `/` or if the system has no way to open
    a directory without following symlinks. A client cannot use
    [`--log-file`](rsync.1#opt) together with it.

0.  `-no-overwrite`

    Do not let a client overwrite existing files in DIR. Rrsync turns on
    [`--ignore-existing`](rsync.1#opt) on the server for this.

    That option only protects the file that is being transferred. Rrsync also
    refuses these options because they can change *other* existing files:

    - [`--log-file`](rsync.1#opt), [`--partial-dir`](rsync.1#opt) and
      [`--delay-updates`](rsync.1#opt).
    - [`--delay-symlinks`](rsync.1#opt) because it creates the symlinks at the
      end of the transfer. It replaces a file that got the same name since the
      check.
    - [`-b`](rsync.1#opt) and [`--backup-dir`](rsync.1#opt) because a backup
      replaces a file that already has its name.

    You can still use `-log` because its file is outside DIR.

0.  `-help`, `-h`

    Output this help message and exit.

## SECURITY RESTRICTIONS

The rrsync script validates the path arguments it is sent to try to restrict
them to staying within the specified DIR.

Unless DIR is `/`, the rrsync script rejects rsync's
[`--copy-links`](rsync.1#opt), [`--copy-dirlinks`](rsync.1#opt),
[`--copy-unsafe-links`](rsync.1#opt) and [`--keep-dirlinks`](rsync.1#opt)
options so that a copy cannot follow a symlink within the DIR to get to a file
outside the DIR.

It also runs rsync with [`--confine-root`](rsync.1#opt) set to DIR.  This
refuses filter files and other paths sent by the client that lead outside DIR.
Uploads use [`--drop-D`](rsync.1#opt) and cannot create device files, FIFOs or
sockets.  These two limits do not apply when DIR is `/`.

The rrsync script rejects rsync's [`--secluded-args`](rsync.1#opt) (`-s`) option
because it would allow options to be sent to the server-side that the script
cannot check.  If you want to support `--secluded-args`, use a daemon-over-ssh
setup.

The rrsync script only accepts some of the options that a client sends to the
server.  These are the ones that rsync normally uses, a few for BackupPC and a
few that users often add.

The [`--nice`](rsync.1#opt--nice) option can only set the CPU nice value 19, the
idle I/O priority or both.  Other values could give the server process a higher
priority.

If a client pulls files with
[`--ignore-missing-args`](rsync.1#opt--ignore-missing-args), rrsync skips a
source argument that does not exist.  It is stricter than rsync in these cases
and refuses the whole transfer:

- All the source arguments are missing.  Rsync would succeed and transfer
  nothing.
- The directory that the argument is in does not exist.  With
  [`--relative`](rsync.1#opt), only the part before a `/./` has to exist.  Rsync
  would transfer the other arguments and exit with code 23.
- The argument ends in `/` or `/.` and the client does not use `--relative`.
- The argument disappears after rrsync has checked it.

The script (or a copy of it) can be manually edited if you want it to customize
the option handling.

## BASH SECURITY ISSUE

If your users have bash set as their home shell, bash may try to be overly
helpful and ensure that the user's login bashrc files are run prior to
executing the forced command.  This can be a problem if the user can somehow
update their home bashrc files, perhaps via the restricted copy, a shared home
directory, or something similar.

One simple way to avoid the issue is to switch the user to a simpler shell,
such as dash.  On some systems `/bin/sh` is really bash.  It does not read the
bashrc files when it is started under that name.

Another potential fix is to ensure that the user's home directory is not a
shared mount and that they have no means of copying files outside of their
restricted directories.  This may require you to force the enabling of symlink
munging on the server side.

## EXAMPLES

The `~/.ssh/authorized_keys` file might have lines in it like this:

> ```
> restrict,command="rrsync client/logs" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...
> restrict,command="rrsync -ro results" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...
> ```

## FILES

~/.ssh/authorized_keys

## SEE ALSO

[**rsync**(1)](rsync.1), [**rsyncd.conf**(5)](rsyncd.conf.5)

## VERSION

This manpage is current for version @VERSION@ of rsync.

## CREDITS

rsync is distributed under the GNU General Public License.  See the file
[COPYING](COPYING) for details.

An rsync web site is available at <https://rsync.samba.org/> and its github
project is <https://github.com/RsyncProject/rsync>.

## AUTHOR

The original rrsync perl script was written by Joe Smith.  Many people have
later contributed to it.  The python version was created by Wayne Davison.
