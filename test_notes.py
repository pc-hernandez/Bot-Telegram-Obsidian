import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from notes import (
    NoteStore, build_filename, build_note, entities_to_markdown, extract_tags,
    forward_header, merge_tags, neutralize_untrusted, title_words, unique_path,
)

DT = datetime(2026, 11, 27, 14, 5)


class TestFilename(unittest.TestCase):
    def test_basico(self):
        self.assertEqual(build_filename(DT, "Comprar pão e leite amanhã cedo sem falta"),
                         "2026-11-27 1405 - Comprar pão e leite amanhã cedo.md")

    def test_caracteres_invalidos(self):
        name = build_filename(DT, 'Ideia: "app" <x>/y\\z|w? *legal*')
        for ch in '<>:"/\\|?*':
            self.assertNotIn(ch, name[:-3])
        self.assertEqual(name, "2026-11-27 1405 - Ideia app x y z w.md")

    def test_link_vira_dominio(self):
        self.assertEqual(title_words("https://www.youtube.com/watch?v=abc123 ver depois"),
                         "youtube.com ver depois")

    def test_markdown_e_linhas(self):
        self.assertEqual(title_words("\n\n# Título **forte**\nsegunda linha"), "Título forte")

    def test_vazio_e_ponto_final(self):
        self.assertEqual(title_words("   "), "nota")
        self.assertEqual(title_words("***"), "nota")
        self.assertEqual(title_words("fim..."), "fim")

    def test_limite_tamanho(self):
        self.assertLessEqual(len(title_words("a" * 200)), 50)

    def test_sufixo(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "x.md").write_text("")
            (d / "x (2).md").write_text("")
            self.assertEqual(unique_path(d, "x.md").name, "x (3).md")
            self.assertEqual(unique_path(d, "y.md").name, "y.md")
        finally:
            shutil.rmtree(d)


class TestContent(unittest.TestCase):
    def test_nota(self):
        self.assertEqual(build_note(DT, "linha 1\n\n- item **b**"),
                         "---\ncriado: 2026-11-27T14:05\norigem: telegram\ntags: [inbox]\n---\nlinha 1\n\n- item **b**\n")

    def test_tags(self):
        self.assertEqual(extract_tags("#ideia #trabalho/proj texto\nmais"), (["ideia", "trabalho/proj"], "texto\nmais"))
        self.assertEqual(extract_tags("texto com #tag no meio"), ([], "texto com #tag no meio"))
        self.assertEqual(extract_tags("# Título"), ([], "# Título"))
        self.assertEqual(extract_tags("#2024 ano"), ([], "#2024 ano"))
        self.assertEqual(extract_tags("#ideia,"), ([], "#ideia,"))
        self.assertEqual(extract_tags("#ideia\n\nCorpo"), (["ideia"], "Corpo"))
        self.assertIn("tags: [inbox, ideia]", build_note(DT, "x", ["ideia", "inbox"]))

    def test_merge_tags_inline_e_lista(self):
        c = build_note(DT, "x", ["a"])
        self.assertIn("tags: [inbox, a, b]", merge_tags(c, ["b", "a"]))
        obsidian = "---\ncriado: x\ntags:\n  - inbox\n  - a\norigem: telegram\n---\ncorpo\n"
        self.assertEqual(merge_tags(obsidian, ["c"]),
                         "---\ncriado: x\ntags: [inbox, a, c]\norigem: telegram\n---\ncorpo\n")

    def test_entities(self):
        text = "olá 😀 negrito e link"
        ents = [{"type": "bold", "offset": 7, "length": 8},   # 😀 = 2 unidades UTF-16
                {"type": "text_link", "offset": 17, "length": 4, "url": "https://x.com"}]
        self.assertEqual(entities_to_markdown(text, ents), "olá 😀 **negrito** e [link](https://x.com)")

    def test_entities_aninhadas_e_espaco(self):
        text = "abc def"
        ents = [{"type": "bold", "offset": 0, "length": 7}, {"type": "italic", "offset": 4, "length": 3}]
        self.assertEqual(entities_to_markdown(text, ents), "**abc *def***")
        self.assertEqual(entities_to_markdown("ab ", [{"type": "bold", "offset": 0, "length": 3}]), "**ab** ")
        self.assertEqual(entities_to_markdown("x", [{"type": "pre", "offset": 0, "length": 1, "language": "py"}]),
                         "```py\nx\n```")

    def test_neutraliza_codigo_executavel(self):
        txt = "oi\n```dataviewjs\ndv.paragraph(1)\n```\n```python\nif a<b: pass\n```\n~~~js-engine\nx\n~~~"
        out = neutralize_untrusted(txt)
        self.assertIn("```text bloqueado-dataviewjs", out)
        self.assertIn("~~~text bloqueado-js-engine", out)
        self.assertIn("```python\nif a<b: pass\n```", out)  # código comum intacto
        self.assertNotIn("```dataviewjs", out)

    def test_neutraliza_templater_html_inline_e_imagem(self):
        out = neutralize_untrusted('<% tp.system.exit() %> `$= dv.x` <iframe src="x"> <u>ok</u> ![](http://t.co/p.png) ![[nota]]')
        self.assertNotIn("<%", out)
        self.assertNotIn("<iframe", out)
        self.assertNotIn("`$=", out)
        self.assertIn("<u>ok</u>", out)
        self.assertIn("\\![](http://t.co/p.png)", out)
        self.assertIn("\\![[nota]]", out)
        self.assertNotIn("<%", neutralize_untrusted("```\n<% x %>\n```"))

    def test_neutraliza_cerca_fechada_volta_ao_normal(self):
        out = neutralize_untrusted("```\ncode\n```\n<script>")
        self.assertIn("&lt;script>", out)

    def test_forward(self):
        self.assertEqual(forward_header("Canal", "https://t.me/c/1"), "> Encaminhado de [Canal](https://t.me/c/1)")


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.folder = self.dir / "dest"
        self.folder.mkdir()
        self.store = NoteStore(self.folder, self.dir / "estado.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_mesmo_dia_um_arquivo(self):
        f1 = self.store.save(DT, "primeira nota")
        f2 = self.store.save(datetime(2026, 11, 27, 16, 30), "segunda", ["ideia"])
        self.assertEqual(f1, f2)
        self.assertEqual(f1, "2026-11-27 1405 - primeira nota.md")
        content = (self.folder / f1).read_text(encoding="utf-8")
        self.assertEqual(content, "---\ncriado: 2026-11-27T14:05\norigem: telegram\ntags: [inbox, ideia]\n---\n"
                                  "primeira nota\n\n---\n*16:30*\n\nsegunda\n")

    def test_dias_diferentes(self):
        f1 = self.store.save(DT, "hoje")
        f2 = self.store.save(datetime(2026, 11, 28, 9, 0), "amanhã")
        self.assertNotEqual(f1, f2)
        self.assertEqual(len(list(self.folder.glob("*.md"))), 2)

    def test_nome_existente_ganha_sufixo(self):
        (self.folder / "2026-11-27 1405 - teste.md").write_text("de outra pessoa")
        self.assertEqual(self.store.save(DT, "teste"), "2026-11-27 1405 - teste (2).md")
        self.assertEqual((self.folder / "2026-11-27 1405 - teste.md").read_text(), "de outra pessoa")

    def test_arquivo_do_dia_movido_cria_novo(self):
        f1 = self.store.save(DT, "a")
        (self.folder / f1).unlink()
        f2 = self.store.save(datetime(2026, 11, 27, 15, 0), "b")
        self.assertEqual(f2, "2026-11-27 1500 - b.md")

    def test_estado_persistente_e_recentes(self):
        self.store.save(DT, "um")
        self.store.save(DT, "dois")
        store2 = NoteStore(self.folder, self.dir / "estado.json")
        self.assertEqual([r["previa"] for r in store2.recent(5)], ["dois", "um"])
        store2.save(DT, "três")
        self.assertEqual(len(list(self.folder.glob("*.md"))), 1)

    def test_texto_nao_escapa_da_pasta(self):
        name = self.store.save(DT, "..\\..\\Windows\\evil ../../x")
        self.assertTrue((self.folder / name).exists())
        self.assertEqual([p for p in self.dir.rglob("*.md")], [self.folder / name])

    def test_estado_adulterado_e_bloqueado(self):
        self.store.state["dias"]["2026-11-27"] = "..\\fora.md"
        with self.assertRaises(ValueError):
            self.store.save(DT, "x")


if __name__ == "__main__":
    unittest.main()
