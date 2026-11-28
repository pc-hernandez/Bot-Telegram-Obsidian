"""Lógica pura das notas: nome do arquivo, conteúdo, tags e gravação.

Sem dependência do Telegram, para poder ser testada isoladamente.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
URL_RE = re.compile(r"https?://\S+")
LEADING_TAG_RE = re.compile(r"#([\w][\w/-]*)(?=\s|$)")
MD_SYMBOLS = re.compile(r"[*_`~#>\[\]()!|]")

MAX_WORDS = 6
MAX_TITLE_CHARS = 50
BASE_TAG = "inbox"


# ---------------------------------------------------------------- tags

def extract_tags(text: str) -> tuple[list[str], str]:
    """Remove #tags do início da mensagem e devolve (tags, corpo)."""
    tags: list[str] = []
    rest = text.lstrip()
    while rest.startswith("#"):
        m = LEADING_TAG_RE.match(rest)
        if not m or m.group(1).isdigit():  # Obsidian não aceita tag só numérica
            break
        if m.group(1) not in tags:
            tags.append(m.group(1))
        rest = rest[m.end():].lstrip()
    if not tags:
        return [], text.strip("\n")
    return tags, rest.rstrip()


# ---------------------------------------------------------------- nome do arquivo

def _url_to_domain(match: re.Match) -> str:
    host = urlparse(match.group(0)).netloc
    return host[4:] if host.startswith("www.") else host


def title_words(text: str) -> str:
    """Primeiras palavras da nota, seguras para nome de arquivo no Windows."""
    line = next((ln for ln in text.splitlines() if ln.strip()), "")
    line = URL_RE.sub(_url_to_domain, line)
    line = MD_SYMBOLS.sub(" ", line)
    line = INVALID_CHARS.sub(" ", line)
    words = line.split()[:MAX_WORDS]
    title = " ".join(words)[:MAX_TITLE_CHARS]
    title = title.rstrip(". ")  # Windows não aceita nome terminando em ponto/espaço
    return title or "nota"


def build_filename(dt: datetime, text: str) -> str:
    return f"{dt:%Y-%m-%d %H%M} - {title_words(text)}.md"


def unique_path(folder: Path, filename: str) -> Path:
    path = folder / filename
    n = 2
    while path.exists():
        path = folder / f"{Path(filename).stem} ({n}).md"
        n += 1
    return path


# ---------------------------------------------------------------- conteúdo

def _tags_line(tags: list[str]) -> str:
    return "tags: [" + ", ".join(tags) + "]"


def build_note(dt: datetime, body: str, tags: list[str] | None = None) -> str:
    all_tags = [BASE_TAG] + [t for t in (tags or []) if t != BASE_TAG]
    return (
        "---\n"
        f"criado: {dt:%Y-%m-%dT%H:%M}\n"
        "origem: telegram\n"
        f"{_tags_line(all_tags)}\n"
        "---\n"
        f"{body}\n"
    )


def append_entry(content: str, dt: datetime, body: str) -> str:
    """Acrescenta uma nova mensagem ao arquivo do dia, separada por linha + horário."""
    return content.rstrip("\n") + f"\n\n---\n*{dt:%H:%M}*\n\n{body}\n"


def merge_tags(content: str, new_tags: list[str]) -> str:
    """Junta novas tags ao frontmatter (aceita formato inline ou lista do Obsidian)."""
    if not new_tags or not content.startswith("---\n"):
        return content
    end = content.find("\n---\n", 4)
    if end == -1:
        return content
    fm_lines = content[4:end].split("\n")
    rest = content[end:]

    tags: list[str] = []
    out: list[str] = []
    i = 0
    tags_index = None
    while i < len(fm_lines):
        line = fm_lines[i]
        if line.startswith("tags:"):
            tags_index = len(out)
            value = line[5:].strip()
            if value.startswith("["):
                tags += [t.strip().strip("'\"") for t in value.strip("[]").split(",") if t.strip()]
            elif value:
                tags.append(value)
            i += 1
            while i < len(fm_lines) and fm_lines[i].lstrip().startswith("- "):
                tags.append(fm_lines[i].lstrip()[2:].strip().strip("'\""))
                i += 1
            out.append("")  # placeholder
            continue
        out.append(line)
        i += 1

    for t in new_tags:
        if t not in tags:
            tags.append(t)
    if tags_index is None:
        out.append(_tags_line(tags))
    else:
        out[tags_index] = _tags_line(tags)
    return "---\n" + "\n".join(out) + rest


# ---------------------------------------------------------------- formatação do Telegram

_MARKERS = {
    "bold": ("**", "**"),
    "italic": ("*", "*"),
    "underline": ("<u>", "</u>"),
    "strikethrough": ("~~", "~~"),
    "code": ("`", "`"),
}


def entities_to_markdown(text: str, entities: list[dict] | None) -> str:
    """Converte a formatação do Telegram (entities, em unidades UTF-16) para Markdown.

    entities: [{"type", "offset", "length", "url"?, "language"?}, ...]
    """
    if not text or not entities:
        return text or ""
    data = text.encode("utf-16-le")
    total = len(data) // 2
    inserts: list[tuple[int, int, int, str]] = []  # (pos, 0=fecha/1=abre, ordem, marcador)

    for e in entities:
        etype = e["type"]
        start, end = e["offset"], e["offset"] + e["length"]
        if etype == "pre":
            lang = e.get("language") or ""
            opening, closing = f"```{lang}\n", "\n```"
        elif etype == "text_link":
            opening, closing = "[", f"]({e.get('url', '')})"
        elif etype in _MARKERS:
            opening, closing = _MARKERS[etype]
        else:
            continue
        if etype not in ("pre", "code"):
            # Markdown quebra com espaço colado no marcador ("** texto **")
            seg = data[start * 2:end * 2].decode("utf-16-le", errors="ignore")
            start += len(seg) - len(seg.lstrip())
            end -= len(seg) - len(seg.rstrip())
            if end <= start:
                continue
        start, end = max(0, start), min(total, end)
        inserts.append((start, 1, -end, opening))
        inserts.append((end, 0, -start, closing))

    inserts.sort(key=lambda x: (x[0], x[1], x[2]))
    out: list[str] = []
    pos = 0
    for ipos, _, _, marker in inserts:
        if ipos > pos:
            out.append(data[pos * 2:ipos * 2].decode("utf-16-le", errors="ignore"))
            pos = ipos
        out.append(marker)
    out.append(data[pos * 2:].decode("utf-16-le", errors="ignore"))
    return "".join(out)


# ---------------------------------------------------------------- conteúdo de terceiros

FENCE_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[ \t]*([^\s`]*)(.*)$")
# Linguagens de bloco que plugins do Obsidian executam (Dataview JS, JS Engine, Templater, Buttons...)
EXEC_LANG_RE = re.compile(r"dataview|js|javascript|templater|run|button|exec|eval|script", re.I)
HTML_TAG_RE = re.compile(r"<(?!/?u>)(?=[A-Za-z/!?%])")  # mantém só <u> (sublinhado)
ZWSP = "​"


def neutralize_untrusted(text: str) -> str:
    """Desarma conteúdo encaminhado de terceiros antes de entrar no vault.

    - blocos ```dataviewjs / js / templater... viram blocos de texto comum
    - `$= ...` (JavaScript inline do Dataview) não roda
    - <% ... %> (Templater) não roda
    - HTML (<iframe>, <script>...) aparece como texto
    - ![](url) não carrega imagem remota (evita rastreamento ao abrir a nota)
    """
    out: list[str] = []
    in_fence: str | None = None
    for line in text.split("\n"):
        m = FENCE_RE.match(line)
        if in_fence is None and m:
            indent, fence, lang, rest = m.groups()
            if lang and EXEC_LANG_RE.search(lang):
                line = f"{indent}{fence}text bloqueado-{lang}{rest}"
            in_fence = fence
        elif in_fence is not None:
            if m and m.group(2).startswith(in_fence) and not m.group(3):
                in_fence = None
            line = line.replace("<%", "<" + ZWSP + "%")
        else:
            line = HTML_TAG_RE.sub("&lt;", line)
            line = line.replace("`$=", "`" + ZWSP + "$=")
            line = line.replace("![", "\\![")
        out.append(line)
    return "\n".join(out)


def forward_header(origin: str, link: str | None = None) -> str:
    if link:
        return f"> Encaminhado de [{origin}]({link})"
    return f"> Encaminhado de **{origin}**"


# ---------------------------------------------------------------- gravação

class NoteStore:
    """Grava as notas: um arquivo por dia, dentro da pasta de destino."""

    def __init__(self, folder: Path, state_file: Path):
        self.folder = Path(folder).resolve()
        self.state_file = Path(state_file)
        self.state = self._load_state()

    def _load_state(self) -> dict:
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            state = {}
        state.setdefault("dias", {})
        state.setdefault("recentes", [])
        return state

    def _save_state(self) -> None:
        dias = self.state["dias"]
        for old in sorted(dias)[:-14]:  # guarda só as últimas 2 semanas
            del dias[old]
        self.state["recentes"] = self.state["recentes"][-20:]
        self.state_file.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")

    def _inside(self, path: Path) -> Path:
        resolved = path.resolve()
        if resolved.parent != self.folder:
            raise ValueError(f"caminho fora da pasta de destino: {path}")
        return resolved

    def save(self, dt: datetime, body: str, tags: list[str] | None = None,
             title_text: str | None = None) -> str:
        """Salva a mensagem e devolve o nome do arquivo usado."""
        if not self.folder.is_dir():
            raise FileNotFoundError(f"pasta de destino não existe: {self.folder}")
        day = dt.date().isoformat()
        filename = self.state["dias"].get(day)
        path = self._inside(self.folder / filename) if filename else None

        if path and path.exists():
            content = path.read_text(encoding="utf-8")
            content = merge_tags(content, tags or [])
            content = append_entry(content, dt, body)
        else:
            path = self._inside(unique_path(self.folder, build_filename(dt, title_text or body)))
            content = build_note(dt, body, tags)

        path.write_text(content, encoding="utf-8", newline="\n")
        self.state["dias"][day] = path.name
        preview = " ".join(re.sub(r"[*_`~]", "", title_text or body).split())[:60]
        self.state["recentes"].append({"quando": f"{dt:%Y-%m-%d %H:%M}", "arquivo": path.name, "previa": preview})
        self._save_state()
        return path.name

    def recent(self, n: int = 5) -> list[dict]:
        return list(reversed(self.state["recentes"][-n:]))
