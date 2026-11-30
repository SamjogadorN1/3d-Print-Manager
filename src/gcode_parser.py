"""Le os comentarios do G-code (Orca Slicer) e extrai os dados da impressao."""

import json
import re
import sys
from pathlib import Path

# Quantos segundos vale cada unidade de tempo
UNIDADES = {"d": 86400, "h": 3600, "m": 60, "s": 1}

# Cada campo: (regex, tipo). Aceita "=" ou ":" como separador.
# O primeiro valor encontrado no arquivo e o que vale.
PADROES = {
    "tempo_texto": (r"total estimated time:\s*([^;\n]+)", str),
    "tempo_texto_alt": (r"estimated printing time \(normal mode\)\s*[=:]\s*(.+)", str),
    "filamento_mm": (r"(?:total )?filament (?:used \[mm\]|length \[mm\])\s*[=:]\s*([\d.]+)", float),
    "filamento_g": (r"(?:total )?filament (?:used \[g\]|weight \[g\])\s*[=:]\s*([\d.]+)", float),
    "camadas": (r"total (?:layer number|layers count)\s*[=:]\s*(\d+)", int),
    "altura_camada_mm": (r"^;\s*layer_height\s*=\s*([\d.]+)", float),
    "tipo_filamento": (r"^;\s*filament_type\s*=\s*(\w+)", str),
    "altura_max_mm": (r"max_z_height\s*[=:]\s*([\d.]+)", float),
}


def texto_para_segundos(texto: str) -> int:
    """Converte '1d 2h 3m 4s' em segundos."""
    total = 0
    for valor, unidade in re.findall(r"(\d+)\s*([dhms])", texto):
        total += int(valor) * UNIDADES[unidade]
    return total


def ler_gcode(caminho: str) -> dict:
    """Extrai tempo, filamento e camadas do G-code e devolve um dicionario."""
    arquivo = Path(caminho)
    if not arquivo.is_file() or arquivo.suffix.lower() != ".gcode":
        raise ValueError(f"Arquivo .gcode nao encontrado: {caminho}")

    achados = {}
    with arquivo.open(encoding="utf-8", errors="ignore") as f:
        for linha in f:
            if not linha.startswith(";"):  # so os comentarios interessam
                continue
            for campo, (regex, tipo) in PADROES.items():
                if campo in achados:  # ja achou, ignora repeticoes
                    continue
                m = re.search(regex, linha)
                if m:
                    achados[campo] = tipo(m.group(1).strip())

    # Validacao: sem tempo ou filamento, o arquivo nao serve para o sistema
    texto_tempo = achados.get("tempo_texto") or achados.get("tempo_texto_alt")
    if not texto_tempo or "filamento_g" not in achados:
        raise ValueError("G-code sem tempo ou filamento nos comentarios. Foi fatiado no Orca?")

    return {
        "arquivo": arquivo.name,
        "tempo_segundos": texto_para_segundos(texto_tempo),
        "tempo_texto": texto_tempo,
        "filamento_g": achados["filamento_g"],
        "filamento_mm": achados.get("filamento_mm"),
        "camadas": achados.get("camadas"),
        "altura_camada_mm": achados.get("altura_camada_mm"),
        "tipo_filamento": achados.get("tipo_filamento"),
        "altura_max_mm": achados.get("altura_max_mm"),
    }


if __name__ == "__main__":
    # Teste rapido: python -m src.gcode_parser caminho\arquivo.gcode
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python -m src.gcode_parser caminho\\arquivo.gcode")

    print(json.dumps(ler_gcode(sys.argv[1]), indent=2, ensure_ascii=False))