<#
.SYNOPSIS
    Poppy Playtime Chapter 2 - dublagem, legendas e menus em PT-BR (mod de fa, NAO oficial).

.DESCRIPTION
    Gera o mod NO SEU PC, a partir dos SEUS arquivos do jogo, e instala:
      1. confere o Python 3.10+ e instala as dependencias (pip install -r requirements.txt);
      2. localiza o jogo instalado pela Steam e o depot de 2024 (download_depot);
      3. recusa rodar com o jogo aberto;
      4. gera o pak numa pasta temporaria (python -m patcher build);
      5. copia o pak e os videos em portugues para a pasta do jogo, guardando os originais;
      6. liga a fonte das legendas no Engine.ini do jogo (com backup do arquivo);
      7. opcional: baixa o UE4SS v4.0.0 do GitHub oficial, confere o SHA-256 e instala a lanterna (tecla F).

    Este pacote nao contem nenhum arquivo do jogo. Veja o LEIAME.md.
    (As mensagens deste script nao usam acentos de proposito: assim ele funciona em qualquer
    versao do PowerShell, com qualquer codificacao.)

.PARAMETER GamePath
    Pasta do jogo na Steam (a pasta "Poppy Playtime"). Padrao: detectada pelas bibliotecas da Steam.
.PARAMETER DepotPath
    Pasta do depot de 2024 (a pasta "depot_1817491"). Padrao: <Steam>\steamapps\content\app_1817490\depot_1817491.
.PARAMETER BackupDir
    Onde guardar os videos originais e o registro da instalacao. Padrao: <pasta do jogo>\PTBR_Backup.
.PARAMETER UE4SS
    Instala o UE4SS + lanterna sem perguntar.
.PARAMETER NoUE4SS
    Nao instala o UE4SS e nao pergunta.
.PARAMETER UE4SSZip
    Usa este UE4SS_v4.0.0.zip ja baixado em vez de baixar (o SHA-256 e conferido do mesmo jeito).
.PARAMETER DryRun
    Simulacao: gera o pak e mostra o que seria instalado, sem tocar na pasta do jogo.
.PARAMETER OutDir
    Guarda o pak gerado nesta pasta (nunca a pasta do jogo). Sem isso ele vai para uma pasta temporaria.
.PARAMETER Python
    Caminho do python.exe a usar (por exemplo o de um ambiente virtual).
.PARAMETER SkipPip
    Nao roda o pip (use se as dependencias ja estao instaladas).
.PARAMETER Yes
    Nao faz perguntas: usa os caminhos detectados e as respostas padrao.
.PARAMETER EngineIni
    Caminho do Engine.ini do jogo. Padrao: %LOCALAPPDATA%\Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini.
.PARAMETER TargetRoot
    Avancado/teste: instala nesta pasta (com a mesma estrutura da pasta do jogo) em vez da pasta do jogo.
    Nesse modo o Engine.ini usado e <TargetRoot>\Saved\Config\WindowsNoEditor\Engine.ini (a nao ser que -EngineIni seja dado).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\instalar.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\instalar.ps1 -DryRun -OutDir "$env:TEMP\ptbr_teste"
#>
[CmdletBinding()]
param(
    [string]$GamePath,
    [string]$DepotPath,
    [string]$BackupDir,
    [switch]$UE4SS,
    [switch]$NoUE4SS,
    [string]$UE4SSZip,
    [switch]$DryRun,
    [string]$OutDir,
    [string]$Python,
    [switch]$SkipPip,
    [switch]$Yes,
    [string]$EngineIni,
    [string]$TargetRoot
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# ----------------------------------------------------------------------------- constantes
$Ch2Rel        = 'WindowsNoEditor\Playtime_Prototype4'
$SteamPakRel   = 'Content\Paks\Playtime_Prototype4-WindowsNoEditor.pak'
$DepotPakRel   = 'Content\Paks\pakchunk0-WindowsNoEditor.pak'
$PakName       = 'pakchunk99-WindowsNoEditor_P.pak'
$GameProcess   = 'Playtime_Prototype4-Win64-Shipping'
$GameFolder    = 'Poppy Playtime'
$DepotRel      = 'steamapps\content\app_1817490\depot_1817491'
$DefaultGame   = 'D:\SteamLibrary\steamapps\common\Poppy Playtime'
$DefaultDepot  = 'C:\Program Files (x86)\Steam\steamapps\content\app_1817490\depot_1817491'
$DepotCommand  = 'download_depot 1817490 1817491 6474053569987505700'
$MommyTarget   = 'Mommy Commercial.mp4'
$MommySource   = 'new_mommy_commercial.mp4'
$ExpectedMovies = 10
$ManifestName  = 'ptbr_install.json'
$ModName       = 'PTFlashlight'
$UE4SSUrl      = 'https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip'
$UE4SSSha256   = '251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45'
$MinPython     = [version]'3.10'
# Fonte das legendas: o asset vai no pak; o motor so o usa se o Engine.ini apontar para ele.
$EngineIniRel  = 'Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini'
$IniSection    = '[/Script/Engine.Engine]'
$IniKey        = 'SubtitleFontName'
$IniValue      = '/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont'

if ($UE4SS -and $NoUE4SS) { throw 'Use -UE4SS ou -NoUE4SS, nao os dois.' }

function Write-Step([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }
function Write-Info([string]$Text) { Write-Host "   $Text" }
function Write-Note([string]$Text) { Write-Host "   $Text" -ForegroundColor Yellow }

# ----------------------------------------------------------------------------- caminhos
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

# Todas as bibliotecas da Steam: a raiz + cada "path" de libraryfolders.vdf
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

# Aceita a pasta "Poppy Playtime", "WindowsNoEditor" ou "Playtime_Prototype4"; devolve a Playtime_Prototype4.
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

function Find-Ch2Dir([string]$Given, [string[]]$Candidates, [string]$PakRel, [string]$What, [string]$Hint) {
    if ($Given) {
        $r = Resolve-Ch2Dir $Given $PakRel
        if (-not $r) { throw "$What : nao encontrei '$PakRel' em '$Given'." }
        return $r
    }
    foreach ($c in $Candidates) {
        $r = Resolve-Ch2Dir $c $PakRel
        if ($r) { return $r }
    }
    Write-Note "$What nao foi encontrado automaticamente."
    if ($Hint) { Write-Note $Hint }
    if ($Yes) { throw "$What nao encontrado. Informe o caminho por parametro." }
    while ($true) {
        $answer = Read-Host "   Digite o caminho de: $What (Enter vazio cancela)"
        if (-not $answer) { throw 'Cancelado.' }
        $r = Resolve-Ch2Dir $answer $PakRel
        if ($r) { return $r }
        Write-Note "Nao encontrei '$PakRel' nessa pasta."
    }
}

# A pasta que o usuario ve ("Poppy Playtime" / "depot_1817491") quando a estrutura e a padrao.
function Get-RootArg([string]$Ch2Dir) {
    if ($Ch2Dir.ToLower().EndsWith('\' + $Ch2Rel.ToLower())) { return $Ch2Dir.Substring(0, $Ch2Dir.Length - $Ch2Rel.Length - 1) }
    return $Ch2Dir
}

function Test-InsideDir([string]$Child, [string]$Parent) {
    $c = [IO.Path]::GetFullPath($Child).TrimEnd('\').ToLower() + '\'
    $p = [IO.Path]::GetFullPath($Parent).TrimEnd('\').ToLower() + '\'
    return $c.StartsWith($p)
}

function Test-GameRunning {
    return [bool](Get-Process -Name $GameProcess -ErrorAction SilentlyContinue)
}

# ----------------------------------------------------------------------------- python
function Test-PythonCandidate([string]$Exe, [string[]]$PreArgs) {
    if (-not (Get-Command $Exe -ErrorAction SilentlyContinue)) { return $null }
    $out = $null
    $code = 1
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try {
        $out = & $Exe @PreArgs -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        $code = $LASTEXITCODE
    } catch {
        $code = 1
    } finally {
        $ErrorActionPreference = $old
    }
    if ($code -ne 0 -or -not $out) { return $null }
    $line = ([string](@($out)[-1])).Trim()
    if ($line -notmatch '^\d+\.\d+$') { return $null }
    return New-Object psobject -Property @{ Exe = $Exe; PreArgs = $PreArgs; Version = [version]$line }
}

function Find-Python {
    $found = @()
    if ($Python) {
        $c = Test-PythonCandidate $Python @()
        if (-not $c) { throw "Nao consegui executar o Python informado: $Python" }
        $found += $c
    } else {
        foreach ($cand in @(@('py', '-3'), @('python'), @('python3'))) {
            $pre = @()
            if ($cand.Count -gt 1) { $pre = @($cand[1..($cand.Count - 1)]) }
            $c = Test-PythonCandidate $cand[0] $pre
            if ($c) { $found += $c }
        }
    }
    foreach ($c in $found) { if ($c.Version -ge $MinPython) { return $c } }
    if ($found.Count -gt 0) {
        throw "Python $($found[0].Version) encontrado, mas e preciso o 3.10 ou mais novo. Instale em https://www.python.org/downloads/"
    }
    throw 'Python nao encontrado. Instale o Python 3.10 ou mais novo em https://www.python.org/downloads/ (marque "Add python.exe to PATH") e rode de novo.'
}

function Invoke-Python($Py, [string[]]$Arguments, [string]$What) {
    $pre = @($Py.PreArgs)
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $Py.Exe @pre @Arguments
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) { throw "$What falhou (codigo $code). Veja as mensagens acima." }
}

# ----------------------------------------------------------------------------- arquivos
function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower()
}

function Test-SameFile([string]$A, [string]$B) {
    if (-not (Test-Path -LiteralPath $A -PathType Leaf) -or -not (Test-Path -LiteralPath $B -PathType Leaf)) { return $false }
    if ((Get-Item -LiteralPath $A).Length -ne (Get-Item -LiteralPath $B).Length) { return $false }
    return (Get-Sha256 $A) -eq (Get-Sha256 $B)
}

# Copia para um nome temporario e so depois troca: o destino nunca fica pela metade.
function Copy-FileSafe([string]$Source, [string]$Target) {
    $tmp = "$Target.ptbr_tmp"
    Copy-Item -LiteralPath $Source -Destination $tmp -Force
    if ((Get-Item -LiteralPath $tmp).Length -ne (Get-Item -LiteralPath $Source).Length) {
        Remove-Item -LiteralPath $tmp -Force
        throw "Copia incompleta: $Target"
    }
    Move-Item -LiteralPath $tmp -Destination $Target -Force
}

function Get-Prop($Object, [string]$Name, $Default) {
    if ($null -ne $Object -and ($Object.PSObject.Properties.Name -contains $Name)) { return $Object.$Name }
    return $Default
}

function Read-Manifest([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        try { return ([IO.File]::ReadAllText($Path) | ConvertFrom-Json) } catch { Write-Note "Registro de instalacao ilegivel, sera recriado: $Path" }
    }
    return $null
}

function Write-TextNoBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

# Lista (origem, nome de destino) dos videos em portugues do depot.
function Get-MoviePlan([string]$DepotMovies) {
    $plan = @()
    $pt = @(Get-ChildItem -LiteralPath $DepotMovies -Filter *.mp4 -File | Sort-Object Name)
    foreach ($f in $pt) { $plan += New-Object psobject -Property @{ Source = $f.FullName; Name = $f.Name } }
    $mommy = Join-Path $DepotMovies $MommySource
    if (Test-Path -LiteralPath $mommy -PathType Leaf) {
        # o jogo de 2022 toca "Mommy Commercial.mp4": o video PT entra tambem com esse nome
        $plan += New-Object psobject -Property @{ Source = $mommy; Name = $MommyTarget }
    }
    return ,$plan
}

# ----------------------------------------------------------------------------- UE4SS
function Get-UE4SSLayout([string]$Win64) {
    # v4: Win64\dwmapi.dll + Win64\ue4ss\{UE4SS.dll,Mods}. Instalacoes antigas: tudo direto em Win64.
    if (Test-Path -LiteralPath (Join-Path $Win64 'ue4ss\UE4SS.dll')) {
        return New-Object psobject -Property @{ Present = $true; Mods = (Join-Path $Win64 'ue4ss\Mods') }
    }
    if (Test-Path -LiteralPath (Join-Path $Win64 'UE4SS.dll')) {
        return New-Object psobject -Property @{ Present = $true; Mods = (Join-Path $Win64 'Mods') }
    }
    return New-Object psobject -Property @{ Present = $false; Mods = (Join-Path $Win64 'ue4ss\Mods') }
}

function Get-UE4SSZip([string]$Work) {
    if ($UE4SSZip) {
        if (-not (Test-Path -LiteralPath $UE4SSZip -PathType Leaf)) { throw "Arquivo nao encontrado: $UE4SSZip" }
        $zip = (Get-Item -LiteralPath $UE4SSZip).FullName
    } else {
        $zip = Join-Path $Work 'UE4SS_v4.0.0.zip'
        Write-Info "baixando $UE4SSUrl"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $oldProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'
        try { Invoke-WebRequest -Uri $UE4SSUrl -OutFile $zip -UseBasicParsing } finally { $ProgressPreference = $oldProgress }
    }
    $hash = Get-Sha256 $zip
    if ($hash -ne $UE4SSSha256) {
        throw "O SHA-256 do UE4SS nao confere (esperado $UE4SSSha256, obtido $hash). Nada foi instalado dele."
    }
    Write-Info 'SHA-256 do UE4SS_v4.0.0.zip conferido'
    return $zip
}

# Garante a linha "PTFlashlight : 1" em mods.txt (antes do bloco final "Keybinds"). Devolve $true se mudou.
function Enable-ModLine([string]$ModsTxt) {
    $lines = @()
    if (Test-Path -LiteralPath $ModsTxt -PathType Leaf) { $lines = @([IO.File]::ReadAllLines($ModsTxt)) }
    $wanted = "$ModName : 1"
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$ModName\s*:") {
            if ($lines[$i].Trim() -eq $wanted) { return $false }
            $lines[$i] = $wanted
            Write-TextNoBom $ModsTxt (($lines -join "`r`n") + "`r`n")
            return $true
        }
    }
    # ponto de insercao: depois da ultima linha de mod que vem antes de "Keybinds"
    $limit = $lines.Count
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match '^\s*Keybinds\s*:') { $limit = $i; break } }
    $at = 0
    for ($i = 0; $i -lt $limit; $i++) { if ($lines[$i] -match '^\s*[^;\s][^:]*:\s*\d') { $at = $i + 1 } }
    $new = @()
    if ($at -gt 0) { $new += $lines[0..($at - 1)] }
    $new += $wanted
    if ($at -lt $lines.Count) { $new += $lines[$at..($lines.Count - 1)] }
    Write-TextNoBom $ModsTxt (($new -join "`r`n") + "`r`n")
    return $true
}

# ----------------------------------------------------------------------------- Engine.ini
function Get-IniEncoding([string]$Kind) {
    if ($Kind -eq 'utf16le') { return (New-Object System.Text.UnicodeEncoding($false, $true)) }
    if ($Kind -eq 'utf16be') { return (New-Object System.Text.UnicodeEncoding($true, $true)) }
    if ($Kind -eq 'utf8bom') { return (New-Object System.Text.UTF8Encoding($true)) }
    return [Text.Encoding]::GetEncoding(28591)      # 1 byte = 1 caractere: o resto do arquivo volta identico
}

# Le o .ini guardando a codificacao (BOM) e o fim de linha, para regravar do mesmo jeito.
function Read-IniText([string]$Path) {
    $bytes = [IO.File]::ReadAllBytes($Path)
    $kind = 'bytes'; $skip = 0
    if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) { $kind = 'utf16le'; $skip = 2 }
    elseif ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFE -and $bytes[1] -eq 0xFF) { $kind = 'utf16be'; $skip = 2 }
    elseif ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) { $kind = 'utf8bom'; $skip = 3 }
    $text = (Get-IniEncoding $kind).GetString($bytes, $skip, $bytes.Length - $skip)
    $eol = "`r`n"
    if (-not $text.Contains("`r`n") -and $text.Contains("`n")) { $eol = "`n" }
    return New-Object psobject -Property @{ Text = $text; Kind = $kind; Eol = $eol }
}

function Write-IniText([string]$Path, [string]$Text, [string]$Kind) {
    $enc = Get-IniEncoding $Kind
    $pre = [byte[]]$enc.GetPreamble()
    $body = [byte[]]$enc.GetBytes($Text)
    $all = New-Object byte[] ($pre.Length + $body.Length)
    [Array]::Copy($pre, 0, $all, 0, $pre.Length)
    [Array]::Copy($body, 0, $all, $pre.Length, $body.Length)
    $readOnly = $false
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        $item = Get-Item -LiteralPath $Path -Force
        if ($item.IsReadOnly) { $readOnly = $true; $item.IsReadOnly = $false }
    }
    try {
        [IO.File]::WriteAllBytes($Path, $all)
    } finally {
        if ($readOnly) { (Get-Item -LiteralPath $Path -Force).IsReadOnly = $true }
    }
}

# Garante "SubtitleFontName=<nosso asset>" dentro de [/Script/Engine.Engine], sem duplicar a secao.
# Devolve Text (novo texto), Changed e Previous (valor diferente que a chave tinha antes, se tinha).
function Set-IniFontLine([string]$Text, [string]$Eol) {
    $multi = [Text.RegularExpressions.RegexOptions]'IgnoreCase, Multiline'
    $headRx = New-Object regex ('^[ \t]*' + [regex]::Escape($IniSection) + '[ \t]*\r?$'), $multi
    $nextRx = New-Object regex '^[ \t]*\[', $multi
    $keyRx = New-Object regex ('^[ \t]*' + [regex]::Escape($IniKey) + '[ \t]*=[ \t]*(?<v>[^\r\n]*?)[ \t]*\r?$'), $multi
    $line = "$IniKey=$IniValue"
    $result = New-Object psobject -Property @{ Text = $Text; Changed = $false; Previous = '' }
    $heads = @($headRx.Matches($Text))
    foreach ($h in $heads) {
        $bodyStart = $h.Index + $h.Length
        $next = $nextRx.Match($Text, $bodyStart)
        $bodyEnd = $Text.Length
        if ($next.Success) { $bodyEnd = $next.Index }
        $k = $keyRx.Match($Text.Substring($bodyStart, $bodyEnd - $bodyStart))
        if ($k.Success) {
            $v = $k.Groups['v']
            if ($v.Value -eq $IniValue) { return $result }                 # ja esta la
            $at = $bodyStart + $v.Index
            $result.Previous = $v.Value
            $result.Text = $Text.Substring(0, $at) + $IniValue + $Text.Substring($at + $v.Length)
            $result.Changed = $true
            return $result
        }
    }
    if ($heads.Count -gt 0) {
        # a secao existe, sem a chave: a linha entra logo depois do cabecalho
        $at = $heads[0].Index + $heads[0].Length
        if ($at -lt $Text.Length -and $Text[$at] -eq "`n") {
            $result.Text = $Text.Substring(0, $at + 1) + $line + $Eol + $Text.Substring($at + 1)
        } else {
            $result.Text = $Text.Substring(0, $at) + $Eol + $line + $Eol + $Text.Substring($at)
        }
        $result.Changed = $true
        return $result
    }
    # sem a secao: vai para o fim do arquivo, com uma linha em branco antes
    $t = $Text
    if ($t.Length -gt 0 -and -not $t.EndsWith("`n")) { $t += $Eol }
    if ($t.Trim().Length -gt 0 -and -not ($t.EndsWith("`n`n") -or $t.EndsWith("`n`r`n"))) { $t += $Eol }
    $result.Text = $t + $IniSection + $Eol + $line + $Eol
    $result.Changed = $true
    return $result
}

# Aplica no arquivo (backup antes da primeira alteracao). $State e atualizado no lugar.
function Set-EngineIniFont([string]$Path, [string]$Backup, [hashtable]$State) {
    $exists = Test-Path -LiteralPath $Path -PathType Leaf
    if ($exists) { $ini = Read-IniText $Path } else { $ini = New-Object psobject -Property @{ Text = ''; Kind = 'bytes'; Eol = "`r`n" } }
    $r = Set-IniFontLine $ini.Text $ini.Eol
    if (-not $r.Changed) {
        Write-Info "o Engine.ini ja tem a linha da fonte das legendas: $Path"
        return
    }
    if ($exists) {
        if (-not (Test-Path -LiteralPath $Backup -PathType Leaf)) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $Backup) -Force | Out-Null
            Copy-Item -LiteralPath $Path -Destination $Backup -Force
            if ((Get-Sha256 $Backup) -ne (Get-Sha256 $Path)) { throw "O backup do Engine.ini nao confere: $Backup" }
            Write-Info "backup feito : $Backup"
        }
        $State.backup = $Backup
    } else {
        New-Item -ItemType Directory -Path (Split-Path -Parent $Path) -Force | Out-Null
        $State.file_created = $true
    }
    if ($r.Previous) {
        $State.previous_value = $r.Previous
        Write-Note "O Engine.ini tinha $IniKey=$($r.Previous) ; o valor foi trocado (o desinstalar.ps1 devolve o anterior)."
    }
    Write-IniText $Path $r.Text $ini.Kind
    $check = Read-IniText $Path
    if ((Set-IniFontLine $check.Text $check.Eol).Changed) { throw "O Engine.ini nao ficou com a linha esperada: $Path" }
    if ($exists) { Write-Info "linha acrescentada em: $Path" } else { Write-Info "arquivo criado com a linha: $Path" }
}

# ============================================================================= inicio
Write-Host 'Poppy Playtime Chapter 2 - PT-BR (mod de fa, nao oficial)' -ForegroundColor Green
Write-Host 'O mod e gerado agora, no seu PC, a partir dos seus proprios arquivos do jogo.'
if ($DryRun) { Write-Note 'SIMULACAO (-DryRun): nada sera alterado na pasta do jogo.' }

$scriptDir = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $scriptDir 'patcher\__main__.py'))) {
    throw "Pasta 'patcher' nao encontrada ao lado deste script ($scriptDir)."
}

# ---- 1. caminhos
Write-Step 'Localizando o jogo e o depot de 2024'
$libraries = @(Get-SteamLibraries)
$gameCandidates = @()
foreach ($l in $libraries) { $gameCandidates += (Join-Path $l "steamapps\common\$GameFolder") }
$gameCandidates += $DefaultGame
$depotCandidates = @()
foreach ($l in $libraries) { $depotCandidates += (Join-Path $l $DepotRel) }
$depotCandidates += $DefaultDepot

$gameCh2 = Find-Ch2Dir $GamePath $gameCandidates $SteamPakRel 'a pasta do jogo (Steam)' `
    'Exemplo: D:\SteamLibrary\steamapps\common\Poppy Playtime'
$depotCh2 = Find-Ch2Dir $DepotPath $depotCandidates $DepotPakRel 'a pasta do depot de 2024 (depot_1817491)' `
    "Baixe-o antes pelo console da Steam (steam://open/console):  $DepotCommand"
if ($gameCh2 -eq $depotCh2) { throw 'A pasta do jogo e a do depot sao a mesma.' }
Write-Info "jogo  : $gameCh2"
Write-Info "depot : $depotCh2"

$installCh2 = $gameCh2
$localAppData = $env:LOCALAPPDATA
if (-not $localAppData) { $localAppData = [Environment]::GetFolderPath('LocalApplicationData') }
$engineIniPath = Join-Path $localAppData $EngineIniRel
if ($TargetRoot) {
    $t = $TargetRoot.Trim().Trim('"').TrimEnd('\')
    $installCh2 = Join-Path $t $Ch2Rel
    if (-not (Test-Path -LiteralPath (Join-Path $installCh2 'Content\Paks') -PathType Container)) {
        throw "-TargetRoot precisa ter a estrutura da pasta do jogo: falta $installCh2\Content\Paks"
    }
    Write-Note "destino de teste (-TargetRoot): $installCh2"
    $engineIniPath = Join-Path $t 'Saved\Config\WindowsNoEditor\Engine.ini'     # teste: nunca o Engine.ini de verdade
}
if ($EngineIni) { $engineIniPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EngineIni.Trim().Trim('"')) }
$installRoot = Get-RootArg $installCh2      # a pasta "Poppy Playtime"
$paksDir   = Join-Path $installCh2 'Content\Paks'
$moviesDir = Join-Path $installCh2 'Content\Movies'
$win64Dir  = Join-Path $installCh2 'Binaries\Win64'
$depotMovies = Join-Path $depotCh2 'Content\Movies\Portuguese'
if (-not $BackupDir) { $BackupDir = Join-Path $installRoot 'PTBR_Backup' }
$BackupDir = $BackupDir.Trim().Trim('"').TrimEnd('\')
$backupMovies = Join-Path $BackupDir 'Movies_EN'
$backupIni = Join-Path $BackupDir 'Config\Engine.ini'
$manifestPath = Join-Path $BackupDir $ManifestName

# ---- 2. jogo aberto?
$sameAsGame = ($installCh2 -eq $gameCh2)
if (-not $DryRun -and $sameAsGame -and (Test-GameRunning)) {
    Write-Host ''
    Write-Host "O jogo ($GameProcess) esta aberto. Feche o jogo e rode este script de novo." -ForegroundColor Red
    exit 1
}

# -OutDir e conferido aqui, antes de criar qualquer pasta ou arquivo.
$gameRootArg = Get-RootArg $gameCh2
$depotRootArg = Get-RootArg $depotCh2
$outDirFull = $null
if ($OutDir) {
    $outDirFull = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir.Trim().Trim('"')).TrimEnd('\')
    foreach ($protected in @($gameRootArg, $depotRootArg, $gameCh2, $depotCh2)) {
        if (Test-InsideDir $outDirFull $protected) { throw "-OutDir nao pode ficar dentro da pasta do jogo nem do depot: $outDirFull" }
    }
}

# ---- 3. python + dependencias
Write-Step 'Python e dependencias'
$py = Find-Python
Write-Info "Python $($py.Version): $($py.Exe) $($py.PreArgs -join ' ')"
if ($SkipPip) {
    Write-Info 'pip ignorado (-SkipPip)'
} else {
    Invoke-Python $py @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $scriptDir 'requirements.txt')) 'A instalacao das dependencias (pip)'
}

# ---- 4. gerar o pak
$work = Join-Path ([IO.Path]::GetTempPath()) ('PoppyCh2_PTBR_' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $work -Force | Out-Null
$exitCode = 0
try {
    if ($outDirFull) {
        $buildOut = $outDirFull
        New-Item -ItemType Directory -Path $buildOut -Force | Out-Null
    } else {
        $buildOut = Join-Path $work 'out'
    }
    Write-Step 'Gerando o mod a partir dos seus arquivos (leva alguns segundos)'
    Invoke-Python $py @('-B', '-m', 'patcher', 'build', '--game', $gameRootArg, '--depot', $depotRootArg, '--out', $buildOut) 'A geracao do mod'
    $pakSrc = Join-Path $buildOut $PakName
    if (-not (Test-Path -LiteralPath $pakSrc -PathType Leaf)) { throw "O pak nao foi gerado: $pakSrc" }

    # ---- 5. plano de instalacao
    if (-not (Test-Path -LiteralPath $depotMovies -PathType Container)) { throw "Videos em portugues nao encontrados no depot: $depotMovies" }
    $moviePlan = Get-MoviePlan $depotMovies
    $ptCount = @(Get-ChildItem -LiteralPath $depotMovies -Filter *.mp4 -File).Count
    if ($ptCount -ne $ExpectedMovies) { Write-Note "Esperava $ExpectedMovies videos em portugues no depot, encontrei $ptCount." }

    $wantUE4SS = $false
    if ($UE4SS) { $wantUE4SS = $true }
    elseif (-not $NoUE4SS -and -not $Yes) {
        Write-Host ''
        Write-Host 'Opcional: UE4SS v4.0.0 + lanterna na tecla F, limite de FPS na F8 e console na F10.'
        Write-Host 'O UE4SS e um programa de terceiros, baixado do GitHub oficial (UE4SS-RE/RE-UE4SS).'
        $answer = Read-Host '   Instalar o UE4SS + lanterna? [s/N]'
        $wantUE4SS = ($answer -match '^\s*[sSyY]')
    }

    if ($DryRun) {
        Write-Step 'Simulacao: o que seria instalado'
        Write-Info "pak    : $pakSrc"
        Write-Info "      -> $(Join-Path $paksDir $PakName)"
        foreach ($m in $moviePlan) {
            $target = Join-Path $moviesDir $m.Name
            if (Test-SameFile $m.Source $target) { $state = 'ja esta em portugues' }
            elseif (Test-Path -LiteralPath $target) { $state = 'original iria para o backup' }
            else { $state = 'arquivo novo' }
            Write-Info ("video  : {0}  ({1})" -f $m.Name, $state)
        }
        Write-Info "backup : $backupMovies"
        $iniPlan = 'seria criado com a linha da fonte das legendas'
        if (Test-Path -LiteralPath $engineIniPath -PathType Leaf) {
            $iniNow = Read-IniText $engineIniPath
            if ((Set-IniFontLine $iniNow.Text $iniNow.Eol).Changed) { $iniPlan = "receberia a linha $IniKey=... (com backup antes)" }
            else { $iniPlan = 'ja tem a linha da fonte das legendas' }
        }
        Write-Info "Engine.ini : $engineIniPath"
        Write-Info "      -> $iniPlan"
        if ($wantUE4SS) { Write-Info "UE4SS  : seria instalado em $win64Dir" } else { Write-Info 'UE4SS  : nao' }
        Write-Info ("SHA-256 do pak: " + (Get-Sha256 $pakSrc))
        if ($OutDir) { Write-Info "pak mantido em: $buildOut" }
        Write-Host ''
        Write-Host 'Simulacao concluida. Nada foi alterado na pasta do jogo.' -ForegroundColor Green
    } else {
        foreach ($d in @($paksDir, $moviesDir)) {
            if (-not (Test-Path -LiteralPath $d -PathType Container)) { throw "Pasta nao encontrada: $d" }
        }
        New-Item -ItemType Directory -Path $backupMovies -Force | Out-Null
        $old = Read-Manifest $manifestPath
        $oldAdded = @(Get-Prop $old 'movies_added' @())
        $oldUE = Get-Prop $old 'ue4ss' $null

        # ---- 6. pak
        Write-Step 'Instalando o pak'
        $pakDst = Join-Path $paksDir $PakName
        Copy-FileSafe $pakSrc $pakDst
        if (-not (Test-SameFile $pakSrc $pakDst)) { throw "O pak copiado nao confere: $pakDst" }
        Write-Info "instalado: $pakDst"

        # ---- 7. videos
        Write-Step 'Instalando os videos em portugues (os originais vao para o backup)'
        $added = @()
        foreach ($m in $moviePlan) {
            $target = Join-Path $moviesDir $m.Name
            $bak = Join-Path $backupMovies $m.Name
            if (Test-SameFile $m.Source $target) {
                Write-Info "ja em portugues : $($m.Name)"
            } else {
                if (Test-Path -LiteralPath $target -PathType Leaf) {
                    if (-not (Test-Path -LiteralPath $bak -PathType Leaf)) {
                        Copy-FileSafe $target $bak
                        Write-Info "backup feito    : $($m.Name)"
                    }
                } elseif (-not (Test-Path -LiteralPath $bak -PathType Leaf)) {
                    $added += $m.Name
                }
                Copy-FileSafe $m.Source $target
                Write-Info "instalado       : $($m.Name)"
            }
            if (($oldAdded -contains $m.Name) -and -not ($added -contains $m.Name) -and -not (Test-Path -LiteralPath $bak -PathType Leaf)) {
                $added += $m.Name
            }
        }

        # ---- 8. Engine.ini: liga a fonte das legendas (o asset esta no pak)
        Write-Step 'Fonte das legendas (Engine.ini)'
        $oldIni = Get-Prop $old 'engine_ini' $null
        $iniState = @{ path = $engineIniPath; backup = ''; file_created = $false; previous_value = '' }
        if ($oldIni -and ([string](Get-Prop $oldIni 'path' '')) -eq $engineIniPath) {
            $iniState.backup = [string](Get-Prop $oldIni 'backup' '')
            $iniState.file_created = [bool](Get-Prop $oldIni 'file_created' $false)
            $iniState.previous_value = [string](Get-Prop $oldIni 'previous_value' '')
        }
        $warnings = 0
        try {
            Set-EngineIniFont $engineIniPath $backupIni $iniState
        } catch {
            $warnings++
            Write-Note "Nao consegui alterar o Engine.ini: $($_.Exception.Message)"
            Write-Note 'As legendas funcionam assim mesmo, mas com a letra pequena padrao do motor.'
            Write-Note "Para corrigir, acrescente estas duas linhas no fim de $engineIniPath :"
            Write-Note "   $IniSection"
            Write-Note "   $IniKey=$IniValue"
        }

        # ---- 9. UE4SS (opcional)
        $ueState = @{
            installed_by_us = [bool](Get-Prop $oldUE 'installed_by_us' $false)
            mod_installed   = [bool](Get-Prop $oldUE 'mod_installed' $false)
            mods_dir        = [string](Get-Prop $oldUE 'mods_dir' '')
        }
        if ($wantUE4SS) {
            Write-Step 'UE4SS v4.0.0 + lanterna (PTFlashlight)'
            if (-not (Test-Path -LiteralPath $win64Dir -PathType Container)) { throw "Pasta nao encontrada: $win64Dir" }
            $layout = Get-UE4SSLayout $win64Dir
            if ($layout.Present) {
                Write-Info 'UE4SS ja esta instalado: mantido como esta; so o mod da lanterna sera atualizado.'
            } else {
                if (Test-Path -LiteralPath (Join-Path $win64Dir 'dwmapi.dll')) {
                    throw "Ja existe um dwmapi.dll em $win64Dir que nao e desta instalacao do UE4SS. Remova-o (ou instale o UE4SS manualmente) e rode de novo com -UE4SS."
                }
                $zip = Get-UE4SSZip $work
                $unz = Join-Path $work 'ue4ss_zip'
                Expand-Archive -LiteralPath $zip -DestinationPath $unz -Force
                foreach ($need in @('dwmapi.dll', 'ue4ss\UE4SS.dll', 'ue4ss\Mods\mods.txt')) {
                    if (-not (Test-Path -LiteralPath (Join-Path $unz $need))) { throw "Conteudo inesperado no zip do UE4SS: falta $need" }
                }
                Copy-Item -LiteralPath (Join-Path $unz 'ue4ss') -Destination $win64Dir -Recurse -Force
                Copy-Item -LiteralPath (Join-Path $unz 'dwmapi.dll') -Destination $win64Dir -Force
                $ueState.installed_by_us = $true
                $layout = Get-UE4SSLayout $win64Dir
                Write-Info "UE4SS instalado em: $win64Dir (dwmapi.dll + pasta ue4ss)"
            }
            $modSrc = Join-Path $scriptDir "mods\$ModName"
            if (-not (Test-Path -LiteralPath (Join-Path $modSrc 'Scripts\main.lua'))) { throw "Mod nao encontrado: $modSrc" }
            New-Item -ItemType Directory -Path $layout.Mods -Force | Out-Null
            $modDst = Join-Path $layout.Mods $ModName
            New-Item -ItemType Directory -Path (Join-Path $modDst 'Scripts') -Force | Out-Null
            Copy-Item -LiteralPath (Join-Path $modSrc 'Scripts\main.lua') -Destination (Join-Path $modDst 'Scripts\main.lua') -Force
            $changed = Enable-ModLine (Join-Path $layout.Mods 'mods.txt')
            $ueState.mod_installed = $true
            $ueState.mods_dir = $layout.Mods
            if ($changed) { Write-Info "mod $ModName instalado e ligado em mods.txt" } else { Write-Info "mod $ModName atualizado (ja estava ligado em mods.txt)" }
        }

        # ---- 10. registro da instalacao (usado pelo desinstalar.ps1)
        $manifest = [ordered]@{
            version      = 1
            installed_at = (Get-Date).ToString('s')
            install_dir  = $installCh2
            pak          = $pakDst
            movies       = @($moviePlan | ForEach-Object { $_.Name })
            movies_added = @($added)
            engine_ini   = $iniState
            ue4ss        = $ueState
        }
        Write-TextNoBom $manifestPath ($manifest | ConvertTo-Json -Depth 5)

        Write-Host ''
        if ($warnings -gt 0) { Write-Host 'Instalacao concluida, com aviso (veja acima).' -ForegroundColor Yellow }
        else { Write-Host 'Instalacao concluida.' -ForegroundColor Green }
        Write-Host ''
        Write-Host 'FALTA UM PASSO (uma vez so): na Steam, clique com o botao direito em Poppy Playtime >'
        Write-Host 'Propriedades > Geral > Opcoes de inicializacao e escreva:   -culture=pt'
        Write-Host ''
        Write-Host "Backup dos videos originais: $backupMovies"
        Write-Host 'Para remover tudo depois: desinstalar.ps1'
        if ($ueState.mod_installed) { Write-Host 'Teclas: F = lanterna, F8 = limite de FPS, F10 (ou ~) = console.' }
    }
} catch {
    $exitCode = 1
    Write-Host ''
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
} finally {
    # a pasta temporaria contem arquivos derivados do jogo: nunca fica para tras
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
}
exit $exitCode
