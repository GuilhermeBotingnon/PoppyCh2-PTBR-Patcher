<#
.SYNOPSIS
    Remove o mod PT-BR de Poppy Playtime Chapter 2 e restaura os videos originais.

.DESCRIPTION
    Desfaz o que o instalar.ps1 fez:
      - apaga o pak do mod (pakchunk99-WindowsNoEditor_P.pak);
      - restaura os videos originais a partir do backup;
      - tira do Engine.ini do jogo a linha da fonte das legendas (so essa linha; o resto do
        arquivo fica como esta);
      - remove o mod da lanterna e, se o UE4SS foi instalado pelo instalar.ps1, o UE4SS tambem
        (um UE4SS que ja existia antes e mantido).
    Nao precisa de Python. Recusa rodar com o jogo aberto.
    (As mensagens nao usam acentos de proposito, para funcionar em qualquer PowerShell.)

.PARAMETER GamePath
    Pasta do jogo na Steam (a pasta "Poppy Playtime"). Padrao: detectada pelas bibliotecas da Steam.
.PARAMETER BackupDir
    Pasta de backup usada na instalacao. Padrao: <pasta do jogo>\PTBR_Backup.
.PARAMETER KeepBackup
    Nao apaga os backups depois de restaurar.
.PARAMETER KeepUE4SS
    Nao mexe no UE4SS nem no mod da lanterna.
.PARAMETER Yes
    Nao pede confirmacao.
.PARAMETER EngineIni
    Caminho do Engine.ini do jogo. Padrao: o que a instalacao registrou, ou
    %LOCALAPPDATA%\Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini.
.PARAMETER TargetRoot
    Avancado/teste: a mesma pasta usada em instalar.ps1 -TargetRoot.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\desinstalar.ps1
#>
[CmdletBinding()]
param(
    [string]$GamePath,
    [string]$BackupDir,
    [switch]$KeepBackup,
    [switch]$KeepUE4SS,
    [switch]$Yes,
    [string]$EngineIni,
    [string]$TargetRoot
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$Ch2Rel       = 'WindowsNoEditor\Playtime_Prototype4'
$SteamPakRel  = 'Content\Paks\Playtime_Prototype4-WindowsNoEditor.pak'
$PakName      = 'pakchunk99-WindowsNoEditor_P.pak'
$GameProcess  = 'Playtime_Prototype4-Win64-Shipping'
$GameFolder   = 'Poppy Playtime'
$DefaultGame  = 'D:\SteamLibrary\steamapps\common\Poppy Playtime'
$ManifestName = 'ptbr_install.json'
$ModName      = 'PTFlashlight'
$EngineIniRel = 'Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini'
$IniSection   = '[/Script/Engine.Engine]'
$IniKey       = 'SubtitleFontName'
$IniValue     = '/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont'

function Write-Step([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }
function Write-Info([string]$Text) { Write-Host "   $Text" }
function Write-Note([string]$Text) { Write-Host "   $Text" -ForegroundColor Yellow }

function Get-SteamRoots {
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($k in @(
            @('HKCU:\Software\Valve\Steam', 'SteamPath'),
            @('HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'),
            @('HKLM:\SOFTWARE\Valve\Steam', 'InstallPath'))) {
        try {
            $v = (Get-ItemProperty -LiteralPath $k[0] -Name $k[1] -ErrorAction Stop).($k[1])
            if ($v) { $roots.Add(([string]$v).Replace('/', '\')) }
        } catch { }
    }
    $pf86 = ${env:ProgramFiles(x86)}
    if ($pf86) { $roots.Add((Join-Path $pf86 'Steam')) }
    if ($env:ProgramFiles) { $roots.Add((Join-Path $env:ProgramFiles 'Steam')) }
    $seen = @{}
    foreach ($r in $roots) {
        $n = $r.TrimEnd('\')
        if ($n -and -not $seen.ContainsKey($n.ToLower()) -and (Test-Path -LiteralPath $n)) {
            $seen[$n.ToLower()] = $true
            $n
        }
    }
}

function Get-SteamLibraries {
    $seen = @{}
    foreach ($root in @(Get-SteamRoots)) {
        $libs = @($root)
        foreach ($vdf in @((Join-Path $root 'steamapps\libraryfolders.vdf'), (Join-Path $root 'config\libraryfolders.vdf'))) {
            if (Test-Path -LiteralPath $vdf) {
                $text = [IO.File]::ReadAllText($vdf)
                foreach ($m in [regex]::Matches($text, '"path"\s+"([^"]+)"')) {
                    $libs += $m.Groups[1].Value.Replace('\\', '\')
                }
            }
        }
        foreach ($l in $libs) {
            $n = $l.TrimEnd('\')
            if ($n -and -not $seen.ContainsKey($n.ToLower())) { $seen[$n.ToLower()] = $true; $n }
        }
    }
}

function Resolve-Ch2Dir([string]$Path, [string]$PakRel) {
    if (-not $Path) { return $null }
    $p = $Path.Trim().Trim('"').TrimEnd('\')
    foreach ($cand in @((Join-Path $p $Ch2Rel), (Join-Path $p 'Playtime_Prototype4'), $p)) {
        if (Test-Path -LiteralPath (Join-Path $cand $PakRel) -PathType Leaf) {
            return (Get-Item -LiteralPath $cand).FullName.TrimEnd('\')
        }
    }
    return $null
}

function Get-RootArg([string]$Ch2Dir) {
    if ($Ch2Dir.ToLower().EndsWith('\' + $Ch2Rel.ToLower())) { return $Ch2Dir.Substring(0, $Ch2Dir.Length - $Ch2Rel.Length - 1) }
    return $Ch2Dir
}

function Get-Prop($Object, [string]$Name, $Default) {
    if ($null -ne $Object -and ($Object.PSObject.Properties.Name -contains $Name)) { return $Object.$Name }
    return $Default
}

function Write-TextNoBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Copy-FileSafe([string]$Source, [string]$Target) {
    $tmp = "$Target.ptbr_tmp"
    Copy-Item -LiteralPath $Source -Destination $tmp -Force
    if ((Get-Item -LiteralPath $tmp).Length -ne (Get-Item -LiteralPath $Source).Length) {
        Remove-Item -LiteralPath $tmp -Force
        throw "Copia incompleta: $Target"
    }
    Move-Item -LiteralPath $tmp -Destination $Target -Force
}

function Remove-DirIfEmpty([string]$Path) {
    if ((Test-Path -LiteralPath $Path -PathType Container) -and @(Get-ChildItem -LiteralPath $Path -Force).Count -eq 0) {
        Remove-Item -LiteralPath $Path -Force
        return $true
    }
    return $false
}

# Tira a linha "PTFlashlight : ..." de mods.txt. Devolve $true se mudou.
function Remove-ModLine([string]$ModsTxt) {
    if (-not (Test-Path -LiteralPath $ModsTxt -PathType Leaf)) { return $false }
    $lines = @([IO.File]::ReadAllLines($ModsTxt))
    $kept = @($lines | Where-Object { $_ -notmatch "^\s*$ModName\s*:" })
    if ($kept.Count -eq $lines.Count) { return $false }
    Write-TextNoBom $ModsTxt (($kept -join "`r`n") + "`r`n")
    return $true
}

# ----------------------------------------------------------------------------- Engine.ini
function Get-IniEncoding([string]$Kind) {
    if ($Kind -eq 'utf16le') { return (New-Object System.Text.UnicodeEncoding($false, $true)) }
    if ($Kind -eq 'utf16be') { return (New-Object System.Text.UnicodeEncoding($true, $true)) }
    if ($Kind -eq 'utf8bom') { return (New-Object System.Text.UTF8Encoding($true)) }
    return [Text.Encoding]::GetEncoding(28591)      # 1 byte = 1 caractere: o resto do arquivo volta identico
}

# Le o .ini guardando a codificacao (BOM), para regravar do mesmo jeito.
function Read-IniText([string]$Path) {
    $bytes = [IO.File]::ReadAllBytes($Path)
    $kind = 'bytes'; $skip = 0
    if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) { $kind = 'utf16le'; $skip = 2 }
    elseif ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFE -and $bytes[1] -eq 0xFF) { $kind = 'utf16be'; $skip = 2 }
    elseif ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) { $kind = 'utf8bom'; $skip = 3 }
    $text = (Get-IniEncoding $kind).GetString($bytes, $skip, $bytes.Length - $skip)
    return New-Object psobject -Property @{ Text = $text; Kind = $kind }
}

function Write-IniText([string]$Path, [string]$Text, [string]$Kind) {
    $enc = Get-IniEncoding $Kind
    $pre = [byte[]]$enc.GetPreamble()
    $body = [byte[]]$enc.GetBytes($Text)
    $all = New-Object byte[] ($pre.Length + $body.Length)
    [Array]::Copy($pre, 0, $all, 0, $pre.Length)
    [Array]::Copy($body, 0, $all, $pre.Length, $body.Length)
    $readOnly = $false
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.IsReadOnly) { $readOnly = $true; $item.IsReadOnly = $false }
    try {
        [IO.File]::WriteAllBytes($Path, $all)
    } finally {
        if ($readOnly) { (Get-Item -LiteralPath $Path -Force).IsReadOnly = $true }
    }
}

# Tira "SubtitleFontName=<nosso asset>" de [/Script/Engine.Engine] (ou devolve o valor que a chave
# tinha antes da instalacao). Se a secao ficar vazia, o cabecalho sai junto. Devolve Text e Changed.
function Remove-IniFontLine([string]$Text, [string]$Previous) {
    $multi = [Text.RegularExpressions.RegexOptions]'IgnoreCase, Multiline'
    $headRx = New-Object regex ('^[ \t]*' + [regex]::Escape($IniSection) + '[ \t]*\r?$'), $multi
    $nextRx = New-Object regex '^[ \t]*\[', $multi
    $lineRx = New-Object regex ('^[ \t]*' + [regex]::Escape($IniKey) + '[ \t]*=[ \t]*' + [regex]::Escape($IniValue) + '[ \t]*(?<eol>\r?\n|\r?\z)'), $multi
    $result = New-Object psobject -Property @{ Text = $Text; Changed = $false }
    for ($pass = 0; $pass -lt 100; $pass++) {
        $hit = $false
        $t = $result.Text
        foreach ($h in @($headRx.Matches($t))) {
            $bodyStart = $h.Index + $h.Length
            $next = $nextRx.Match($t, $bodyStart)
            $bodyEnd = $t.Length
            if ($next.Success) { $bodyEnd = $next.Index }
            $body = $t.Substring($bodyStart, $bodyEnd - $bodyStart)
            $m = $lineRx.Match($body)
            if (-not $m.Success) { continue }
            $new = ''
            if ($Previous) { $new = "$IniKey=$Previous" + $m.Groups['eol'].Value; $Previous = '' }
            $body = $body.Substring(0, $m.Index) + $new + $body.Substring($m.Index + $m.Length)
            if ($body.Trim().Length -eq 0) {
                $result.Text = $t.Substring(0, $h.Index) + $t.Substring($bodyEnd)      # secao vazia: sai o cabecalho
            } else {
                $result.Text = $t.Substring(0, $bodyStart) + $body + $t.Substring($bodyEnd)
            }
            $result.Changed = $true
            $hit = $true
            break
        }
        if (-not $hit) { break }
    }
    return $result
}

# ============================================================================= inicio
Write-Host 'Poppy Playtime Chapter 2 - PT-BR: desinstalacao' -ForegroundColor Green

# ---- 1. pasta do jogo
$localAppData = $env:LOCALAPPDATA
if (-not $localAppData) { $localAppData = [Environment]::GetFolderPath('LocalApplicationData') }
$defaultIni = Join-Path $localAppData $EngineIniRel
if ($TargetRoot) {
    $ch2 = Join-Path ($TargetRoot.Trim().Trim('"').TrimEnd('\')) $Ch2Rel
    if (-not (Test-Path -LiteralPath (Join-Path $ch2 'Content\Paks') -PathType Container)) { throw "-TargetRoot: falta $ch2\Content\Paks" }
    Write-Note "pasta de teste (-TargetRoot): $ch2"
    $isRealGame = $false
    $defaultIni = Join-Path ($TargetRoot.Trim().Trim('"').TrimEnd('\')) 'Saved\Config\WindowsNoEditor\Engine.ini'   # teste: nunca o Engine.ini de verdade
} else {
    $ch2 = $null
    if ($GamePath) {
        $ch2 = Resolve-Ch2Dir $GamePath $SteamPakRel
        if (-not $ch2) { throw "Nao encontrei '$SteamPakRel' em '$GamePath'." }
    } else {
        $cands = @()
        foreach ($l in @(Get-SteamLibraries)) { $cands += (Join-Path $l "steamapps\common\$GameFolder") }
        $cands += $DefaultGame
        foreach ($c in $cands) { $ch2 = Resolve-Ch2Dir $c $SteamPakRel; if ($ch2) { break } }
        if (-not $ch2) {
            if ($Yes) { throw 'Pasta do jogo nao encontrada. Informe -GamePath.' }
            $answer = Read-Host '   Pasta do jogo nao encontrada. Digite o caminho da pasta "Poppy Playtime" (Enter vazio cancela)'
            if (-not $answer) { throw 'Cancelado.' }
            $ch2 = Resolve-Ch2Dir $answer $SteamPakRel
            if (-not $ch2) { throw "Nao encontrei '$SteamPakRel' em '$answer'." }
        }
    }
    $isRealGame = $true
}
Write-Info "pasta: $ch2"

$root      = Get-RootArg $ch2
$paksDir   = Join-Path $ch2 'Content\Paks'
$moviesDir = Join-Path $ch2 'Content\Movies'
$win64Dir  = Join-Path $ch2 'Binaries\Win64'
if (-not $BackupDir) { $BackupDir = Join-Path $root 'PTBR_Backup' }
$BackupDir = $BackupDir.Trim().Trim('"').TrimEnd('\')
$backupMovies = Join-Path $BackupDir 'Movies_EN'
$backupConfig = Join-Path $BackupDir 'Config'
$manifestPath = Join-Path $BackupDir $ManifestName

# ---- 2. jogo aberto?
if ($isRealGame -and (Get-Process -Name $GameProcess -ErrorAction SilentlyContinue)) {
    Write-Host ''
    Write-Host "O jogo ($GameProcess) esta aberto. Feche o jogo e rode este script de novo." -ForegroundColor Red
    exit 1
}

$manifest = $null
if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
    try { $manifest = [IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json } catch { Write-Note "Registro de instalacao ilegivel: $manifestPath" }
}
if (-not $manifest) { Write-Note "Registro de instalacao nao encontrado em $BackupDir : removendo o pak e restaurando os videos que estiverem no backup." }

if (-not $Yes) {
    $answer = Read-Host '   Remover o mod PT-BR e restaurar os videos originais? [s/N]'
    if ($answer -notmatch '^\s*[sSyY]') { Write-Host 'Cancelado.'; exit 0 }
}

$exitCode = 0
try {
    # ---- 3. pak
    Write-Step 'Pak'
    $pak = Join-Path $paksDir $PakName
    if (Test-Path -LiteralPath $pak -PathType Leaf) {
        Remove-Item -LiteralPath $pak -Force
        Write-Info "removido: $pak"
    } else {
        Write-Info "o pak nao estava instalado: $pak"
    }

    # ---- 4. videos
    Write-Step 'Videos'
    $restored = @()
    if (Test-Path -LiteralPath $backupMovies -PathType Container) {
        foreach ($f in @(Get-ChildItem -LiteralPath $backupMovies -Filter *.mp4 -File | Sort-Object Name)) {
            Copy-FileSafe $f.FullName (Join-Path $moviesDir $f.Name)
            $restored += $f.Name
            Write-Info "restaurado: $($f.Name)"
            if (-not $KeepBackup) { Remove-Item -LiteralPath $f.FullName -Force }
        }
    }
    foreach ($name in @(Get-Prop $manifest 'movies_added' @())) {
        # video que nao existia antes da instalacao: so sai se nao veio um original do backup
        $target = Join-Path $moviesDir $name
        if (-not ($restored -contains $name) -and (Test-Path -LiteralPath $target -PathType Leaf)) {
            Remove-Item -LiteralPath $target -Force
            Write-Info "removido (nao existia antes): $name"
        }
    }
    $left = @(@(Get-Prop $manifest 'movies' @()) | Where-Object { -not ($restored -contains $_) -and -not (@(Get-Prop $manifest 'movies_added' @()) -contains $_) })
    if ($restored.Count -eq 0 -and $left.Count -eq 0) { Write-Info 'nenhum video no backup para restaurar' }
    if ($left.Count -gt 0) {
        Write-Note "Sem backup para: $($left -join ', ')"
        Write-Note 'Se esses videos estiverem em portugues, use na Steam: Propriedades > Arquivos instalados > Verificar integridade.'
    }

    # ---- 5. Engine.ini: sai so a linha da fonte das legendas (o jogo pode ter mudado o resto desde a instalacao)
    Write-Step 'Fonte das legendas (Engine.ini)'
    $iniInfo = Get-Prop $manifest 'engine_ini' $null
    $iniPath = [string](Get-Prop $iniInfo 'path' '')
    if ($TargetRoot -or -not $iniPath) { $iniPath = $defaultIni }
    if ($EngineIni) { $iniPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EngineIni.Trim().Trim('"')) }
    $previous = ''
    $createdByUs = $false
    if ($iniInfo -and ([string](Get-Prop $iniInfo 'path' '')) -eq $iniPath) {
        $previous = [string](Get-Prop $iniInfo 'previous_value' '')
        $createdByUs = [bool](Get-Prop $iniInfo 'file_created' $false)
    }
    $warnings = 0
    try {
        if (Test-Path -LiteralPath $iniPath -PathType Leaf) {
            $ini = Read-IniText $iniPath
            $r = Remove-IniFontLine $ini.Text $previous
            if (-not $r.Changed) {
                Write-Info "o Engine.ini nao tem a linha da fonte das legendas: $iniPath"
            } elseif ($createdByUs -and $r.Text.Trim().Length -eq 0) {
                Remove-Item -LiteralPath $iniPath -Force
                Write-Info "removido (tinha sido criado pela instalacao): $iniPath"
            } else {
                Write-IniText $iniPath $r.Text $ini.Kind
                if ($previous) { Write-Info "valor anterior de $IniKey devolvido em: $iniPath" }
                else { Write-Info "linha $IniKey removida de: $iniPath" }
            }
        } else {
            Write-Info "Engine.ini nao encontrado, nada a fazer: $iniPath"
        }
        if (-not $KeepBackup) {
            $backupIni = Join-Path $backupConfig 'Engine.ini'
            if (Test-Path -LiteralPath $backupIni -PathType Leaf) { Remove-Item -LiteralPath $backupIni -Force }
            [void](Remove-DirIfEmpty $backupConfig)
        }
    } catch {
        $warnings++
        Write-Note "Nao consegui alterar o Engine.ini: $($_.Exception.Message)"
        Write-Note "Apague a mao a linha  $IniKey=$IniValue  em $iniPath"
    }

    # ---- 6. UE4SS / lanterna
    if ($KeepUE4SS) {
        Write-Step 'UE4SS: mantido (-KeepUE4SS)'
    } else {
        Write-Step 'UE4SS / lanterna'
        $ue = Get-Prop $manifest 'ue4ss' $null
        $byUs = [bool](Get-Prop $ue 'installed_by_us' $false)
        $modsDirs = @()
        $recorded = [string](Get-Prop $ue 'mods_dir' '')
        if ($recorded) { $modsDirs += $recorded }
        $modsDirs += (Join-Path $win64Dir 'ue4ss\Mods')
        $modsDirs += (Join-Path $win64Dir 'Mods')
        $touched = $false
        foreach ($md in @($modsDirs | Select-Object -Unique)) {
            $modDir = Join-Path $md $ModName
            if (Test-Path -LiteralPath $modDir -PathType Container) {
                Remove-Item -LiteralPath $modDir -Recurse -Force
                Write-Info "removido: $modDir"
                $touched = $true
            }
            if (Remove-ModLine (Join-Path $md 'mods.txt')) { Write-Info "linha '$ModName' removida de mods.txt"; $touched = $true }
        }
        if ($byUs) {
            foreach ($item in @((Join-Path $win64Dir 'dwmapi.dll'), (Join-Path $win64Dir 'ue4ss'))) {
                if (Test-Path -LiteralPath $item) {
                    Remove-Item -LiteralPath $item -Recurse -Force
                    Write-Info "removido: $item"
                    $touched = $true
                }
            }
            # pasta que o UE4SS cria ao abrir o jogo; so sai se estiver vazia
            if (Remove-DirIfEmpty (Join-Path $paksDir 'LogicMods')) { Write-Info 'removida a pasta vazia Content\Paks\LogicMods' }
        } elseif ((Test-Path -LiteralPath (Join-Path $win64Dir 'ue4ss\UE4SS.dll')) -or (Test-Path -LiteralPath (Join-Path $win64Dir 'UE4SS.dll'))) {
            Write-Note 'O UE4SS nao foi instalado pelo instalar.ps1 (ou nao ha registro): ele foi mantido.'
            Write-Note "Para remover manualmente, apague dwmapi.dll e a pasta ue4ss em: $win64Dir"
        }
        if (-not $touched) { Write-Info 'nada do UE4SS / lanterna para remover' }
    }

    # ---- 7. registro e pasta de backup
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) { Remove-Item -LiteralPath $manifestPath -Force }
    if (-not $KeepBackup) {
        [void](Remove-DirIfEmpty $backupMovies)
        [void](Remove-DirIfEmpty $BackupDir)
    }

    Write-Host ''
    if ($warnings -gt 0) { Write-Host 'Desinstalacao concluida, com aviso (veja acima).' -ForegroundColor Yellow }
    else { Write-Host 'Desinstalacao concluida.' -ForegroundColor Green }
    Write-Host 'Lembre de tirar  -culture=pt  das opcoes de inicializacao do jogo na Steam.'
} catch {
    $exitCode = 1
    Write-Host ''
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
}
exit $exitCode
