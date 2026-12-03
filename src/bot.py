"""Bot do Telegram: recebe G-code, confirma a impressao, controla o estoque e avisa o termino."""

import logging
import os
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from src.database import (
    PRECO_KG_PADRAO,
    adicionar_filamento,
    atualizar_status,
    buscar_filamento_para,
    criar_tabelas,
    listar_em_andamento,
    listar_filamentos,
    listar_impressoes,
    obter_filamento,
    registrar_impressao,
)

from src.exportar import exportar

from src.gcode_parser import ler_gcode

# Carrega as variaveis do arquivo .env
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
LIMITE_MB = 20  # bots do Telegram so conseguem baixar arquivos de ate 20 MB
ALERTA_G = 150  # avisa quando o rolo tiver esta quantidade (ou menos) de filamento
MAX_PENDENTES = 50  # quantos G-codes aguardando confirmacao ficam guardados

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
# O httpx loga a URL das requisicoes, e a URL contem o token do bot
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

USO_ADDFILAMENTO = (
    "Uso: /addfilamento TIPO PESO_G PRECO_KG [NOME]\n"
    "Exemplo: /addfilamento PETG 1000 100 PETG preto"
)


def formatar_tempo(segundos: int) -> str:
    """Transforma segundos em '1h 02min' (ou '20s' se for menos de 1 minuto)."""
    if segundos < 60:
        return f"{segundos}s"
    horas, resto = divmod(segundos, 3600)
    return f"{horas}h {resto // 60:02d}min"


def segundos_do_aviso(context: ContextTypes.DEFAULT_TYPE, dados: dict) -> int:
    """No modo demo usa o tempo curto; senao, o tempo estimado pelo fatiador."""
    return context.bot_data.get("demo") or dados["tempo_segundos"]


# ---------- Aviso de termino (agendamento) ----------


async def avisar_termino(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Roda quando chega a hora prevista: avisa no Telegram e conclui a impressao."""
    info = context.job.data
    try:
        await context.bot.send_message(
            chat_id=context.job.chat_id,
            text=(
                f"Impressao #{info['id']} ({info['arquivo']}) deve ter terminado!\n"
                "Confira a peca na mesa."
            ),
        )
    except Exception:
        # Se falhar o envio, a impressao continua 'em_andamento' e sera reagendada
        logger.exception("Falha ao enviar o aviso de termino")
        return
    atualizar_status(info["id"], "concluida", somente_se="em_andamento")


def agendar_aviso(job_queue, impressao_id: int, chat_id: int, arquivo: str, segundos: float) -> None:
    """Agenda o aviso de termino para daqui a 'segundos'."""
    job_queue.run_once(
        avisar_termino,
        when=max(segundos, 1),
        chat_id=chat_id,
        data={"id": impressao_id, "arquivo": arquivo},
        name=f"impressao-{impressao_id}",
    )


async def reagendar(app: Application) -> None:
    """Ao iniciar o bot, recria os avisos das impressoes que ainda estavam em andamento."""
    pendentes = listar_em_andamento()
    for r in pendentes:
        restante = (datetime.fromisoformat(r["termino_previsto"]) - datetime.now()).total_seconds()
        agendar_aviso(app.job_queue, r["id"], r["chat_id"], r["arquivo"], restante)
    logger.info("%d aviso(s) de termino reagendado(s).", len(pendentes))


# ---------- Comandos ----------


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Responde ao comando /start."""
    await update.message.reply_text(
        "Ola! Sou o Chief 3D.\n"
        "Envie um arquivo .gcode (exportado do Orca Slicer): eu mostro o resumo e voce "
        "confirma quando for imprimir. So entao eu registro, desconto o filamento e "
        "aviso quando terminar.\n\n"
        "Comandos:\n"
        "/andamento - impressoes em andamento\n"
        "/historico - ultimas impressoes\n"
        "/estoque - rolos de filamento\n"
        "/addfilamento - cadastrar um rolo\n"
        "/cancelar ID - cancelar o aviso de uma impressao\n"
        "/demo SEGUNDOS - avisos rapidos para testes (/demo off desliga)\n\n"
        + USO_ADDFILAMENTO
    )


async def addfilamento(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cadastra um rolo: /addfilamento TIPO PESO_G PRECO_KG [NOME]."""
    args = context.args
    if len(args) < 3:
        await update.message.reply_text(USO_ADDFILAMENTO)
        return
    try:
        tipo = args[0].upper()
        peso = float(args[1].replace(",", "."))
        preco = float(args[2].replace(",", "."))
        nome = " ".join(args[3:]) or tipo  # sem nome, usa o proprio tipo
        rolo_id = adicionar_filamento(nome, tipo, peso, preco)
    except ValueError:
        await update.message.reply_text("Dados invalidos.\n" + USO_ADDFILAMENTO)
        return
    await update.message.reply_text(
        f"Rolo #{rolo_id} cadastrado: {nome} ({tipo}), {peso:.0f} g a R$ {preco:.2f}/kg."
    )


async def estoque(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mostra os rolos e quanto resta de cada um."""
    rolos = listar_filamentos()
    if not rolos:
        await update.message.reply_text("Nenhum rolo cadastrado. Use /addfilamento.")
        return
    linhas = []
    for r in rolos:
        percentual = r["peso_restante_g"] / r["peso_inicial_g"] * 100
        aviso = " (acabando!)" if r["peso_restante_g"] <= ALERTA_G else ""
        linhas.append(
            f"#{r['id']} {r['nome']} ({r['tipo']}): "
            f"{r['peso_restante_g']:.0f} g de {r['peso_inicial_g']:.0f} g "
            f"({percentual:.0f}%){aviso}"
        )
    await update.message.reply_text("Estoque:\n" + "\n".join(linhas))


async def demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/demo 20 -> proximos avisos em 20 s. /demo off -> volta ao tempo real."""
    if not context.args:
        atual = context.bot_data.get("demo")
        if atual:
            await update.message.reply_text(f"Modo demo ligado: aviso em {atual} s.")
        else:
            await update.message.reply_text(
                "Modo demo desligado.\nUso: /demo SEGUNDOS ou /demo off"
            )
        return
    if context.args[0].lower() == "off":
        context.bot_data.pop("demo", None)
        await update.message.reply_text("Modo demo desligado: avisos no tempo real.")
        return
    try:
        segundos = int(context.args[0])
        if segundos < 1:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Use: /demo SEGUNDOS (ex.: /demo 20) ou /demo off")
        return
    context.bot_data["demo"] = segundos
    await update.message.reply_text(
        f"Modo demo ligado: o aviso chega {segundos} s depois de iniciar a impressao."
    )


async def andamento(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Lista as impressoes em andamento e quanto falta."""
    linhas = listar_em_andamento()
    if not linhas:
        await update.message.reply_text("Nenhuma impressao em andamento.")
        return
    agora = datetime.now()
    partes = []
    for r in linhas:
        restante = (datetime.fromisoformat(r["termino_previsto"]) - agora).total_seconds()
        partes.append(
            f"#{r['id']} {r['arquivo']} - faltam {formatar_tempo(max(int(restante), 0))}"
        )
    await update.message.reply_text("Em andamento:\n" + "\n".join(partes))


async def cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/cancelar ID -> remove o aviso e marca a impressao como cancelada."""
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Uso: /cancelar ID (veja os ids em /andamento)")
        return
    impressao_id = int(context.args[0])
    for job in context.job_queue.get_jobs_by_name(f"impressao-{impressao_id}"):
        job.schedule_removal()
    if atualizar_status(impressao_id, "cancelada", somente_se="em_andamento"):
        await update.message.reply_text(
            f"Impressao #{impressao_id} cancelada e aviso removido.\n"
            "O filamento ja descontado nao volta ao estoque."
        )
    else:
        await update.message.reply_text("Nao achei essa impressao em andamento.")


async def historico(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mostra as 5 ultimas impressoes."""
    linhas = listar_impressoes(5)
    if not linhas:
        await update.message.reply_text("Nenhuma impressao registrada ainda.")
        return
    texto = "Ultimas impressoes:\n" + "\n".join(
        f"#{r['id']} {r['arquivo']} - {formatar_tempo(r['tempo_segundos'])} - "
        f"{r['filamento_g']:.1f} g - R$ {r['custo']:.2f} - {r['status']}"
        for r in linhas
    )
    await update.message.reply_text(texto)


# ---------- G-code: resumo + confirmacao ----------


async def receber_gcode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Recebe o arquivo e mostra o resumo com botoes. Nada e gravado ainda."""
    doc = update.message.document
    nome = doc.file_name or ""
    chat_id = update.effective_chat.id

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

    # Pasta temporaria: o arquivo some depois de lido
    with tempfile.TemporaryDirectory() as pasta:
        destino = Path(pasta) / Path(nome).name  # .name evita caminhos maliciosos
        try:
            arquivo = await doc.get_file()
            await arquivo.download_to_drive(destino)
            dados = ler_gcode(str(destino))
        except ValueError as erro:
            # G-code sem tempo/filamento nos comentarios
            await update.message.reply_text(f"Nao consegui ler o arquivo: {erro}")
            return
        except Exception:
            # Falha de rede etc.: registra no log e avisa sem quebrar o bot
            logger.exception("Falha ao baixar ou ler o G-code")
            await update.message.reply_text("Erro ao processar o arquivo. Tente novamente.")
            return

    # Previa: qual rolo seria usado e quanto custaria (sem gravar nada)
    rolo = buscar_filamento_para(dados.get("tipo_filamento"), dados["filamento_g"])
    preco_kg = rolo["preco_kg"] if rolo else PRECO_KG_PADRAO
    custo = round(dados["filamento_g"] / 1000 * preco_kg, 2)
    if rolo:
        ficaria = rolo["peso_restante_g"] - dados["filamento_g"]
        linha_estoque = (
            f"Rolo '{rolo['nome']}': {rolo['peso_restante_g']:.0f} g agora, "
            f"ficaria com {ficaria:.0f} g."
        )
        if ficaria <= ALERTA_G:
            linha_estoque += "\nAtencao: ficaria com pouco filamento."
    else:
        linha_estoque = (
            "Sem rolo desse tipo com filamento suficiente: nao vou descontar do estoque.\n"
            "Cadastre com /addfilamento."
        )

    # Guarda os dados ate voce decidir (fica so na memoria do bot)
    pendentes = context.bot_data.setdefault("pendentes", {})
    if len(pendentes) >= MAX_PENDENTES:
        pendentes.pop(next(iter(pendentes)))  # descarta o mais antigo
    token = uuid.uuid4().hex[:8]
    pendentes[token] = {"dados": dados, "chat_id": chat_id}

    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Iniciar impressao", callback_data=f"iniciar:{token}"),
                InlineKeyboardButton("Nao vou imprimir", callback_data=f"descartar:{token}"),
            ]
        ]
    )
    await update.message.reply_text(
        f"Arquivo: {dados['arquivo']}\n"
        f"Tempo: {formatar_tempo(dados['tempo_segundos'])}\n"
        f"Filamento: {dados['filamento_g']:.1f} g ({dados.get('tipo_filamento') or '?'})\n"
        f"Camadas: {dados.get('camadas')} ({dados.get('altura_camada_mm')} mm)\n"
        f"Custo estimado: R$ {custo:.2f}\n"
        f"{linha_estoque}\n\n"
        "Nada foi registrado ainda. Confirme quando for imprimir:",
        reply_markup=teclado,
    )


async def decidir(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Trata os botoes: grava e agenda o aviso, ou descarta."""
    query = update.callback_query
    await query.answer()  # tira o 'carregando' do botao
    acao, _, token = query.data.partition(":")
    chat_id = query.message.chat.id

    pendentes = context.bot_data.setdefault("pendentes", {})
    pendente = pendentes.get(token)
    # Pedido inexistente (bot reiniciou ou ja foi decidido) ou de outro chat
    if pendente is None or pendente["chat_id"] != chat_id:
        await query.edit_message_text("Este pedido expirou. Envie o G-code de novo.")
        return
    pendentes.pop(token)  # uso unico: evita registrar duas vezes

    if acao == "descartar":
        await query.edit_message_text(
            "Ok, descartado. Nada foi registrado nem descontado do estoque."
        )
        return

    dados = pendente["dados"]
    try:
        # O estoque pode ter mudado desde o envio, entao busca o rolo de novo
        rolo = buscar_filamento_para(dados.get("tipo_filamento"), dados["filamento_g"])
        rolo_id = rolo["id"] if rolo else None
        segundos_aviso = segundos_do_aviso(context, dados)
        termino = datetime.now() + timedelta(seconds=segundos_aviso)
        impressao_id = registrar_impressao(
            dados,
            filamento_id=rolo_id,
            chat_id=chat_id,
            termino_previsto=termino.isoformat(timespec="seconds"),
        )
        agendar_aviso(context.job_queue, impressao_id, chat_id, dados["arquivo"], segundos_aviso)
    except Exception:
        logger.exception("Falha ao registrar a impressao")
        await query.edit_message_text("Erro ao registrar a impressao. Envie o G-code de novo.")
        return

    custo = listar_impressoes(1)[0]["custo"]
    if rolo_id is not None:
        restante = obter_filamento(rolo_id)["peso_restante_g"]
        linha_estoque = f"Rolo '{rolo['nome']}': restam {restante:.0f} g"
        if restante <= ALERTA_G:
            linha_estoque += "\nATENCAO: filamento acabando!"
    else:
        linha_estoque = (
            "Sem rolo desse tipo com filamento suficiente: nao descontei do estoque.\n"
            "Cadastre com /addfilamento."
        )

    await query.edit_message_text(
        f"Impressao #{impressao_id} iniciada!\n"
        f"Arquivo: {dados['arquivo']}\n"
        f"Filamento: {dados['filamento_g']:.1f} g ({dados.get('tipo_filamento') or '?'})\n"
        f"Custo estimado: R$ {custo:.2f}\n"
        f"{linha_estoque}\n"
        f"Aviso de termino em {formatar_tempo(int(segundos_aviso))}."
    )


def main() -> None:
    # Falha cedo e com mensagem clara se o token nao estiver configurado
    if not TOKEN or TOKEN == "seu_token_aqui":
        raise SystemExit("Defina TELEGRAM_BOT_TOKEN no arquivo .env")

    criar_tabelas()  # garante que o banco existe antes de receber mensagens

    app = Application.builder().token(TOKEN).post_init(reagendar).build()
    if app.job_queue is None:
        raise SystemExit('Instale o agendador: pip install "python-telegram-bot[job-queue]"')

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("historico", historico))
    app.add_handler(CommandHandler("estoque", estoque))
    app.add_handler(CommandHandler("addfilamento", addfilamento))
    app.add_handler(CommandHandler("andamento", andamento))
    app.add_handler(CommandHandler("cancelar", cancelar))
    app.add_handler(CommandHandler("demo", demo))
    app.add_handler(CommandHandler("exportar", exportar))
    app.add_handler(MessageHandler(filters.Document.ALL, receber_gcode))
    app.add_handler(CallbackQueryHandler(decidir, pattern=r"^(iniciar|descartar):"))

    logger.info("Bot iniciado. Pressione Ctrl+C para parar.")
    app.run_polling()  # polling periodico: e o nosso gatilho


if __name__ == "__main__":
    main()
