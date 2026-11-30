"""Bot do Telegram: recebe G-code, extrai os dados, grava no banco e responde."""

import logging
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from src.database import criar_tabelas, listar_impressoes, registrar_impressao
from src.gcode_parser import ler_gcode

# Carrega as variaveis do arquivo .env
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
LIMITE_MB = 20  # bots do Telegram so conseguem baixar arquivos de ate 20 MB

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
# O httpx loga a URL das requisicoes, e a URL contem o token do bot
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def formatar_tempo(segundos: int) -> str:
    """Transforma segundos em '1h 02min'."""
    horas, resto = divmod(segundos, 3600)
    return f"{horas}h {resto // 60:02d}min"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Responde ao comando /start."""
    await update.message.reply_text(
        "Ola! Sou o 3D Print Manager.\n"
        "Envie um arquivo .gcode (exportado do Orca Slicer) e eu registro a impressao.\n"
        "Use /historico para ver as ultimas impressoes."
    )


async def receber_gcode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Recebe um arquivo, extrai os dados do G-code e grava no banco."""
    doc = update.message.document
    nome = doc.file_name or ""

    # Validacoes antes de baixar
    if not nome.lower().endswith(".gcode"):
        await update.message.reply_text("Envie um arquivo .gcode exportado do Orca Slicer.")
        return
    if doc.file_size and doc.file_size > LIMITE_MB * 1024 * 1024:
        await update.message.reply_text(
            f"Arquivo maior que {LIMITE_MB} MB. O Telegram nao permite que o bot baixe."
        )
        return

    await update.message.reply_text("Lendo o G-code...")

    # Pasta temporaria: o arquivo some depois de processado
    with tempfile.TemporaryDirectory() as pasta:
        destino = Path(pasta) / Path(nome).name  # .name evita caminhos maliciosos
        try:
            arquivo = await doc.get_file()
            await arquivo.download_to_drive(destino)
            dados = ler_gcode(str(destino))
            impressao_id = registrar_impressao(dados)
        except ValueError as erro:
            # G-code sem tempo/filamento nos comentarios
            await update.message.reply_text(f"Nao consegui ler o arquivo: {erro}")
            return
        except Exception:
            # Falha de rede, banco etc.: registra no log e avisa sem quebrar o bot
            logger.exception("Falha ao processar o G-code")
            await update.message.reply_text("Erro ao processar o arquivo. Tente novamente.")
            return

    custo = listar_impressoes(1)[0]["custo"]
    await update.message.reply_text(
        f"Impressao #{impressao_id} registrada!\n"
        f"Arquivo: {dados['arquivo']}\n"
        f"Tempo: {formatar_tempo(dados['tempo_segundos'])}\n"
        f"Filamento: {dados['filamento_g']:.1f} g ({dados.get('tipo_filamento') or '?'})\n"
        f"Camadas: {dados.get('camadas')} ({dados.get('altura_camada_mm')} mm)\n"
        f"Custo estimado: R$ {custo:.2f}"
    )


async def historico(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mostra as 5 ultimas impressoes."""
    linhas = listar_impressoes(5)
    if not linhas:
        await update.message.reply_text("Nenhuma impressao registrada ainda.")
        return
    texto = "Ultimas impressoes:\n" + "\n".join(
        f"#{r['id']} {r['arquivo']} - {formatar_tempo(r['tempo_segundos'])} - "
        f"{r['filamento_g']:.1f} g - R$ {r['custo']:.2f}"
        for r in linhas
    )
    await update.message.reply_text(texto)


def main() -> None:
    # Falha cedo e com mensagem clara se o token nao estiver configurado
    if not TOKEN or TOKEN == "seu_token_aqui":
        raise SystemExit("Defina TELEGRAM_BOT_TOKEN no arquivo .env")

    criar_tabelas()  # garante que o banco existe antes de receber mensagens

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("historico", historico))
    app.add_handler(MessageHandler(filters.Document.ALL, receber_gcode))

    logger.info("Bot iniciado. Pressione Ctrl+C para parar.")
    app.run_polling()  # polling periodico: e o nosso gatilho


if __name__ == "__main__":
    main()
