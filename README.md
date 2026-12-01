# Rushborn Distribution

Repositório de distribuição pública do Rushborn. Nesta primeira etapa, jogo e
launcher são publicados **exclusivamente para Windows x64**.

Os binários ficam somente nos assets dos GitHub Releases. Este repositório
guarda os manifestos assinados, o ferramental de publicação e os workflows de
release. O jogador baixa apenas o pacote inicial do launcher; a instalação e as
atualizações do jogo são feitas pelo próprio launcher.

## Estrutura

```text
rushborn-distribution/
├── README.md
├── manifests/
│   ├── launcher/
│   │   └── windows-x64.json
│   └── game/
│       └── standard/
│           └── windows-x64.json
├── config/
│   └── servers.example.json
├── installer/
│   └── rushborn.iss
├── tools/
│   ├── release.py
│   └── test_release.py
└── .github/
    └── workflows/
        ├── publish-launcher.yml
        ├── publish-game.yml
        └── verify.yml
```

`manifests/launcher/windows-x64.json` e
`manifests/game/standard/windows-x64.json` são substituídos pelo manifesto
assinado da última publicação. Antes da primeira release eles contêm apenas um
placeholder não assinado e não devem ser usados como origem de instalação.

## Releases e assets

O launcher e o jogo têm versionamento e tags independentes:

```text
launcher-v1.0.0
├── RushbornSetup.exe
├── manifest.json
├── checksums.sha256
├── objects-0001.pack
└── ...

game-v0.1.0
├── manifest.json
├── checksums.sha256
├── objects-0001.pack
└── ...
```

Cada release é criada por workflow manual ou por push de uma tag
`launcher-v*`/`game-v*`. Não há publicação a cada commit.

O GitHub limita cada asset a 2 GiB e cada release a 1000 assets. Por isso os
objetos de conteúdo (chunks CDC) são concatenados em packs de até 1 GiB. O
manifesto registra `pack` e `offset` de cada objeto; o launcher baixa somente
os intervalos necessários com HTTP Range e retoma downloads interrompidos. A
deduplicação, a reparação seletiva e o reaproveitamento de chunks continuam
sendo feitos pelo hash SHA-256 de cada objeto.

## URLs públicas

Sem autenticação no GitHub:

```text
https://raw.githubusercontent.com/rkpontes/rushborn-distribution/main/manifests/launcher/windows-x64.json
https://raw.githubusercontent.com/rkpontes/rushborn-distribution/main/manifests/game/standard/windows-x64.json
```

O manifesto assinado inclui a base dos assets da release. A assinatura RSA do
manifesto é independente do Authenticode dos executáveis: o Authenticode é
aplicado antes do cálculo dos hashes; depois o manifesto assina os bytes UTF-8
do `payload`.

## Manifesto

Envelope:

```json
{
  "key_id": "release-1",
  "payload": "<base64 do JSON assinado>",
  "signature": "<base64 da assinatura RSA PKCS#1 v1.5 SHA-256>"
}
```

Payload (schema 2):

```json
{
  "schema_version": 2,
  "product": "game",
  "distribution": "standard",
  "platform": "windows-x64",
  "version": "0.1.0",
  "release": 42,
  "tag": "game-v0.1.0",
  "minimum_launcher_version": "1.0.0",
  "entrypoint": "rushborn.exe",
  "protocol": 1,
  "objects": {
    "base": "https://github.com/rkpontes/rushborn-distribution/releases/download/game-v0.1.0/",
    "layout": "pack"
  },
  "packs": [
    {
      "name": "objects-0001.pack",
      "sha256": "<sha256 do pack>",
      "size": 1048576
    }
  ],
  "files": [
    {
      "path": "rushborn.exe",
      "sha256": "<sha256 do arquivo inteiro>",
      "size": 123456,
      "executable": true,
      "pack": "objects-0001.pack",
      "offset": 0,
      "chunks": [
        {
          "sha256": "<sha256 do chunk>",
          "size": 1048576,
          "pack": "objects-0001.pack",
          "offset": 0
        }
      ]
    }
  ]
}
```

`chunks` só aparece quando o arquivo tem mais de um chunk. O identificador de
plataforma é sempre `windows-x64`; novas plataformas podem ser adicionadas
depois sem alterar o formato dos manifestos existentes.

## Instalação inicial

`RushbornSetup.exe` instala a estrutura autocontida:

```text
Rushborn/
├── RushbornLauncher.exe
├── RushbornUpdater.exe
├── config/
│   └── servers.json
├── launcher/
├── game/
├── downloads/
├── cache/
├── logs/
└── data/
```

O instalador não exige privilégios administrativos, preserva os dados do
jogador e cria atalhos. `config/servers.json` e sua assinatura são gerados a
partir do arquivo do repositório do launcher; o workflow assina o arquivo antes
de empacotar.

## Publicação

### Pré-requisitos no GitHub

Variables do repositório ou do environment `distribution`:

| Nome | Conteúdo |
| --- | --- |
| `RUSHBORN_SIGNING_KEY_ID` | Identificador da chave, por exemplo `release-1` |
| `RUSHBORN_SIGNING_KEYS` | JSON das chaves públicas, com módulo RSA em hexadecimal |
| `RUSHBORN_LAUNCHER_SOURCE` | Opcional; padrão `rkpontes/trinity-launcher-flutter` |
| `RUSHBORN_FLUTTER_VERSION` | Opcional; SDK do launcher, padrão `3.50.1` (compatível com o lockfile) |
| `RUSHBORN_GAME_SOURCE` | Opcional; padrão `rkpontes/trinity-godot` |
| `RUSHBORN_SERVERS_JSON` | Opcional; lista `servers` (schema 2) da release; o `game_manifest_url` é sempre o manifesto do jogo na `main` |
| `RUSHBORN_SERVER_PROTOCOL` | Opcional; protocolo implantado, conferido contra o jogo |

Secrets:

| Nome | Conteúdo |
| --- | --- |
| `RUSHBORN_SIGNING_PRIVATE_KEY` | PEM da chave RSA de assinatura dos manifestos |
| `WINDOWS_CERTIFICATE` | PFX em Base64, opcional |
| `WINDOWS_CERTIFICATE_PASSWORD` | Senha do PFX, opcional |
| `SOURCE_READ_TOKEN` | PAT de leitura dos repositórios de origem, se privados |

O environment `distribution` pode exigir aprovação manual. A execução usa o
`GITHUB_TOKEN` com permissão de escrita para criar a release e atualizar o
manifesto na `main`.

`RUSHBORN_SIGNING_KEYS` precisa conter as entradas usadas pelo launcher:

```json
{
  "main/launcher/release-1": "<módulo RSA em hexadecimal>",
  "config/release-1": "<módulo RSA em hexadecimal>",
  "standard/game/release-1": "<módulo RSA em hexadecimal>"
}
```

O workflow compara a chave privada com cada entrada antes de publicar. Extraia
o módulo com:

```sh
openssl rsa -in signing.pem -noout -modulus | cut -d= -f2
```

### Launcher

```text
Actions → Publish launcher (Windows x64) → Run workflow
```

Informe a versão sem o prefixo (`1.0.0`) e a revisão do repositório do
launcher. O workflow compila `RushbornLauncher.exe` e `RushbornUpdater.exe`,
assina com Authenticode quando o certificado está configurado, gera
`RushbornSetup.exe`, assina o manifesto, publica a release `launcher-v1.0.0` e
atualiza `manifests/launcher/windows-x64.json`. Se `RUSHBORN_SERVERS_JSON`
estiver definido, ele fornece a lista `servers` do `config/servers.json` no
pacote publicado; o `game_manifest_url` é sempre fixado para
`https://raw.githubusercontent.com/<repo>/main/manifests/game/standard/windows-x64.json`.
O arquivo é assinado pelo workflow. Use o schema `2` (veja
`config/servers.example.json`): `servers` contém apenas os endpoints dos
servidores.

Também é possível publicar com `git tag launcher-v1.0.0 && git push origin
launcher-v1.0.0`. Nesse caso a revisão do launcher é `main`; para builds
reprodutíveis prefira o workflow manual com um SHA fixo.

### Jogo

```text
Actions → Publish game (Windows x64) → Run workflow
```

Informe a versão, a revisão do repositório Godot, a distribuição (`standard` por
padrão), a versão mínima do launcher e o protocolo. O protocolo deve ser igual
ao implantado no servidor. O workflow exporta o cliente, assina o executável
quando configurado, gera os packs e o manifesto, publica `game-v0.1.0` e
atualiza `manifests/game/standard/windows-x64.json`.

### Desenvolvimento local

```sh
python3 -m unittest discover -s tools
python3 tools/release.py --help
```

Para uma release de teste local, gere uma chave RSA descartável:

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out signing.pem
export RUSHBORN_SIGNING_KEY_ID=dev-1
export RUSHBORN_SIGNING_PRIVATE_KEY="$(cat signing.pem)"
python3 tools/release.py build --help
```

Nunca versione a chave privada. O launcher deve confiar na chave pública
correspondente em `RUSHBORN_SIGNING_KEYS` e a configuração de servidores em
`config/<key_id>`.

## Servidores e distribuições

`config/servers.json` (schema `2`) separa o download do jogo da escolha de
servidor:

- `game_manifest_url` é a única origem do build: o launcher baixa e atualiza o
  cliente a partir desse manifesto assinado, mesmo sem servidor configurado.
  Aceita o marcador `{platform}`.
- Cada item de `servers` declara `id`, `name`, `region`, `description`,
  `api_url`, `game_url` e `enabled`. O seletor troca apenas API/WebSocket e o
  protocolo é conferido contra o catálogo do servidor.

O seletor de servidor do launcher não altera a origem da autoatualização do
launcher. O `game_manifest_url` do pacote publicado também é sempre fixado pelo
workflow para o manifesto do jogo na `main`; a variable
`RUSHBORN_SERVERS_JSON` define apenas a lista `servers`. Sem a variable, o
workflow usa o `config/servers.json` do código-fonte do launcher, que já aponta
para o manifesto do GitHub.

## Limitações desta etapa

- Somente `windows-x64` é construído e publicado.
- Não há builds Linux, macOS ou ARM64.
- O código-fonte do launcher e do jogo mantém seu suporte multiplataforma; ele
  apenas não é exercitado pelos workflows de distribuição.
- O cache de objetos é compartilhado entre versões e servidores; os slots de
  instalação impedem que uma atualização em andamento afete a versão ativa.
