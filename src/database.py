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
    """Cria as tabelas se ainda nao existirem."""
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


def registrar_impressao(dados: dict, filamento_id: int = None, preco_kg: float = None) -> int:
    """Grava uma impressao a partir do dicionario do parser e devolve o id."""
    if preco_kg is None:
        preco_kg = PRECO_KG_PADRAO
    custo = round(dados["filamento_g"] / 1000 * preco_kg, 2)  # gramas -> kg x preco
    with conexao() as conn:
        cur = conn.execute(
            "INSERT INTO impressoes (arquivo, tempo_segundos, filamento_g, camadas, "
            "altura_camada_mm, tipo_filamento, custo, filamento_id, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
            ),
        )
        return cur.lastrowid


def listar_impressoes(limite: int = 10) -> list:
    """Devolve as impressoes mais recentes primeiro."""
    with conexao() as conn:
        return conn.execute(
            "SELECT * FROM impressoes ORDER BY id DESC LIMIT ?", (limite,)
        ).fetchall()


if __name__ == "__main__":
    # Teste rapido: python -m src.database
    criar_tabelas()
    print("Filamentos:", len(listar_filamentos()))
    print("Impressoes:", len(listar_impressoes(1000)))
