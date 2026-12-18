# Rushborn Distribution

Ponto de publicação do Rushborn para Windows e macOS. Os binários ficam somente
nos assets dos GitHub Releases deste repositório público.

## Visão geral

| Etapa | Como |
| --- | --- |
| Desenvolvimento | `make dev` no `trinity-server` (API, PostgreSQL e servidor de jogo locais) |
| Publicação | GitHub Actions → **Publish Rushborn** → Run workflow |
| Instalação | O jogador baixa `Rushborn-Launcher-Windows.zip`, extrai em qualquer pasta e abre `RushbornLauncher.exe` |

Cada release `vX.Y.Z` tem três assets:

- `Rushborn-Windows.zip`: jogo (`rushborn.exe`).
- `Rushborn-Launcher-Windows.zip`: `RushbornLauncher.exe` e a pasta `launcher/`.
- `manifest.json`: versão global, protocolo, SHA-256, tamanho e commit de cada
  pacote, commit do servidor e lista de servidores.

O launcher lê sempre
`https://github.com/rkpontes/rushborn-distribution/releases/latest/download/manifest.json`.
Como o release só deixa de ser rascunho depois que os três assets foram enviados,
o manifesto `latest` nunca aponta para uma publicação incompleta.

## Publicar

1. Actions → **Publish Rushborn** → Run workflow.
2. Campos (todos opcionais): `version` (vazio = próximo patch; o primeiro é
   `0.1.0`), `godot_ref`, `server_ref`, `launcher_ref` (padrão `main`),
   `deploy_server` (padrão ligado) e `notes`.

O workflow:

1. Resolve os três commits, lê o protocolo de `scripts/network/match_wire.gd`
   (fonte única) e valida `servers.json`.
2. Reaproveita o pacote do jogo ou do launcher quando o commit é igual ao do
   release anterior; caso contrário, exporta o jogo (Godot 4.7.2 verificado por
   SHA-512) e testa/compila o launcher no Windows.
3. Com `deploy_server`, dispara `Rushborn server` no `trinity-server` com o commit
   do jogo: testes multiplayer, imagem `ghcr.io/rkpontes/trinity-server:<server>-<client>`
   (reaproveitada se já existir) e deploy com rollback. Se a lista só tiver
   servidores `self_hosted`, monta a imagem sem deploy na VPS.
4. Confere em cada servidor `GET /v1/status`: online, mesmo protocolo e mesmo
   commit do cliente. Sem isso não publica.
5. Gera `manifest.json`, cria o release como rascunho, envia os assets, publica
   como `latest` e confere o download anônimo.

Execuções são serializadas (`concurrency: publish-rushborn`). Uma nova execução
depois de falha substitui o rascunho com a mesma tag; um release já publicado
nunca é alterado. Os commits usados ficam nas notas do release e no manifesto.

## Publicar macOS

Em **Actions → Publish Rushborn macOS → Run workflow**, selecione o ref
do jogo em `godot_ref` e o do launcher em `launcher_ref` (padrão `main`).
O secret `RUSHBORN_SOURCE_TOKEN` lê os dois repositórios e o ambiente
`release` controla a publicação. A variável opcional
`RUSHBORN_PUBLIC_GAME_URL` configura o endpoint da versão standalone, cujo
padrão é `wss://test.rushborn.com/game`. O workflow verifica o ZIP, a
assinatura, o PCK e a arquitetura arm64 do app. A publicação pode rodar com o
servidor offline. O workflow **Build Rushborn macOS Playtest** verifica
se o servidor aceita o protocolo e o catálogo do PCK exportado.

Baixe [Rushborn-Launcher-macOS.zip](https://github.com/rkpontes/rushborn-distribution/releases/download/macos-latest/Rushborn-Launcher-macOS.zip), extraia o
`Rushborn.app` e abra com dois cliques no Finder. Na primeira abertura, o
app prepara a instalação em `~/Library/Application Support/Rushborn`.
O launcher instala o jogo, aplica atualizações e restaura a interface
anterior se a nova falhar.
O ZIP `Rushborn-macOS.zip` também está disponível para uso standalone.
Os pacotes requerem um Mac com Apple Silicon e usam assinatura ad hoc.

O workflow publica a tag `macos-<run-id>-<tentativa>`, verifica os arquivos
públicos e só então atualiza o manifesto na branch `macos-feed` e o
instalador no link fixo da pré-release `macos-latest`.
O launcher Windows continua consultando o release estável do fluxo
**Publish Rushborn**.

### Gerar o ZIP de teste para o túnel

Em um Mac com Apple Silicon, rode o script na raiz do Project Trinity com
Xcode, o Flutter fixado em `environment.flutter` no `pubspec.yaml` do launcher,
Godot e os templates de exportação macOS instalados. Os checkouts `rushborn-distribution`,
`trinity-godot` e `trinity-launcher-flutter` ficam lado a lado.

```sh
bash rushborn-distribution/tools/build-macos-playtest.sh
```

O ZIP sai em `trinity-godot/build/macos/Rushborn-macOS-Teste.zip`. Passe um
caminho como argumento para gravar em outro local. Se necessário, indique
os executáveis com `GODOT=/caminho/Godot` e `FLUTTER=/caminho/flutter`.
O script usa o servidor `br-test` de `servers.json`, consulta a API e
confere o protocolo e o catálogo exportado com o WebSocket do túnel. Em
seguida, testa a seleção de versão no launcher e verifica as assinaturas e
arquiteturas dos dois aplicativos no ZIP final.

No GitHub, abra **Actions → Build Rushborn macOS Playtest → Run workflow**.
Escolha refs do Godot e do launcher que contenham as mudanças do playtest.
O workflow usa o secret `RUSHBORN_SOURCE_TOKEN` para ler os dois repositórios
privados. Com o túnel ativo e compatível, o ZIP fica em **Artifacts** da
execução. O workflow de releases permanece separado.

Extraia a pasta `Rushborn macOS Teste` inteira e abra o `Rushborn Launcher.app`
dentro dela. A pasta inclui o jogo instalado e o catálogo de servidores do teste.

## Servidores

`servers.json` é a lista pública publicada no manifesto. Cada item:

```json
{"id": "br-1", "name": "Brasil", "region": "BR", "endpoint": "https://play.exemplo.com"}
```

`endpoint` precisa ser `https://`; o jogo conecta em `wss://<host>/game`, salvo
quando `game_endpoint` é informado. Nunca coloque credenciais nesse arquivo. A
publicação falha enquanto a lista estiver vazia.

`"self_hosted": true` marca um servidor público atualizado à mão (por exemplo, um
computador de casa atrás de Cloudflare Tunnel, guia em `docs/home-tunnel.md` do
`trinity-server`). O workflow monta a imagem dele no GHCR, mas não faz deploy
nem confere o status; o manifesto leva o commit do servidor montado. Depois de
publicar, rode o script do servidor de casa.

Servidores de desenvolvimento podem usar `http://`/`ws://` em `127.0.0.1` ou em
IP de LAN privada (10.x, 172.16–31.x, 192.168.x). A lista atual tem só o
servidor local do `make dev` (`http://127.0.0.1:9082`, jogo em
`ws://127.0.0.1:9080/game`), que funciona quando servidor e launcher estão na
mesma máquina. Enquanto não houver servidor público, o workflow não faz deploy
nem confere status e publica só jogo e launcher; o manifesto fica sem o campo
`server`. O servidor local precisa estar no mesmo protocolo do jogo publicado.

Para trocar a lista só numa máquina, crie `config/servers.local.json` ao lado do
`RushbornLauncher.exe` com o mesmo formato; ele substitui a lista publicada.

## Configuração única (humano)

| Onde | Item | Para quê |
| --- | --- | --- |
| rushborn-distribution → Secrets | `RUSHBORN_SOURCE_TOKEN` | Token fine-grained com *Contents: read* nos três repositórios privados e *Actions: write* no `trinity-server` |
| rushborn-distribution → Environments | `release` (opcional: revisores obrigatórios) | Aprovação humana antes de publicar |
| trinity-server → Secrets | `RUSHBORN_CLIENT_READ_TOKEN` | Leitura do `trinity-godot` ao montar a imagem |
| trinity-server → Environments | `prd` (e `hml`, se usar) | Deploy por SSH: secrets `VPS_HOST`, `VPS_USER`, `VPS_SSH_PRIVATE_KEY`, `DEPLOY_ENV_FILE` (detalhes em `docs/operations.md` do servidor) |
| VPS | chave pública de deploy no `authorized_keys`; proxy host do jogo no Nginx Proxy Manager → `rushborn-prd-ws:8080` com WebSocket | Deploy e HTTPS |
| este repo | `servers.json` | Endpoints reais |
| rushborn-distribution → Variables | `RUSHBORN_NEWS_URL` (opcional) | Feed do site para o launcher, ex.: `https://<site>/api/news?channel=launcher`. Vazio mantém as notícias do `/v1/status`. Só entra no próximo build do launcher |

Nenhum token é incluído em pacotes, manifestos ou no launcher.

## Instalação do jogador

Extraia o zip do launcher em qualquer pasta gravável (por exemplo `D:\Games\Rushborn`)
e abra `RushbornLauncher.exe`. Tudo fica dentro dessa pasta, sem AppData nem registro:

```text
Rushborn/
├── RushbornLauncher.exe   bootstrap: aplica/reverte a atualização do launcher
├── launcher/              interface (RushbornLauncherUI.exe)
├── game/                  jogo instalado
├── downloads/             pacotes parciais (retomáveis) e staging
├── data/                  estado, sessão protegida por DPAPI, dados do jogo
├── logs/
└── config/                servers.local.json opcional
```

A pasta pode ser movida ou copiada inteira. Para desinstalar, apague a pasta.

## Problemas comuns

| Sintoma | Causa provável |
| --- | --- |
| "Manifesto indisponível" | Sem internet ou nenhum release `vX.Y.Z` publicado |
| "Versão incompatível" | Servidor com outro protocolo; aguarde ou publique de novo |
| Download para no meio | Retome; o arquivo `.part` é continuado com HTTP Range |
| "Pacote corrompido" | SHA-256 diferente do manifesto; o jogo anterior é mantido |
| Launcher voltou à versão anterior | A nova versão não abriu em 60 s; veja `logs/bootstrap.log` |
| Workflow falha em "Check every published server" | Servidor público não está com o commit do jogo publicado; rode com `deploy_server` |

## Desenvolvimento deste repositório

```bash
python3 -m unittest discover -s tools -v
```
