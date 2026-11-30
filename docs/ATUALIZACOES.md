# MikzFix Remote: atualizações automáticas (fase 5)

Os PCs dos clientes só recebem uma versão quando o Miguel a aprova para produção. Builds de teste nunca chegam aos clientes.

## Versão

`<base>-mf<N>`, por exemplo `1.4.9-mf8`.

- `<base>` é a versão do RustDesk em que o fork assenta (`version` do `Cargo.toml`, `crate::VERSION`). Não muda com os nossos builds, por isso o protocolo com os outros clientes não muda.
- `N` é o número da corrida do GitHub Actions do build (`github.run_number` do workflow `playground`), passado como `MIKZFIX_BUILD` na compilação. Só cresce. Um build local sem `MIKZFIX_BUILD` é `N = 0`: mostra que há versão nova mas nunca se instala sozinho.
- Onde aparece: no binário (todas as plataformas, é o que o atualizador compara), em "Sobre" na app, no `ProductVersion` do MSI (`1.4.9.N`, visível em Aplicações e funcionalidades) e no `latest.json`. O pacote macOS, Linux e Android mantém `1.4.9` e o `versionCode` do Android não mexe (baixá-lo partia as instalações).
- Comparação: (major, minor, patch, N). Uma versão igual ou mais antiga nunca é oferecida.

## Caminho de uma versão

1. **Build de teste**: `playground` (workflow_dispatch, ramo `mikzfix-remote-v2`, tag `mikzfix-remote-vX-test`). No fim de uma corrida completa, o job `registar-versao` põe `mikzfix-versao.json` na prerelease: versão, commit, e os ficheiros que esta corrida produziu (nome, tamanho, `updated_at`). O `playground` recusa as tags `nightly` e `mikzfix-remote-producao`.
2. **Teste**: o Miguel instala os ficheiros da prerelease nas máquinas dele. Antes de aprovar, abrir **Sobre** em cada plataforma e confirmar que a versão é `1.4.9-mf<N>` com o mesmo N do `build` em `mikzfix-versao.json` da prerelease. No Windows o CI já o confirma: o passo "Check the MikzFix version in the binary" corre `rustdesk.exe --mikzfix-version` e falha o job se não der `1.4.9-mf<MIKZFIX_BUILD>`.
3. **Aprovar**: Actions > `publicar-producao` > `tag-teste` = a tag aprovada (notas pt/en opcionais). Não compila nada: confere que cada ficheiro é do build registado (um build parcial depois, por exemplo só Mac, é apanhado), calcula sha256, gera `latest.json` e põe tudo na release `mikzfix-remote-producao` (ficheiros primeiro, `latest.json` no fim). Recusa uma versão que não seja mais recente do que a produção atual. O MSI do Windows é sempre obrigatório; com `permitir-parcial` as outras plataformas em falta ficam como estão no site.
4. **Site**: o cron do servidor (`/home/ubuntu/scripts/sync-mikzfix-remote-builds.sh`, de 15 em 15 min) lê essa release, valida o `latest.json`, descarrega só os ficheiros que mudaram, confere tamanho e sha256 de cada um e só então troca os ficheiros em `mikzfix.tech/downloads/mikzfix-remote/` (nomes estáveis), com o `latest.json` por último.
5. **Clientes**: a app pede `https://mikzfix.tech/downloads/mikzfix-remote/latest.json` ao arrancar (1 a 11 min depois) e a cada 12 h mais até 1 h ao acaso.

### Cuidados com o número do build

- N é o `run_number` do workflow `playground`. Só cresce enquanto o ficheiro se chamar `playground.yml`: se for renomeado ou apagado e criado de novo, a contagem recomeça em 1 e os builds novos ficam "mais antigos" do que a produção (o atualizador nunca desce, por isso os PCs deixam de atualizar). Nesse caso somar um valor fixo a N no `flutter-build.yml` (`MIKZFIX_BUILD`) acima da última produção.
- Repetir jobs falhados (re-run) mantém o mesmo N; uma corrida nova à mesma tag tem N novo e o `registar-versao` dela substitui o registo. O `playground` tem `concurrency` por tag, por isso duas corridas à mesma tag não se misturam (a segunda espera).
- Outros workflows que chamam o `flutter-build.yml` (nightly, tag) têm a sua própria contagem: os binários deles não servem para produção.

## O que a app faz com uma versão nova

| Plataforma | O quê |
|---|---|
| Windows instalado com o MSI | O serviço descarrega o MSI, confere tamanho e sha256, espera que não haja nenhuma sessão e corre `msiexec /i ... /qn` sem propriedades `MIKZFIX_*`: o acesso sem PIN, o arranque com o computador e o serviço ficam como estavam (MSI v5+). |
| Windows instalado pelo botão "Instalar" do portátil (sem MSI) | Só o cartão na janela com "Descarregar" (abre o site). |
| macOS com o serviço instalado | O serviço (root) descarrega o DMG para uma pasta privada, confere tamanho e sha256, e usa a atualização silenciosa que já existia (confere também `CFBundleShortVersionString = 1.4.9`). |
| Linux, Android, macOS sem serviço | Só o aviso (cartão no ambiente de trabalho, barra no Android) com ligação a `mikzfix.tech/remote`. |

**Tentativas**: o serviço guarda `{versao, tentativas, quando}` ao lado do marcador (Windows: `atualizacao-tentativas.json` na pasta de instalação; macOS: `/var/root/.mikzfix-remote-tentativas.json`). Cada tentativa de uma versão (download e instalação) conta uma; ao fim de 3 tentativas falhadas da mesma versão deixa de a tentar (uma linha no log a cada verificação) até sair uma versão mais recente.

**Windows depois da atualização**: o MSI corre com `LAUNCH_TRAY_APP=N`, por isso o serviço (acesso remoto) volta logo, mas o ícone da bandeja só volta no próximo início de sessão ou quando o cliente abrir a app. O texto da janela diz isso.

Na janela (desktop) aparece um cartão: "Atualização disponível" (diz que se instala sozinha só quando este PC instala sozinho e o manifesto tem um ficheiro para a plataforma dele; senão mostra "Descarregar") e "A instalar a atualização" enquanto o serviço instala. Componentes próprios, sem diálogos do sistema.

Regras (em `src/mikzfix_update/manifesto.rs`, com testes): assinatura Ed25519 do manifesto obrigatória; só `https://mikzfix.tech/downloads/mikzfix-remote/<ficheiro>` com `?v=<hex>` opcional (sem utilizador, porta, outra pasta, outro host ou caracteres codificados), sem redirecionamentos para fora, manifesto até 64 KB, ficheiros até 1 GB, sha256 obrigatório e conferido antes de correr qualquer coisa, nunca uma descida de versão, nunca a partir de um build local.

**Por omissão ligadas**: `allow-auto-update` passa a `Y` por omissão no nosso build. O cliente pode desligar (opção `allow-auto-update=N`).

## Assinatura do manifesto (Ed25519)

- O `publicar-producao` assina os bytes exatos do `latest.json` com a chave privada Ed25519 (segredo do GitHub Actions `MIKZFIX_UPDATE_SIGNING_KEY` em MikzG/rustdesk-mikzfix, PKCS#8 PEM) e publica `latest.json.sig` (base64 dos 64 bytes) antes do `latest.json`. Sem o segredo o job falha. A assinatura é conferida no próprio job com a chave pública da app (`.github/mikzfix/assinatura.py`, openssl).
- A app traz a chave pública (`CHAVE_PUBLICA_B64` em `src/mikzfix_update/manifesto.rs`, `VxVcqXr6A2CiQmxtIPpw7aNU9dGqWiMmKAARF285wUQ=`). Descarrega `latest.json.sig` (até 512 bytes) e `latest.json` de mikzfix.tech e só lê o manifesto se a assinatura conferir (libsodium, já no projeto); qualquer falha é "sem atualização" com uma linha no log.
- O sync do site também confere a assinatura (python3-cryptography) e não publica um `latest.json` sem assinatura válida; escreve o `.sig` antes do `latest.json`.
- Cópia de segurança da chave privada: `/mnt/MikzNAS/backups/keys/mikzfix-remote/`. Mudar de chave = gerar uma nova, pôr a pública em `CHAVE_PUBLICA_B64` (e em `assinatura.py` e no sync do site), fazer um build e instalá-lo nos PCs pelo caminho antigo ainda assinado com a chave antiga, e só depois trocar o segredo. Os PCs com a chave antiga deixam de aceitar manifestos assinados com a nova.

## latest.json

```json
{
  "schema": 1,
  "app": "mikzfix-remote",
  "version": "1.4.9-mf8",
  "build": 8,
  "published_at": "2026-12-01T10:00:00Z",
  "source_tag": "mikzfix-remote-v5-test",
  "commit": "0123abcd...",
  "min_supported": "",
  "notes": {"pt": "...", "en": "..."},
  "platforms": {
    "windows-x86_64-msi": {"url": "https://mikzfix.tech/downloads/mikzfix-remote/MikzFix_RemoteDesk_win.msi?v=<12 hex do sha256>", "sha256": "...", "size": 25723813},
    "windows-x86_64-exe": {...}, "macos-aarch64": {...}, "macos-x86_64": {...},
    "linux-x86_64-deb": {...}, "linux-x86_64-appimage": {...}, "android-universal": {...}
  }
}
```

O `?v=` muda a cada versão, por isso a cache do Cloudflare (que guarda `.dmg`, `.exe` e `.apk` 4 h) nunca serve à app um ficheiro antigo.

## Testes

- `src/mikzfix_update/manifesto.rs`: versões, manifesto, lista de endereços, chaves por plataforma, sha256 e tamanho, marcador "a instalar". O crate precisa do vcpkg; fora do CI correm com um crate pequeno que inclui o ficheiro (`fase5/testes/manifesto` no Mac do Miguel).
- `.github/mikzfix/test_publicar.py`: registo do build, escolha dos ficheiros, geração do `latest.json` (corre também no início do `publicar-producao`).

## Nota sobre o `publicar-producao`

O GitHub só deixa correr à mão (`workflow_dispatch`) workflows que existam no ramo por omissão (`master`). O ficheiro tem de estar também no `master` (basta esse ficheiro); ao correr, escolhe-se o ramo `mikzfix-remote-v2`.
