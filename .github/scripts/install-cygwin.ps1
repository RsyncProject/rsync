param([switch]$OpenSSH)

$ErrorActionPreference = 'Stop'

function Assert-CygwinRunner {
    if (-not $IsWindows -or $env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
        throw 'Cygwin installation is restricted to disposable hosted Windows runners'
    }
}

function Invoke-ProvisionProcess($FilePath, [string[]]$Arguments, $LogBase, [int]$TimeoutSeconds) {
    $start = [Diagnostics.ProcessStartInfo]::new($FilePath)
    $start.WorkingDirectory = [IO.Directory]::CreateDirectory("$LogBase.work").FullName
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.WindowStyle = 'Hidden'
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($arg in $Arguments) { $start.ArgumentList.Add($arg) }

    $process = $stdout = $stderr = $copies = $null
    try {
        $stdout = [IO.File]::Create("$LogBase.stdout.log")
        $stderr = [IO.File]::Create("$LogBase.stderr.log")
        $process = [Diagnostics.Process]::Start($start)
        # Drain both streams to disk while setup is running, even when a mirror stalls.
        $copies = [Threading.Tasks.Task[]]@(
            $process.StandardOutput.BaseStream.CopyToAsync($stdout)
            $process.StandardError.BaseStream.CopyToAsync($stderr)
        )
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            throw [TimeoutException]::new("$(Split-Path -Leaf $LogBase) exceeded $TimeoutSeconds seconds")
        }
        return $process.ExitCode
    } finally {
        try {
            if ($process -and -not $process.HasExited) {
                try { $process.Kill($true) } catch [InvalidOperationException] { if (-not $process.HasExited) { throw } }
                if (-not $process.WaitForExit(10000)) { throw "Could not stop $FilePath" }
            }
            if ($copies -and -not [Threading.Tasks.Task]::WaitAll($copies, 10000)) {
                throw "Output streams did not close: $FilePath"
            }
        } finally {
            if ($process) {
                $process.StandardOutput.Dispose()
                $process.StandardError.Dispose()
                $process.Dispose()
            }
            if ($stdout) { $stdout.Dispose() }
            if ($stderr) { $stderr.Dispose() }
        }
    }
}

function Invoke-CygwinProcess($FilePath, [string[]]$Arguments, $LogBase, [int]$TimeoutSeconds) {
    Assert-CygwinRunner
    Invoke-ProvisionProcess $FilePath $Arguments $LogBase $TimeoutSeconds
}

function Write-ProvisionEvent($Logs, $Message) {
    $line = "$([datetime]::UtcNow.ToString('o')) $Message"
    Add-Content -LiteralPath (Join-Path $Logs 'timings.log') -Value $line
    Write-Host $line
}

function Invoke-ProvisionStage($Logs, $Name, [scriptblock]$Action) {
    Write-ProvisionEvent $Logs "$Name start"
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $result = 'error'
    try {
        $code = & $Action
        $result = "exit=$code"
        return $code
    } catch [TimeoutException] {
        $result = 'timeout'
        Write-Warning $_.Exception.Message
        return 124
    } catch {
        Write-ProvisionEvent $Logs "$Name failed: $($_.Exception.Message)"
        throw
    } finally {
        Write-ProvisionEvent $Logs "$Name $result elapsed_ms=$($watch.ElapsedMilliseconds)"
    }
}

function Get-CygwinPackageDir($TempDir, [uri]$Mirror) {
    $base = Join-Path $TempDir 'cygwin-packages'
    $cache = Join-Path $base $Mirror.Host
    # Offline setup trusts local indexes. Only archive files may survive a cache restore.
    try {
        $unexpected = Get-Item -LiteralPath $base, $cache -Force -ErrorAction SilentlyContinue |
            Where-Object { -not $_.PSIsContainer -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) }
        if (-not $unexpected -and (Test-Path -LiteralPath $cache)) {
            $unexpected = Get-ChildItem -LiteralPath $cache -Recurse -Force | Where-Object {
                ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (-not $_.PSIsContainer -and $_.Name -cnotmatch '\.tar\.(xz|zst|bz2|gz|lzma)$')
            } | Select-Object -First 1
        }
        if (-not $unexpected) { return [IO.Directory]::CreateDirectory($cache).FullName }
        $reason = 'unexpected cache contents'
    } catch [IO.IOException], [UnauthorizedAccessException] {
        $reason = $_.Exception.Message
    }
    Write-Warning "Ignoring cache for $($Mirror.Host): $reason. Starting a cold download"
    return [IO.Directory]::CreateDirectory((Join-Path $TempDir ('cygwin-cold-' + [guid]::NewGuid().ToString('N')))).FullName
}

function Invoke-SetupPhase($Setup, [string[]]$Arguments, $LogBase, $NativeLogDir, [int]$TimeoutSeconds) {
    $names = 'setup.log', 'setup.log.full'
    $previous = @{}
    foreach ($name in $names) {
        $file = Get-Item -LiteralPath (Join-Path $NativeLogDir $name) -ErrorAction SilentlyContinue
        if ($file) { $previous[$name] = "$($file.LastWriteTimeUtc.Ticks):$($file.Length)" }
    }
    try {
        Invoke-CygwinProcess -FilePath $Setup -Arguments $Arguments -LogBase $LogBase -TimeoutSeconds $TimeoutSeconds
    } finally {
        # Download mode writes its logs in the package directory; install mode uses /var/log.
        # Very early setup failures can instead leave them in the process working directory.
        foreach ($name in $names) {
            $file = Get-Item -LiteralPath (Join-Path $NativeLogDir $name) -ErrorAction SilentlyContinue
            if (-not $file -or "$($file.LastWriteTimeUtc.Ticks):$($file.Length)" -ceq $previous[$name]) {
                $file = Get-Item -LiteralPath (Join-Path "$LogBase.work" $name) -ErrorAction SilentlyContinue
            }
            if ($file) {
                $target = if ($name -eq 'setup.log') { "$LogBase.setup.log" } else { "$LogBase.setup.log.full.log" }
                Copy-Item -LiteralPath $file.FullName -Destination $target
            }
        }
    }
}

function Repair-CygwinMimeCache($Root, $Logs) {
    $dir = Join-Path $Root 'usr/share/mime'
    $outputs = 'mime.cache', 'inode/socket.xml'
    $before = @{}
    foreach ($name in $outputs) {
        $before[$name] = (Get-Item -LiteralPath (Join-Path $dir $name) -ErrorAction SilentlyContinue).LastWriteTimeUtc
    }

    # Force the update even if a version stamp was left behind. Give GLib only the
    # binary cache for readback so it cannot silently fall back to the text globs.
    $repair = @'
set -eo pipefail
export PATH=/usr/bin:/usr/sbin LC_ALL=C
update-mime-database -V "$1"
probe=$(mktemp -d "$PWD/readback.XXXXXXXX")
mkdir "$probe/mime"
cp "$1/mime.cache" "$probe/mime/"
export XDG_DATA_HOME="$probe" XDG_DATA_DIRS="$probe"
gio info -a standard::fast-content-type "$1/inode/socket.xml" | grep -E '^[[:space:]]*standard::fast-content-type:'
'@
    $logBase = Join-Path $Logs 'mime-cache'
    $code = $null
    try {
        $code = Invoke-CygwinProcess -FilePath (Join-Path $Root 'bin/bash.exe') -LogBase $logBase -TimeoutSeconds 60 -Arguments @(
            '--noprofile', '--norc', '-c', $repair, 'mime-cache', '/usr/share/mime'
        )
    } finally {
        if ($code -ne 0) {
            Get-ChildItem -LiteralPath $dir -Depth 1 -File -Filter '*.xml.new' -ErrorAction SilentlyContinue |
                Select-Object -First 5 | ForEach-Object { Write-ProvisionEvent $Logs "mime-cache unfinished XML: $($_.FullName)" }
        }
    }
    if ($code -ne 0) { return $code }
    foreach ($name in $outputs) {
        $file = Get-Item -LiteralPath (Join-Path $dir $name) -ErrorAction SilentlyContinue
        if ($file -isnot [IO.FileInfo] -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $file.Length -eq 0 -or $file.LastWriteTimeUtc -eq $before[$name]) {
            Write-ProvisionEvent $Logs "mime-cache did not regenerate $name"
            return 1
        }
    }
    if ((Get-Content -LiteralPath "$logBase.stdout.log" -Tail 1) -cnotmatch '^\s*standard::fast-content-type: application/xml$') {
        Write-ProvisionEvent $Logs 'mime-cache: GLib could not identify XML using the regenerated cache'
        return 1
    }
    return 0
}

function Install-Cygwin($Root, $TempDir, [switch]$OpenSSH) {
    $logs = [IO.Directory]::CreateDirectory((Join-Path $TempDir 'cygwin-provision')).FullName
    $setup = Join-Path $TempDir 'setup-x86_64.exe'
    $sums = Join-Path $TempDir 'cygwin-sha512.sum'
    $packages = 'make,autoconf,automake,gcc-core,git,attr,libattr-devel,python39,python39-pip,libzstd-devel,liblz4-devel,libssl-devel,libxxhash0,libxxhash-devel,libidn2-devel'
    if ($OpenSSH) { $packages += ',openssh,openssl' }
    $common = @('--quiet-mode', '--wait', '--verbose', '--no-shortcuts', '--root', $Root, '--packages', $packages)

    $code = Invoke-ProvisionStage $logs 'bootstrap' {
        $curl = Join-Path $env:SystemRoot 'System32/curl.exe'
        $curlArgs = @('--disable', '--fail', '--fail-early', '--silent', '--show-error', '--location',
                  '--proto', '=https', '--proto-redir', '=https', '--connect-timeout', '10', '--max-time', '40',
                  '--retry', '1', '-o', $setup, 'https://cygwin.com/setup-x86_64.exe',
                  '-o', $sums, 'https://cygwin.com/sha512.sum')
        $rc = Invoke-CygwinProcess -FilePath $curl -Arguments $curlArgs -LogBase (Join-Path $logs 'bootstrap') -TimeoutSeconds 90
        if ($rc -ne 0) { return $rc }
        $record = @(Select-String -LiteralPath $sums -Pattern '^([0-9a-f]{128})\s+\*?setup-x86_64\.exe$')
        if ($record.Count -ne 1) { throw 'Expected one setup-x86_64.exe entry in the Cygwin checksum manifest' }
        if ((Get-FileHash -LiteralPath $setup -Algorithm SHA512).Hash -ine $record[0].Matches[0].Groups[1].Value) {
            throw 'Cygwin setup SHA-512 mismatch'
        }
        return 0
    }
    if ($code -ne 0) { return $code }

    $attempt = 0
    foreach ($mirror in 'https://mirrors.rit.edu/cygwin/', 'https://mirrors.kernel.org/sourceware/cygwin/') {
        $cache = Get-CygwinPackageDir $TempDir $mirror
        $attempt++
        $stage = "download-$attempt"
        Write-ProvisionEvent $logs "$stage mirror=$mirror"
        $code = Invoke-ProvisionStage $logs $stage {
            $logBase = Join-Path $logs $stage
            $setupArgs = $common + @('--download', '--only-site', '--site', $mirror, '--local-package-dir', $cache)
            $rc = Invoke-SetupPhase $setup $setupArgs $logBase $cache 300
            if ($rc -ne 0) { return $rc }
            # Setup reports unknown package names without failing the download.
            $missing = Select-String -LiteralPath "$logBase.stdout.log" -CaseSensitive -Pattern "^Package '([^']+)' not found\.$" |
                Where-Object { $_.Matches[0].Groups[1].Value -cin $packages.Split(',') } | Select-Object -First 1
            if ($missing) {
                Write-ProvisionEvent $logs "$stage $($missing.Line)"
                return 1
            }
            $site = [uri]::EscapeDataString($mirror).ToLowerInvariant()
            $index = Get-Item -LiteralPath (Join-Path $cache "$site/x86_64/setup.ini") -ErrorAction SilentlyContinue
            if ($index -isnot [IO.FileInfo] -or ($index.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $index.Length -eq 0) {
                Write-ProvisionEvent $logs "$stage missing verified package index for $mirror"
                return 1
            }
            return 0
        }
        if ($code -eq 0) { break }
    }
    if ($code -ne 0) { return $code }

    $code = Invoke-ProvisionStage $logs 'install' {
        $logBase = Join-Path $logs 'install'
        $setupArgs = $common + @('--local-install', '--local-package-dir', $cache)
        $rc = Invoke-SetupPhase $setup $setupArgs $logBase (Join-Path $Root 'var/log') 540
        if ($rc -ne 0) { return $rc }
        # Unattended setup can finish with exit zero after extraction or postinstall errors.
        $markers = '^abnormal exit: exit code=-?[1-9][0-9]*$', '^note: Installation incomplete\.'
        $failures = @(Select-String -LiteralPath "$logBase.stdout.log" -CaseSensitive -Context 3,1 -Pattern $markers | Select-Object -First 2)
        if (-not $failures.Count) { return 0 }
        foreach ($item in $failures) { Write-ProvisionEvent $logs "install $($item.Line)" }
        if ($failures.Count -gt 1) { return 1 }
        $failure = $failures[0]

        # Only retry the MIME writer, never another failed hook or an incomplete installation.
        $hook = 'running: {0} --norc --noprofile "/etc/postinstall/zp_shared-mime-info.sh"' -f (Join-Path $Root 'bin/bash.exe')
        $context = @($failure.Context.PreContext | Where-Object { $_ })
        if ($failure.Line -cne 'abnormal exit: exit code=1' -or $context.Count -lt 2 -or
            $context[-2] -cne $hook -or $context[-1] -cne 'Failed to write XML file; For permission problems, try rerunning as root' -or
            $failure.Context.PostContext -cnotcontains 'Ending cygwin install') {
            return 1
        }
        Invoke-ProvisionStage $logs 'mime-cache' { Repair-CygwinMimeCache $Root $logs }
    }
    if ($code -ne 0) { return $code }

    $code = Invoke-ProvisionStage $logs 'verify' {
        $installed = Get-Content -LiteralPath (Join-Path $Root 'etc/setup/installed.db') |
            ForEach-Object { ($_ -split ' ', 2)[0] }
        $missing = @($packages.Split(',') | Where-Object { $_ -cnotin $installed })
        if ($missing) { throw "Missing Cygwin packages: $($missing -join ', ')" }
        $tools = @('make', 'aclocal', 'gcc', 'git', 'python3')
        if ($OpenSSH) { $tools += 'ssh', 'sshd', 'ssh-keygen', 'openssl' }
        $probe = 'PATH=/usr/bin:/usr/sbin; for tool do command -v "$tool" >/dev/null || { echo "Missing Cygwin tool: $tool" >&2; exit 1; }; done'
        if ($OpenSSH) {
            # The endpoint creates its scratch directory under the passwd home, not Windows HOME.
            $probe += @'

set -eo pipefail
home=$(getent passwd "$(id -u)" | cut -d: -f6)
case "$home" in
    /?*) mkdir -p -m 700 -- "$home" ;;
    *) echo 'Missing absolute Cygwin passwd home' >&2; exit 1 ;;
esac
test -w "$home" && test -x "$home"
'@
        }
        Invoke-CygwinProcess -FilePath (Join-Path $Root 'bin/bash.exe') -Arguments (@('--noprofile', '--norc', '-c', $probe, 'verify') + $tools) -LogBase (Join-Path $logs 'verify') -TimeoutSeconds 60
    }
    if ($code -ne 0) { return $code }

    (Join-Path $Root 'bin') >> $env:GITHUB_PATH
    # The version wrapper cannot infer an Autoconf version from rsync's handwritten configure script.
    'WANT_AUTOCONF=latest' >> $env:GITHUB_ENV
    return 0
}

if ($MyInvocation.InvocationName -ne '.') {
    Assert-CygwinRunner
    exit (Install-Cygwin -Root 'C:\tools\cygwin' -TempDir $env:RUNNER_TEMP -OpenSSH:$OpenSSH)
}
