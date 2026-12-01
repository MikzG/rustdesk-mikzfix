#!/bin/bash
# mikzfix: archive of the production versions, so the site can go back to the previous one.
#
# Every production that reaches mikzfix-remote-producao also gets its own release
# mikzfix-remote-producao-<versão> with the exact same files, latest.json and latest.json.sig
# (bytes identical, so no re-signing is ever needed to restore it).
#
#   arquivar-producao.sh atual <erro|aviso>
#       Archives what mikzfix-remote-producao serves NOW, if that version is not archived yet
#       (used for the productions published before the archive existed, and as a safety net
#       before every publish). Checks the signature and every file before archiving.
#       "aviso": a problem is a warning (the publish goes on); "erro": it fails the job.
#   arquivar-producao.sh pasta <dir>
#       Archives a production that was just published from <dir> (latest.json, .sig, files).
#
# Env: GH_TOKEN, REPO, PRODUCAO (mikzfix-remote-producao).
set -euo pipefail
AQUI=$(cd "$(dirname "$0")" && pwd)
VERSAO_RE='^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}-mf[1-9][0-9]{0,8}$'

cria_arquivo() {  # $1 pasta (latest.json, latest.json.sig, ficheiros), $2 versão
  # NOTE: called from "if ! atual", where set -e does not apply: every step checks itself
  local pasta=$1 v=$2 tag="$PRODUCAO-$2" commit alvo=() ficheiros=()
  commit=$(jq -r '.commit // ""' "$pasta/latest.json")
  # no --target: the GITHUB_TOKEN cannot create a tag on a commit whose workflows differ
  # from the default branch (HTTP 403); the source commit stays recorded in latest.json
  : "$commit"
  python3 "$AQUI/publicar.py" ficheiros "$pasta/latest.json" > "$pasta/.nomes" || return 1
  while IFS= read -r n; do ficheiros+=("$pasta/$n"); done < "$pasta/.nomes"
  [ -f "$pasta/mikzfix-versao.json" ] && ficheiros+=("$pasta/mikzfix-versao.json")
  if gh release view "$tag" -R "$REPO" > /dev/null 2>&1; then
    echo "$tag já existe: só se completam os ficheiros (--clobber)"
  else
    gh release create "$tag" -R "$REPO" ${alvo[@]+"${alvo[@]}"} --latest=false \
      --title "MikzFix Remote $v (arquivo da produção)" \
      --notes "Cópia exata da produção $v (ficheiros, latest.json e latest.json.sig). Serve para o site voltar a esta versão com o publicar-producao (reverter-para = $v). Não é lida pela app nem pelo site." || return 1
  fi
  # the files first, the signed manifest last (an archive without latest.json is never used)
  for f in "${ficheiros[@]}"; do gh release upload "$tag" -R "$REPO" "$f" --clobber || return 1; done
  gh release upload "$tag" -R "$REPO" "$pasta/latest.json.sig" --clobber || return 1
  gh release upload "$tag" -R "$REPO" "$pasta/latest.json" --clobber || return 1
  echo "arquivada: $tag (${#ficheiros[@]} ficheiro(s) + latest.json + latest.json.sig)"
}

atual() {
  local d v
  d=$(mktemp -d)
  if ! gh release view "$PRODUCAO" -R "$REPO" > /dev/null 2>&1; then
    echo "Ainda não há $PRODUCAO: nada a arquivar."; return 0
  fi
  gh release download "$PRODUCAO" -R "$REPO" -p latest.json -p latest.json.sig -D "$d" || { echo "$PRODUCAO sem latest.json ou latest.json.sig"; return 1; }
  v=$(jq -r '.version // ""' "$d/latest.json")
  [[ "$v" =~ $VERSAO_RE ]] || { echo "versão inválida no latest.json da produção: $v"; return 1; }
  if gh release view "$PRODUCAO-$v" -R "$REPO" > /dev/null 2>&1 \
      && gh release download "$PRODUCAO-$v" -R "$REPO" -p latest.json -O "$d/arquivado.json" 2> /dev/null \
      && cmp -s "$d/arquivado.json" "$d/latest.json"; then
    echo "A produção $v já está arquivada em $PRODUCAO-$v."; return 0
  fi
  python3 "$AQUI/publicar.py" ficheiros "$d/latest.json" > "$d/.nomes" || return 1
  while IFS= read -r n; do gh release download "$PRODUCAO" -R "$REPO" -p "$n" -D "$d" || return 1; done < "$d/.nomes"
  gh release download "$PRODUCAO" -R "$REPO" -p mikzfix-versao.json -D "$d" 2> /dev/null || true
  python3 "$AQUI/assinatura.py" verificar "$d/latest.json" "$d/latest.json.sig" || return 1
  python3 "$AQUI/publicar.py" conferir "$d" "$v" - > /dev/null || return 1
  cria_arquivo "$d" "$v" || return 1
}

case "${1:-}" in
  atual)
    if ! atual; then
      if [ "${2:-erro}" = aviso ]; then
        echo "::warning::Não foi possível arquivar a produção atual (o site não poderá voltar a ela). A publicação continua."
        exit 0
      fi
      exit 1
    fi ;;
  pasta)
    [ -d "${2:-}" ] || { echo "uso: $0 pasta <dir>"; exit 2; }
    v=$(jq -r '.version // ""' "$2/latest.json")
    [[ "$v" =~ $VERSAO_RE ]] || { echo "versão inválida: $v"; exit 1; }
    python3 "$AQUI/assinatura.py" verificar "$2/latest.json" "$2/latest.json.sig"
    python3 "$AQUI/publicar.py" conferir "$2" "$v" - > /dev/null
    cria_arquivo "$2" "$v" ;;
  *) echo "uso: $0 atual <erro|aviso> | pasta <dir>"; exit 2 ;;
esac
