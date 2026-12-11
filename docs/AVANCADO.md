# Manual avançado

Este arquivo reúne os detalhes que não cabem no [README](../README.md): os scripts do PowerShell e
suas opções, o que acontece com o `Engine.ini`, como gerar o `.exe` e o resumo técnico do patcher.
Para instalar do jeito mais simples, siga o README.

- [Instalar pelos scripts (PowerShell)](#instalar-pelos-scripts-powershell)
- [Engine.ini](#engineini)
- [Desinstalar pelos scripts](#desinstalar-pelos-scripts)
- [UE4SS e a lanterna](#ue4ss-e-a-lanterna)
- [Gerar o .exe](#gerar-o-exe)
- [Como funciona (resumo técnico)](#como-funciona-resumo-técnico)
- [Estrutura do repositório](#estrutura-do-repositório)

## Instalar pelos scripts (PowerShell)

Requisitos, além dos do README:

- **Python 3.10 ou mais novo** (<https://www.python.org/downloads/>; na instalação marque
  *Add python.exe to PATH*). O instalador roda `pip install -r requirements.txt`, que instala
  três pacotes no seu Python: `pycryptodome`, `fonttools` e `skia-pathops`.
- A versão dublada já baixada pelo console da Steam
  (`download_depot 1817490 1817491 6474053569987505700`).

Com o jogo fechado, abra um terminal na pasta do patcher e rode:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar.ps1
```

O script acha sozinho a pasta do jogo (pelas bibliotecas da Steam) e a pasta do depot. Se não
achar, ele pergunta o caminho. No final ele pergunta se você quer o UE4SS + lanterna.

O que ele faz, em ordem: confere o Python e instala as dependências; recusa continuar se o jogo
estiver aberto; gera o mod numa pasta temporária (alguns segundos); copia o pak e os vídeos para
a pasta do jogo, guardando os vídeos originais em `Poppy Playtime\PTBR_Backup`; liga a fonte das
legendas no `Engine.ini`; apaga a pasta temporária.

| Opção | Para quê |
| --- | --- |
| `-GamePath "D:\...\common\Poppy Playtime"` | informar a pasta do jogo |
| `-DepotPath "C:\...\depot_1817491"` | informar a pasta do build de 2024 |
| `-UE4SS` / `-NoUE4SS` | instalar (ou não) o UE4SS + lanterna sem perguntar |
| `-UE4SSZip "C:\...\UE4SS_v4.0.0.zip"` | usar um zip do UE4SS já baixado (o SHA-256 é conferido) |
| `-DryRun` | simulação: gera o pak e mostra o que seria instalado, sem tocar na pasta do jogo |
| `-OutDir "C:\alguma\pasta"` | guardar o pak gerado nessa pasta |
| `-BackupDir "D:\...\pasta"` | escolher onde fica o backup |
| `-EngineIni "C:\...\Engine.ini"` | informar o `Engine.ini` do jogo, se ele não estiver no lugar padrão |
| `-Python "C:\...\python.exe"` | usar um Python específico (por exemplo de um ambiente virtual) |
| `-SkipPip` | não rodar o `pip` |
| `-Yes` | não fazer perguntas |

O instalador `.exe` e os scripts gravam o mesmo registro (`PTBR_Backup\ptbr_install.json`), então
dá para instalar por um e desinstalar pelo outro.

Diferenças do `.exe` em relação ao script:

- a opção **LEGENDAS NAS FALAS** pode ser desligada. Nesse caso o pak é gerado sem as legendas e
  sem a fonte das legendas, e a linha do `Engine.ini` não é gravada (se uma instalação anterior a
  gravou, ela é retirada);
- se só o passo do UE4SS falhar, o registro da instalação é gravado mesmo assim, porque a dublagem
  já está instalada nesse ponto.

## Engine.ini

As legendas usam a fonte VCR do próprio jogo, em tamanho 30, no lugar da letra pequena padrão do
motor. Para isso o instalador acrescenta uma linha no `Engine.ini` do jogo, que fica em
`%LOCALAPPDATA%\Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini`. Antes, ele guarda
uma cópia em `PTBR_Backup\Config\Engine.ini`. O que entra:

```ini
[/Script/Engine.Engine]
SubtitleFontName=/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont
```

Se a seção `[/Script/Engine.Engine]` já existir, só a linha entra nela (a seção não é duplicada);
se a linha já estiver lá, nada muda. O resto do arquivo não é tocado. Se o instalador não
conseguir gravar o arquivo, ele avisa e mostra as duas linhas para você colar à mão: sem elas as
legendas funcionam, só que com a letra pequena.

Fora da pasta do jogo, o `Engine.ini` é a única coisa alterada.

## Desinstalar pelos scripts

Com o jogo fechado:

```powershell
powershell -ExecutionPolicy Bypass -File .\desinstalar.ps1
```

Ele apaga o pak do mod, devolve os vídeos originais do backup, tira do `Engine.ini` a linha
`SubtitleFontName=...` (e a seção `[/Script/Engine.Engine]`, se ela ficar vazia), remove a
lanterna e, se o UE4SS foi instalado por este instalador, remove o UE4SS também (um UE4SS que
você já tinha antes é mantido). Não precisa do Python nem do depot. Depois, apague `-culture=pt`
das opções de inicialização.

No `Engine.ini` só essa linha é removida: o arquivo não é trocado pela cópia do backup, porque o
jogo pode ter gravado outras configurações nele depois da instalação.

Opções: `-GamePath`, `-BackupDir`, `-EngineIni`, `-KeepBackup` (não apaga o backup),
`-KeepUE4SS`, `-Yes`.

Os três pacotes do Python não são removidos; se quiser, use
`python -m pip uninstall pycryptodome fonttools skia-pathops`.

## UE4SS e a lanterna

O UE4SS é um programa de terceiros. O instalador baixa o arquivo `UE4SS_v4.0.0.zip` do GitHub
oficial e só instala se o SHA-256 for
`251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45`. As DLLs dele não têm
assinatura digital; se o antivírus colocar o `dwmapi.dll` em quarentena, o jogo abre normalmente,
só que sem a lanterna.

A tecla F ignora um segundo toque que chegue menos de 250 ms depois do anterior (evita que a
lanterna acenda e apague sozinha). Esse valor, o brilho e as teclas ficam no começo do arquivo
`mods\PTFlashlight\Scripts\main.lua`, na tabela `Config`. O arquivo
`Binaries\Win64\ue4ss\UE4SS.log` mostra linhas `[PTFlashlight]` quando o mod é carregado.

## Gerar o .exe

O `.exe` não fica no repositório: ele é publicado na página de releases ou gerado com o
`build_exe.ps1`. Com o Python 3.10+ de 64 bits (o instalador padrão do python.org, que já traz o
tkinter):

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

O script instala o PyInstaller e as dependências com o `pip` e grava
`dist\PoppyCh2_PTBR_Instalador.exe` (cerca de 17 MB), com o ícone de `assets\icon.ico` e a versão
de `patcher\__init__.py`, mostrando o tamanho e o SHA-256. As pastas `dist\` e `build\` não entram
no repositório. Opções: `-SkipPip`, `-Python`, `-CopyTo`.

Dentro do `.exe` vão só o nosso código, as duas tabelas de `patcher\data`, o `main.lua`, o ícone,
a fonte VT323 com a sua licença (`assets\fonts`) e o Python com as bibliotecas. A janela usa apenas
o tkinter que já vem com o Python; se a fonte não puder ser carregada, ela usa a Consolas.

Para abrir a janela direto do código, sem gerar o `.exe`: `python gui\app.py`.

O `.exe` (e o `gui\app.py`) tem uma única opção de teste, sem janela e sem tocar na pasta do jogo:

| Opção | Para quê |
| --- | --- |
| `--selftest-out PASTA [--selftest-expect SHA256]` | gera o pak com e sem legendas em `PASTA`, relê os dois e grava `selftest.json` (código de saída 0 = tudo certo) |

### Modo de teste da janela (só no código)

O modo de teste da janela fica em `gui\devtools.py`, um módulo de desenvolvimento que **não vai no
`.exe`**: o `gui\app.py` não o importa e o `build_exe.ps1` o exclui. Qualquer outra opção
`--selftest-...` passada ao `.exe` ou ao `gui\app.py` é recusada (código de saída 2), sem abrir a janela.

Ele sempre trabalha numa pasta de teste (`--selftest-target RAIZ`, uma pasta fora da Steam com a
estrutura da pasta do jogo) e barra qualquer instalação fora dela. A lista completa das opções está
no começo do arquivo. As principais:

| Comando | Para quê |
| --- | --- |
| `python gui\devtools.py --selftest-target RAIZ` | abre a janela em modo de teste: INSTALAR DUBLAGEM e DESINSTALAR trabalham em `RAIZ` |
| `... --selftest-show options\|howto\|log\|confirm` | já abre nas opções, no guia, nos detalhes ou na pergunta do DESINSTALAR |
| `... --selftest-keys "Down,400,Return"` | faz o que cada tecla da lista faria (um número é uma espera em ms) |
| `... --selftest-slow MS` | atrasa a instalação (`MS` por 1%), para ver a barra andar |
| `... --selftest-no-fx` | sem animações (REC piscando, chuvisco na troca de tela) |
| `... --selftest-pos off --selftest-auto install\|uninstall` | teste escondido: instala ou desinstala em `RAIZ` pela janela, sem mostrar nada na tela, e sai sozinho |
| `... --selftest-pos off --selftest-walk PASTA` | teste escondido: passa por todas as telas e itens com mouse e teclado simulados e grava `walk.json` em `PASTA` (código de saída 0 = nenhum erro) |
| `... --selftest-out PASTA --selftest-action install\|uninstall` | sem janela: instala ou desinstala em `RAIZ` e grava `selftest.json` em `PASTA` |

O teste escondido (`--selftest-pos off`) reabre o script numa área de trabalho do Windows separada,
que nunca aparece: nada surge na tela nem na barra de tarefas, o foco de quem está usando o PC não
muda, e o processo se encerra sozinho (com `--selftest-timeout S` como tempo máximo; o padrão é 90 s).

## Como funciona (resumo técnico)

Tudo roda localmente; `python -m patcher build --game ... --depot ... --out ...` faz só a parte
de gerar o pak e nunca escreve na pasta do jogo (`--dry-run` gera, confere e descarta;
`--no-subtitles` gera o pak sem as legendas e sem a fonte das legendas).

1. **Chave dos paks.** Os `.pak` do jogo são cifrados. A chave não está neste pacote: o patcher
   procura, no executável **do seu** build de 2024, o trecho de código que monta a chave (uma
   sequência de oito instruções `mov dword ptr [rbp+N], imm32`), e só aceita o resultado se ele
   abrir o índice do seu `.pak`. A chave fica apenas na memória, durante a execução.
2. **Dublagem.** Os áudios `L10N/pt` de 2024 são lidos do seu pak e têm um identificador de
   formato renomeado para o que o build de 2022 espera. O áudio em si não é alterado.
3. **Legendas.** `patcher/data/subs_map.json` diz apenas *qual linha de qual tabela* pertence a
   cada áudio. O texto e os tempos são lidos das tabelas `/Game/SubtitlesData/` do seu build
   de 2024 e gravados como legendas nativas do motor.
4. **Interface.** O `Game.locres` em português de 2024 é copiado com 16 edições descritas em
   `patcher/data/locres_edits.json` (chave + rótulo novo escrito por nós).
5. **Fonte.** As letras acentuadas são montadas na hora a partir das duas fontes dos seus
   arquivos (a de 2022 e a de 2024).
6. **Fonte das legendas.** O asset `/Game/PTBR/PTBR_SubtitleFont` é criado na hora como uma
   cópia do asset de fonte `VCR_OSD_MONO_1_001_Font` do seu jogo de 2022, com outro nome e com o
   tamanho 30 gravado nele. Ele só aponta para a fonte que já está no seu jogo; nenhum desenho
   de letra é copiado. O motor passa a usá-lo por causa da linha do `Engine.ini`.
7. **Pak.** Tudo é empacotado, relido e conferido byte a byte.

O resultado é um arquivo extra (`pakchunk99-WindowsNoEditor_P.pak`) na pasta do jogo. Nenhum
`.pak` original é alterado.

O mod foi feito e testado para o build da Steam de 2022 com o depot indicado acima. O patcher
confere a estrutura de cada arquivo e para com uma mensagem de erro se encontrar algo diferente
do esperado.

## Estrutura do repositório

```
README.md  LEIAME.md  LICENSE  requirements.txt
instalar.ps1  desinstalar.ps1   instalar / desinstalar pelo PowerShell
build_exe.ps1                   gera o instalador .exe com o PyInstaller
gui\app.py                      a janela do instalador .exe (tkinter)
gui\devtools.py                 modo de teste da janela, só para desenvolvimento (não vai no .exe)
patcher\                        código Python (chave, leitura dos paks, áudio, legendas, textos, fontes, pak)
patcher\installer.py            instalar / desinstalar em Python (a mesma lógica dos scripts; usado pela janela)
patcher\data\                   subs_map.json (caminhos + números de linha), locres_edits.json (rótulos)
mods\PTFlashlight\              o mod Lua da lanterna
assets\                         ícone, banner e imagem de divulgação (arte original, sem material do jogo)
assets\fonts\                   a fonte VT323 da janela e a sua licença (OFL)
docs\                           este manual e as imagens do README
```
