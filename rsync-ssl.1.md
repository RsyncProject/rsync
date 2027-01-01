## NAME

rsync-ssl - a helper script for connecting to an ssl rsync daemon

## SYNOPSIS

```
rsync-ssl [--type=SSL_TYPE] RSYNC_ARGS
```

The online version of this manpage (that includes cross-linking of topics)
is available at <https://download.samba.org/pub/rsync/rsync-ssl.1>.

## DESCRIPTION

The rsync-ssl script helps you to run an rsync copy to/from an rsync daemon
that requires ssl connections.

The script requires that you specify an rsync-daemon arg in the style of either
`hostname::` (with 2 colons) or `rsync://hostname/`.  The default port used for
connecting is 874 (one higher than the normal 873) unless overridden in the
environment (see [`RSYNC_SSL_PORT`](#)).  You can specify an overriding port via
[`--port`](rsync.1#opt) or by including it in the normal spot in the URL format,
though both of those require your rsync version to be at least 3.2.0.

## OPTIONS

If an arg is a `--type=SSL_TYPE` option, the script will only use
that particular program to open an ssl connection instead of trying to find an
openssl, socat or stunnel executable via a simple heuristic (assuming that
the [`RSYNC_SSL_TYPE`](#) environment variable is not set as well -- see below).
This option must specify one of `openssl`, `socat` or `stunnel`. The equal sign is
required for this particular option.  The wrapper's option scan stops at a
`--` argument: the `--` and everything after it are passed through to rsync
unchanged, so a `--type=...` token after a `--` is not consumed by the
wrapper.

All the other options are passed through to the rsync command, so consult the
[**rsync**(1)](rsync.1) manpage for more information on how it works.

## ENVIRONMENT VARIABLES

The ssl helper scripts are affected by the following environment variables:

0.  `RSYNC_SSL_TYPE`

    Specifies the program type that should be used to open the ssl connection.
    It must be one of `openssl`, `socat` or `stunnel`. The `--type=SSL_TYPE`
    option overrides this, when specified.

0.  `RSYNC_SSL_PORT`

    If specified, the value is the port number that is used as the default when
    the user does not specify a port in their rsync command.  When not
    specified, the default port number is 874.  (Note that older rsync versions
    (prior to 3.2.0) did not communicate an overriding port number value to the
    helper script.)

0.  `RSYNC_SSL_CERT`

    If specified, the value is a filename that contains a certificate to use
    for the connection.

0.  `RSYNC_SSL_KEY`

    If specified, the value is a filename that contains a key for the provided
    certificate to use for the connection.

0.  `RSYNC_SSL_CA_CERT`

    If specified, the value is a filename that contains a certificate authority
    certificate that is used to validate the connection.  When set, the server
    certificate is verified against this CA **and** its name is checked against
    the host you are connecting to (the chain and the identity), for all of the
    openssl, gnutls, socat and stunnel backends. Set it to an empty string to
    disable certificate validation entirely (an encrypt-only connection).

    When it is not set, openssl and socat verify the certificate against the
    system's default CA certificates. The gnutls and stunnel backends refuse to
    start.

0.  `RSYNC_SSL_ALLOW_INSECURE_GNUTLS`

    Set to `1` to allow the gnutls backend to run when `RSYNC_SSL_CA_CERT` is not
    set.  The script then cannot be sure that gnutls-cli rejects a bad server
    certificate.

0.  `RSYNC_SSL_ALLOW_INSECURE_STUNNEL`

    Set to `1` to allow the stunnel backend to run without a CA certificate (and
    thus with no server-certificate validation at all).  Without this, stunnel
    mode refuses to start unless `RSYNC_SSL_CA_CERT` is set, since an unvalidated
    TLS connection can be silently man-in-the-middled.

0.  `RSYNC_SSL_SKIP_HOSTNAME_CHECK`

    Set to `1` to verify the certificate **chain** but skip the **hostname**
    (identity) check, for the openssl and stunnel backends.  Use this only when
    the server certificate legitimately cannot match the host you connect to --
    for example when the server's internal-CA certificate carries a different
    name. The CA chain is still checked. This is narrower than disabling
    validation with an empty `RSYNC_SSL_CA_CERT`.

0.  `RSYNC_SSL_OPENSSL`

    Specifies the openssl executable to run when the connection type is set to
    openssl.  If unspecified, the $PATH is searched for "openssl".

0.  `RSYNC_SSL_GNUTLS`

    Specifies the gnutls-cli executable to run when the connection type is set
    to gnutls.  If unspecified, the $PATH is searched for "gnutls-cli".

0.  `RSYNC_SSL_SOCAT`

    Specifies the socat executable to run when the connection type is set to
    socat.  If unspecified, the $PATH is searched for "socat".

0.  `RSYNC_SSL_STUNNEL`

    Specifies the stunnel executable to run when the connection type is set to
    stunnel.  If unspecified, the $PATH is searched first for "stunnel4" and
    then for "stunnel".

## EXAMPLES

>     rsync-ssl -aiv example.com::mod/ dest

>     rsync-ssl --type=openssl -aiv example.com::mod/ dest

>     rsync-ssl --type=socat -aiv example.com::mod/ dest

>     rsync-ssl -aiv --port 9874 example.com::mod/ dest

>     rsync-ssl -aiv rsync://example.com:9874/mod/ dest

## THE SERVER SIDE

For help setting up an SSL/TLS supporting rsync, see the [instructions in
rsyncd.conf](rsyncd.conf.5#SSL_TLS_Daemon_Setup).

## SEE ALSO

[**rsync**(1)](rsync.1), [**rsyncd.conf**(5)](rsyncd.conf.5)

## CAVEATS

The stunnel backend requires stunnel 4 or newer.  It also requires
`RSYNC_SSL_CA_CERT` unless `RSYNC_SSL_ALLOW_INSECURE_STUNNEL=1` explicitly
opts out of server-certificate validation.

The `openssl` type uses `openssl s_client`, which is retained for
compatibility.  If your OpenSSL version's `s_client` has trouble handling
rsync traffic, try `--type=socat` or `--type=stunnel`.

For verified OpenSSL connections, an IP literal must match an IP subject
alternative name in the server certificate. A scoped IPv6 address retains its
scope for the connection but only the address is checked against the certificate.
IP connections do not request DNS-based server name indication (SNI).

This script also supports a `--type=gnutls` option, but at the time of this
release the gnutls-cli command was dropping output, making it unusable.  If
that bug has been fixed in your version, feel free to put gnutls into an
exported RSYNC_SSL_TYPE environment variable to make its use the default.

## BUGS

Please report bugs! See the web site at <https://rsync.samba.org/>.

## VERSION

This manpage is current for version @VERSION@ of rsync.

## CREDITS

Rsync is distributed under the GNU General Public License.  See the file
[COPYING](COPYING) for details.

A web site is available at <https://rsync.samba.org/>.  The site includes an
[FAQ](https://rsync.samba.org/FAQ.html) which may cover questions unanswered by
this manual page.

## AUTHOR

This manpage was written by Wayne Davison.

Mailing lists for support and development are available at
<https://lists.samba.org/>.
