"""Tests for publicar.py (python3 .github/mikzfix/test_publicar.py)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publicar as p  # noqa: E402

INICIO = "2026-12-01T10:00:00Z"


def asset(nome, size=10, quando="2026-12-01T10:30:00Z"):
    return {"name": nome, "size": size, "updated_at": quando}


def release_completa(quando="2026-12-01T10:30:00Z"):
    assets = [asset(n, 10 + i, quando) for i, n in enumerate(p.MAPA)]
    assets.append(asset("MikzFix_RemoteDesk_ios_unsigned.ipa", 5, quando))
    assets.append(asset("MikzFix_RemoteDesk_win.exe", 3, "2026-07-01T00:00:00Z"))  # old, other name
    return {"assets": assets}


class Testes(unittest.TestCase):
    def test_versao(self):
        self.assertEqual(p.versao("1.4.9-mf8"), (1, 4, 9, 8))
        self.assertEqual(p.versao("1.4.9"), (1, 4, 9, 0))
        self.assertGreater(p.versao("1.4.9-mf9"), p.versao("1.4.9-mf8"))
        self.assertGreater(p.versao("1.4.10-mf1"), p.versao("1.4.9-mf99"))
        for mau in ["", "1.4", "v1.4.9", "1.4.9-8", "1.4.9-mf", "1.4.9-mfx"]:
            with self.assertRaises(p.Erro):
                p.versao(mau)

    def test_registar_so_os_deste_build(self):
        rel = release_completa()
        rel["assets"].append(asset(p.NOME_VERSAO))
        r = p.registar(rel, "1.4.9", "8", INICIO, "abc123", 99, "mikzfix-remote-v5-test")
        self.assertEqual(r["version"], "1.4.9-mf8")
        nomes = [f["name"] for f in r["ficheiros"]]
        self.assertIn("MikzFix_RemoteDesk.msi", nomes)
        self.assertIn("MikzFix_RemoteDesk_ios_unsigned.ipa", nomes)
        self.assertNotIn("MikzFix_RemoteDesk_win.exe", nomes)  # from July
        self.assertNotIn(p.NOME_VERSAO, nomes)
        with self.assertRaises(p.Erro):
            p.registar(rel, "1.4.9", "0", INICIO, "abc", 1, "t")

    def test_escolher_completo(self):
        rel = release_completa()
        v = p.registar(rel, "1.4.9", "8", INICIO, "abc", 1, "t")
        escolha, avisos = p.escolher(rel, v, False)
        self.assertEqual(len(escolha), 7)
        self.assertEqual(avisos, [])
        destinos = {e["destino"] for e in escolha}
        self.assertIn("MikzFix_RemoteDesk_win.msi", destinos)
        self.assertIn("MikzFix_RemoteDesk_linux.appimage", destinos)

    def test_escolher_recusa_ficheiro_substituido(self):
        rel = release_completa()
        v = p.registar(rel, "1.4.9", "8", INICIO, "abc", 1, "t")
        # a later macOS-only run replaced the Apple Silicon DMG
        for a in rel["assets"]:
            if a["name"] == "MikzFix_RemoteDesk_mac_apple_silicon.dmg":
                a["updated_at"] = "2026-12-01T12:00:00Z"
        with self.assertRaises(p.Erro):
            p.escolher(rel, v, False)
        escolha, avisos = p.escolher(rel, v, True)
        self.assertEqual(len(escolha), 6)
        self.assertEqual(len(avisos), 1)

    def test_escolher_sem_msi_nunca(self):
        rel = release_completa()
        v = p.registar(rel, "1.4.9", "8", INICIO, "abc", 1, "t")
        rel["assets"] = [a for a in rel["assets"] if a["name"] != "MikzFix_RemoteDesk.msi"]
        with self.assertRaises(p.Erro):
            p.escolher(rel, v, True)

    def test_gerar(self):
        rel = release_completa()
        v = p.registar(rel, "1.4.9", "8", INICIO, "abc123def4567890", 1, "mikzfix-remote-v5-test")
        with tempfile.TemporaryDirectory() as d:
            pasta, saida = os.path.join(d, "teste"), os.path.join(d, "saida")
            os.makedirs(pasta)
            escolha = []
            for i, (origem, (destino, chave)) in enumerate(p.MAPA.items()):
                dados = (origem * 3).encode()[: 10 + i]
                dados = dados + b"x" * (10 + i - len(dados))
                with open(os.path.join(pasta, origem), "wb") as f:
                    f.write(dados)
                escolha.append({"origem": origem, "destino": destino, "chave": chave, "size": 10 + i})
            with open(os.path.join(pasta, p.NOME_VERSAO), "w") as f:
                json.dump(v, f)
            latest = p.gerar(escolha, v, pasta, {"version": "1.4.9-mf7"}, saida, "Correções.", "Fixes.", "1.4.9-mf5",
                             agora="2026-12-01T11:00:00Z")
            self.assertEqual(latest["version"], "1.4.9-mf8")
            self.assertEqual(latest["min_supported"], "1.4.9-mf5")
            msi = latest["platforms"]["windows-x86_64-msi"]
            with open(os.path.join(saida, "MikzFix_RemoteDesk_win.msi"), "rb") as f:
                h = hashlib.sha256(f.read()).hexdigest()
            self.assertEqual(msi["sha256"], h)
            self.assertEqual(msi["url"], f"{p.PREFIXO}MikzFix_RemoteDesk_win.msi?v={h[:12]}")
            self.assertEqual(len(latest["platforms"]), 7)
            for f in ["latest.json", "notas.md", p.NOME_VERSAO]:
                self.assertTrue(os.path.exists(os.path.join(saida, f)), f)
            with open(os.path.join(saida, "latest.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f), latest)
            # never the same or an older version than production
            for atual in ["1.4.9-mf8", "1.4.9-mf9", "1.5.0-mf1"]:
                with self.assertRaises(p.Erro):
                    p.gerar(escolha, v, pasta, {"version": atual}, os.path.join(d, "x"))
            # minimum above the version
            with self.assertRaises(p.Erro):
                p.gerar(escolha, v, pasta, None, os.path.join(d, "y"), minima="1.4.9-mf9")
            # a file that does not have the size the release said
            with open(os.path.join(pasta, "MikzFix_RemoteDesk.msi"), "ab") as f:
                f.write(b"!")
            with self.assertRaises(p.Erro):
                p.gerar(escolha, v, pasta, None, os.path.join(d, "z"))


class Assinatura(unittest.TestCase):
    """latest.json signing with a THROWAWAY key made here (never the real one)."""

    def test_assinar_e_verificar(self):
        import subprocess
        import assinatura as a
        with tempfile.TemporaryDirectory() as d:
            chave = os.path.join(d, "teste.pem")
            outra = os.path.join(d, "outra.pem")
            for k in (chave, outra):
                subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", k], check=True, capture_output=True)
            pub = a.publica(chave)
            latest = os.path.join(d, "latest.json")
            sig = os.path.join(d, "latest.json.sig")
            with open(latest, "w") as f:
                f.write('{"schema":1,"app":"mikzfix-remote","version":"1.4.9-mf8"}\n')
            a.assinar(chave, latest, sig)
            a.verificar(latest, sig, pub)
            # tampered byte
            with open(latest, "r+") as f:
                f.seek(40)
                f.write("X")
            with self.assertRaises(a.Erro):
                a.verificar(latest, sig, pub)
            # other key, and the production key does not accept a test signature
            a.assinar(chave, latest, sig)
            with self.assertRaises(a.Erro):
                a.verificar(latest, sig, a.publica(outra))
            with self.assertRaises(a.Erro):
                a.verificar(latest, sig)
            # garbage signature
            with open(sig, "w") as f:
                f.write("lixo")
            with self.assertRaises(a.Erro):
                a.verificar(latest, sig, pub)


if __name__ == "__main__":
    unittest.main()
