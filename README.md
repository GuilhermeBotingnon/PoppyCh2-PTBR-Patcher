<p align="center">
  <img src="assets/banner.png" alt="PT-BR Patcher: Poppy Playtime Chapter 2 com dublagem, legendas e menus em português do Brasil" width="100%">
</p>

<p align="center">
  <a href="https://github.com/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher/releases/latest"><img src="https://img.shields.io/github/v/release/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher?style=for-the-badge&label=vers%C3%A3o&color=1fae68" alt="Versão mais recente"></a>
  <a href="https://github.com/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher/releases"><img src="https://img.shields.io/github/downloads/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher/total?style=for-the-badge&label=downloads&color=ffd23f" alt="Downloads"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-3b82f6?style=for-the-badge" alt="Licença MIT"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4?style=for-the-badge" alt="Windows 10 e 11">
</p>

<p align="center">
  <a href="https://github.com/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher/releases/latest">
    <img src="https://img.shields.io/badge/Baixar%20o%20instalador-.exe%20para%20Windows-1fae68?style=for-the-badge&labelColor=161b26" alt="Baixar o instalador" height="46">
  </a>
</p>

# Poppy Playtime Chapter 2 em PT-BR

Mod de fã, **não oficial**, que coloca **dublagem, legendas e menus em português do Brasil** no
Poppy Playtime Chapter 2 da Steam. Você baixa um instalador, clica em **Instalar** e pronto.

A versão do Chapter 2 que a Steam instala hoje (de 2022) não tem português. Existe uma versão de
2024 do mesmo jogo, que a própria Steam entrega para quem tem o jogo, com a dublagem brasileira.
O instalador junta as duas no seu PC: o jogo continua leve como o de 2022, só que falando português.

> [!IMPORTANT]
> Este projeto **não contém nenhum arquivo do jogo**: nenhum áudio, vídeo, texto, fonte ou chave.
> Tudo é lido dos **seus próprios arquivos**, no seu PC, na hora de instalar. Você precisa ter o
> Poppy Playtime Chapter 2 na sua conta Steam.

## Telas

<table>
  <tr>
    <td align="center" width="33%">
      <a href="docs/img/instalador-inicio.png"><img src="docs/img/instalador-inicio.png" alt="Tela inicial do instalador, com as duas pastas encontradas"></a>
      <br><sub><b>1.</b> O instalador acha as pastas sozinho</sub>
    </td>
    <td align="center" width="33%">
      <a href="docs/img/instalador-progresso.png"><img src="docs/img/instalador-progresso.png" alt="Instalação em andamento, com a barra de progresso"></a>
      <br><sub><b>2.</b> Você acompanha cada etapa</sub>
    </td>
    <td align="center" width="33%">
      <a href="docs/img/instalador-concluido.png"><img src="docs/img/instalador-concluido.png" alt="Tela de instalação concluída"></a>
      <br><sub><b>3.</b> No fim, é só jogar</sub>
    </td>
  </tr>
</table>

## O que o mod faz

| | O que muda no jogo | Detalhes |
| --- | --- | --- |
| **Dublagem** | 82 áudios dublados em português do Brasil | São os áudios da versão de 2024, adaptados para a versão que a Steam instala. |
| **Legendas** | 81 falas com legenda em português | Opcional. Usa a fonte VCR do próprio jogo, em tamanho bom de ler. |
| **Menus** | Interface e textos em português | Com 16 rótulos ajustados para caber nos botões e as letras acentuadas (ç, ã, é...) na fonte do menu. |
| **Vídeos** | 10 vídeos em português | As fitas e os vídeos dos minijogos. Os originais ficam guardados num backup. |
| **Lanterna** | Lanterna na tecla **F** | Opcional. Instala o [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) v4.0.0 e o nosso mod `PTFlashlight`. |
| **Fácil de desfazer** | Nenhum `.pak` original é alterado | O mod é um arquivo extra na pasta do jogo e os vídeos originais vão para um backup. O botão **Desinstalar** desfaz tudo. |

## Como instalar

**Antes de começar, você precisa de:**

- Windows 10 ou 11 (64 bits) e o **Poppy Playtime Chapter 2** instalado pela Steam;
- cerca de **10 GB livres** no disco da Steam (para a versão dublada, que pode ser apagada depois)
  e 1 GB no disco do jogo;
- internet.

### 1. Baixe o instalador

Baixe o arquivo **`PoppyCh2_PTBR_Instalador.exe`** na
[página de downloads](https://github.com/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher/releases/latest).
Não precisa instalar Python nem mais nada.

### 2. Baixe a versão dublada pela Steam

1. Com a Steam aberta, aperte `Win + R`, digite `steam://open/console` e dê Enter. A Steam abre a
   aba **Console**.
2. Cole o comando abaixo no console e dê Enter:

   ```
   download_depot 1817490 1817491 6474053569987505700
   ```

3. Espere. São cerca de **9 GB** e o console não mostra barra de progresso. Quando terminar,
   aparece uma mensagem com a pasta de destino, normalmente:

   ```
   C:\Program Files (x86)\Steam\steamapps\content\app_1817490\depot_1817491
   ```

O download é feito pela própria Steam, com a sua conta, e só funciona se a conta tiver o jogo.
O botão **Como baixar a versão dublada** do instalador mostra este mesmo passo a passo, com botões
para copiar os comandos:

<p align="center">
  <img src="docs/img/guia-download.png" alt="Guia do instalador com os comandos do console da Steam" width="520">
</p>

### 3. Abra o instalador e clique em Instalar

1. **Feche o jogo** e abra o `PoppyCh2_PTBR_Instalador.exe`. Ele leva alguns segundos para abrir.
   Se o Windows mostrar um aviso azul, veja [a primeira pergunta abaixo](#perguntas-e-problemas).
2. Em **Pastas**, confira se as duas aparecem com **Encontrado**. Se alguma não aparecer, use
   **Procurar…**.
3. Em **Opções**, escolha se quer as **legendas** e a **lanterna**.
4. Clique em **Instalar** e espere a barra chegar ao fim (costuma levar menos de um minuto).

### 4. Ligue o português no jogo

Na Steam, clique com o botão direito em **Poppy Playtime** > **Propriedades** > **Geral** >
**Opções de inicialização** e escreva:

```
-culture=pt
```

Sem isso os menus ficam em inglês (a dublagem e os vídeos já saem em português). O instalador
mostra esse texto no final, com um botão para copiar.

### 5. Jogue

Pronto. Se quiser recuperar espaço, você já pode apagar a pasta `depot_1817491` (se um dia for
reinstalar o mod, será preciso baixá-la de novo).

<details>
<summary><b>Prefere não usar o .exe? Instale pelo PowerShell</b></summary>

<br>

Os scripts fazem a mesma coisa que o instalador, e são só texto: dá para ler antes de rodar.

1. Instale o [Python 3.10 ou mais novo](https://www.python.org/downloads/) (na instalação, marque
   *Add python.exe to PATH*).
2. Baixe o código deste repositório (**Code > Download ZIP**) e extraia.
3. Faça o [passo 2](#2-baixe-a-versão-dublada-pela-steam) acima (versão dublada).
4. Feche o jogo, abra a pasta extraída, clique com o botão direito num espaço vazio e escolha
   *Abrir no Terminal*. Rode:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
   ```

5. Faça o [passo 4](#4-ligue-o-português-no-jogo) (`-culture=pt`).

Para desinstalar: `powershell -ExecutionPolicy Bypass -File .\desinstalar.ps1`.
Todas as opções dos scripts estão em [docs/AVANCADO.md](docs/AVANCADO.md).

</details>

## Teclas da lanterna

Só valem se você marcou a opção **Lanterna (UE4SS)**.

| Tecla | O que faz |
| --- | --- |
| **F** | Liga e desliga a lanterna (a mesma que o jogo usa nas partes escuras). |
| **F8** | Limite de FPS: um toque limita em 60, outro toque tira o limite. |
| **F10** ou **~** | Abre o console do jogo. Em teclado ABNT2 o `~` normalmente não funciona: use o F10. |

## Desinstalar

Com o jogo fechado, abra o instalador e clique em **Desinstalar**. Ele apaga o arquivo do mod,
devolve os vídeos originais, desfaz o ajuste do `Engine.ini` e remove a lanterna (e o UE4SS, se
foi ele que instalou). Depois, apague o `-culture=pt` das opções de inicialização do jogo.

## Perguntas e problemas

<details>
<summary><b>O Windows mostrou "O Windows protegeu o computador". É seguro?</b></summary>

<br>

Esse aviso (SmartScreen) aparece para qualquer programa novo e sem assinatura digital. Clique em
**Mais informações** e depois em **Executar assim mesmo**.

O `.exe` é feito com o [PyInstaller](https://pyinstaller.org/) a partir do código deste
repositório. Dentro dele vão só o nosso código, duas tabelas pequenas, o script da lanterna e o
Python com as bibliotecas. Se preferir não confiar num executável, use os
[scripts do PowerShell](#como-instalar) ou gere o `.exe` você mesmo
([docs/AVANCADO.md](docs/AVANCADO.md#gerar-o-exe)).

</details>

<details>
<summary><b>O antivírus acusou o instalador ou colocou em quarentena</b></summary>

<br>

É um falso positivo comum em programas feitos com o PyInstaller, ainda mais quando o arquivo é
novo e pouco baixado. Você pode liberar o arquivo no antivírus ou usar os scripts do PowerShell,
que fazem a mesma coisa.

Com a opção da lanterna, o antivírus também pode implicar com o `dwmapi.dll` do UE4SS (um
programa de terceiros, sem assinatura digital). Se ele for para a quarentena, o jogo abre
normalmente, só que sem a lanterna.

</details>

<details>
<summary><b>O instalador diz que não encontrou a versão dublada</b></summary>

<br>

Confira se o download do [passo 2](#2-baixe-a-versão-dublada-pela-steam) terminou (o console da
Steam avisa). Depois, no instalador, clique em **Como baixar a versão dublada** > **Já baixei,
procurar de novo**. Se ainda assim não aparecer, use **Procurar…** e escolha a pasta
`depot_1817491`.

</details>

<details>
<summary><b>Baixei um manifest diferente, ou o console da Steam deu erro</b></summary>

<br>

Use exatamente o comando do passo 2: o mod foi feito para o manifest `6474053569987505700` do
depot `1817491`. Com outra versão, o instalador confere cada arquivo e para com a mensagem
"Não consegui gerar o mod com esses arquivos", em vez de instalar algo quebrado. Nesse caso,
baixe de novo com o comando certo.

Se o console disser que o depot ou o manifest não está disponível, confira se a conta que está
aberta na Steam é a que tem o jogo.

</details>

<details>
<summary><b>Os menus continuam em inglês</b></summary>

<br>

Falta o `-culture=pt` nas opções de inicialização ([passo 4](#4-ligue-o-português-no-jogo)).

</details>

<details>
<summary><b>Faltam letras acentuadas no menu, ou a legenda saiu com letra muito pequena</b></summary>

<br>

- **Letras faltando:** o arquivo do mod não foi carregado. Confira se
  `pakchunk99-WindowsNoEditor_P.pak` está em
  `Poppy Playtime\WindowsNoEditor\Playtime_Prototype4\Content\Paks`. Se não estiver, instale de novo.
- **Legenda pequena:** falta a linha da fonte das legendas no `Engine.ini`. Instale de novo, com o
  jogo fechado. Os detalhes estão em [docs/AVANCADO.md](docs/AVANCADO.md#engineini).

</details>

<details>
<summary><b>A tecla F não faz nada</b></summary>

<br>

A lanterna só funciona dentro da fase (no menu não há personagem) e só se você marcou a opção
**Lanterna (UE4SS)** ao instalar. Confira também se o antivírus não tirou o `dwmapi.dll` da pasta
do jogo.

</details>

<details>
<summary><b>Usei "Verificar integridade dos arquivos" e os vídeos voltaram para o inglês</b></summary>

<br>

A verificação da Steam devolve os vídeos originais. Rode o instalador de novo (com a pasta
`depot_1817491` ainda no disco).

</details>

<details>
<summary><b>O jogo atualizou e o mod parou de funcionar</b></summary>

<br>

O mod foi feito para a versão atual da Steam (de 2022). Se o jogo mudar, desinstale o mod e
aguarde uma versão nova do patcher.

</details>

<details>
<summary><b>Como desinstalar?</b></summary>

<br>

Abra o instalador e clique em **Desinstalar** (veja [Desinstalar](#desinstalar)). Quem instalou
pelos scripts pode usar o `desinstalar.ps1`. Os dois caminhos gravam o mesmo registro, então dá
para instalar por um e desinstalar pelo outro.

</details>

## Limitações conhecidas

- **Fitas VHS sem legenda.** As legendas existem só nas falas que são áudios do jogo. Os vídeos
  ficam dublados, mas sem legenda.
- **Imagens de título continuam em inglês.** Telas e logotipos que são imagens não são trocados.
- **Tempo das legendas.** Os tempos vêm das tabelas do jogo e foram marcados para as falas em
  inglês; em algumas falas a legenda pode adiantar ou atrasar um pouco.
- **Uma fala sem legenda.** `Mommy_Escape_Audio` fica dublada, mas sem legenda.
- **Tamanho da legenda fixo.** Foi escolhido para 1080p; em 4K a legenda fica proporcionalmente
  menor.
- **Lanterna na perseguição.** Num trecho de perseguição o jogo confere se a lanterna está ligada.
  Deixe-a desligada ali se quiser o comportamento original.

## Como funciona

Tudo acontece no seu PC. O patcher lê os dois jogos que você já tem, monta um arquivo novo e
confere o resultado antes de instalar:

```mermaid
flowchart TD
    G["Jogo instalado pela Steam<br/>(versão de 2022, sem português)"]
    D["Versão dublada<br/>(depot de 2024, baixado pela Steam)"]
    P["PT-BR Patcher<br/>roda só no seu PC"]
    G --> P
    D --> P
    P --> K["Acha a chave dos .pak no seu executável<br/>(fica só na memória)"]
    K --> L["Lê áudios, legendas, textos e fontes<br/>dos seus próprios arquivos"]
    L --> A["Adapta para a versão de 2022<br/>e confere byte a byte"]
    A --> O1["pakchunk99-WindowsNoEditor_P.pak<br/>(arquivo extra: nenhum .pak original muda)"]
    P --> O2["10 vídeos em português<br/>(originais guardados em PTBR_Backup)"]
    P --> O3["1 linha no Engine.ini<br/>(fonte das legendas, com backup)"]
    P -. opcional .-> O4["UE4SS + lanterna na tecla F"]
```

- **Chave.** Os `.pak` do jogo são cifrados. A chave não está neste repositório: o patcher a
  encontra no executável do seu próprio jogo e a usa só na memória, durante a instalação.
- **Dublagem e legendas.** Os áudios em português de 2024 recebem um ajuste de formato para a
  versão de 2022 (o som em si não muda), e as legendas são gravadas neles como legendas nativas
  do motor.
- **Menus e fontes.** Os textos em português de 2024 entram com 16 rótulos ajustados, e as letras
  acentuadas são montadas a partir das fontes dos seus arquivos.
- **Conferência.** O arquivo gerado é relido e conferido byte a byte antes de ir para a pasta do jogo.

O resumo técnico completo, as opções dos scripts e como gerar o `.exe` estão em
[docs/AVANCADO.md](docs/AVANCADO.md).

## Créditos e aviso legal

- Este é um **mod de fã, não oficial**. O projeto **não é afiliado, patrocinado nem endossado**
  pela Mob Entertainment (criadora de Poppy Playtime) nem pela Valve. Poppy Playtime e todo o seu
  conteúdo pertencem aos respectivos donos.
- A **dublagem em português**, os textos, os vídeos e as fontes são do jogo e **pertencem aos seus
  donos**. O mérito da dublagem é de quem a produziu; este projeto só a leva para a versão do jogo
  que a Steam instala.
- **Nenhum arquivo do jogo é distribuído aqui.** O repositório e o instalador têm só o nosso
  código, pequenas tabelas (caminhos de arquivos, números de linhas e rótulos de menu escritos por
  nós) e o script da lanterna.
- O [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) é um projeto de terceiros. O instalador o baixa
  do GitHub oficial e confere o SHA-256 antes de instalar.
- O ícone e as imagens do projeto são arte original, sem nenhum material do jogo.

## Licença

O código deste repositório é distribuído sob a licença [MIT](LICENSE). A licença cobre só os
arquivos deste repositório.
