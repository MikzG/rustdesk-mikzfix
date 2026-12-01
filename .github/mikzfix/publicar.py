"""mikzfix: helpers for the test builds and the promotion to production (no rebuild).

Subcommands (all inputs are files or plain arguments, nothing is fetched here):

  registar  <release.json> <base> <build> <run_created_at> <commit> <run_id> <tag>
      Prints mikzfix-versao.json: which files of the test prerelease were produced by this
      run (updated_at >= run creation). Run by playground.yml after a full, successful build.

  escolher  <release.json> <mikzfix-versao.json> <permitir_parcial: true|false>
      Prints the list of files to promote. Refuses a file that is in the release but was not
      produced by the recorded run (a later partial build replaced it), unless partial
      publishing was allowed, in which case that platform is left out.

  gerar     <escolha.json> <mikzfix-versao.json> <dir com os ficheiros> <latest.json atual ou ->
            <pasta de saída>
      Hashes the files, copies them with the stable site names and writes latest.json (the
      manifest the app reads from https://mikzfix.tech/downloads/mikzfix-remote/latest.json)
      and notas.md. Refuses a version that is not newer than the current production one, nor
      than the highest version ever published (MAIOR_PUBLICADA, from the archive): after a
      rollback, the bad version (or an older one) can never be published again.
      Notes and the minimum version come from the environment (NOTAS_PT, NOTAS_EN, MINIMA).

  maior     <ficheiro com uma tag por linha>
      Prints the highest version among the archive tags mikzfix-remote-producao-<versão>
      (empty when there is none).

  ficheiros <latest.json>
      Prints the stable file names a latest.json points to (one per line).

  conferir  <pasta> <versão esperada ou -> <latest.json da produção atual ou ->
      Checks an archived production (latest.json + files in <pasta>): the version is the
      expected one, every file named in latest.json is there with its size and sha256. With
      the current production given, the archived version must be OLDER (rollback only; the
      "must be newer" rule stays for normal publishes). Prints the file names. The signature
      is checked separately (assinatura.py verificar).
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sys

APP = "mikzfix-remote"
PREFIXO = "https://mikzfix.tech/downloads/mikzfix-remote/"
VERSAO_RE = re.compile(r"^(\d{1,9})\.(\d{1,9})\.(\d{1,9})(?:-mf(\d{1,9}))?$")

# release asset (test prerelease) -> (stable name on the site, manifest key)
MAPA = {
    "MikzFix_RemoteDesk.msi": ("MikzFix_RemoteDesk_win.msi", "windows-x86_64-msi"),
    "MikzFix_RemoteDesk.exe": ("MikzFix_RemoteDesk_win.exe", "windows-x86_64-exe"),
    "MikzFix_RemoteDesk_mac_apple_silicon.dmg": ("MikzFix_RemoteDesk_mac_apple_silicon.dmg", "macos-aarch64"),
    "MikzFix_RemoteDesk_mac_intel.dmg": ("MikzFix_RemoteDesk_mac_intel.dmg", "macos-x86_64"),
    "MikzFix_RemoteDesk.deb": ("MikzFix_RemoteDesk_linux.deb", "linux-x86_64-deb"),
    "MikzFix_RemoteDesk.AppImage": ("MikzFix_RemoteDesk_linux.appimage", "linux-x86_64-appimage"),
    "MikzFix_RemoteDesk.apk": ("MikzFix_RemoteDesk_android.apk", "android-universal"),
}
# Even a partial publication must carry the Windows installer (most customers).
OBRIGATORIO = "MikzFix_RemoteDesk.msi"
NOME_VERSAO = "mikzfix-versao.json"


class Erro(Exception):
    pass


def versao(s):
    m = VERSAO_RE.match((s or "").strip())
    if not m:
        raise Erro(f"versão inválida: {s!r}")
    return tuple(int(x) if x else 0 for x in m.groups())


def texto_versao(t):
    base = f"{t[0]}.{t[1]}.{t[2]}"
    return f"{base}-mf{t[3]}" if t[3] else base


def ler(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def registar(release, base, build, inicio, commit, run_id, tag):
    b = int(build)
    if b <= 0:
        raise Erro("número de build inválido")
    v = versao(f"{base}-mf{b}")
    ficheiros = [
        {"name": a["name"], "size": a["size"], "updated_at": a["updated_at"]}
        for a in release.get("assets", [])
        if a["name"] != NOME_VERSAO and a.get("updated_at", "") >= inicio
    ]
    return {
        "schema": 1,
        "app": APP,
        "version": texto_versao(v),
        "build": b,
        "commit": commit,
        "run_id": str(run_id),
        "tag": tag,
        "run_created_at": inicio,
        "ficheiros": sorted(ficheiros, key=lambda f: f["name"]),
    }


def escolher(release, versao_json, parcial):
    if versao_json.get("app") != APP:
        raise Erro(f"{NOME_VERSAO} não é do {APP}")
    versao(versao_json.get("version"))
    feitos = {f["name"]: f for f in versao_json.get("ficheiros", [])}
    atuais = {a["name"]: a for a in release.get("assets", [])}
    escolha, avisos = [], []
    for origem, (destino, chave) in MAPA.items():
        a, f = atuais.get(origem), feitos.get(origem)
        problema = None
        if a is None:
            problema = f"{origem} não está na prerelease"
        elif f is None:
            problema = f"{origem} não foi feito pelo build {versao_json.get('build')}"
        elif (a["size"], a["updated_at"]) != (f["size"], f["updated_at"]):
            problema = f"{origem} foi substituído depois do build {versao_json.get('build')} (outro build parcial?)"
        if problema:
            if not parcial or origem == OBRIGATORIO:
                raise Erro(problema)
            avisos.append(problema + ": fica de fora")
            continue
        escolha.append({"origem": origem, "destino": destino, "chave": chave, "size": a["size"]})
    return escolha, avisos


def sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


PREFIXO_ARQUIVO = "mikzfix-remote-producao-"
NOME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def maior_arquivada(tags):
    """The highest version among archive tags (mikzfix-remote-producao-<versão>), or None."""
    melhor = None
    for t in tags:
        t = t.strip()
        if not t.startswith(PREFIXO_ARQUIVO):
            continue
        try:
            v = versao(t[len(PREFIXO_ARQUIVO):])
        except Erro:
            continue
        if v[3] > 0 and (melhor is None or v > melhor):
            melhor = v
    return melhor


def ficheiros_do_latest(latest):
    """{stable name: (sha256, size)} from a latest.json, with the same rules as the site sync."""
    plats = latest.get("platforms") if isinstance(latest, dict) else None
    if not isinstance(plats, dict) or not plats:
        raise Erro("latest.json sem plataformas")
    out = {}
    for chave, e in plats.items():
        url = e.get("url") if isinstance(e, dict) else None
        if not isinstance(url, str) or not url.startswith(PREFIXO):
            raise Erro(f"{chave}: endereço fora de {PREFIXO}")
        nome = url[len(PREFIXO):].split("?")[0]
        if not NOME_RE.match(nome) or nome not in {d for d, _ in MAPA.values()}:
            raise Erro(f"{chave}: ficheiro {nome!r} não é um dos nomes do site")
        sha, size = e.get("sha256"), e.get("size")
        if not isinstance(sha, str) or not re.match(r"^[0-9a-f]{64}$", sha) or not isinstance(size, int) or size <= 0:
            raise Erro(f"{chave}: sha256 ou tamanho inválido")
        if nome in out:
            raise Erro(f"{nome} aparece duas vezes")
        out[nome] = (sha, size)
    return out


def conferir(pasta, esperada, atual):
    """Checks an archived production before a rollback. Returns the file names (plus latest.json)."""
    latest = ler(os.path.join(pasta, "latest.json"))
    if latest.get("app") != APP:
        raise Erro("o latest.json do arquivo não é do mikzfix-remote")
    v = versao(latest.get("version"))
    if esperada and v != versao(esperada):
        raise Erro(f"o arquivo tem a versão {texto_versao(v)}, pedida {esperada}")
    if atual is not None:
        a = versao(atual.get("version"))
        if v >= a:
            raise Erro(f"{texto_versao(v)} não é mais antiga do que a produção atual ({texto_versao(a)}): "
                       "para subir de versão usa a publicação normal")
    nomes = []
    for nome, (sha, size) in sorted(ficheiros_do_latest(latest).items()):
        f = os.path.join(pasta, nome)
        if not os.path.isfile(f):
            raise Erro(f"{nome} está no latest.json mas não no arquivo")
        if os.path.getsize(f) != size or sha256(f) != sha:
            raise Erro(f"{nome}: tamanho ou sha256 diferente do latest.json")
        nomes.append(nome)
    if not os.path.isfile(os.path.join(pasta, "latest.json.sig")):
        raise Erro("o arquivo não tem latest.json.sig")
    return nomes


def gerar(escolha, versao_json, pasta, atual, saida, notas_pt="", notas_en="", minima="", agora=None, maior=""):
    nova = versao(versao_json["version"])
    if nova[3] <= 0:
        raise Erro("a versão de produção tem de ter número de build")
    if atual is not None:
        anterior = versao(atual.get("version"))
        if nova <= anterior:
            raise Erro(f"{texto_versao(nova)} não é mais recente do que a produção atual ({texto_versao(anterior)})")
    if maior.strip():
        m = versao(maior)
        if nova <= m:
            raise Erro(f"{texto_versao(nova)} não é mais recente do que a maior versão já publicada ({texto_versao(m)}): "
                       "os PCs que já a têm nunca descem, por isso a correção tem de ter um número maior")
    if minima.strip():
        m = versao(minima)
        if m > nova:
            raise Erro("a versão mínima é maior do que a versão publicada")
        minima = texto_versao(m)
    else:
        minima = ""
    os.makedirs(saida, exist_ok=True)
    plataformas = {}
    for e in escolha:
        src = os.path.join(pasta, e["origem"])
        tam = os.path.getsize(src)
        if tam != e["size"] or tam <= 0:
            raise Erro(f"{e['origem']}: {tam} bytes descarregados, a release diz {e['size']}")
        h = sha256(src)
        shutil.copyfile(src, os.path.join(saida, e["destino"]))
        if sha256(os.path.join(saida, e["destino"])) != h:
            raise Erro(f"{e['destino']}: a cópia não bate")
        plataformas[e["chave"]] = {"url": f"{PREFIXO}{e['destino']}?v={h[:12]}", "sha256": h, "size": tam}
    if not plataformas:
        raise Erro("nenhum ficheiro para publicar")
    agora = agora or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    latest = {
        "schema": 1,
        "app": APP,
        "version": texto_versao(nova),
        "build": nova[3],
        "published_at": agora,
        "source_tag": versao_json.get("tag", ""),
        "commit": versao_json.get("commit", ""),
        "min_supported": minima,
        "notes": {"pt": notas_pt.strip(), "en": notas_en.strip()},
        "platforms": plataformas,
    }
    with open(os.path.join(saida, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if os.path.exists(os.path.join(pasta, NOME_VERSAO)):
        shutil.copyfile(os.path.join(pasta, NOME_VERSAO), os.path.join(saida, NOME_VERSAO))
    linhas = [
        f"Versão de produção **{texto_versao(nova)}**, promovida de `{latest['source_tag']}` (commit `{latest['commit'][:12]}`), {agora}.",
        "",
        "Os PCs com o MikzFix Remote instalado atualizam-se sozinhos a partir de https://mikzfix.tech/downloads/mikzfix-remote/latest.json.",
        "",
    ]
    if latest["notes"]["pt"]:
        linhas += [latest["notes"]["pt"], ""]
    linhas += ["| Plataforma | Ficheiro | Tamanho | sha256 |", "|---|---|---|---|"]
    for chave, p in sorted(plataformas.items()):
        nome = p["url"][len(PREFIXO):].split("?")[0]
        linhas.append(f"| {chave} | {nome} | {p['size']} | `{p['sha256']}` |")
    with open(os.path.join(saida, "notas.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")
    return latest


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        if cmd == "registar" and len(argv) == 9:
            r = registar(ler(argv[2]), argv[3], argv[4], argv[5], argv[6], argv[7], argv[8])
            print(json.dumps(r, ensure_ascii=False, indent=2))
        elif cmd == "escolher" and len(argv) == 5:
            escolha, avisos = escolher(ler(argv[2]), ler(argv[3]), argv[4] == "true")
            for a in avisos:
                print(f"AVISO: {a}", file=sys.stderr)
            print(json.dumps(escolha, ensure_ascii=False, indent=2))
        elif cmd == "gerar" and len(argv) == 7:
            atual = None if argv[5] == "-" or not os.path.exists(argv[5]) else ler(argv[5])
            r = gerar(ler(argv[2]), ler(argv[3]), argv[4], atual, argv[6],
                      os.environ.get("NOTAS_PT", ""), os.environ.get("NOTAS_EN", ""), os.environ.get("MINIMA", ""),
                      maior=os.environ.get("MAIOR_PUBLICADA", ""))
            print(json.dumps(r, ensure_ascii=False, indent=2))
        elif cmd == "maior" and len(argv) == 3:
            with open(argv[2], encoding="utf-8") as f:
                m = maior_arquivada(f.read().splitlines())
            print(texto_versao(m) if m else "")
        elif cmd == "ficheiros" and len(argv) == 3:
            for nome in sorted(ficheiros_do_latest(ler(argv[2]))):
                print(nome)
        elif cmd == "conferir" and len(argv) == 5:
            atual = None if argv[4] == "-" or not os.path.exists(argv[4]) else ler(argv[4])
            for nome in conferir(argv[2], "" if argv[3] == "-" else argv[3], atual):
                print(nome)
        else:
            print(__doc__)
            return 2
    except Erro as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
