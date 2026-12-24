# Publicação macOS local

O workflow Publish Rushborn macOS continua disponível no GitHub Actions. Não execute publicação local e hospedada simultaneamente.

Requisitos: Mac Apple Silicon, Xcode, Flutter/Dart compatíveis com pubspec.yaml do launcher, Godot 4.7.2 stable e templates, Git, gh, jq, Python 3. Autentique com `gh auth login` usando uma conta com permissão de publicação e escrita no feed. Use clones limpos e commits já enviados ao GitHub. O canal macos-feed precisa estar inicializado.

Por padrão, os clones trinity-godot e trinity-launcher-flutter ficam ao lado de rushborn-distribution. Ajuste RUSHBORN_GAME_DIR, RUSHBORN_LAUNCHER_DIR e GODOT se necessário. Configure RUSHBORN_PUBLIC_GAME_URL com o mesmo valor de produção do Actions, quando necessário. RUSHBORN_NEWS_URL é opcional: se não estiver definida, o launcher usa as notícias do `/v1/status`. Para usar o feed do site, configure-a com o mesmo valor de produção do Actions antes do build.

```sh
make macos-check
make macos-build
make macos-validate
make macos-publish
# ou make macos-release
```

Os artefatos ficam em ~/Library/Caches/rushborn-distribution/macos por padrão. RUSHBORN_BUILD_DIR permite escolher outro diretório dedicado fora dos clones. O build executa testes Flutter, verifica arquitetura e assinatura e testa o bootstrap. A publicação cria uma prerelease, verifica os downloads, atualiza macos-feed e o instalador permanente. A assinatura permanece ad hoc. Não é necessário self-hosted runner. Em caso de falha parcial na publicação, confira a release, o feed e o instalador antes de tentar novamente.
