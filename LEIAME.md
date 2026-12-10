# Poppy Playtime Chapter 2 em PT-BR (patcher)

Mod de fã, **não oficial**, que coloca **dublagem, legendas e menus em português do Brasil** no
Poppy Playtime Chapter 2 da Steam.

> **Aviso.** Este projeto não é afiliado nem endossado pelos donos do jogo. Você precisa ter o
> jogo (Chapter 2) na sua própria conta Steam. **Este pacote não contém nenhum conteúdo do jogo**:
> nenhum áudio, vídeo, texto, legenda, fonte, asset ou chave. Ele só tem o nosso código e
> pequenas tabelas (caminhos de arquivos, números de linhas e alguns rótulos de menu escritos por
> nós). Tudo que é do jogo é lido **dos seus próprios arquivos**, no seu PC, na hora de instalar.

## O que ele faz

A versão do Chapter 2 que a Steam instala hoje (build de 2022) não tem português. Existe uma
versão de 2024 do mesmo jogo, que a própria Steam entrega para quem tem o jogo, com dublagem,
legendas e fontes em PT-BR. O patcher junta as duas coisas no seu PC:

- **Dublagem**: os 82 áudios em português do build de 2024 passam a tocar no jogo instalado.
- **Legendas**: o texto e os tempos são lidos das tabelas do build de 2024 e gravados nos
  próprios áudios (81 falas).
- **Menus e textos da interface** em português, com 16 rótulos ajustados para caber nos botões.
- **Fonte**: a fonte do menu ganha as letras acentuadas (ç, ã, é...) que faltavam em 2022.
- **Fonte das legendas**: as legendas passam a usar a fonte VCR do próprio jogo, em tamanho 30,
  no lugar da letra pequena padrão do motor. Para isso o instalador acrescenta uma linha no
  `Engine.ini` do jogo (com backup; veja abaixo).
- **Vídeos**: os 10 vídeos em português do build de 2024 substituem os equivalentes em inglês
  (os originais vão para um backup).
- **Opcional**: [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) v4.0.0 + o nosso mod
  `PTFlashlight` (lanterna na tecla **F**, limite de FPS na **F8**, console na **F10**).

O resultado é um arquivo extra (`pakchunk99-WindowsNoEditor_P.pak`) na pasta do jogo. Nenhum
`.pak` original é alterado. Fora da pasta do jogo, a única coisa alterada é o `Engine.ini`
(uma seção com uma linha).

## Requisitos

- Windows 10 ou 11 e o **Poppy Playtime Chapter 2** instalado pela Steam.
- **Python 3.10 ou mais novo** (<https://www.python.org/downloads/>; na instalação marque
  *Add python.exe to PATH*). O instalador roda `pip install -r requirements.txt`, que instala
  três pacotes no seu Python: `pycryptodome`, `fonttools` e `skia-pathops`. (Quem usa o
  [instalador .exe](#instalador-exe) não precisa do Python.)
- Cerca de **10 GB livres** no disco onde a Steam está instalada (para o build de 2024, que
  pode ser apagado depois) e cerca de 1 GB no disco do jogo (backup dos vídeos originais).
- Internet para baixar o build de 2024 e os pacotes do Python.

## Passo 1: baixar o build de 2024 pela Steam

1. Com a Steam aberta, aperte `Win + R`, digite `steam://open/console` e dê Enter. A Steam abre
   a aba **Console**.
2. No console, digite o comando abaixo e dê Enter:

   ```
   download_depot 1817490 1817491 6474053569987505700
   ```

3. Espere. O console não mostra barra de progresso; são cerca de 9 GB. Quando terminar aparece
   uma mensagem com a pasta de destino, normalmente:

   ```
   C:\Program Files (x86)\Steam\steamapps\content\app_1817490\depot_1817491
   ```

O download é feito pela própria Steam, com a sua conta. Só funciona se a conta tiver o jogo.

## Passo 2: rodar o instalador

1. **Feche o jogo.**
2. Abra a pasta deste patcher, clique com o botão direito num espaço vazio e escolha
   *Abrir no Terminal* (no Windows 10: `Shift` + botão direito > *Abrir janela do PowerShell
   aqui*). Também serve abrir o PowerShell e usar `cd` até a pasta.
3. Rode:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
   ```

O instalador acha sozinho a pasta do jogo (pelas bibliotecas da Steam) e a pasta do depot. Se
não achar, ele pergunta o caminho. No final ele pergunta se você quer o UE4SS + lanterna.

O que ele faz, em ordem: confere o Python e instala as dependências; recusa continuar se o jogo
estiver aberto; gera o mod numa pasta temporária (alguns segundos); copia o pak e os vídeos para
a pasta do jogo, guardando os vídeos originais em `Poppy Playtime\PTBR_Backup`; liga a fonte das
legendas no `Engine.ini`; apaga a pasta temporária.

**Engine.ini.** O arquivo fica em
`%LOCALAPPDATA%\Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini`. O instalador
guarda uma cópia em `PTBR_Backup\Config\Engine.ini` e acrescenta:

```ini
[/Script/Engine.Engine]
SubtitleFontName=/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont
```

Se a seção `[/Script/Engine.Engine]` já existir, só a linha entra nela (a seção não é
duplicada); se a linha já estiver lá, nada muda. O resto do arquivo não é tocado. Se o
instalador não conseguir gravar o arquivo, ele avisa e mostra as duas linhas para você colar à
mão: sem elas as legendas funcionam, só que com a letra pequena.

Opções úteis:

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

Depois de instalar você pode apagar a pasta `depot_1817491` para recuperar o espaço. Se um dia
precisar reinstalar o mod, será preciso baixá-la de novo.

## Instalador .exe

Quem prefere uma janela em vez do PowerShell pode usar o `PoppyCh2_PTBR_Instalador.exe` no lugar
do Passo 2. Ele faz o mesmo que o `instalar.ps1` e o `desinstalar.ps1` e já traz o Python e as
bibliotecas dentro: não é preciso instalar nada. O Passo 1 (baixar o build de 2024) e o Passo 3
(`-culture=pt`) continuam valendo. O `.exe` não fica neste repositório: ele é distribuído à
parte ou gerado com o `build_exe.ps1` (veja abaixo).

1. **Feche o jogo** e abra o `PoppyCh2_PTBR_Instalador.exe`. Ele leva alguns segundos para abrir.
2. Confira as duas pastas. O instalador acha sozinho a pasta do jogo e a do depot de 2024; use
   **Procurar...** para trocar. O botão **Como baixar a versão dublada** mostra o Passo 1.
3. Escolha o que instalar:
   - **Dublagem e textos PT-BR**: sempre instalado (áudios, vídeos, menus e a fonte do menu).
   - **Legendas nas falas**: vem marcado. Desmarcado, o pak é gerado sem as legendas e sem a
     fonte das legendas, e a linha do `Engine.ini` não é gravada (se uma instalação anterior a
     gravou, ela é retirada).
   - **Lanterna (UE4SS) — tecla F**: baixa o UE4SS v4.0.0 do GitHub oficial, confere o SHA-256
     e instala o mod `PTFlashlight`, como a opção `-UE4SS` do script.
4. Clique em **Instalar** e acompanhe pela barra e pelo quadro de mensagens. No final, faça o
   Passo 3.

O botão **Desinstalar** desfaz tudo, como o `desinstalar.ps1`. Os dois caminhos gravam o mesmo
registro (`PTBR_Backup\ptbr_install.json`), então dá para instalar por um e desinstalar pelo
outro. O instalador se recusa a trabalhar com o jogo aberto.

**Antivírus.** O `.exe` é feito com o [PyInstaller](https://pyinstaller.org/), não tem assinatura
digital e é um arquivo novo e pouco baixado. Programas assim são marcados por engano com
frequência: o Windows pode mostrar "O Windows protegeu o computador" (clique em *Mais informações*
> *Executar assim mesmo*) e alguns antivírus podem acusar um falso positivo ou colocar o arquivo
em quarentena. O `.exe` não contém nenhum arquivo do jogo nem a chave, só o nosso código, as duas
tabelas de `patcher\data`, o `main.lua` e o Python com as bibliotecas. Se você não quiser confiar
num executável, use os scripts (Passo 2), que são texto e fazem a mesma coisa, ou gere o `.exe`
você mesmo.

**Gerar o .exe.** Com o Python 3.10+ de 64 bits (o instalador padrão do python.org, que já traz
o tkinter):

```powershell
powershell -ExecutionPolicy Bypass -File .uild_exe.ps1
```

O script instala o PyInstaller e as dependências com o `pip` e grava
`dist\PoppyCh2_PTBR_Instalador.exe` (cerca de 17 MB), mostrando o tamanho e o SHA-256. As pastas
`dist\` e `build\` não entram no repositório.

## Passo 3: ligar o português no jogo

Na Steam: botão direito em **Poppy Playtime** > **Propriedades** > **Geral** >
**Opções de inicialização**, e escreva:

```
-culture=pt
```

Sem isso o jogo abre com os textos em inglês (a dublagem e os vídeos já ficam em português).

## Teclas (só com o UE4SS + lanterna instalados)

| Tecla | O que faz |
| --- | --- |
| **F** | Liga / desliga a lanterna (a mesma lanterna que o jogo usa nas partes escuras). |
| **F8** | Limite de FPS: 1º toque = 60 FPS, 2º toque = sem limite. |
| **F10** ou **~** | Abre o console do jogo. Em teclado ABNT2 o `~` normalmente não funciona: use F10. |

A tecla F ignora um segundo toque que chegue menos de 250 ms depois do anterior (evita que a
lanterna acenda e apague sozinha). Esse valor, o brilho e as teclas ficam no começo do arquivo
`mods\PTFlashlight\Scripts\main.lua`, na tabela `Config`.

O UE4SS é um programa de terceiros. O instalador baixa o arquivo `UE4SS_v4.0.0.zip` do GitHub
oficial e só instala se o SHA-256 for
`251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45`. As DLLs dele não têm
assinatura digital; se o antivírus colocar o `dwmapi.dll` em quarentena, o jogo abre
normalmente, só que sem a lanterna.

## Limitações conhecidas

- **Fitas VHS sem legenda.** As legendas existem só nas falas que são áudios do jogo. Os vídeos
  (como as fitas VHS) ficam dublados, mas o mod não coloca legenda neles.
- **Imagens de título continuam em inglês.** As telas e logotipos que são imagens no build de
  2022 não são trocados.
- **Tempos das legendas feitos para o áudio em inglês.** Os tempos vêm das tabelas do jogo e
  foram marcados em cima das falas originais; em algumas falas a legenda pode adiantar ou
  atrasar um pouco em relação à voz em português.
- **A lanterna pode afetar a perseguição da Mommy.** Nesse trecho o jogo confere se a lanterna
  está ligada. Deixe-a desligada ali se quiser o comportamento original.
- Uma fala (`Mommy_Escape_Audio`) fica dublada, mas sem legenda.
- **Tamanho da legenda fixo.** A fonte das legendas tem 30 pixels e não acompanha a resolução:
  o tamanho foi escolhido para 1080p; em 4K a legenda fica proporcionalmente menor e, em
  resoluções baixas, maior.
- A opção **Verificar integridade dos arquivos** da Steam devolve os vídeos em inglês. Rode o
  instalador de novo (com o depot ainda no disco).
- Se o jogo for atualizado pela Steam, o mod pode parar de funcionar. Desinstale e aguarde uma
  versão nova do patcher.
- O mod foi feito e testado para o build da Steam de 2022 com o depot indicado acima. O patcher
  confere a estrutura de cada arquivo e para com uma mensagem de erro se encontrar algo
  diferente do esperado.

## Desinstalar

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

## Problemas comuns

- **"Python não encontrado"**: instale o Python 3.10+ e abra um terminal novo.
- **"O jogo está aberto"**: feche o jogo (confira no Gerenciador de Tarefas) e rode de novo.
- **"depot de 2024 não foi encontrado"**: confira se o Passo 1 terminou e passe a pasta com
  `-DepotPath`.
- **Textos em inglês**: falta o `-culture=pt` (Passo 3).
- **Letras acentuadas faltando no menu**: o pak não foi carregado; confira se
  `pakchunk99-WindowsNoEditor_P.pak` está em
  `Poppy Playtime\WindowsNoEditor\Playtime_Prototype4\Content\Paks`.
- **Legendas com letra muito pequena**: falta a linha do `Engine.ini` (veja o Passo 2). Rode o
  instalador de novo ou cole as duas linhas à mão, com o jogo fechado.
- **A tecla F não faz nada**: só funciona dentro da fase (no menu não há personagem) e com o
  UE4SS instalado. O arquivo `Binaries\Win64\ue4ss\UE4SS.log` mostra linhas `[PTFlashlight]`.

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

Estrutura do pacote:

```
instalar.ps1  desinstalar.ps1  requirements.txt  LEIAME.md  LICENSE
build_exe.ps1       gera o instalador .exe com o PyInstaller
guipp.py          a janela do instalador .exe (tkinter)
patcher\            código Python (chave, leitura dos paks, áudio, legendas, textos, fontes, pak)
patcher\installer.py  instalar / desinstalar em Python (a mesma lógica dos scripts; usado pela janela)
patcher\data\       subs_map.json (caminhos + números de linha), locres_edits.json (rótulos)
mods\PTFlashlight\  o mod Lua da lanterna
```

## Licença

O código deste pacote é distribuído sob a licença MIT (arquivo `LICENSE`). A licença cobre só
os arquivos deste pacote. Poppy Playtime e todo o seu conteúdo pertencem aos respectivos donos.
