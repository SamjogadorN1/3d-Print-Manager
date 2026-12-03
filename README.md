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