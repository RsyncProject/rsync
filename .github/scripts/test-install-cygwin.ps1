# Run with pwsh. The setup fixture is plain text and is never executed.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'install-cygwin.ps1')

function Check($Condition, $Message) {
    if (-not $Condition) { throw "Test ${Case}: $Message" }
}

function OptionValue([string[]]$Arguments, [string]$Option) {
    $i = [array]::IndexOf($Arguments, $Option)
    Check ($i -ge 0 -and $i + 1 -lt $Arguments.Count) "Missing argument for $Option"
    return $Arguments[$i + 1]
}

function Record-Call([string]$Stage) {
    Check ($LogBase -eq (Join-Path $fixtureTemp "cygwin-provision/$Stage")) "Wrong $Stage log destination"
    $observedCalls.Add($Stage)
}

function Invoke-CygwinProcess {
    param([string]$FilePath, [string[]]$Arguments, [string]$LogBase, [int]$TimeoutSeconds)
    Check ($TimeoutSeconds -gt 0) 'Unbounded native process'
    $stageBudgets.Add($TimeoutSeconds)
    if ([IO.Path]::GetFileName($FilePath) -eq 'curl.exe') {
        Record-Call 'bootstrap'
        $urls = @($Arguments -match '^https?://')
        Check ($urls.Count -eq 2 -and $urls -ccontains 'https://cygwin.com/setup-x86_64.exe' -and
            $urls -ccontains 'https://cygwin.com/sha512.sum') "Unexpected bootstrap URLs: $urls"
        Check ($Arguments[0] -cin '--disable', '-q' -and (OptionValue $Arguments '--proto-redir') -ceq '=https') 'Wrong curl startup or redirect policy'
        if ($Case -eq 'bootstrap-timeout') { throw [TimeoutException]::new('fixture bootstrap stalled') }
        $outputs = @(for ($i = 0; $i -lt $Arguments.Count; $i++) {
            if ($Arguments[$i] -cin '-o', '--output') { $Arguments[++$i] }
        })
        Check ($outputs.Count -eq $urls.Count) 'Missing curl output'
        for ($i = 0; $i -lt $outputs.Count; $i++) {
            $out = $outputs[$i]
            Check ([IO.Path]::GetDirectoryName($out) -eq $fixtureTemp) "Unexpected bootstrap destination: $out"
            if ($urls[$i] -ceq 'https://cygwin.com/setup-x86_64.exe') {
                $payload = if ($Case -eq 'bad-sha') { 'different bytes' } else { $fixture }
                [IO.File]::WriteAllText($out, $payload)
            } else {
                [IO.File]::WriteAllText($out, "$fixtureDigest *setup-x86_64.exe`n")
            }
        }
        return 0
    }
    if ((Split-Path -Leaf $LogBase) -ceq 'mime-cache') {
        Record-Call 'mime-cache'
        Check ($FilePath -eq (Join-Path $fixtureRoot 'bin/bash.exe')) 'Wrong Cygwin root for MIME repair'
        $repair = $Arguments[3]
        Check ($Arguments[-1] -ceq '/usr/share/mime' -and $repair.Contains('update-mime-database -V "$1"')) 'Must force a verbose rebuild of the installed cache'
        Check ($repair.Contains('cp "$1/mime.cache" "$probe/mime/"') -and $repair.Contains('XDG_DATA_HOME="$probe"') -and
            $repair.Contains('XDG_DATA_DIRS="$probe"') -and $repair.Contains('gio info -a standard::fast-content-type')) 'GLib must read only the rebuilt binary cache'
        $mime = Join-Path $fixtureRoot 'usr/share/mime'
        if ($Case -eq 'mime-timeout') { throw [TimeoutException]::new('fixture updater stalled') }
        if ($Case -eq 'mime-fails') {
            [IO.File]::WriteAllText((Join-Path $mime 'inode/socket.xml.new'), '')
            return 31
        }
        if ($Case -ne 'mime-stale') {
            [IO.File]::WriteAllText((Join-Path $mime 'mime.cache'), 'rebuilt cache fixture')
        }
        if ($Case -ne 'mime-no-xml') {
            [IO.File]::WriteAllText((Join-Path $mime 'inode/socket.xml'),
                '<mime-type xmlns="http://www.freedesktop.org/standards/shared-mime-info" type="inode/socket"/>')
        }
        $type = if ($Case -eq 'mime-bad-readback') { 'application/octet-stream' } else { 'application/xml' }
        [IO.File]::WriteAllLines("$LogBase.stdout.log", @('update-mime-database output', "  standard::fast-content-type: $type"))
        return 0
    }
    if ([IO.Path]::GetFileName($FilePath) -eq 'bash.exe') {
        Record-Call 'verify'
        Check ($FilePath -eq (Join-Path $fixtureRoot 'bin/bash.exe')) 'Probed a different Cygwin root'
        $probe = $Arguments -join ' '
        Check ($probe -match '\bmake\b' -and $probe -match '\bgcc\b' -and $probe -match '\bcommand -v\b') 'Missing build-tool probe'
        Check ($probe.Contains('PATH=/usr/bin:/usr/sbin')) 'Probe could select host tools'
        Check ($probe.Contains('getent passwd "$(id -u)"') -eq $wantSsh) 'Wrong account lookup for this profile'
        Check ($probe.Contains('mkdir -p -m 700 -- "$home"') -eq $wantSsh) 'Wrong interop home setup'
        foreach ($extra in 'ssh', 'sshd', 'ssh-keygen', 'openssl') {
            Check (($Arguments -ccontains $extra) -eq $wantSsh) "Wrong $extra probe"
        }
        if ($Case -in 'verify-fails', 'mime-verify-fails') { return 29 }
        return 0
    }

    Check ($FilePath -eq (Join-Path $fixtureTemp 'setup-x86_64.exe')) "Did not run the verified setup: $FilePath"
    Check ($Arguments -ccontains '--wait' -and $Arguments -cnotcontains '--no-verify') 'Wrong setup supervision or verification'
    Check ($Arguments -ccontains '--verbose') 'Setup must emit diagnostics about an incomplete phase'
    $download = $Arguments -ccontains '--download'
    Check ($download -xor ($Arguments -ccontains '--local-install')) 'Expected separate download and local install'
    $packages = (OptionValue $Arguments '--packages').Split(',')
    foreach ($required in 'make', 'gcc-core', 'git', 'python39') {
        Check ($packages -ccontains $required) "Missing package $required"
    }
    foreach ($extra in 'openssh', 'openssl') {
        Check (($packages -ccontains $extra) -eq $wantSsh) "Wrong $extra selection"
    }
    $cache = OptionValue $Arguments '--local-package-dir'
    if ($download) {
        $site = [uri](OptionValue $Arguments '--site')
        Check ($site.Scheme -ceq 'https' -and $Arguments -ccontains '--only-site') 'Download did not pin one HTTPS mirror'
        Check (-not $seenMirrorHosts.Contains($site.Host)) 'Retried the same mirror'
        Check ([IO.Path]::GetFullPath($cache).StartsWith("$fixtureTemp\", [StringComparison]::OrdinalIgnoreCase)) 'Cache outside fixture'
        $normalCache = Join-Path $fixtureTemp "cygwin-packages/$($site.Host)"
        if ($Case -in 'stale-index', 'partial-archive') {
            Check ($cache -ne $normalCache) 'Reused a cache containing a non-archive'
        } else {
            Check ($cache -eq $normalCache) 'Wrong mirror package directory'
        }
        if ($Case -eq 'ci') {
            Check ($seededFile.StartsWith("$cache\", [StringComparison]::OrdinalIgnoreCase) -and
                (Test-Path -LiteralPath $seededFile)) 'Did not reuse the restored package archive'
        }
        $seenMirrorHosts.Add($site.Host)
        $usedCaches.Add($cache)
        $stage = "download-$($seenMirrorHosts.Count)"
        $nativeLogs = $cache
    } else {
        Check ($Arguments -cnotcontains '--site') 'Local install selected a network mirror'
        Check ((OptionValue $Arguments '--root') -eq $fixtureRoot) 'Installed into a different root'
        Check ($cache -eq $usedCaches[-1]) 'Wrong local install directory'
        Check (Test-Path -LiteralPath (Join-Path $cache 'successful-download')) 'Did not install from the successful download'
        $stage = 'install'
        $nativeLogs = Join-Path $fixtureRoot 'var/log'
    }
    Record-Call $stage
    $stdout = ''
    if ($download -and $Case -eq 'unknown-requested-package' -and $seenMirrorHosts.Count -eq 1) {
        $stdout = "Package 'libzstd-devel' not found."
    } elseif ($download -and $Case -eq 'ci') {
        $stdout = "Package 'unrequested-package' not found."
    } elseif (-not $download) {
        $stdout = switch ($Case) {
            'postinstall-fails'  { 'abnormal exit: exit code=1' }
            'incomplete-install' { 'note: Installation incomplete.  Check /var/log/setup.log.full for details' }
            'ci'                 { "postinstall exit code=0`nnote: Installation complete." }
            default              { '' }
        }
        if ($Case -like 'mime-*' -or $Case -eq 'install-fails') {
            $hook = if ($Case -eq 'mime-other-hook') { 'other.sh' } else { 'zp_shared-mime-info.sh' }
            $stdout = @(
                ('running: {0} --norc --noprofile "/etc/postinstall/{1}"' -f (Join-Path $fixtureRoot 'bin/bash.exe'), $hook)
                'Failed to write XML file; For permission problems, try rerunning as root'
                ''
                'abnormal exit: exit code=1'
                'Ending cygwin install'
            ) -join [Environment]::NewLine
            if ($Case -eq 'mime-incomplete') { $stdout += "`nnote: Installation incomplete." }
            if ($Case -eq 'mime-mixed') { $stdout = "abnormal exit: exit code=2`n$stdout" }
            if ($Case -eq 'mime-other-error') { $stdout = $stdout.Replace('Failed to write XML file', 'Unknown error') }
            if ($Case -eq 'mime-truncated') { $stdout = $stdout.Replace('Ending cygwin install', '') }
        }
    }
    [IO.File]::WriteAllText("$LogBase.stdout.log", $stdout)
    [IO.File]::WriteAllText("$LogBase.stderr.log", '')
    if ($Case -eq 'install-fails' -and -not $download) { $nativeLogs = "$LogBase.work" }
    [void][IO.Directory]::CreateDirectory($nativeLogs)
    foreach ($log in 'setup.log', 'setup.log.full') {
        [IO.File]::AppendAllText((Join-Path $nativeLogs $log), "$stage $log")
    }
    if ($download) {
        if ($Case -eq 'cleanup-fails') { throw 'Fixture process did not stop' }
        if ($Case -eq 'timeouts' -or ($Case -eq 'fallback' -and $seenMirrorHosts.Count -eq 1)) {
            throw [TimeoutException]::new('fixture mirror stalled')
        }
        if ($Case -eq 'downloads-fail') { return (29 + $seenMirrorHosts.Count) }
        if ($Case -eq 'no-index') { return 0 }
        $encoded = [uri]::EscapeDataString($site.AbsoluteUri).ToLowerInvariant()
        $repo = [IO.Directory]::CreateDirectory((Join-Path $cache "$encoded/x86_64"))
        $index = Join-Path $repo.FullName 'setup.ini'
        if ($Case -eq 'index-directory') { [void][IO.Directory]::CreateDirectory($index) }
        else { [IO.File]::WriteAllText($index, 'repository fixture') }
        [IO.File]::WriteAllText((Join-Path $cache 'successful-download'), $site.Host)
    } elseif ($Case -eq 'install-fails') {
        return 23
    } else {
        if ($Case -like 'mime-*') {
            $mime = Join-Path $fixtureRoot 'usr/share/mime'
            [void][IO.Directory]::CreateDirectory((Join-Path $mime 'inode'))
            if ($Case -eq 'mime-stale') {
                [IO.File]::WriteAllText((Join-Path $mime 'mime.cache'), 'cache from an earlier install')
            }
        }
        [void][IO.Directory]::CreateDirectory((Join-Path $fixtureRoot 'bin'))
        [IO.File]::WriteAllText((Join-Path $fixtureRoot 'bin/bash.exe'), 'not executable')
        [void][IO.Directory]::CreateDirectory((Join-Path $fixtureRoot 'etc/setup'))
        $installed = if ($Case -eq 'missing-package') { $packages -ne 'libzstd-devel' } else { $packages }
        $records = @('INSTALLED.DB 3') + @($installed | ForEach-Object { "$_ $_-fixture.tar.xz 0" })
        [IO.File]::WriteAllLines((Join-Path $fixtureRoot 'etc/setup/installed.db'), $records)
    }
    return 0
}

function Test-Install([string]$Case, [string[]]$Stages, [int]$ExitCode, [string]$Failure, [switch]$OpenSSH) {
    $base = Join-Path $scratch.FullName $Case
    $fixtureRoot = Join-Path $base 'installed root'
    $fixtureTemp = Join-Path $base 'runner temp'
    $wantSsh = [bool]$OpenSSH
    [void][IO.Directory]::CreateDirectory($fixtureTemp)
    if ($Case -in 'ci', 'install-fails') {
        $oldLogs = [IO.Directory]::CreateDirectory((Join-Path $fixtureRoot 'var/log'))
        foreach ($log in 'setup.log', 'setup.log.full') {
            [IO.File]::WriteAllText((Join-Path $oldLogs.FullName $log), $previousFailure)
        }
    }
    if ($Case -in 'ci', 'stale-index', 'partial-archive') {
        $repo = Join-Path $fixtureTemp 'cygwin-packages/mirrors.rit.edu/https%3a%2f%2fmirrors.rit.edu%2fcygwin%2f/x86_64'
        $file = switch ($Case) {
            'ci'              { 'release/make/make-4.4.1-2.tar.xz' }
            'stale-index'     { 'setup.ini' }
            'partial-archive' { 'release/make/make-4.4.1-2.tar.xz.tmp' }
        }
        $seededFile = Join-Path $repo $file
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($seededFile))
        [IO.File]::WriteAllText($seededFile, 'restored fixture')
    }
    $env:GITHUB_PATH = Join-Path $base 'path'
    $env:GITHUB_ENV = Join-Path $base 'env'
    foreach ($file in $env:GITHUB_PATH, $env:GITHUB_ENV) { Set-Content -LiteralPath $file -Value 'existing' }
    $Stages = @('bootstrap') + $Stages
    $seenMirrorHosts = [Collections.Generic.List[string]]::new()
    $usedCaches = [Collections.Generic.List[string]]::new()
    $observedCalls = [Collections.Generic.List[string]]::new()
    $stageBudgets = [Collections.Generic.List[int]]::new()
    $errorText = ''
    try {
        $code = Install-Cygwin -Root $fixtureRoot -TempDir $fixtureTemp -OpenSSH:$OpenSSH
    } catch {
        $errorText = $_.Exception.Message
        if (-not $Failure -or $errorText.Contains("Test ${Case}:")) { throw }
    }
    if ($Failure) {
        Check ($errorText -match $Failure) "Wrong failure: $errorText"
    } else {
        Check ($code -is [int] -and $code -eq $ExitCode) "Expected status $ExitCode, got: $code"
    }
    Check (($observedCalls -join ',') -ceq ($Stages -join ',')) "Unexpected native calls: $observedCalls"
    Check (($stageBudgets | Measure-Object -Sum).Sum -lt 1800) 'Provisioning timeouts consume the peer readiness window'
    $pathLines = @(Get-Content -LiteralPath $env:GITHUB_PATH)
    $envLines = @(Get-Content -LiteralPath $env:GITHUB_ENV)
    Check ($pathLines[0] -ceq 'existing' -and $envLines[0] -ceq 'existing') 'Overwrote runner environment files'
    if ($Failure -or $ExitCode -ne 0) {
        Check ($pathLines.Count -eq 1 -and $envLines.Count -eq 1) 'Published a failed install'
    } else {
        Check ($pathLines.Count -eq 2 -and $pathLines[1].Replace('\', '/') -ceq ($fixtureRoot.Replace('\', '/') + '/bin')) 'Missing Cygwin PATH'
        Check ($envLines.Count -eq 2 -and $envLines[1] -ceq 'WANT_AUTOCONF=latest') 'Missing Autoconf selection'
    }

    $logs = Join-Path $fixtureTemp 'cygwin-provision'
    $times = @(Get-Content -LiteralPath (Join-Path $logs 'timings.log'))
    foreach ($stage in $Stages) {
        Check (@($times -match " $stage (exit=-?\d+|timeout|error) elapsed_ms=\d+( |$)").Count -eq 1) "Missing or duplicate elapsed time for $stage"
        if ($stage -eq 'install' -or $stage.StartsWith('download-')) {
            foreach ($log in 'setup.log', 'setup.log.full') {
                $name = if ($log -eq 'setup.log.full') { "$stage.$log.log" } else { "$stage.$log" }
                $file = Join-Path $logs $name
                $previous = if ($Case -eq 'ci' -and $stage -eq 'install') { $previousFailure } else { '' }
                Check ((Get-Content -LiteralPath $file -Raw) -ceq "$previous$stage $log") "Wrong saved $stage $log"
            }
        }
    }
    if ($Case -eq 'fallback') { Check ($times -match ' download-1 timeout elapsed_ms=') 'Unreported mirror timeout' }
    if ($Case -eq 'install-fails') { Check ($times -match ' install exit=23 elapsed_ms=') 'Unreported setup exit' }
    if ($Case -eq 'mime-fails') { Check ($times -match 'socket\.xml\.new') 'Missing unfinished XML path' }
    Write-Host "Passed $Case"
}

function Test-CacheFailure {
    $Case = 'cache access'
    $base = [IO.Directory]::CreateDirectory((Join-Path $scratch.FullName $Case)).FullName
    $mirror = [uri]'https://mirrors.rit.edu/cygwin/'
    [void][IO.Directory]::CreateDirectory((Join-Path $base "cygwin-packages/$($mirror.Host)"))
    function Get-ChildItem { throw [UnauthorizedAccessException]::new('fixture cache cannot be read') }
    $fresh = Get-CygwinPackageDir $base $mirror
    Check ((Split-Path $fresh -Parent) -eq $base -and (Split-Path $fresh -Leaf) -like 'cygwin-cold-*' -and
        [IO.Directory]::Exists($fresh)) 'Unreadable cache prevented a cold download'
    $blocked = Join-Path $base 'not a directory'
    [IO.File]::WriteAllText($blocked, 'fixture')
    $failed = $false
    try { $null = Get-CygwinPackageDir $blocked $mirror } catch [IO.IOException] { $failed = $true }
    Check $failed 'Accepted an unusable fresh download directory'
    Write-Host "Passed $Case"
}

function Test-Process {
    $Case = 'native process'
    $childFile = Join-Path $scratch.FullName 'child fixture.ps1'
    $stateFile = Join-Path $scratch.FullName 'process IDs'
    $log = Join-Path $scratch.FullName 'native output'
    @'
param($Mode, $Value)
if ($Mode -eq 'exit') {
    [Console]::WriteLine($Value)
    [Console]::Error.WriteLine('fixture stderr')
    exit 37
}
$hold = '-NoProfile -NonInteractive -Command "[void][Threading.ManualResetEvent]::new($false).WaitOne(20000)"'
$child = Start-Process -FilePath (Join-Path $PSHOME 'pwsh.exe') -ArgumentList $hold -WindowStyle Hidden -PassThru
$parent = Get-Process -Id $PID
@($parent, $child) | ForEach-Object { "$($_.Id) $($_.StartTime.ToFileTimeUtc())" } | Set-Content -LiteralPath $Value
[void]$child.WaitForExit(25000)
'@ | Set-Content -LiteralPath $childFile
    $exe = Join-Path $PSHOME 'pwsh.exe'
    $common = @('-NoProfile', '-NonInteractive', '-File', $childFile)
    $code = Invoke-ProvisionProcess -FilePath $exe -Arguments ($common + 'exit', 'value with spaces') -LogBase $log -TimeoutSeconds 15
    Check ($code -is [int] -and $code -eq 37) "Lost native exit 37: $code"
    Check ((Get-Content -LiteralPath "$log.stdout.log" -Raw).TrimEnd() -ceq 'value with spaces') 'Lost native argument or stdout'
    Check ((Get-Content -LiteralPath "$log.stderr.log" -Raw).TrimEnd() -ceq 'fixture stderr') 'Lost native stderr'
    $timedOut = $false
    $survivors = @()
    try {
        $null = Invoke-ProvisionProcess -FilePath $exe -Arguments ($common + 'stall', $stateFile) -LogBase "$log-timeout" -TimeoutSeconds 5
    } catch [TimeoutException] {
        $timedOut = $true
    } finally {
        $rows = @(Get-Content -LiteralPath $stateFile -ErrorAction SilentlyContinue)
        foreach ($row in $rows) {
            $id, $started = $row.Split(' ')
            $p = Get-Process -Id $id -ErrorAction SilentlyContinue
            if ($p) {
                try {
                    if ($p.StartTime.ToFileTimeUtc() -eq [long]$started -and -not $p.WaitForExit(1000)) {
                        $survivors += $id
                        $p.Kill($true)
                        Check ($p.WaitForExit(5000)) "Cannot clean up fixture process $id"
                    }
                } finally { $p.Dispose() }
            }
        }
    }
    Check ($rows.Count -eq 2) 'Timeout did not exercise both fixture processes'
    Check ($timedOut -and -not $survivors.Count) "Missing timeout or surviving fixture processes: $survivors"
    Write-Host 'Passed native process'
}

$fixture = 'not an executable'
$fixtureDigest = [Convert]::ToHexString([Security.Cryptography.SHA512]::HashData([Text.Encoding]::ASCII.GetBytes($fixture)))
$previousFailure = "2025/01/01 00:00:00 abnormal exit: exit code=1`n"
$scratch = [IO.Directory]::CreateTempSubdirectory('rsync cygwin ')
$savedPath, $savedEnv = $env:GITHUB_PATH, $env:GITHUB_ENV
try {
    Test-Install 'ci' @('download-1', 'install', 'verify')
    Test-Install 'fallback' @('download-1', 'download-2', 'install', 'verify') -OpenSSH
    Test-Install 'bad-sha' @() -Failure 'SHA-512'
    Test-Install 'bootstrap-timeout' @() 124
    Test-Install 'downloads-fail' @('download-1', 'download-2') 31
    Test-Install 'timeouts' @('download-1', 'download-2') 124
    Test-Install 'cleanup-fails' @('download-1') -Failure 'Fixture process did not stop'
    Test-Install 'no-index' @('download-1', 'download-2') 1
    Test-Install 'index-directory' @('download-1', 'download-2') 1
    Test-Install 'unknown-requested-package' @('download-1', 'download-2', 'install', 'verify')
    Test-Install 'install-fails' @('download-1', 'install') 23
    Test-Install 'postinstall-fails' @('download-1', 'install') 1
    Test-Install 'incomplete-install' @('download-1', 'install') 1
    Test-Install 'mime-recover' @('download-1', 'install', 'mime-cache', 'verify')
    Test-Install 'mime-recover-ssh' @('download-1', 'install', 'mime-cache', 'verify') -OpenSSH
    Test-Install 'mime-other-hook' @('download-1', 'install') 1
    Test-Install 'mime-other-error' @('download-1', 'install') 1
    Test-Install 'mime-mixed' @('download-1', 'install') 1
    Test-Install 'mime-incomplete' @('download-1', 'install') 1
    Test-Install 'mime-truncated' @('download-1', 'install') 1
    Test-Install 'mime-fails' @('download-1', 'install', 'mime-cache') 31
    Test-Install 'mime-timeout' @('download-1', 'install', 'mime-cache') 124
    Test-Install 'mime-stale' @('download-1', 'install', 'mime-cache') 1
    Test-Install 'mime-no-xml' @('download-1', 'install', 'mime-cache') 1
    Test-Install 'mime-bad-readback' @('download-1', 'install', 'mime-cache') 1
    Test-Install 'mime-verify-fails' @('download-1', 'install', 'mime-cache', 'verify') 29
    Test-Install 'verify-fails' @('download-1', 'install', 'verify') 29
    Test-Install 'missing-package' @('download-1', 'install') -Failure 'libzstd-devel'
    Test-Install 'stale-index' @('download-1', 'install', 'verify')
    Test-Install 'partial-archive' @('download-1', 'install', 'verify')
    Test-CacheFailure
    Test-Process
} catch {
    Write-Warning "Retained failed test fixture: $($scratch.FullName)"
    throw
} finally {
    $env:GITHUB_PATH, $env:GITHUB_ENV = $savedPath, $savedEnv
}
$owned = Get-Item -LiteralPath $scratch.FullName
if ($owned.Parent.FullName -ne [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetTempPath()) -or
    $owned.Name -cne $scratch.Name -or ($owned.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Refusing to remove unexpected test directory: $owned"
}
Remove-Item -Recurse -Force -LiteralPath $owned.FullName
