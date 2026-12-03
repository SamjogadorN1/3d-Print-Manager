# 3D Print Manager

Bot de Telegram que organiza o fluxo de impressão 3D: lê o G-code, registra a impressão, controla o estoque de filamento e avisa quando a peça deve estar pronta.

> Trabalho final de **Automação e Programabilidade em Redes** (Unisenac Campus Pelotas, prof. Me. Wagner Loch).

## 1. Sobre o Projeto e Problema Resolvido

Minha impressora 3D (Ender 3 V3 SE) não tem Wi-Fi nem API, então não há como acompanhá-la pela rede. Na prática isso gerava três dores:

- esquecer de conferir quando a impressão terminava;
- não saber quanto filamento sobrava em cada rolo;
- não ter histórico nem noção do custo de cada peça.

O projeto resolve isso ao redor da impressora: envio o arquivo `.gcode` ao bot, ele extrai os dados do fatiador (Orca Slicer) e mostra o resumo. Quando confirmo que vou imprimir, ele registra a impressão, desconta o filamento do rolo e agenda um aviso para o horário previsto de término.

**Ganho prático:** controle automático do estoque e do custo, histórico de todas as peças e aviso no celular sem precisar ficar olhando a impressora.

## 2. Arquitetura e Fluxo de Funcionamento

**Gatilho → Processamento → Saída**

1. **Gatilho:** envio de um arquivo `.gcode` ao bot (polling da API do Telegram) e, depois da confirmação, um agendamento (JobQueue) para o horário de término.
2. **Processamento:** o parser lê os comentários do G-code com expressões regulares, valida os campos obrigatórios (tempo e filamento), escolhe o rolo do mesmo tipo com filamento suficiente e calcula o custo.
3. **Saída:** resumo formatado com botões de confirmação, registro no SQLite, desconto do estoque e mensagem automática quando a impressão termina.

```mermaid
flowchart LR
    A[Envio do .gcode no Telegram] --> B[Parser lê os comentários do G-code]
    B --> C{Arquivo válido?}
    C -- não --> D[Mensagem de erro]
    C -- sim --> E[Resumo com botões]
    E -- Iniciar impressão --> F[Grava no SQLite e desconta o filamento]
    F --> G[Agenda o aviso de término]
    G --> H[Mensagem: impressão terminou]
    E -- Não vou imprimir --> I[Descarta sem registrar nada]
```

**Tratamento de erros:** arquivo que não é `.gcode`, maior que 20 MB (limite do Telegram para bots), G-code sem metadados, falha de download, rede ou banco e falha no envio do aviso são tratados com `try/except` e mensagens ao usuário. Os avisos pendentes são recriados se o bot reiniciar.

**Estrutura:**

```
src/
  bot.py            # comandos e fluxo do Telegram
  gcode_parser.py   # leitura dos comentários do G-code
  database.py       # SQLite: rolos e histórico
  exportar.py       # relatório em JSON (/exportar)
```

## 3. Tecnologias e APIs Utilizadas

- **Python 3** com `re` (regex), `sqlite3`, `json`, `tempfile`
- **Telegram Bot API** (HTTPS) via `python-telegram-bot`, incluindo `JobQueue` (APScheduler) para os agendamentos
- **SQLite** para estoque de filamento e histórico
- **python-dotenv** para as credenciais em variáveis de ambiente
- **Orca Slicer** (origem dos arquivos G-code)

## 4. Pré-requisitos e Como Executar

Pré-requisitos: Python 3.10+, Git e um bot criado no Telegram com o **@BotFather** (que fornece o token).

```bash
git clone https://github.com/SamjogadorN1/3D-Print-Manager.git
cd 3D-Print-Manager
python -m venv venv
venv\Scripts\activate          # Windows (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # Windows (Linux/macOS: cp .env.example .env)
```

Edite o `.env` e coloque o token do seu bot:

```
TELEGRAM_BOT_TOKEN=seu_token_aqui
DB_PATH=data/printmanager.db
FILAMENT_PRICE_PER_KG=100.00
```

Execute:

```bash
python -m src.bot
```

O token fica apenas no `.env`, que é ignorado pelo Git.

**Comandos do bot:**

| Comando | O que faz |
|---|---|
| enviar um `.gcode` | mostra o resumo e pede confirmação |
| `/addfilamento TIPO PESO_G PRECO_KG NOME` | cadastra um rolo |
| `/estoque` | lista os rolos e o que resta |
| `/andamento` | impressões em andamento e tempo restante |
| `/historico` | últimas impressões |
| `/cancelar ID` | cancela o aviso de uma impressão |
| `/demo SEGUNDOS` | modo de demonstração: aviso rápido (`/demo off` desliga) |
| `/exportar` | envia o histórico e os totais em um arquivo JSON |

## 5. Demonstração (Resultados)

**Resumo do G-code com botões de confirmação**

![Resumo do G-code](docs/img/resumo.png)

**Impressão iniciada e estoque descontado**

![Impressão iniciada](docs/img/iniciada.png)

**Aviso automático de término**

![Aviso de término](docs/img/aviso.png)

**Histórico e estoque**

![Histórico](docs/img/historico.png)

## 6. Melhorias Futuras (Roadmap)

1. **Monitoramento real da impressora** (progresso, temperatura e falhas) via OctoPrint ou Klipper, usando a API REST deles.
2. **Hospedagem 24/7** do bot (Docker em um servidor ou rodando no celular com Termux), para funcionar sem o terminal aberto.
3. **Dashboard e relatórios por período**, com gráficos de custo e consumo (o `/exportar` já gera o JSON; falta CSV e visualização).