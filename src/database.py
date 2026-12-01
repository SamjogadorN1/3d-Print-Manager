"""Banco de dados SQLite: rolos de filamento e historico de impressoes."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
DB_PATH = os.getenv("DB_PATH", "data/printmanager.db")
PRECO_KG_PADRAO = float(os.getenv("FILAMENT_PRICE_PER_KG", "100"))


@contextmanager
def conexao():
    """Abre o banco, confirma (commit) se der certo e desfaz (rollback) se der erro."""
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)  # cria a pasta data/
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # permite acessar colunas pelo nome
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def criar_tabelas() -> None:
    """Cria as tabelas se ainda nao existirem e atualiza bancos antigos."""
    with conexao() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS filamentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                tipo TEXT,
                peso_inicial_g REAL NOT NULL,
                peso_restante_g REAL NOT NULL,
                preco_kg REAL NOT NULL,
                criado_em TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS impressoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                arquivo TEXT NOT NULL,
                tempo_segundos INTEGER NOT NULL,
                filamento_g REAL NOT NULL,
                camadas INTEGER,
                altura_camada_mm REAL,
                tipo_filamento TEXT,
                custo REAL NOT NULL,
                filamento_id INTEGER REFERENCES filamentos(id),
                status TEXT NOT NULL DEFAULT 'em_andamento',
                criado_em TEXT NOT NULL
            )
            """
        )
        # Migracao: adiciona as colunas novas se o banco for de uma etapa anterior
        colunas = [r["name"] for r in conn.execute("PRAGMA table_info(impressoes)")]
        if "termino_previsto" not in colunas:
            conn.execute("ALTER TABLE impressoes ADD COLUMN termino_previsto TEXT")
        if "chat_id" not in colunas:
            conn.execute("ALTER TABLE impressoes ADD COLUMN chat_id INTEGER")


def adicionar_filamento(nome: str, tipo: str, peso_g: float, preco_kg: float) -> int:
    """Cadastra um rolo novo e devolve o id dele."""
    if peso_g <= 0 or preco_kg < 0:
        raise ValueError("Peso deve ser maior que zero e preco nao pode ser negativo.")
    with conexao() as conn:
        cur = conn.execute(
            "INSERT INTO filamentos (nome, tipo, peso_inicial_g, peso_restante_g, preco_kg, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (nome, tipo, peso_g, peso_g, preco_kg, agora()),
        )
        return cur.lastrowid


def listar_filamentos() -> list:
    with conexao() as conn:
        return conn.execute("SELECT * FROM filamentos ORDER BY id").fetchall()


def obter_filamento(filamento_id: int):
    """Devolve um rolo pelo id (ou None se nao existir)."""
    with conexao() as conn:
        return conn.execute(
            "SELECT * FROM filamentos WHERE id = ?", (filamento_id,)
        ).fetchone()


def buscar_filamento_para(tipo: str, gramas: float):
    """Acha o rolo mais antigo do mesmo tipo que ainda tem filamento suficiente."""
    if not tipo:
        return None
    with conexao() as conn:
        return conn.execute(
            "SELECT * FROM filamentos "
            "WHERE UPPER(tipo) = UPPER(?) AND peso_restante_g >= ? "
            "ORDER BY id LIMIT 1",
            (tipo, gramas),
        ).fetchone()


def registrar_impressao(
    dados: dict,
    filamento_id: int = None,
    preco_kg: float = None,
    chat_id: int = None,
    termino_previsto: str = None,
) -> int:
    """Grava a impressao e, se houver rolo, desconta o filamento. Devolve o id."""
    with conexao() as conn:  # tudo na mesma transacao: ou grava tudo ou nada
        if filamento_id is not None:
            rolo = conn.execute(
                "SELECT preco_kg FROM filamentos WHERE id = ?", (filamento_id,)
            ).fetchone()
            if rolo is None:
                raise ValueError("Rolo de filamento nao encontrado.")
            if preco_kg is None:
                preco_kg = rolo["preco_kg"]  # usa o preco do proprio rolo
        if preco_kg is None:
            preco_kg = PRECO_KG_PADRAO

        custo = round(dados["filamento_g"] / 1000 * preco_kg, 2)  # gramas -> kg x preco
        cur = conn.execute(
            "INSERT INTO impressoes (arquivo, tempo_segundos, filamento_g, camadas, "
            "altura_camada_mm, tipo_filamento, custo, filamento_id, criado_em, "
            "termino_previsto, chat_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                dados["arquivo"],
                dados["tempo_segundos"],
                dados["filamento_g"],
                dados.get("camadas"),
                dados.get("altura_camada_mm"),
                dados.get("tipo_filamento"),
                custo,
                filamento_id,
                agora(),
                termino_previsto,
                chat_id,
            ),
        )
        if filamento_id is not None:
            # MAX(..., 0) impede que o estoque fique negativo
            conn.execute(
                "UPDATE filamentos SET peso_restante_g = MAX(peso_restante_g - ?, 0) "
                "WHERE id = ?",
                (dados["filamento_g"], filamento_id),
            )
        return cur.lastrowid


def listar_impressoes(limite: int = 10) -> list:
    """Devolve as impressoes mais recentes primeiro."""
    with conexao() as conn:
        return conn.execute(
            "SELECT * FROM impressoes ORDER BY id DESC LIMIT ?", (limite,)
        ).fetchall()


def listar_em_andamento() -> list:
    """Impressoes com aviso de termino ainda pendente."""
    with conexao() as conn:
        return conn.execute(
            "SELECT * FROM impressoes "
            "WHERE status = 'em_andamento' "
            "AND termino_previsto IS NOT NULL AND chat_id IS NOT NULL "
            "ORDER BY termino_previsto"
        ).fetchall()


def atualizar_status(impressao_id: int, novo_status: str, somente_se: str = None) -> bool:
    """Muda o status. Com somente_se, so muda se o status atual for esse.
    Devolve True se alguma linha foi alterada."""
    sql = "UPDATE impressoes SET status = ? WHERE id = ?"
    params = [novo_status, impressao_id]
    if somente_se:
        sql += " AND status = ?"
        params.append(somente_se)
    with conexao() as conn:
        return conn.execute(sql, params).rowcount > 0


if __name__ == "__main__":
    # Teste rapido: python -m src.database
    criar_tabelas()
    print("Filamentos:", len(listar_filamentos()))
    print("Impressoes:", len(listar_impressoes(1000)))
