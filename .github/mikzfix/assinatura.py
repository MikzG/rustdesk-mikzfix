"""mikzfix: Ed25519 signature of latest.json with openssl (no Python packages needed).

  assinar    <chave privada PEM> <latest.json> <latest.json.sig>
      Writes base64 of the 64-byte signature over the exact bytes of latest.json.
  verificar  <latest.json> <latest.json.sig> [chave pública base64]
      Checks it with the public key embedded in the app (CHAVE_PUBLICA_B64) or the one given.
  publica    <chave privada PEM>
      Prints the raw public key in base64 (what the app embeds).

The private key never goes to stdout or a log; the caller keeps it in a 0600 temp file.
"""
import base64
import os
import subprocess
import sys
import tempfile

# Must match CHAVE_PUBLICA_B64 in src/mikzfix_update/manifesto.rs.
CHAVE_PUBLICA_B64 = "VxVcqXr6A2CiQmxtIPpw7aNU9dGqWiMmKAARF285wUQ="
# DER prefix of an Ed25519 SubjectPublicKeyInfo; the 32 key bytes follow it.
SPKI_ED25519 = bytes.fromhex("302a300506032b6570032100")


class Erro(Exception):
    pass


def openssl(*args):
    r = subprocess.run(["openssl", *args], capture_output=True)
    return r.returncode, r.stdout, r.stderr


def assinar(chave_pem, latest, saida):
    with tempfile.TemporaryDirectory() as d:
        binario = os.path.join(d, "sig.bin")
        rc, _, err = openssl("pkeyutl", "-sign", "-inkey", chave_pem, "-rawin", "-in", latest, "-out", binario)
        if rc != 0:
            raise Erro(f"openssl não assinou: {err.decode(errors='replace').strip()[:200]}")
        with open(binario, "rb") as f:
            sig = f.read()
    if len(sig) != 64:
        raise Erro(f"assinatura com {len(sig)} bytes (esperado 64): a chave é Ed25519?")
    with open(saida, "w", encoding="ascii") as f:
        f.write(base64.b64encode(sig).decode() + "\n")


def verificar(latest, sig_txt, chave_b64=CHAVE_PUBLICA_B64):
    try:
        with open(sig_txt, encoding="ascii") as f:
            sig = base64.b64decode(f.read().strip(), validate=True)
        chave = base64.b64decode(chave_b64, validate=True)
    except (ValueError, UnicodeDecodeError) as e:
        raise Erro(f"assinatura ou chave inválida: {e}")
    if len(sig) != 64 or len(chave) != 32:
        raise Erro("assinatura ou chave com tamanho errado")
    with tempfile.TemporaryDirectory() as d:
        pem = os.path.join(d, "pub.pem")
        binario = os.path.join(d, "sig.bin")
        with open(pem, "w", encoding="ascii") as f:
            f.write("-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(SPKI_ED25519 + chave).decode() + "\n-----END PUBLIC KEY-----\n")
        with open(binario, "wb") as f:
            f.write(sig)
        rc, _, _ = openssl("pkeyutl", "-verify", "-pubin", "-inkey", pem, "-rawin", "-in", latest, "-sigfile", binario)
    if rc != 0:
        raise Erro("a assinatura do latest.json não confere com a chave pública")


def publica(chave_pem):
    rc, der, err = openssl("pkey", "-in", chave_pem, "-pubout", "-outform", "DER")
    if rc != 0 or not der.startswith(SPKI_ED25519) or len(der) != len(SPKI_ED25519) + 32:
        raise Erro("não é uma chave Ed25519")
    return base64.b64encode(der[len(SPKI_ED25519):]).decode()


def main(a):
    try:
        if len(a) == 5 and a[1] == "assinar":
            assinar(a[2], a[3], a[4])
            print("latest.json assinado")
        elif len(a) in (4, 5) and a[1] == "verificar":
            verificar(*a[2:])
            print("assinatura confere")
        elif len(a) == 3 and a[1] == "publica":
            print(publica(a[2]))
        else:
            print(__doc__)
            return 2
    except Erro as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
