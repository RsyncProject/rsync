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

Use `--type=SSL_TYPE` to choose the program that opens the ssl connection.  The
type is `openssl`, `socat` or `stunnel`.  The equal sign is required.  The
option overrides the [`RSYNC_SSL_TYPE`](#) environment variable.  If you set
neither, the script uses the first of these programs that it finds on the $PATH.

The script passes all other options to rsync.  It also passes on a `--` and
everything after it, even a `--type=SSL_TYPE`.  See the [**rsync**(1)](rsync.1)
manpage for the options of rsync.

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

    The file with the certificate of the certificate authority (CA) that the
    server certificate has to come from.  The name in the server certificate
    must also match the host that you connect to.

    If you do not set this, openssl and socat use the default CA certificates of
    the system.  The gnutls and stunnel types refuse to start.

    Set it to an empty string to turn off all checks of the certificate.  The
    connection is then encrypted but you do not know who the server is.

0.  `RSYNC_SSL_ALLOW_INSECURE_GNUTLS`

    Set to `1` to allow the gnutls backend to run when `RSYNC_SSL_CA_CERT` is not
    set.  The script then cannot be sure that gnutls-cli rejects a bad server
    certificate.

0.  `RSYNC_SSL_ALLOW_INSECURE_STUNNEL`

    Set to `1` to allow the stunnel type to run when `RSYNC_SSL_CA_CERT` is not
    set.  It then does not check the server certificate at all.  An attacker in
    the network can pretend to be the server without you noticing.

0.  `RSYNC_SSL_SKIP_HOSTNAME_CHECK`

    Set to `1` if the server certificate has a different name than the host that
    you connect to.  This can be the case with a CA of your own.  The script
    then still checks that the certificate comes from the CA but not its name.
    That is safer than an empty `RSYNC_SSL_CA_CERT`.  It only works with the
    openssl and stunnel types.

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
