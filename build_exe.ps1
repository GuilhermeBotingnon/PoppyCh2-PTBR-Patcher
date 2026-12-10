<#
.SYNOPSIS
    Gera dist\PoppyCh2_PTBR_Instalador.exe (instalador grafico, um arquivo so) com o PyInstaller.

.DESCRIPTION
    Empacota gui\app.py + a pasta patcher + o mod da lanterna num unico .exe, sem console.
    Dentro do .exe vao so o nosso codigo, as duas tabelas de patcher\data, o main.lua e o Python
    com as bibliotecas (tkinter, pycryptodome, fonttools, skia-pathops). Nenhum arquivo do jogo
    e nenhuma chave entram nele: tudo isso continua sendo lido do PC do usuario na hora de instalar.

    O .exe NAO vai para o repositorio (dist\ e build\ estao no .gitignore).
    (As mensagens deste script nao usam acentos de proposito, como nos outros .ps1.)

.PARAMETER Python
    python.exe a usar. Padrao: "python" do PATH (testado com o Python 3.11 de 64 bits).
.PARAMETER SkipPip
    Nao roda o pip (use se o PyInstaller e as dependencias ja estao instalados).
.PARAMETER CopyTo
    Copia o .exe pronto tambem para esta pasta.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
#>
[CmdletBinding()]
param(
    [string]$Python = 'python',
    [switch]$SkipPip,
    [string]$CopyTo
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$ExeName = 'PoppyCh2_PTBR_Instalador'
$root = $PSScriptRoot
$dist = Join-Path $root 'dist'
$work = Join-Path $root 'build'

function Invoke-Py([string[]]$Arguments, [string]$What) {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$What falhou (codigo $LASTEXITCODE)." }
}

foreach ($need in @('gui\app.py', 'patcher\installer.py', 'patcher\data\subs_map.json', 'patcher\data\locres_edits.json', 'mods\PTFlashlight\Scripts\main.lua')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $need) -PathType Leaf)) { throw "Arquivo nao encontrado: $need" }
}

Invoke-Py @('-c', 'import sys, tkinter; assert sys.version_info >= (3, 10), sys.version; assert sys.maxsize > 2**32, "Python de 32 bits"') 'A conferencia do Python (3.10+, 64 bits, com tkinter)'
if (-not $SkipPip) {
    Invoke-Py @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $root 'requirements.txt'), 'pyinstaller') 'A instalacao das dependencias (pip)'
}

# Bibliotecas grandes que o fonttools so usa em funcoes que o patcher nao chama: ficam de fora,
# para o .exe ter o mesmo conteudo em qualquer PC onde for gerado.
$exclude = @('numpy', 'scipy', 'matplotlib', 'PIL', 'lxml', 'sympy', 'pandas', 'brotli', 'brotlicffi', 'zopfli',
             'unicodedata2', 'uharfbuzz', 'reportlab', 'IPython', 'pytest', 'setuptools', 'pkg_resources')
$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--noupx',
             '--name', $ExeName,
             '--distpath', $dist, '--workpath', $work, '--specpath', $work,
             '--paths', $root,
             '--add-data', ((Join-Path $root 'patcher\data') + ';patcher\data'),
             '--add-data', ((Join-Path $root 'mods\PTFlashlight\Scripts\main.lua') + ';mods\PTFlashlight\Scripts'))
foreach ($m in $exclude) { $pyiArgs += @('--exclude-module', $m) }
$pyiArgs += (Join-Path $root 'gui\app.py')

Push-Location -LiteralPath $root
try {
    Invoke-Py $pyiArgs 'O PyInstaller'
} finally {
    Pop-Location
}

$exe = Join-Path $dist "$ExeName.exe"
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "O .exe nao foi gerado: $exe" }
$item = Get-Item -LiteralPath $exe
Write-Host ''
Write-Host "Pronto : $exe" -ForegroundColor Green
Write-Host ("Tamanho: {0} bytes ({1:N1} MB)" -f $item.Length, ($item.Length / 1MB))
Write-Host ("SHA-256: " + (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower())
if ($CopyTo) {
    New-Item -ItemType Directory -Path $CopyTo -Force | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $CopyTo "$ExeName.exe") -Force
    Write-Host "Copia  : $(Join-Path $CopyTo "$ExeName.exe")"
}
