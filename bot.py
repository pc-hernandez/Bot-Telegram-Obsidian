"""Bot do Telegram que salva cada mensagem como nota .md no inbox do Obsidian."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from telegram import Message, MessageEntity, Update
from telegram.ext import (
    ApplicationBuilder,
    ApplicationHandlerStop,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from telegram.error import InvalidToken

from notes import NoteStore, entities_to_markdown, extract_tags, forward_header, neutralize_untrusted

BASE_DIR = Path(__file__).resolve().parent

log = logging.getLogger("bot")


TOKEN_RE = re.compile(r"\d{6,}:[\w-]{30,}")


class RedactingFormatter(logging.Formatter):
    """Nunca deixa o token aparecer no log (a biblioteca o inclui em algumas mensagens de erro)."""

    def format(self, record: logging.LogRecord) -> str:
        return TOKEN_RE.sub("<TOKEN>", super().format(record))


def setup_logging() -> None:
    handlers: list[logging.Handler] = [
        RotatingFileHandler(BASE_DIR / "bot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stderr is not None:  # pythonw não tem console
        handlers.append(logging.StreamHandler())
    fmt = RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in handlers:
        h.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    # httpx registra a URL de cada requisição, que contém o token
    logging.getLogger("httpx").setLevel(logging.WARNING)


def single_instance() -> bool:
    """Impede dois bots rodando juntos (o Telegram só entrega mensagens para um)."""
    import ctypes
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\BotTelegramNotas")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


_MUTEX = None


def load_config() -> dict:
    load_dotenv(BASE_DIR / ".env", override=True)  # relido a cada tentativa: dá para corrigir o .env sem reiniciar
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    if not token:
        raise SystemExit("TELEGRAM_TOKEN não definido no .env")
    allowed = {int(x) for x in os.getenv("CHAT_IDS_PERMITIDOS", "").replace(";", ",").split(",") if x.strip()}
    folder = Path(os.getenv("PASTA_DESTINO", "").strip())
    if not folder.is_dir():
        raise SystemExit(f"PASTA_DESTINO não existe: {folder}")
    photos = os.getenv("SALVAR_FOTOS", "false").strip().lower() in ("1", "true", "sim", "yes")
    return {"token": token, "allowed": allowed, "folder": folder, "photos": photos}


CONFIG: dict = {}
STORE: NoteStore | None = None


# ---------------------------------------------------------------- helpers

def _entities(entities: tuple[MessageEntity, ...] | None) -> list[dict]:
    return [{"type": str(e.type), "offset": e.offset, "length": e.length,
             "url": e.url, "language": e.language} for e in (entities or ())]


def _forward_info(msg: Message) -> str | None:
    origin = msg.forward_origin
    if origin is None:
        return None
    kind = origin.type
    link = None
    if kind == "user":
        name = origin.sender_user.full_name
    elif kind == "hidden_user":
        name = origin.sender_user_name
    elif kind == "chat":
        name = origin.sender_chat.title or "chat"
    elif kind == "channel":
        name = origin.chat.title or "canal"
        if origin.chat.username:
            link = f"https://t.me/{origin.chat.username}/{origin.message_id}"
    else:
        name = "desconhecido"
    return forward_header(name, link)


def _local_dt(msg: Message):
    # Usa a hora em que a mensagem foi enviada (importa para as pendentes ao ligar o PC)
    return msg.date.astimezone()


async def _save(msg: Message, text: str, entities, extra_top: str | None = None) -> None:
    md = entities_to_markdown(text, _entities(entities))
    tags, body = extract_tags(md)
    title = body
    header = _forward_info(msg)
    if header:
        # conteúdo escrito por outra pessoa: não pode rodar código no Obsidian
        header, body = neutralize_untrusted(header), neutralize_untrusted(body)
    # extra_top é gerado pelo bot (ex.: link da foto), por isso entra depois da neutralização
    parts = [p for p in (header, extra_top, body) if p]
    body = "\n\n".join(parts)
    if not body.strip():
        await msg.reply_text("❌ Nada para salvar (a mensagem só tinha tags).")
        return
    filename = STORE.save(_local_dt(msg), body, tags, title_text=title or None)
    log.info("salvo em %s (msg %s)", filename, msg.message_id)
    await msg.reply_text(f"✅ Salvo: {filename}")


# ---------------------------------------------------------------- handlers

async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None or chat.id not in CONFIG["allowed"]:
        user = update.effective_user
        log.warning("ignorado: chat_id=%s user=%s (%s)",
                    chat.id if chat else None, user.id if user else None,
                    user.full_name if user else "?")
        raise ApplicationHandlerStop


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fotos = "ligado" if CONFIG["photos"] else "desligado"
    await update.message.reply_text(
        f"🟢 Funcionando. Mande um texto e ele vira nota.\nPasta: {CONFIG['folder']}\nFotos: {fotos}"
    )


async def cmd_ultimas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    items = STORE.recent(5)
    if not items:
        await update.message.reply_text("Nenhuma nota salva ainda.")
        return
    lines = [f"• {i['quando']} — {i['arquivo']}\n   {i['previa']}" for i in items]
    await update.message.reply_text("Últimas notas:\n\n" + "\n".join(lines))


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    await _save(msg, msg.text, msg.entities)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not CONFIG["photos"]:
        if msg.caption:
            await _save(msg, msg.caption, msg.caption_entities, extra_top="*(foto não salva)*")
        else:
            await msg.reply_text("📷 Salvar fotos está desligado (SALVAR_FOTOS=false no .env).")
        return
    dt = _local_dt(msg)
    anexos = (STORE.folder / "anexos")
    anexos.mkdir(exist_ok=True)
    name = f"{dt:%Y-%m-%d_%H%M%S}_{msg.message_id}.jpg"  # nome gerado aqui, nunca do texto
    tg_file = await msg.photo[-1].get_file()
    await tg_file.download_to_drive(anexos / name)
    await _save(msg, msg.caption or "", msg.caption_entities, extra_top=f"![](anexos/{name})")


async def on_other(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if msg.caption:
        await _save(msg, msg.caption, msg.caption_entities, extra_top="*(mídia não salva)*")
    else:
        await msg.reply_text("❌ Tipo de mensagem não suportado. Mande texto.")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("erro ao processar update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(f"❌ Erro ao salvar: {context.error}")
        except Exception:
            log.exception("não consegui responder o erro")


# ---------------------------------------------------------------- main

class PollingStopped(Exception):
    pass


async def _watchdog(app) -> None:
    # Se o token for revogado com o bot rodando, o polling para mas o processo fica vivo.
    while True:
        await asyncio.sleep(30)
        if not app.updater.running:
            app.bot_data["polling_stopped"] = True
            app.stop_running()
            return


async def _post_init(app) -> None:
    me = await app.bot.get_me()
    log.info("conectado como @%s", me.username)
    app.create_task(_watchdog(app))


def build_app():
    app = ApplicationBuilder().token(CONFIG["token"]).post_init(_post_init).build()
    app.add_handler(TypeHandler(Update, guard), group=-1)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("ultimas", cmd_ultimas))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & ~filters.COMMAND, on_other))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    global CONFIG, STORE
    setup_logging()
    if not single_instance():
        log.warning("já existe um bot rodando; esta cópia vai fechar")
        return

    while True:
        try:
            CONFIG = load_config()
            STORE = NoteStore(CONFIG["folder"], BASE_DIR / "estado.json")
            if not CONFIG["allowed"]:
                log.warning("CHAT_IDS_PERMITIDOS vazio: todas as mensagens serão ignoradas (veja o chat_id no log)")
            log.info("bot iniciando; pasta=%s fotos=%s", CONFIG["folder"], CONFIG["photos"])
            app = build_app()
            # drop_pending_updates=False: processa o que chegou com o PC desligado.
            # bootstrap_retries=-1: espera a internet voltar ao ligar o PC.
            app.run_polling(allowed_updates=[Update.MESSAGE], drop_pending_updates=False,
                            bootstrap_retries=-1, close_loop=False)
            if not app.bot_data.get("polling_stopped"):
                break  # encerrado normalmente (Ctrl+C)
            raise PollingStopped("polling parou (token revogado?)")
        except SystemExit as e:  # erro de configuração no .env
            log.error("%s; relendo o .env em 60s", e)
            time.sleep(60)
        except InvalidToken:
            log.error("TOKEN RECUSADO pelo Telegram: confira TELEGRAM_TOKEN no .env (relendo em 60s)")
            time.sleep(60)
        except PollingStopped as e:
            log.error("%s; reiniciando em 30s", e)
            time.sleep(30)
        except Exception:
            log.exception("bot caiu; reiniciando em 30s")
            time.sleep(30)


if __name__ == "__main__":
    main()
