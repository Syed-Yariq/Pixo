Add-Type -AssemblyName System.Runtime.WindowsRuntime
$ErrorActionPreference = "SilentlyContinue"

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, $ResultType, [int]$TimeoutMs = 2000) {
    if ($null -eq $WinRtTask) { return $null }
    try {
        $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
        $netTask.Wait($TimeoutMs) | Out-Null
        if ($netTask.IsCompleted -and -not $netTask.IsFaulted) {
            return $netTask.Result
        }
    } catch {}
    return $null
}

[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime] | Out-Null
[Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime] | Out-Null

$asStreamMethod = [System.IO.WindowsRuntimeStreamExtensions].GetMethod(
    'AsStreamForRead',
    [type[]]@([Windows.Storage.Streams.IRandomAccessStream])
)

$manager = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])

$lastThumbKey = ""
$lastThumbB64 = ""

function Select-BestSession {
    if ($null -eq $script:manager) {
        $script:manager = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
    }
    if ($null -eq $script:manager) { return $null }

    $all = @()
    try { $all = @($script:manager.GetSessions()) } catch {}
    $curr = $null
    try { $curr = $script:manager.GetCurrentSession() } catch {}

    # 1. Prefer any session actively playing
    foreach ($s in $all) {
        try {
            $pb = $s.GetPlaybackInfo()
            if ($pb -and ([string]$pb.PlaybackStatus -eq "Playing")) {
                return $s
            }
        } catch {}
    }

    # 2. Fallback to current session if it has title or paused status
    if ($null -ne $curr) {
        try {
            $pb = $curr.GetPlaybackInfo()
            $st = if ($pb) { [string]$pb.PlaybackStatus } else { "" }
            $pr = Await-WinRT ($curr.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
            if (($pr -and $pr.Title) -or $st -eq "Paused") {
                return $curr
            }
        } catch {}
    }

    # 3. Any session with a title
    foreach ($s in $all) {
        try {
            $pr = Await-WinRT ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
            if ($pr -and $pr.Title) {
                return $s
            }
        } catch {}
    }
    return $curr
}

function Get-MediaSnapshot {
    $result = [ordered]@{
        active = $false
        title = ""
        artist = ""
        album = ""
        app = ""
        status = "Stopped"
        position = 0
        duration = 0
        thumbnail = ""
    }

    $session = Select-BestSession
    if ($null -eq $session) {
        return ($result | ConvertTo-Json -Compress)
    }

    $pb = $session.GetPlaybackInfo()
    $tl = $session.GetTimelineProperties()
    $props = Await-WinRT ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])

    $title = if ($props -and $props.Title) { [string]$props.Title } else { "" }
    $artist = if ($props -and $props.Artist) { [string]$props.Artist } else { "" }
    if (-not $artist -and $props -and $props.Subtitle) {
        $artist = [string]$props.Subtitle
    }
    $album = if ($props -and $props.AlbumTitle) { [string]$props.AlbumTitle } else { "" }
    $appId = if ($session.SourceAppUserModelId) { [string]$session.SourceAppUserModelId } else { "" }
    $status = if ($pb) { [string]$pb.PlaybackStatus } else { "Stopped" }

    $pos = 0
    $dur = 0
    if ($tl) {
        try {
            $pos = [int][Math]::Max(0, $tl.Position.TotalSeconds)
            $dur = [int][Math]::Max(0, $tl.EndTime.TotalSeconds)
        } catch {}
    }

    $thumbKey = "$title|$artist|$album"
    if ($thumbKey -ne $script:lastThumbKey -or $script:lastThumbB64 -eq "") {
        $script:lastThumbKey = $thumbKey
        $script:lastThumbB64 = ""
        if ($props -and $props.Thumbnail -and $null -ne $script:asStreamMethod) {
            $stream = $null
            $netStream = $null
            $ms = $null
            try {
                $stream = Await-WinRT ($props.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType]) 3000
                if ($null -ne $stream) {
                    $netStream = $script:asStreamMethod.Invoke($null, @($stream))
                    if ($null -ne $netStream) {
                        if ($netStream.CanSeek -and $netStream.Position -ne 0) {
                            $netStream.Position = 0
                        }
                        $ms = New-Object System.IO.MemoryStream
                        $buf = New-Object byte[] 65536
                        while ($ms.Length -lt 4194304) {
                            $read = $netStream.Read($buf, 0, $buf.Length)
                            if ($read -le 0) { break }
                            $ms.Write($buf, 0, $read)
                        }
                        $bytes = $ms.ToArray()
                        if ($bytes.Length -gt 0 -and $bytes.Length -lt 4194304) {
                            $script:lastThumbB64 = [Convert]::ToBase64String($bytes)
                        }
                    }
                }
            } catch {}
            finally {
                if ($null -ne $ms) { try { $ms.Dispose() } catch {} }
                if ($null -ne $netStream) { try { $netStream.Dispose() } catch {} }
                if ($null -ne $stream) { try { $stream.Dispose() } catch {} }
            }
        }
    }

    $result.active = ($title -ne "" -or $status -eq "Playing" -or $status -eq "Paused")
    $result.title = $title
    $result.artist = $artist
    $result.album = $album
    $result.app = $appId
    $result.status = $status
    $result.position = $pos
    $result.duration = $dur
    $result.thumbnail = $script:lastThumbB64
    return ($result | ConvertTo-Json -Compress)
}

function Invoke-MediaCommand($cmd) {
    $session = Select-BestSession
    if ($null -eq $session) { return }
    switch -Regex ($cmd) {
        '^playpause$' {
            $pb = $session.GetPlaybackInfo()
            if ($pb -and ([string]$pb.PlaybackStatus -eq 'Playing')) {
                $session.TryPauseAsync() | Out-Null
            } else {
                $session.TryPlayAsync() | Out-Null
            }
        }
        '^next$' { $session.TrySkipNextAsync() | Out-Null }
        '^prev$' { $session.TrySkipPreviousAsync() | Out-Null }
        '^seek:(\d+)$' {
            $sec = [int64]$matches[1]
            $ticks = $sec * 10000000
            $session.TryChangePlaybackPositionAsync($ticks) | Out-Null
        }
    }
}

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $cmd = $line.Trim()
    if ($cmd -eq "quit") { break }
    elseif ($cmd -eq "poll") {
        [Console]::Out.WriteLine((Get-MediaSnapshot))
        [Console]::Out.Flush()
    }
    elseif ($cmd -ne "") {
        Invoke-MediaCommand $cmd
        Start-Sleep -Milliseconds 140
        [Console]::Out.WriteLine((Get-MediaSnapshot))
        [Console]::Out.Flush()
    }
}
