## NAME

rsyncd.conf - configuration file for rsync in daemon mode

## SYNOPSIS

rsyncd.conf

The online version of this manpage (that includes cross-linking of topics)
is available at <https://download.samba.org/pub/rsync/rsyncd.conf.5>.

## DESCRIPTION

The rsyncd.conf file is the runtime configuration file for rsync when run as an
rsync daemon.

The rsyncd.conf file controls authentication, access, logging and available
modules.

## FILE FORMAT

Configuration keywords use ASCII letters and are matched without regard to
ASCII letter case. Locale settings do not change the meaning of a keyword.

The file consists of modules and parameters. A module begins with the name of
the module in square brackets and continues until the next module begins.
Modules contain parameters of the form `name = value`.

The file is line-based -- that is, each newline-terminated line represents
either a comment, a module name or a parameter.

Only the first equals sign in a parameter is significant. Whitespace before or
after the first equals sign is discarded. Leading, trailing and internal
whitespace in module and parameter names is irrelevant. Leading and trailing
whitespace in a parameter value is discarded. Internal whitespace within a
parameter value is retained verbatim.

Any line **beginning** with a hash (`#`) is ignored, as are lines containing
only whitespace. (If a hash occurs after anything other than leading
whitespace, it is considered a part of the line's content.)

Any line ending in a `\` is "continued" on the next line in the customary UNIX
fashion.

The values following the equals sign in parameters are all either a string (no
quotes needed) or a boolean, which may be given as yes/no, 0/1 or true/false.
Case is not significant in boolean values, but is preserved in string values.

## LAUNCHING THE RSYNC DAEMON

The rsync daemon is launched by specifying the [`--daemon`](rsync.1#dopt) option
to rsync.

The daemon must run with root privileges if you wish to use chroot, to bind to
a port numbered under 1024 (as is the default 873), or to set file ownership.
Otherwise, it must just have permission to read and write the appropriate data,
log, and lock files.

You can launch it either via inetd, as a stand-alone daemon, or from an rsync
client via a remote shell.  If run as a stand-alone daemon then just run the
command "`rsync --daemon`" from a suitable startup script.

Systems using systemd can use the example unit files in the source tree's
`packaging/systemd` directory.  The `rsync.service` file runs a stand-alone
daemon using `rsync --daemon --no-detach`, while `rsync.socket` and
`rsync@.service` show a socket-activated setup for incoming connections.  These
files may need local adjustment to match your installed rsync path, packaging
layout, and module policy.

The optional `50-rsync-hardening.conf` example restricts process execution.
To opt in, copy it into `rsync.service.d/` or `rsync@.service.d/` under
`/etc/systemd/system/` for the service in use. Reload systemd and restart
the standalone daemon if it is running. Remove the drop-in and repeat these
steps to return to the shipped defaults.

The drop-in does not change module paths or network settings. It can affect
programs started by daemon hooks, such as programs that need executable
memory generated at runtime or invoke a non-native system call ABI. Verify
the modules and hooks used by the installation before enabling it.

When run via inetd you should add a line like this to /etc/services:

>     rsync           873/tcp

and a single line something like this to /etc/inetd.conf:

>     rsync   stream  tcp     nowait  root   @BINDIR@/rsync rsyncd --daemon

Replace "@BINDIR@/rsync" with the path to where you have rsync installed on
your system.  You will then need to send inetd a HUP signal to tell it to
reread its config file.

A standalone rsync daemon reads global settings at startup and opens the
configuration again for each client connection. Keep the file readable for
as long as the daemon is running. A pipe, such as a pipe-backed process
substitution, cannot supply a fresh configuration for each connection.
Do not send the rsync daemon a HUP signal to reload this file. Changes to
listener settings such as the port require a restart. A daemon started by
inetd or a remote shell reads the configuration for its single connection.

## GLOBAL PARAMETERS

The first parameters in the file (before a [module] header) are the global
parameters:

[comment]: # (An OL starting at 0 is converted into a DL by the parser.)

0.  `motd file`

    This parameter allows you to specify a "message of the day" (MOTD) to display
    to clients on each connect. This usually contains site information and any
    legal notices. The default is no MOTD file.  This can be overridden by the
    [`--dparam=motdfile=FILE`](rsync.1#dopt) command-line option when starting
    the daemon.

0.  `pid file`

    This parameter tells the rsync daemon to write its process ID to that file.
    The rsync keeps the file locked so that it can know when it is safe to
    overwrite an existing file.  The default is to write no such file.

    The filename can be overridden by the
    [`--dparam=pidfile=FILE`](rsync.1#dopt) command-line option when starting
    the daemon.

0.  `port`

    You can override the default port the daemon will listen on by specifying
    this value (defaults to 873).  This is ignored if the daemon is being run
    by inetd, and is superseded by the [`--port`](rsync.1#dopt) command-line
    option.

0.  `address`

    You can override the default IP address the daemon will listen on by
    specifying this value.  This is ignored if the daemon is being run by
    inetd, and is superseded by the [`--address`](rsync.1#dopt) command-line
    option.

0.  `socket options`

    This parameter can provide endless fun for people who like to tune their
    systems to the utmost degree. You can set all sorts of socket options which
    may make transfers faster (or slower!). Read the manpage for the
    **setsockopt()** system call for details on some of the options you may be
    able to set. By default no special socket options are set.  These settings
    can also be specified via the [`--sockopts`](rsync.1#dopt) command-line option.
    See [the client option](rsync.1#opt--sockopts) for the value syntax.

0.  `listen backlog`

    You can override the default backlog value when the daemon listens for
    connections.  It defaults to 5.

0.  `daemon chroot`

    The daemon chroots to this directory before it talks to a client. The
    "[path](#)" and "[use chroot](#)" settings of the modules then apply inside
    it. Use this parameter to chroot the whole daemon, "[use chroot](#)" to
    chroot only the transfers or both. The directory can need some files of the
    system, such as libraries, for the daemon to work. By default the daemon
    does not chroot.

0.  `daemon uid`

    This parameter specifies a uid under which the daemon will run. The daemon
    usually runs as user root, and when this is left unset the user is left
    unchanged. See also the "[uid](#)" parameter.

0.  `daemon gid`

    This parameter specifies a gid under which the daemon will run. The daemon
    usually runs as group root, and when this is left unset, the group is left
    unchanged. See also the "[gid](#)" parameter.

0.  `proxy protocol`

    Set this to true if the daemon is behind a proxy that sends a V1 or V2 PROXY
    header.  Rsync then takes the address of the client from the header.  It
    uses that address in the log and for "[hosts allow](#)" and "[hosts
    deny](#)".  It closes every connection that does not start with the header.
    You must also set "[proxy protocol hosts](#)" or every connection is
    refused.

    The default is false.  Rsync then uses the address of the connection itself.

    _CAUTION_: make sure that only the proxy can connect to the rsync port.  Any
    other client could send a header with a false address.  Use a firewall for
    that, such as iptables `-uid-owner root` rules if the proxy is on the same
    host.  You can also require a password so that a false address does not give
    a client any extra access.

    To use this for only some modules, run several daemons on different ports.

0.  `proxy protocol hosts`

    The addresses that are allowed to send a PROXY header.  These are the
    addresses of your proxies and not those of the clients.  The list has the
    same form as "[hosts allow](#)".  It is empty by default and then no address
    matches.

    The proxy has to connect over IP or over a Unix stream socket that has a
    name in the filesystem. For such a Unix socket, only `unix:` and `*` match.
    Every process that can connect to the socket can send any address. Make sure
    that only the proxy can access the directory of the socket. Rsync refuses
    abstract and unnamed Unix sockets even with `*`.

    This does not change what `unix:` means in "[hosts allow](#)" and
    "[hosts deny](#)" when the proxy protocol is off.

The parameters above can only be set globally.  If one is set in a module, rsync
logs a message and ignores it.

You may also include any [MODULE PARAMETERS](#) in the global part of the
config file, in which case the supplied value will override the default for
that parameter.

You can use environment variables in a value by writing them as %VAR%:

- In a text value, rsync replaces %VAR% when it first uses the value.  This lets
  you use variables that rsync sets for a connection, such as RSYNC_USER_NAME.
- In any other value, such as true or false, rsync replaces %VAR% when it reads
  the config file.

If the variable does not exist or a percent sign has no partner, rsync leaves
the text as it is.  This is safer than an empty value, for example in a path.
Use %% if you want a percent sign in a value.

## MODULE PARAMETERS

The modules come after the global parameters.  Each module makes a directory
tree available under a name.  It starts with its name in square brackets, such
as [module].  Its parameters follow.  The name cannot contain a slash or a
closing square bracket.  Rsync removes whitespace at the start and end of the
name and changes any other whitespace in it to a single space.

The name "[global]" is special.  It does not start a module but goes back to the
global settings.  You can change the defaults there and they then apply to the
modules that come after it in the file.  This is useful if several modules share
the same settings.

As with [GLOBAL PARAMETERS](#), you may use references to environment variables
in the values of parameters.  See that section for details.

0.  `comment`

    This parameter specifies a description string that is displayed next to the
    module name when clients obtain a list of available modules. The default is
    no comment.

0.  `path`

    The directory that the module makes available.  Every module needs this
    parameter.

    A "/./" in the path splits it into two parts.  For example:

    >     path = /var/rsync/./module1

    With "[use chroot](#)", rsync chroots to "/var/rsync" and serves the
    directory "/module1" inside it.  Without a chroot, rsync just removes the
    "/./" from the path.

    You can use an environment variable in the path, even one that rsync sets
    when a user connects.  This example uses the name of the user who logged in:

    >     path = /home/%RSYNC_USER_NAME%

    The path can have spaces in it.  Do not escape them.  If the name of the
    directory ends with a space, add a slash after it to keep the space.

0.  `use chroot`

    Chroot to the "[path](#)" of the module before the transfer starts.  This is
    an extra protection against security holes in rsync.  It also has some
    disadvantages:

    - The daemon needs super-user privileges.
    - Rsync cannot follow a symlink that is absolute or leads out of the new
      root.
    - It is harder to keep users and groups by name (see below).

    If you do not set this parameter, rsync tries to chroot.  If that fails, it
    logs a warning and continues without one.  There are two cases where the
    chroot has to succeed:

    - You set the parameter to true.  This was the default before 3.2.7.
    - The "[path](#)" has a "/./" in it and you did not set the parameter.

    With a "/./" in the "[path](#)", rsync chroots to the first part and serves
    the second part.  You can then put libraries for the lookup of users and
    groups into the chroot without showing them to clients.  It is usually
    better to use a "[name converter](#)" and no such libraries.  If you also
    set "[daemon chroot](#)", that chroot happens first.

    Rsync has to keep clients inside the module itself if there is no chroot or
    if the "[path](#)" has a "/./" in it.  It then does the following:

    - It removes each ".." that would lead above the module from a path.
    - It takes an absolute path in an option such as
      [`--backup-dir`](rsync.1#opt) or [`--compare-dest`](rsync.1#opt) to start
      at the top of the module.  It removes a slash at the start of a source
      path.
    - It munges symlinks unless you turn that off with "[munge symlinks](#)".

    With a chroot, "[numeric ids](#)" is on by default unless you set a "[name
    converter](#)".  Rsync does not look up names then.  If you put the
    libraries for that into the chroot yourself, also set `numeric ids = false`.
    Make sure that the user of the module cannot change these files and hide
    them with "[exclude](#)".  A name converter is easier and safer.

0.  `name converter`

    A program that converts between the names and IDs of users and groups.  Give
    its full path or the name of a program on the $PATH.  The default is to run
    no program.

    The program can do the normal lookups without any extra files in the chroot
    of the module.  It can also do conversions of your own.  The daemon starts
    it before the chroot and runs it as the user of the daemon and not as the
    user of the transfer.

    The program gets all the environment variables that are described under
    [`pre-xfer exec`](#).  It can use them to treat modules or requests
    differently.

    The python script "nameconvert" in the support directory does the normal
    lookups.  You can change it or use it as an example for your own program.

0.  `numeric ids`

    Do not match users and groups by name in this module.  The daemon then does
    not read any files or libraries for users and groups.  The transfer works as
    if the client had used [`--numeric-ids`](rsync.1#opt).

    This is on by default for a module with a chroot and no "[name
    converter](#)".  It is off for all other modules.  Only turn it off in a
    chroot if you have put the files for the lookup there and no user can change
    them.

    Rsync can only keep the owner and group of files if the module runs as root
    (see "[uid](#)") or uses "[fake super](#)".

0.  `munge symlinks`

    Store the symlinks that clients upload in a form that cannot be followed.
    No client can then use such a symlink to read or write another file.

    Rsync puts "/rsyncd-munged/" in front of the target of each symlink.  This
    directory does not normally exist.  Rsync removes the prefix when it sends
    the symlink and clients see the original target.  The
    [`--munge-links`](rsync.1#opt) option does the same but has no effect on a
    daemon.

    The default depends on the chroot:

    - It is off if rsync chroots to the module itself.  A symlink cannot lead
      out of the module then.
    - It is on without a chroot and if the "[path](#)" has a "/./" in it.

    Rsync refuses to run a module if "/rsyncd-munged/" exists in it as a
    directory or a symlink to one.  If you turn this parameter on for a module
    that is the root of its chroot, add "/rsyncd-munged/" to "[exclude](#)".  No
    user can create it then.

    If you turn this parameter off where it is on by default, a writable module
    still changes incoming symlinks.  Rsync removes a slash at the start of the
    target and each ".." that would lead above the module.  The symlink can then
    only point to something inside the module.

    This parameter only changes how symlinks are stored.  The "[insecure
    links](#)" parameter decides if rsync follows a symlink that already exists
    in the module.

    The python script "munge-symlinks" in the support directory of the source
    code adds or removes the prefix for symlinks that you create in the module
    yourself.

0.  `insecure links`

    Follow **any** symlink in the paths of this module.  The default is false.

    Normally the daemon only follows a symlink if it belongs to root or to the
    user that the module runs as.  It refuses a symlink of any other user.  This
    applies to the files and directories of the module and to the paths in
    options such as [`--backup-dir`](rsync.1#opt), [`--temp-dir`](rsync.1#opt),
    [`--partial-dir`](rsync.1#opt) and [`--compare-dest`](rsync.1#opt).

    A client cannot change this.  The daemon refuses a client that uses
    [`--insecure-links`](rsync.1#opt).

    > **WARNING:** if you set this to true, anyone who can create a symlink in the
    > module can make the daemon read and write files **outside** the module.  This
    > includes other users of the same host.  It brings back the vulnerabilities
    > that the default prevents, such as CVE-2026-53797 and CVE-2026-53801.  Only
    > use it on an isolated host where no untrusted user can create a symlink in
    > the module.

0.  `charset`

    This specifies the name of the character set in which the module's
    filenames are stored.  If the client uses an [`--iconv`](rsync.1#opt) option,
    the daemon will use the value of the "charset" parameter regardless of the
    character set the client actually passed.  This allows the daemon to support
    charset conversion in a chroot module without extra files in the chroot area, and
    also ensures that name-translation is done in a consistent manner.  If the
    "charset" parameter is not set, the `--iconv` option is refused, just as if
    "iconv" had been specified via "[refuse options](#)".  This is the default.

    If you wish to force users to always use `--iconv` for a particular module,
    add "no-iconv" to the "[refuse options](#)" parameter.  Keep in mind that this
    will restrict access to your module to very new rsync clients.

0.  `max connections`

    This parameter allows you to specify the maximum number of simultaneous
    connections you will allow.  Any clients connecting when the maximum has
    been reached will receive a message telling them to try later.  The default
    is 0, which means no limit.  A negative value disables the module.  See
    also the "[lock file](#)" parameter.

0.  `log file`

    When the "log file" parameter is set to a non-empty string, the rsync
    daemon will log messages to the indicated file rather than using syslog.
    This is particularly useful on systems (such as AIX) where **syslog()**
    doesn't work for chrooted programs.  The file is opened before **chroot()**
    is called, allowing it to be placed outside the transfer.  If this value is
    set on a per-module basis instead of globally, the global log will still
    contain any authorization failures or config-file error messages.

    File logging uses the daemon's locale and follows the same byte escaping
    and line termination rules as [`--log-file`](rsync.1#opt--log-file).
    These rules do not change what the daemon sends to syslog.

    If the daemon fails to open the specified file, it will fall back to using
    syslog and output an error about the failure.  (Note that the failure to
    open the specified log file used to be a fatal error.)

    This setting can be overridden by using the
    [`--log-file=FILE`](rsync.1#dopt) or
    [`--dparam=logfile=FILE`](rsync.1#dopt) command-line options.  The former
    overrides all the log-file parameters of the daemon and all module settings.
    The latter sets the daemon's log file and the default for all the modules,
    which still allows modules to override the default setting.

0.  `syslog facility`

    This parameter allows you to specify the syslog facility name to use when
    logging messages from the rsync daemon. You may use any standard syslog
    facility name which is defined on your system. Common names are auth,
    authpriv, cron, daemon, ftp, kern, lpr, mail, news, security, syslog, user,
    uucp, local0, local1, local2, local3, local4, local5, local6 and local7.
    The default is daemon.  This setting has no effect if the "[log file](#)"
    setting is a non-empty string (either set in the per-modules settings, or
    inherited from the global settings).

0.  `syslog tag`

    This parameter allows you to specify the syslog tag to use when logging
    messages from the rsync daemon. The default is "rsyncd".  This setting has
    no effect if the "[log file](#)" setting is a non-empty string (either set in
    the per-modules settings, or inherited from the global settings).

    For example, if you wanted each authenticated user's name to be included in
    the syslog tag, you could do something like this:

    >     syslog tag = rsyncd.%RSYNC_USER_NAME%

0.  `max verbosity`

    This parameter allows you to control the maximum amount of verbose
    information that you'll allow the daemon to generate (since the information
    goes into the log file). The default is 1, which allows the client to
    request one level of verbosity.

    This also affects the user's ability to request higher levels of
    [`--info`](rsync.1#opt) and [`--debug`](rsync.1#opt) logging.  If the max
    value is 2, then no info and/or debug value that is higher than what would be
    set by `-vv` will be honored by the daemon in its logging.  To see how high
    of a verbosity level you need to accept for a particular info/debug level,
    refer to `rsync --info=help` and
    `rsync --debug=help`.  For instance, it takes max-verbosity 4 to be able to
    output debug TIME2 and FLIST3.

0.  `lock file`

    This parameter specifies the file to use to support the "[max connections](#)"
    parameter. The rsync daemon uses record locking on this file to ensure that
    the max connections limit is not exceeded for the modules sharing the lock
    file.  The default is `/var/run/rsyncd.lock`.

0.  `read only`

    This parameter determines whether clients will be able to upload files or
    not. If "read only" is true then any attempted uploads will fail. If
    "read only" is false then uploads will be possible if file permissions on
    the daemon side allow them. The default is for all modules to be read only.

    Note that "[auth users](#)" can override this setting on a per-user basis.

0.  `write only`

    This parameter determines whether clients will be able to download files or
    not. If "write only" is true then any attempted downloads will fail. If
    "write only" is false then downloads will be possible if file permissions
    on the daemon side allow them.  The default is for this parameter to be
    disabled.

    Helpful hint: you probably want to specify "[refuse options](#) = delete"
    for a write-only module.

0.  `open noatime`

    When set to True, this parameter tells the rsync daemon to open files with
    the O_NOATIME flag
    (on systems that support it) to avoid changing the access time of the files
    that are being transferred.  If your OS does not support the O_NOATIME flag
    then rsync will silently ignore this option.  Note also that some
    filesystems are mounted to avoid updating the atime on read access even
    without the O_NOATIME flag being set.

    When set to False, this parameter ensures that files on the server are not
    opened with O_NOATIME.

    When set to Unset (the default) the user controls the setting via
    [`--open-noatime`](rsync.1#opt).

0.  `list`

    This parameter determines whether this module is listed when the client
    asks for a listing of available modules.  In addition, if this is false,
    the daemon will pretend the module does not exist when a client denied by
    "[hosts allow](#)" or "[hosts deny](#)" attempts to access it.  Realize that if
    "[reverse lookup](#)" is disabled globally but enabled for the module, the
    resulting reverse lookup to a potentially client-controlled DNS server may
    still reveal to the client that it hit an existing module.  The default is
    for modules to be listable.

0.  `uid`

    The name or ID of the user that the transfers of this module run as.  This
    user and the "[gid](#)" decide which files the module can access.  By
    default, a daemon that runs as root uses the user "nobody".  Any other
    daemon does not change the user.

    Use the RSYNC_USER_NAME environment variable to run as the user who logged
    in to the module:

    >     uid = %RSYNC_USER_NAME%
    >     gid = *

0.  `gid`

    The names or IDs of one or more groups that the module uses.  The first one
    is the default group and the others are supplementary groups.  A "`*`" at
    the start of the list stands for all the normal groups of the user (see
    "[uid](#)").

    By default, a daemon that runs as root uses the group "nobody" (or
    "nogroup") and no supplementary groups.  Any other daemon does not change
    its groups.  The system might not allow that anyway.

    Separate the groups with spaces or commas.  If a name has a space in it, put
    a comma at the start of the list.  Only commas separate the groups then.
    Rsync ignores empty entries and whitespace around a name.

0.  `fake super`

    Setting "fake super = yes" for a module causes the daemon side to behave as
    if the [`--fake-super`](rsync.1#opt) command-line option had been specified.
    This allows the full attributes of a file to be stored without having to have
    the daemon actually running as root.  The default is false.

0.  `filter`

    The daemon has its own filter chain that determines what files it will let
    the client access.  This chain is not sent to the client and is independent
    of any filters the client may have specified.  Files excluded by the daemon
    filter chain (`daemon-excluded` files) are treated as non-existent if the
    client tries to pull them, are skipped with an error message if the client
    tries to push them (triggering exit code 23), and are never deleted from
    the module.  You can use daemon filters to prevent clients from downloading
    or tampering with private administrative files, such as files you may add
    to support uid/gid name translations.

    The daemon filter chain is built from the "filter", "[include from](#)",
    "[include](#)", "[exclude from](#)", and "[exclude](#)" parameters, in that order of
    priority.  Anchored patterns are anchored at the root of the module.  To
    prevent access to an entire subtree, for example, "`/secret`", you **must**
    exclude everything in the subtree; the easiest way to do this is with a
    triple-star pattern like "`/secret/***`".  None of these parameters are set
    by default.

    The filter chain matches the **logical name** of each item relative to the
    module root, not the physical file it resolves to.  It is a visibility and
    tamper filter, **not** a security boundary against symlinks: a symlink inside
    the module whose own name is not excluded can still be followed to an excluded
    target (the name the filter sees -- e.g. "`link`" -- is not the excluded name
    -- e.g. "`secret`").  What protects a writable module from symlink trickery is
    the "[munge symlinks](#)" parameter (enabled by default for a writable,
    non-chrooted module), **not** this filter; do not rely on `exclude`/`filter` to
    confine a peer who can introduce or traverse a symlink.

    Filter rules are sensitive to case and Unicode normalization even when the
    filesystem is not. On macOS, the daemon also checks the name stored on disk
    if the item exists.

    The "filter" parameter takes a space-separated list of daemon filter rules,
    though it is smart enough to know not to split a token at an internal space
    in a rule (e.g. "`- /foo  - /bar`" is parsed as two rules).  You may specify
    one or more merge-file rules using the [normal
    syntax](rsync.1#MERGE-FILE_FILTER_RULES).  Only one "filter"
    parameter can apply to a given module in the config file, so put all the
    rules you want in a single parameter.  Note that per-directory merge-file
    rules do not provide as much protection as global rules, but they can be
    used to make [`--delete`](rsync.1#opt) work better during a client download
    operation if the per-dir merge files are included in the transfer and the
    client requests that they be used.

0.  `exclude`

    This parameter takes a space-separated list of daemon exclude patterns.  As
    with the client [`--exclude`](rsync.1#opt) option, patterns can be qualified
    with "`- `" or "`+ `" to explicitly indicate exclude/include.  Only one
    "exclude" parameter can apply to a given module.  See the "[filter](#)"
    parameter for a description
    of how excluded files affect the daemon.

0.  `include`

    Use an "include" to override the effects of the "[exclude](#)" parameter.  Only
    one "include" parameter can apply to a given module.  See the "[filter](#)"
    parameter for a description of how excluded files affect the daemon.

0.  `exclude from`

    This parameter specifies the name of a file on the daemon that contains
    daemon exclude patterns, one per line.  Only one "exclude from" parameter
    can apply to a given module; if you have multiple exclude-from files, you
    can specify them as a merge file in the "[filter](#)" parameter.  See the
    "[filter](#)" parameter for a description of how excluded files affect the
    daemon.

0.  `include from`

    Analogue of "[exclude from](#)" for a file of daemon include patterns.  Only one
    "include from" parameter can apply to a given module.  See the "[filter](#)"
    parameter for a description of how excluded files affect the daemon.

0.  `incoming chmod`

    This parameter allows you to specify a set of comma-separated chmod strings
    that will affect the permissions of all incoming files (files that are
    being received by the daemon).  These changes happen after all other
    permission calculations, and this will even override destination-default
    and/or existing permissions when the client does not specify
    [`--perms`](rsync.1#opt).  See the description of the
    [`--chmod`](rsync.1#opt) rsync option and the **chmod**(1) manpage for
    information on the format of this string.  The default is to change nothing.

0.  `outgoing chmod`

    This parameter allows you to specify a set of comma-separated chmod strings
    that will affect the permissions of all outgoing files (files that are
    being sent out from the daemon).  These changes happen first, making the
    sent permissions appear to be different than those stored in the filesystem
    itself.  For instance, you could disable group write permissions on the
    server while having it appear to be on to the clients.  See the description
    of the [`--chmod`](rsync.1#opt) rsync option and the **chmod**(1) manpage for
    information on the format of this string.  The default is to change nothing.

0.  `auth users`

    The users that can connect to this module.  A client then has to give a
    username and a password.  Rsync checks them with a challenge and a response
    against the "[secrets file](#)", where the passwords are stored as plain
    text.  By default, everyone can connect without a password ("anonymous
    rsync").

    Put spaces or commas between the entries of the list.  An entry is one of
    these:

    - A username.  It can have shell wildcards and does not have to exist on the
      system.
    - A "@" and the name of a group, such as "@rsync".  It matches every user of
      the system that is a member of the group.

    You can add one of these to an entry:

    - `:deny` refuses the user or group.
    - `:ro` only allows reading.
    - `:rw` allows reading and writing.

    `:ro` and `:rw` override the "[read only](#)" setting of the module.

    Rsync uses the first entry that matches and does not look at the others.
    For example:

    >     auth users = joe:deny @guest:deny admin:rw @rsync:ro susan joe sam

    - The user joe is always refused.  The second joe has no effect.
    - Everyone in the group "guest" is refused, even admin, susan and sam.
    - The user admin can read and write.
    - Everyone else in the group "rsync" can only read.
    - The users susan and sam get the "[read only](#)" setting of the module.

    If a name has a space in it, put a comma at the start of the list.  Only
    commas separate the entries then:

    >     auth users = , joe:deny, @Some Group:deny, admin:rw, @RO Group:ro

    When rsync gets to an entry for a group, it looks up the user on the system.
    A user that does not exist there has no groups. Rsync refuses the login if
    the system spells the name differently or if the lookup of the groups fails.

    The "[secrets file](#)" can have passwords for users and for groups.  If you
    reach the daemon through a remote shell and need another username there, see
    [USING RSYNC-DAEMON FEATURES VIA A REMOTE-SHELL
    CONNECTION](rsync.1#USING_RSYNC-DAEMON_FEATURES_VIA_A_REMOTE-SHELL_CONNECTION)
    in **rsync**(1).

0.  `secrets file`

    The file with the passwords for "[auth users](#)", such as
    `/etc/rsyncd.secrets`.  There is no default.

    Each line has the form "username:password" or "@groupname:password".  Rsync
    skips a line that starts with a hash (#).  A password can have any
    characters in it.  Some operating systems shorten a long password that is
    typed at the prompt of the client.  Use [`--password-file`](rsync.1#opt) on
    the client there.

    A user can always log in with their own password.  If an entry for a group
    in "[auth users](#)" matched, the password of that group works too.  You do
    not have to give a group a password.

    Other users must not be able to read or write the file.  If the daemon runs
    as root, the file must also belong to root.  See "[strict modes](#)" for the
    details.  If the file is missing or rsync rejects it, nobody can log in to
    the module.

0.  `use pam`

    Apply the PAM account policy for the `rsync` service after the normal rsync
    challenge-response check succeeds. The daemon passes the connection address
    to PAM as the remote host. A refused or expired account cannot access the
    module. Rsync does not use PAM to verify the password, change passwords,
    open a PAM session or answer interactive prompts.

    The default is false. A module with this option enabled requires
    "[auth users](#)" and a build configured with `--enable-pam`. The daemon
    refuses access to the module if either is missing.

    Configure an account policy for the `rsync` PAM service before enabling
    this option. PAM can use the system's default policy when no service
    policy is configured.

    Older rsync daemons ignore this setting and do not enforce PAM account
    policy. Enable it only after every daemon serving the module supports it.
    Take the module out of service before rolling back to an older daemon.

0.  `auth digest`

    The weakest digest that the daemon accepts when a user logs in to the module
    (see "[auth users](#)").  From the strongest to the weakest, the digests are
    `sha512`, `sha256`, `sha1`, `md5` and `md4`.  For example:

    >     auth digest = sha256

    This accepts `sha256` and `sha512`.  If the two sides agree on a weaker one,
    the daemon refuses the connection before it sends the challenge.

    There is **no default** and the daemon accepts any digest.  It uses the one
    that it prefers among those that the client offers.  If the client offers
    none, it uses `md5` or, with a protocol below 30, `md4`.  A login with a
    weak digest is a risk because someone who records it can guess the password
    much faster.  An attacker in the network can also change the offer of the
    client to get a weak digest.  The file `SECURITY.md` in the source code
    describes this in detail.

    Set this parameter if all your clients can use a strong digest.  Versions
    before 3.2.7 and the openrsync that comes with macOS only have `md5` and
    `md4`.  The SHA digests need an rsync that is built with openssl on both
    sides.  If the daemon does not have the digest that you name, nobody can log
    in to the module.

    You can set this for a module or for all modules in the global part of the
    config file.

0.  `strict modes`

    Check who can access the "[secrets file](#)".  The default is true.  Rsync
    then rejects the file in these cases:

    - Others can read or write it.
    - The daemon runs as root and the file does not belong to root.

    Rsync does not check the permissions of the group.  For example, the modes
    600 and 640 are fine and 644 is not.

    Set this to false to turn off the check.  This parameter was added for rsync
    on Windows.

0.  `hosts allow`

    The hosts that can connect.  Put spaces or commas between the entries.  The
    result also depends on "[hosts deny](#)":

    - If you set neither, every host can connect.  This is the default.
    - If you only set "hosts allow", only the hosts that match it can connect.
    - If you only set "hosts deny", all hosts except those that match it can
      connect.
    - If you set both, a host that matches "hosts allow" can always connect.  A
      host that only matches "hosts deny" is refused.  A host that matches
      neither can connect.

    Each entry is one of these:

    - An IPv4 address such as a.b.c.d or an IPv6 address such as a:b:c::d:e:f.
      It has to be exactly the address of the client.
    - A network in the form ipaddr/n, where n is the number of bits in the
      netmask.
    - A network in the form ipaddr/maskaddr, where maskaddr is the full netmask.
      For IPv6 this is for example ffff:ffff:ffff:ffff:: instead of /64.
    - A hostname with wildcards as in a shell.  Rsync compares it with the name
      that it looks up for the address of the client.  This needs "[reverse
      lookup](#)".  It is on by default.
    - A hostname without wildcards.  Rsync compares it with the name of the
      client if "[reverse lookup](#)" is on.  It also compares the address of
      this hostname with that of the client if "[forward lookup](#)" is on.
      Both are on by default and one match is enough.
    - A '@' and the name of a netgroup.  The name that rsync looks up for the
      address of the client has to be in the netgroup.
    - `unix:` for a direct connection over a named Unix domain socket that the
      daemon got on standard input.  This does not check the user or group of
      the client and does not replace a login to the module.  It does not match
      a client that comes through the PROXY protocol.

    An IPv6 link-local address can have a scope:

    >     fe80::1%link1
    >     fe80::%link1/64
    >     fe80::%link1/ffff:ffff:ffff:ffff::

    A hostname can have non-ASCII characters in it if rsync has IDN support
    (look for "IDN" in `rsync --version`).  Save this file as UTF-8 then.  Rsync
    converts each part of the name with such a character to the ASCII form that
    DNS uses ("Punycode").  It does not matter if an accented letter is written
    as one character or with a combining character.  Everything else in the
    entry stays as you wrote it.

    A name that rsync cannot convert matches nothing.  This is also the case if
    the conversion would add a character that you did not write.  For example, a
    fullwidth asterisk (U+FF0A) would turn into a "*".

0.  `hosts deny`

    The hosts that cannot connect.  The list has the same form as "[hosts
    allow](#)".  That parameter also explains how the two work together.  The
    default is an empty list.

0.  `reverse lookup`

    Look up the hostname for the IP address of a client.  Rsync uses the name
    for "[hosts allow](#)", "[hosts deny](#)" and the "%h" escape of "[log
    format](#)".  The default is true.  Turn it off to save time if the lookup
    does not give you a useful name.  Rsync then uses the name "UNDETERMINED".

    If this is on globally, rsync looks up the name as soon as a client
    connects.  It does not help to turn it off for a module then.  Turn it off
    globally and on for the modules that need it.

0.  `forward lookup`

    Controls whether the daemon performs a forward lookup on any hostname
    specified in a "[hosts allow](#)" or "[hosts deny](#)" setting.  By default
    this is enabled, allowing the use of an explicit hostname that would not be
    returned by reverse DNS of the connecting IP.

0.  `ignore errors`

    This parameter tells rsyncd to ignore I/O errors on the daemon when
    deciding whether to run the delete phase of the transfer. Normally rsync
    skips the [`--delete`](rsync.1#opt) step if any I/O errors have occurred in
    order to prevent disastrous deletion due to a temporary resource shortage or
    other I/O error. In some cases this test is counter productive so you can use
    this parameter to turn off this behavior. The default is false.  Clients can
    do the same with [`--ignore-errors`](rsync.1#opt).

0.  `ignore nonreadable`

    This tells the rsync daemon to completely ignore files that are not
    readable by the user. This is useful for public archives that may have some
    non-readable files among the directories, and the sysadmin doesn't want
    those files to be seen at all. The default is false.

0.  `transfer logging`

    This parameter enables per-file logging of downloads and uploads in a
    format somewhat similar to that used by ftp daemons.  The daemon always
    logs the transfer at the end, so if a transfer is aborted, no mention will
    be made in the log file.  The default is false.

    If you want to customize the log lines, see the "[log format](#)" parameter.

0.  `log format`

    This parameter allows you to specify the format used for logging file
    transfers when "[transfer logging](#)" is enabled.  The format is a text string
    containing embedded single-character escape sequences prefixed with a
    percent (%) character.  An optional numeric field width may also be
    specified between the percent and the escape letter (e.g.
    "`%-50n %8l %07p`").  In addition, one or more apostrophes may be specified
    prior to a numerical escape to indicate that the numerical value should be
    made more human-readable.  The 3 supported levels are the same as for the
    [`--human-readable`](rsync.1#opt) command-line option, though the default is
    for human-readability to be off.  Each added apostrophe increases the level
    (e.g. "`%''l %'b %f`").

    The default log format is "`%o %h [%a] %m (%u) %f %l`", and a "`%t [%p] `"
    is always prefixed when using the "[log file](#)" parameter.  (A perl script
    that will summarize this default log format is included in the rsync source
    code distribution in the "support" subdirectory: rsyncstats.)

    The single-character escapes that are understood are as follows:

    - %a the remote IP address (only available for a daemon)
    - %b the number of bytes actually transferred
    - %B the permission bits of the file (e.g. rwxrwxrwt)
    - %c the total size of the block checksums received for the basis file
      (only when sending)
    - %C the full-file checksum if it is known for the file. For older rsync
      protocols/versions, the checksum was salted, and is thus not a useful
      value (and is not displayed when that is the case). For the checksum to
      output for a file, either the [`--checksum`](rsync.1#opt) option must be
      in-effect or the file must have been transferred without a salted checksum
      being used.  See the [`--checksum-choice`](rsync.1#opt) option for a way to
      choose the algorithm.
    - %f the filename (long form on sender; no trailing "/")
    - %G the gid of the file (decimal) or "DEFAULT"
    - %h the remote host name (only available for a daemon)
    - %i an itemized list of what is being updated
    - %l the length of the file in bytes
    - %L the string "` -> SYMLINK`", "` => HARDLINK`", or "" (where `SYMLINK`
      or `HARDLINK` is a filename)
    - %m the module name
    - %M the last-modified time of the file
    - %n the filename (short form; trailing "/" on dir)
    - %o the operation, which is "send", "recv", or "del." (the latter includes
      the trailing period)
    - %p the process ID of this rsync session
    - %P the module path
    - %t the current date time
    - %u the authenticated username or an empty string
    - %U the uid of the file (decimal)

    For a list of what the characters mean that are output by "%i", see the
    [`--itemize-changes`](rsync.1#opt) option in the rsync manpage.

0.  `timeout`

    This parameter allows you to limit the client's choice for I/O timeout
    (see [`--timeout`](rsync.1#opt)) for this module. It applies if the client
    sets no timeout or a longer one. A client can still choose a shorter timeout.
    Using this parameter you can ensure that rsync won't wait on a dead client forever. The timeout is
    specified in seconds. A value of zero means no limit and is the default. A
    good choice for anonymous rsync daemons may be 600 (giving a 10 minute
    timeout).

0.  `refuse options`

    This parameter allows you to specify a space-separated list of rsync
    command-line options that will be refused by your rsync daemon.  You may
    specify the full option name, its one-letter abbreviation, or a wild-card
    string that matches multiple options. Beginning in 3.2.0, you can also
    negate a match term by starting it with a "!".

    When an option is refused, the daemon prints an error message and exits.

    For example, this would refuse [`--checksum`](rsync.1#opt) (`-c`) and all the
    various delete options:

    >     refuse options = c delete

    The reason the above refuses all delete options is that the options imply
    [`--delete`](rsync.1#opt), and implied options are refused just like explicit
    options.

    The use of a negated match allows you to fine-tune your refusals after a
    wild-card, such as this:

    >     refuse options = delete-* !delete-during

    Negated matching can also turn your list of refused options into a list of
    accepted options. To do this, begin the list with a "`*`" (to refuse all
    options) and then specify one or more negated matches to accept.  For
    example:

    >     refuse options = * !a !v !compress*

    Don't worry that the "`*`" will refuse certain vital options such as
    `--dry-run`, `--server`, `--no-iconv`, `--secluded-args`, etc. These
    important options are not matched by wild-card, so they must be overridden
    by their exact name.  For instance, if you're forcing iconv transfers you
    could use something like this:

    >     refuse options = * no-iconv !a !v

    As an additional aid (beginning in 3.2.0), refusing (or "`!refusing`") the
    "a" or "archive"  option also affects all the options that the
    [`--archive`](rsync.1#opt) option implies (`-rdlptgoD`), but only if
    the option is matched explicitly (not using a wildcard). If you want to do
    something tricky, you can use "`archive*`" to avoid this side-effect, but
    keep in mind that no normal rsync client ever sends the actual archive
    option to the server.

    As an additional safety feature, the refusal of "delete" also refuses
    `remove-source-files` when the daemon is the sender; if you want the latter
    without the former, instead refuse "`delete-*`" as that refuses all the
    delete modes without affecting [`--remove-source-files`](rsync.1#opt). (Keep
    in mind that the client's `--delete` option typically results in
    [`--delete-during`](rsync.1#opt).)

    When un-refusing delete options, you should either specify "`!delete*`" (to
    accept all delete options) or specify a limited set that includes "delete",
    such as:

    >     refuse options = * !a !delete !delete-during

    ... whereas this accepts any delete option except
    [`--delete-after`](rsync.1#opt):

    >     refuse options = * !a !delete* delete-after

    A note on refusing "compress": it may be better to set the "[dont compress](#)"
    daemon parameter to "`*`" and ensure that
    [`RSYNC_COMPRESS_LIST=zlib`](rsync.1#RSYNC_COMPRESS_LIST) is set in the
    environment of the daemon in order to disable compression silently
    instead of returning an error that forces the client to remove the `-z`
    option.

    If you are un-refusing the compress option, you may want to match
    "`!compress*`" if you also want to allow the
    [`--compress-level`](rsync.1#opt) option.

    Note that the "copy-devices" & "write-devices" options are refused by
    default, but they can be explicitly accepted with "`!copy-devices`" and/or
    "`!write-devices`".  The options "log-file", "log-file-format" and
    "insecure-links" are forcibly refused and cannot be accepted.

    Here are all the options that are not matched by wild-cards:

    - `--server`: Required for rsync to even work.
    - [`--rsh`](rsync.1#opt), `-e`: Required to convey compatibility flags to the
      server.
    - [`--out-format`](rsync.1#opt): This is required to convey output behavior to
      a remote receiver.  While rsync passes the older alias `--log-format` for
      compatibility reasons, this option should not be confused with
      [`--log-file-format`](rsync.1#opt).
    - `--sender`: Use "[write only](#)" parameter instead of refusing this.
    - [`--dry-run`](rsync.1#opt), `-n`: Who would want to disable this?
    - [`--secluded-args`](rsync.1#opt), `-s`: Is the oldest arg-protection method.
    - [`--from0`](rsync.1#opt), `-0`: Makes it easier to accept/refuse
      [`--files-from`](rsync.1#opt) without affecting this helpful modifier.
    - [`--iconv`](rsync.1#opt): This is auto-disabled based on "[charset](#)"
      parameter.
    - `--no-iconv`: Most transfers use this option.
    - [`--checksum-seed`](rsync.1#opt): Is a fairly rare, safe option.
    - [`--copy-devices`](rsync.1#opt), [`--write-devices`](rsync.1#opt): Are
      non-wild but also auto-disabled.

0.  `dont compress`

    **NOTE:** This parameter currently has no effect except in one instance: if
    it is set to "`*`" then it minimizes or disables compression for all files
    (for those that don't want to refuse the [`--compress`](rsync.1#opt) option
    completely).

    This parameter allows you to select filenames based on wildcard patterns
    that should not be compressed when pulling files from the daemon (no
    analogous parameter exists to govern the pushing of files to a daemon).
    Compression can be expensive in terms of CPU usage, so it is usually good
    to not try to compress files that won't compress well, such as already
    compressed files.

    The "dont compress" parameter takes a space-separated list of
    case-insensitive wildcard patterns. Any source filename matching one of the
    patterns will be compressed as little as possible during the transfer.  If
    the compression algorithm has an "off" level, then no compression occurs
    for those files.  If an algorithm has the ability to change the level in
    mid-stream, it will be minimized to reduce the CPU usage as much as
    possible.

    See the [`--skip-compress`](rsync.1#opt) parameter in the **rsync**(1)
    manpage for the list of file suffixes that are skipped by default if this
    parameter is not set.

0.  `early exec`, `pre-xfer exec`, `post-xfer exec`

    You may specify a command to be run in the early stages of the connection,
    or right before and/or after the transfer.  If the `early exec` or
    `pre-xfer exec` command returns an error code, the transfer is aborted
    before it begins.  Any output from the `pre-xfer exec` command on stdout
    (up to several KB) will be displayed to the user when aborting, but is
    _not_ displayed if the script returns success.  The other programs cannot
    send any text to the user.  All output except for the `pre-xfer exec`
    stdout goes to the corresponding daemon's stdout/stderr, which is typically
    discarded.  See the [`--no-detach`](rsync.1#dopt) option for a way to see the
    daemon's output, which can assist with debugging.

    Note that the `early exec` command runs before any part of the transfer
    request is known except for the module name.  This helper script can be
    used to setup a disk mount or decrypt some data into a module dir, but you
    may need to use "[lock file](#)" and "[max connections](#)" to avoid
    concurrency issues.  If the client rsync specified the
    [`--early-input=FILE`](rsync.1#opt) option, it can send up to about 5K of
    data to the stdin of the early script.  The stdin will otherwise be empty.

    None of the three commands are set by default.

    Note that the `post-xfer exec` command is still run even if one of the
    other scripts returns an error code. The `pre-xfer exec` command will _not_
    be run, however, if the `early exec` command fails.

    The following environment variables will be set, though some are specific
    to the pre-xfer or the post-xfer environment:

    - `RSYNC_MODULE_NAME`: The name of the module being accessed.
    - `RSYNC_MODULE_PATH`: The path configured for the module.
    - `RSYNC_HOST_ADDR`: The accessing host's IP address.
    - `RSYNC_HOST_NAME`: The accessing host's name.
    - `RSYNC_USER_NAME`: The accessing user's name (empty if no user).
    - `RSYNC_PID`: A unique number for this transfer.
    - `RSYNC_REQUEST`: (pre-xfer only) The module/path info specified by the
      user.  Note that the user can specify multiple source files, so the
      request can be something like "mod/path1 mod/path2", etc.
    - `RSYNC_ARG#`: (pre-xfer only) The pre-request arguments are set in these
      numbered values. RSYNC_ARG0 is always "rsyncd", followed by the options
      that were used in RSYNC_ARG1, and so on.  There will be a value of "."
      indicating that the options are done and the path args are beginning --
      these contain similar information to RSYNC_REQUEST, but with values
      separated and the module name stripped off.
    - `RSYNC_EXIT_STATUS`: (post-xfer only) the server side's exit value.  This
      will be 0 for a successful run, a positive value for an error that the
      server generated, or a -1 if rsync failed to exit properly.  Note that an
      error that occurs on the client side does not currently get sent to the
      server side, so this is not the final exit status for the whole transfer.
    - `RSYNC_RAW_STATUS`: (post-xfer only) the raw exit value from
      **waitpid()**.

    A `%VAR%` reference expanded into one of these commands is escaped for the
    quoting context it appears in, which is correct for the single shell that
    runs the command.  It is not correct for a command that starts a SECOND
    shell, such as `sh -c '... %RSYNC_USER_NAME% ...'`: the outer shell consumes
    the escaping, and the inner one sees the value bare.  A value of `touc?`
    would then be glob-expanded against `/usr/bin/`, so the substitution is not
    data any more -- it chooses the command.

    Because rsync cannot escape for an unknown number of shell passes, a value
    carrying any character that a shell could act on is refused outright, and
    the transfer is aborted with

    >     refusing to run shell hook: %VAR% holds a shell metacharacter

    The refused characters are whitespace, the quoting and expansion characters
    `'` `"` `` ` `` `$` `\`, the separators `;` `&` `|`, redirections `<` `>`,
    parentheses, the pattern characters `*` `?` `[` `]`, `#`, `!`, `~`, `{` `}`,
    and any control character.  Some of those are harmless on their own and are
    refused for what a *second* shell would do with them -- `!` negates in
    command position, so a hook written as an access check can be turned from a
    denial into an approval, and `~` is tilde-expanded.

    This applies to EVERY `%RSYNC_*%` value, including ones you supplied
    yourself.  In particular a module whose `path` contains any of them cannot
    be interpolated into one of these commands: `path = /srv/My Backups` with a command mentioning
    `%RSYNC_MODULE_PATH%` will refuse every transfer of that module, not just a
    hostile one.  The restriction is deliberate -- rsync cannot tell your space
    from an attacker's once both are inside the same string, and `path` itself
    may be built from a peer value such as `path = /home/%RSYNC_USER_NAME%`.

    If you need such a value in a hook, pass it through the environment instead
    of interpolating it: the same names are exported to the command, so
    `"$RSYNC_MODULE_PATH"` inside your script is unrestricted by this check.
    Quote it there as shown -- rsync no longer has any say in how your script
    splits the value.

    Even though the commands can be associated with a particular module, they
    are run using the permissions of the user that started the daemon (not the
    module's uid/gid setting) without any chroot restrictions.

    These settings honor 2 environment variables: use RSYNC_SHELL to set a
    shell to use when running the command (which otherwise uses your
    **system()** call's default shell), and use RSYNC_NO_XFER_EXEC to disable
    all three commands and the "[name converter](#)" completely.

0.  `temp dir`

    Specifies a directory that rsync should use for temporary files created
    during the transfer of updated files. If that directory is on a different
    partition, each file is copied into place after its transfer instead of
    renamed. The default is the directory of the file that is being updated.

    This parameter works like the [`--temp-dir`](rsync.1#opt) option. See the
    **rsync**(1) manpage for more information.

## CONFIG DIRECTIVES

There are currently two config directives available that allow a config file to
incorporate the contents of other files:  `&include` and `&merge`.  Both allow
a reference to either a file or a directory.  They differ in how segregated the
file's contents are considered to be.

The `&include` directive treats each file as more distinct, with each one
inheriting the defaults of the parent file, starting the parameter parsing as
globals/defaults, and leaving the defaults unchanged for the parsing of the
rest of the parent file.

The `&merge` directive, on the other hand, treats the file's contents as if it
were simply inserted in place of the directive, and thus it can set parameters
in a module started in another file, can affect the defaults for other files,
etc.

When an `&include` or `&merge` directive refers to a directory, it will read in
all the `*.conf` or `*.inc` files (respectively) that are contained inside that
directory (without any recursive scanning), with the files sorted into alpha
order.  So, if you have a directory named "rsyncd.d" with the files "foo.conf",
"bar.conf", and "baz.conf" inside it, this directive:

>     &include /path/rsyncd.d

would be the same as this set of directives:

>     &include /path/rsyncd.d/bar.conf
>     &include /path/rsyncd.d/baz.conf
>     &include /path/rsyncd.d/foo.conf

except that it adjusts as files are added and removed from the directory.

The advantage of the `&include` directive is that you can define one or more
modules in a separate file without worrying about unintended side-effects
between the self-contained module files.

The advantage of the `&merge` directive is that you can load config snippets
that can be included into multiple module definitions, and you can also set
global values that will affect connections (such as `motd file`), or globals
that will affect other include files.

For example, this is a useful /etc/rsyncd.conf file:

>     port = 873
>     log file = /var/log/rsync.log
>     pid file = /var/lock/rsync.lock
>
>     &merge /etc/rsyncd.d
>     &include /etc/rsyncd.d

This would merge any `/etc/rsyncd.d/*.inc` files (for global values that should
stay in effect), and then include any `/etc/rsyncd.d/*.conf` files (defining
modules without any global-value cross-talk).

## SECURITY

An rsync daemon gives clients on the network access to a part of your filesystem
and its main process usually runs as root.  Use this list to set it up safely.
The file `SECURITY.md` in the source code describes the threats in detail.

0.  **Confine each module to its path.**

    Leave "[use chroot](#)" on.  By default, rsync tries to chroot to the
    "[path](#)" of the module.  Without a chroot, rsync still does not leave the
    module through a symlink but a chroot is the stronger protection.

0.  **Drop privileges.**

    Give each module a "[uid](#)" and "[gid](#)" with few privileges.  Only the
    main process needs root to chroot and to use its port.  Keep a module "[read
    only](#)" unless clients have to upload files.  Use "[numeric ids](#)" or a
    "[name converter](#)" so that a malicious client cannot give files to an
    unexpected local user.

0.  **Restrict who can connect.**

    Use "[hosts allow](#)" and "[hosts deny](#)", set the "[address](#)" of the
    daemon and use a firewall.  Everyone who can reach the port can use a module
    without "[auth users](#)".

0.  **Authenticate with a strong secret and digest.**

    Use "[auth users](#)" and long random passwords.  Only the user of the
    daemon should be able to read the "[secrets file](#)".  Set "[auth
    digest](#)" to refuse the weak digests of old clients, as in
    `auth digest = sha512`.  See [AUTHENTICATION STRENGTH](#).

0.  **Encrypt the connection.**

    The daemon does **not** encrypt the data.  On a network that you do not
    trust, put it behind a TLS proxy (see [SSL/TLS Daemon Setup](#)) or use it
    over ssh.

0.  **Keep symlink handling safe.**

    Do not turn off "[munge symlinks](#)" for a writable module.  An uploaded
    symlink could then lead a later transfer outside the module.  Do **not** set
    "[insecure links](#) = yes" on a host with untrusted local users.  It brings
    back vulnerabilities such as CVE-2026-53797 and CVE-2026-53801.

0.  **Refuse options you do not want.**

    Use "[refuse options](#)" to reject client options a module should not allow.

## AUTHENTICATION STRENGTH

When a user logs in to a module, the daemon sends a challenge.  The client
answers with a digest of the password and the challenge.  The password itself is
never sent.

The strength of the login depends on the digest.  Rsync 3.2.7 or newer uses
`sha512` by default if both sides are built with openssl.  A client that does
not offer a list of digests gets `md5` or, with a protocol below 30, `md4`.  The
choice of the digest is not protected from an attacker in the network.  Set
"[auth digest](#)" to refuse the weak ones.

Use a long random password.  It cannot be guessed in practice, whatever the
digest is.

The rsync daemon protocol does not encrypt the data that it transfers.  For the
best protection, use rsync over ssh or over a TLS connection that checks the
certificate (see [`rsync-ssl`](rsync-ssl.1)).  Both protect the login and the
data.  A daemon needs an SSL proxy in front of it for TLS.

## SSL/TLS Daemon Setup

When setting up an rsync daemon for access via SSL/TLS, you will need to
configure a TCP proxy (such as haproxy or nginx) as the front-end that handles
the encryption.

- You should limit the access to the backend-rsyncd port to only allow the
  proxy to connect.  If it is on the same host as the proxy, then configuring
  it to only listen on localhost is a good idea.
- You should consider turning on the "[proxy protocol](#)" rsync-daemon parameter
  if your proxy supports sending that information.  The examples below assume that
  this is enabled.

The rsyncd.conf settings for a proxy on the same host are as follows:

> ```
> address = localhost
> proxy protocol = true
> proxy protocol hosts = 127.0.0.1 ::1
> ```

An example haproxy setup is as follows:

> ```
> frontend fe_rsync-ssl
>    bind :::874 ssl crt /etc/letsencrypt/example.com/combined.pem
>    mode tcp
>    use_backend be_rsync
>
> backend be_rsync
>    mode tcp
>    server local-rsync 127.0.0.1:873 check send-proxy
> ```

An example nginx proxy setup is as follows:

> ```
> stream {
>    server {
>        listen 874 ssl;
>        listen [::]:874 ssl;
>
>        ssl_certificate /etc/letsencrypt/example.com/fullchain.pem;
>        ssl_certificate_key /etc/letsencrypt/example.com/privkey.pem;
>
>        proxy_pass localhost:873;
>        proxy_protocol on; # Requires rsyncd.conf "proxy protocol = true"
>        proxy_timeout 1m;
>        proxy_connect_timeout 5s;
>    }
> }
> ```

If rsyncd should be accessible encrypted and unencrypted at the same time make
the proxy listen on port 873 as well and let it handle both streams.

## DAEMON CONFIG EXAMPLES

A simple rsyncd.conf file that allows anonymous rsync to an ftp area at
`/home/ftp` would be:

> ```
> [ftp]
>         path = /home/ftp
>         comment = ftp export area
> ```

A more sophisticated example would be:

> ```
> uid = nobody
> gid = nobody
> use chroot = yes
> max connections = 4
> syslog facility = local5
> pid file = /var/run/rsyncd.pid
>
> [ftp]
>         path = /var/ftp/./pub
>         comment = whole ftp area (approx 6.1 GB)
>
> [sambaftp]
>         path = /var/ftp/./pub/samba
>         comment = Samba ftp area (approx 300 MB)
>
> [rsyncftp]
>         path = /var/ftp/./pub/rsync
>         comment = rsync ftp area (approx 6 MB)
>
> [sambawww]
>         path = /public_html/samba
>         comment = Samba WWW pages (approx 240 MB)
>
> [cvs]
>         path = /data/cvs
>         comment = CVS repository (requires authentication)
>         auth users = tridge, susan
>         secrets file = /etc/rsyncd.secrets
> ```

The /etc/rsyncd.secrets file would look something like this:

>     tridge:mypass
>     susan:herpass

## FILES

The system daemon normally reads `/etc/rsyncd.conf`. A build configured with
`--with-rsyncd-distconf=PATH` uses the vendor file at PATH only if the system
configuration file is absent. With no path argument the vendor file is
`/usr/etc/rsyncd.conf`. The fallback is disabled by default.

An explicit [`--config`](rsync.1#dopt) does not fall back. An unprivileged
daemon started through a remote shell still uses `rsyncd.conf` in the working
directory by default.

## SEE ALSO

[**rsync**(1)](rsync.1), [**rsync-ssl**(1)](rsync-ssl.1)

## BUGS

Please report bugs! The rsync bug tracking system is online at
<https://github.com/RsyncProject/rsync/issues>.

## VERSION

This manpage is current for version @VERSION@ of rsync.

## CREDITS

Rsync is distributed under the GNU General Public License.  See the file
[COPYING](COPYING) for details.

An rsync web site is available at <https://rsync.samba.org/> and its github
project is <https://github.com/RsyncProject/rsync>.

## THANKS

Thanks to Warren Stanley for his original idea and patch for the rsync daemon.
Thanks to Karsten Thygesen for his many suggestions and documentation!

## AUTHOR

Rsync was originally written by Andrew Tridgell and Paul Mackerras.  Many
people from around the world have helped to maintain and improve it.

Special thanks go to Wayne Davison, who maintained rsync from 2004 to 2024.

Mailing lists for support and development are available at
<https://lists.samba.org/>.
