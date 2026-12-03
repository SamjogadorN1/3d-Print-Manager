import json
import logging
import tempfile
from datetime import datetime
from pathlib import Path

from telegram import Update
from telegram.ext import ContextTypes

from src.database import listar_filamentos, listar_impressoes

logger = logging.getLogger(__name__)


def montar_relatorio() -> dict:
    """Le o banco e devolve um dicionario com as impressoes e os totais agregados."""
    impressoes = [dict(r) for r in listar_impressoes(100000)]  # sqlite Row -> dict
    for i in impressoes:
        i.pop("chat_id", None)  # campo interno, nao entra no relatorio

    # Agregacao por status (concluida, em_andamento, cancelada...)
    por_status = {}
    for i in impressoes:
        grupo = por_status.setdefault(
            i["status"], {"quantidade": 0, "filamento_g": 0.0, "custo": 0.0, "horas": 0.0}
        )
        grupo["quantidade"] += 1
        grupo["filamento_g"] += i["filamento_g"]
        grupo["custo"] += i["custo"]
        grupo["horas"] += i["tempo_segundos"] / 3600
    for grupo in por_status.values():
        grupo["filamento_g"] = round(grupo["filamento_g"], 1)
        grupo["custo"] = round(grupo["custo"], 2)
        grupo["horas"] = round(grupo["horas"], 2)

    # Filtro: impressoes canceladas nao entram nos totais gerais
    validas = [i for i in impressoes if i["status"] != "cancelada"]
    return {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "totais": {
            "impressoes": len(validas),
            "filamento_g": round(sum(i["filamento_g"] for i in validas), 1),
            "custo": round(sum(i["custo"] for i in validas), 2),
            "horas": round(sum(i["tempo_segundos"] for i in validas) / 3600, 2),
        },
        "por_status": por_status,
        "filamentos": [dict(r) for r in listar_filamentos()],
        "impressoes": impressoes,
    }


async def exportar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Gera o historico.json e envia como arquivo no chat."""
    try:
        relatorio = montar_relatorio()
        if not relatorio["impressoes"]:
            await update.message.reply_text("Nenhuma impressao registrada ainda.")
            return
        totais = relatorio["totais"]
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "historico.json"
            caminho.write_text(
                json.dumps(relatorio, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            await update.message.reply_document(
                document=caminho.read_bytes(),
                filename="historico.json",
                caption=(
                    f"{totais['impressoes']} impressoes, {totais['horas']} h, "
                    f"{totais['filamento_g']} g, R$ {totais['custo']:.2f}"
                ),
            )
    except Exception:
        logger.exception("Falha ao gerar o relatorio")
        await update.message.reply_text("Erro ao gerar o relatorio. Tente novamente.")