import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# Carrega as variáveis do arquivo .env
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
# O httpx loga a URL das requisições, e a URL contém o token do bot
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Responde ao comando /start."""
    await update.message.reply_text(
        "Olá! Sou o 3D Print Manager.\n"
        "Em breve vou registrar suas impressões e controlar o filamento."
    )


def main() -> None:
    # Falha cedo e com mensagem clara se o token não estiver configurado
    if not TOKEN or TOKEN == "seu_token_aqui":
        raise SystemExit("Defina TELEGRAM_BOT_TOKEN no arquivo .env")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))

    logger.info("Bot iniciado. Pressione Ctrl+C para parar.")
    app.run_polling()  # polling periódico: é o nosso gatilho


if __name__ == "__main__":
    main()