## NAME

rrsync - a script to setup restricted rsync users via ssh logins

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

    Record server-side transfers and deletions in FILE. A relative FILE is
    resolved from rrsync's initial working directory. The log must be a regular
    file outside DIR; the path cannot pass through DIR even when it later
    leaves by `..` or a symlink. An existing log is appended without changing
    its permissions. A new log is created with mode 0600, subject to the
    process umask. The client's `--log-file` is refused while `-log` is set.

    The transfer is refused if the log cannot be opened securely. A later log
    write failure makes rsync exit with an error, but files transferred before
    that failure are not rolled back. Keep hard-link and bind-mount aliases of
    the log outside the client's reach; path traversal cannot identify every
    such alias. This option is unavailable when DIR is `/` or the platform
    lacks the required no-follow directory operations.

0.  `-no-overwrite`

    Enforce `--ignore-existing` on the server. Prevents overwriting existing
    files when the server is the receiver.

    Because `--ignore-existing` protects only the file being transferred, this
    also refuses the options that can reach a *different* existing file in the
    restricted dir: `--log-file`, `--partial-dir`, `--delay-updates`,
    `--delay-symlinks` (which creates its symlinks at the end of the transfer,
    replacing whatever has appeared at that name since the check), and backup
    mode (`-b`, `--backup-dir`, whose published backup replaces whatever
    already occupies the backup name). Resumable uploads with an explicit
    `--partial-dir`, `--delay-updates` and `--delay-symlinks` are therefore
    unavailable under this option. Administrator-controlled `-log` remains
    available because its log stays outside the restricted dir.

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

The rrsync script rejects rsync's [`--protect-args`](rsync.1#opt) (`-s`) option
because it would allow options to be sent to the server-side that the script
cannot check.  If you want to support `--protect-args`, use a daemon-over-ssh
setup.

The rrsync script accepts just a subset of rsync's options that the real rsync
uses when running the server command.  A few extra convenience options are also
included to help it to interact with BackupPC and accept some convenient user
overrides.

The [`--nice`](rsync.1#opt--nice) option is limited to local CPU nice 19, idle
I/O priority or both.  Other values could raise the server process priority and
are rejected.

The rrsync script accepts rsync's
[`--ignore-missing-args`](rsync.1#opt--ignore-missing-args) as a sending server.
It skips an operand found missing before opening or pinning it;
a later open or pin failure remains an error. With `--relative`, a missing
directory operand ending in `/` or `/.` is skipped when its source anchor
exists. Without `--relative`, those operands remain directory errors. A missing
source anchor also causes rrsync to reject the whole transfer, while stock
rsync would transfer other operands and exit with status 23. If all source
operands are missing, rrsync refuses the transfer rather than letting rsync
send `.`; stock rsync would succeed with an empty transfer.

The script (or a copy of it) can be manually edited if you want it to customize
the option handling.

## BASH SECURITY ISSUE

If your users have bash set as their home shell, bash may try to be overly
helpful and ensure that the user's login bashrc files are run prior to
executing the forced command.  This can be a problem if the user can somehow
update their home bashrc files, perhaps via the restricted copy, a shared home
directory, or something similar.

One simple way to avoid the issue is to switch the user to a simpler shell,
such as dash.  When choosing the new home shell, make sure that you're not
choosing bash in disguise, as it is unclear if it avoids the security issue.

Another potential fix is to ensure that the user's home directory is not a
shared mount and that they have no means of copying files outside of their
restricted directories.  This may require you to force the enabling of symlink
munging on the server side.

A future version of openssh may have a change to the handling of forced
commands that allows it to avoid using the user's home shell.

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
