<#
.SYNOPSIS
    Gera dist\PoppyCh2_PTBR_Instalador.exe (instalador grafico, um arquivo so) com o PyInstaller.

.DESCRIPTION
    Empacota gui\app.py + a pasta patcher + o mod da lanterna num unico .exe, sem console.
    Dentro do .exe vao so o nosso codigo, as duas tabelas de patcher\data, o main.lua, o nosso
    icone (assets\icon.ico: arte propria), a fonte VT323 da janela (assets\fonts, licenca OFL,
    com o OFL.txt junto) e o Python com as bibliotecas (tkinter, pycryptodome, fonttools,
    skia-pathops). Nenhum arquivo do jogo e nenhuma chave entram nele: tudo isso continua sendo
    lido do PC do usuario na hora de instalar.
    O modo de teste da janela (gui\devtools.py) tambem fica de fora: o .exe so tem a conferencia
    do pak, sem janela (--selftest-out).

    O .exe sai com o icone e com as informacoes de versao (a de patcher\__init__.py) gravadas nele.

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

foreach ($need in @('gui\app.py', 'patcher\installer.py', 'patcher\data\subs_map.json', 'patcher\data\locres_edits.json', 'mods\PTFlashlight\Scripts\main.lua',
                    'assets\icon.ico', 'assets\fonts\VT323-Regular.ttf', 'assets\fonts\OFL.txt')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $need) -PathType Leaf)) { throw "Arquivo nao encontrado: $need" }
}

Invoke-Py @('-c', 'import sys, tkinter; assert sys.version_info >= (3, 10), sys.version; assert sys.maxsize > 2**32, "Python de 32 bits"') 'A conferencia do Python (3.10+, 64 bits, com tkinter)'
if (-not $SkipPip) {
    Invoke-Py @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $root 'requirements.txt'), 'pyinstaller') 'A instalacao das dependencias (pip)'
}

# Versao (patcher\__init__.py) -> recurso de versao do .exe (aparece em Propriedades > Detalhes).
Push-Location -LiteralPath $root
try {
    $version = (& $Python -c 'import patcher; print(patcher.__version__)' | Select-Object -First 1)
    if ($LASTEXITCODE -ne 0) { throw 'Nao consegui ler a versao em patcher\__init__.py.' }
} finally {
    Pop-Location
}
$version = "$version".Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "Versao inesperada: '$version' (esperado: N.N.N)." }
$quad = (($version -split '\.') + '0') -join ', '
New-Item -ItemType Directory -Path $work -Force | Out-Null
$versionFile = Join-Path $work 'version_info.txt'
$versionText = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($quad), prodvers=($quad), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041604B0', [
      StringStruct('CompanyName', 'PoppyCh2 PT-BR Patcher (mod de fa, nao oficial)'),
      StringStruct('FileDescription', 'Instalador PT-BR - Poppy Playtime Chapter 2 (mod de fa)'),
      StringStruct('FileVersion', '$version'),
      StringStruct('InternalName', '$ExeName'),
      StringStruct('LegalCopyright', 'Licenca MIT. Mod de fa, sem vinculo com os donos do jogo.'),
      StringStruct('OriginalFilename', '$ExeName.exe'),
      StringStruct('ProductName', 'PoppyCh2 PT-BR Patcher'),
      StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [0x0416, 1200])])
  ]
)
"@
Set-Content -LiteralPath $versionFile -Value $versionText -Encoding ASCII

# Bibliotecas grandes que o fonttools so usa em funcoes que o patcher nao chama: ficam de fora,
# para o .exe ter o mesmo conteudo em qualquer PC onde for gerado.
$exclude = @('numpy', 'scipy', 'matplotlib', 'PIL', 'lxml', 'sympy', 'pandas', 'brotli', 'brotlicffi', 'zopfli',
             'unicodedata2', 'uharfbuzz', 'reportlab', 'IPython', 'pytest', 'setuptools', 'pkg_resources')
# O modulo de desenvolvimento da janela (gui\devtools.py: modo de teste) nunca entra no .exe. O gui\app.py
# nao o importa; a exclusao aqui e uma segunda garantia.
$exclude += 'devtools'
$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--noupx',
             '--name', $ExeName,
             '--icon', (Join-Path $root 'assets\icon.ico'),
             '--version-file', $versionFile,
             '--distpath', $dist, '--workpath', $work, '--specpath', $work,
             '--paths', $root,
             '--add-data', ((Join-Path $root 'patcher\data') + ';patcher\data'),
             '--add-data', ((Join-Path $root 'mods\PTFlashlight\Scripts\main.lua') + ';mods\PTFlashlight\Scripts'),
             '--add-data', ((Join-Path $root 'assets\icon.ico') + ';assets'),
             '--add-data', ((Join-Path $root 'assets\fonts\VT323-Regular.ttf') + ';assets\fonts'),
             '--add-data', ((Join-Path $root 'assets\fonts\OFL.txt') + ';assets\fonts'))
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
Write-Host "Versao : $version"
Write-Host ("Tamanho: {0} bytes ({1:N1} MB)" -f $item.Length, ($item.Length / 1MB))
Write-Host ("SHA-256: " + (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower())
if ($CopyTo) {
    New-Item -ItemType Directory -Path $CopyTo -Force | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $CopyTo "$ExeName.exe") -Force
    Write-Host "Copia  : $(Join-Path $CopyTo "$ExeName.exe")"
}
