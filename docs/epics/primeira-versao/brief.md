# Primeira versão do Grifo

## Problema
O Bruno usa há anos um tradutor de texto selecionado (Crow Translate): seleciona um texto em
qualquer programa, aperta um atalho e vê a tradução. Ele quer o mesmo jeito de trabalhar,
mas com várias ações sobre o texto selecionado, não só traduzir. As mais usadas no dia a
dia: corrigir erros de digitação, traduzir para alguns idiomas fixos e reescrever ou resumir
um trecho, de preferência substituindo o texto direto onde ele está.

O Crow Translate (C++/Qt) e o Pot (Tauri/Rust) estão arquivados. O Grifo é um app novo,
escrito do zero em **Python + PySide6 (Qt)**, usando os dois só como inspiração.

## Inspirações
- **Crow Translate** — https://crow-translate.github.io ·
  https://github.com/Shatur95/crow-translate (GPL-3.0, C++/Qt).
  Fluxo "seleciona → atalho → resultado", janela pop-up leve, ícone na bandeja, atalhos
  configuráveis.
- **Pot** — https://github.com/pot-app/pot-desktop (GPL-3.0, Tauri + React). Janela que
  aparece perto do mouse, vários serviços, uso de LLMs compatíveis com OpenAI para traduzir.
- **Paletas de comando** (VS Code, Raycast, PowerToys Run): busca por digitação, navegação
  só com teclado, Enter executa.

Nenhum código desses projetos é copiado; só ideias de uso.

## Resultado esperado
O Bruno instala o Grifo no Windows e ele fica na bandeja. Ao selecionar um texto em qualquer
programa e apertar **Ctrl+Alt+Espaço**, abre uma paleta perto do mouse, com uma busca, o
início do texto selecionado e a lista de ações:

- **Corrigir texto** (IA): corrige ortografia, digitação e gramática, sem mudar idioma nem tom.
- **Traduzir para <idioma>** (IA): uma ação para cada idioma da lista configurada
  (padrão: Inglês, Espanhol, Português (Brasil)).
- **Traduzir para todos os idiomas** (IA): mostra as traduções uma embaixo da outra, cada uma
  com Copiar.
- **Melhorar texto**, **Mais formal**, **Mais informal** (IA): reescrevem o trecho.
- **Resumir** e **Explicar** (IA).
- **Maiúsculas** / **Minúsculas** / **Remover quebras de linha**: conversões locais, sem IA.
- **Pesquisar no Google**: abre o navegador padrão com a busca.

Quando o resultado é um texto, a paleta mostra **Copiar**, **Substituir** (cola o resultado no
lugar da seleção, no programa de origem) e **Voltar**.

As ações de IA usam um serviço compatível com a API da OpenAI (OpenAI, OpenRouter, Ollama,
etc.), configurado na janela **Configurações**: endereço, modelo, chave, lista de idiomas e
atalho, com um botão **Testar conexão**.

## Escopo
- Incluído:
  - Projeto Python novo (uv, pytest, ruff) com o pacote `grifo`.
  - Configurações em JSON em `%APPDATA%\Grifo\config.json`; chave da IA lida da variável
    de ambiente `GRIFO_AI_API_KEY` ou, se ela não existir, do Gerenciador de Credenciais do
    Windows (`keyring`), onde fica a chave digitada nas configurações.
  - Atalho global, captura do texto selecionado e ícone na bandeja (Windows).
  - Paleta com busca, navegação por teclado e exibição de resultados.
  - Cliente de IA (chat completions compatível com OpenAI, sem streaming) e as ações de IA.
  - Ações locais (maiúsculas, minúsculas, remover quebras, pesquisar).
  - Substituir (cola o resultado no lugar da seleção).
  - Janela de configurações.
  - Executável para Windows (PyInstaller) e iniciar com o Windows (opcional, nas configurações).
- Fora de escopo:
  - macOS e Linux (o código isola o que é do Windows, mas só o Windows é suportado).
  - Barra de ícones flutuante sobre a seleção (só a paleta por atalho).
  - Tradutores sem IA (Google, DeepL, LibreTranslate), OCR e leitura em voz alta.
  - Criar ou editar ações e prompts pela interface.
  - Resposta da IA em streaming (o texto aparece de uma vez).
  - Outros formatos de API de IA (Anthropic Messages, Gemini nativo).
  - Histórico de resultados, atualização automática, assinatura de código.

## Critérios de aceite
- Dado o Grifo aberto, quando ele inicia, então aparece um ícone "Grifo" na bandeja com os
  itens Configurações e Sair.
- Dado um texto selecionado em outro programa, quando o Bruno aperta Ctrl+Alt+Espaço, então a
  paleta abre mostrando o início do texto selecionado e a lista de ações, e a área de
  transferência continua como estava antes.
- Dado a paleta aberta, quando ele digita "maiu", então só "Maiúsculas" aparece (a busca
  ignora acentos e maiúsculas/minúsculas).
- Dado a paleta com o texto "ação rápida", quando ele escolhe "Maiúsculas", então a paleta
  mostra "AÇÃO RÁPIDA" e os botões Copiar, Substituir e Voltar.
- Dado a IA configurada e o texto "eu nao sabia que ia xover", quando ele escolhe
  "Corrigir texto", então a paleta mostra a versão corrigida devolvida pela IA, sem travar a
  janela enquanto espera.
- Dado um resultado na tela, quando ele clica em Substituir (ou Ctrl+Enter), então a paleta
  fecha e o texto selecionado no programa de origem é trocado pelo resultado.
- Dado a lista com 3 idiomas, quando ele escolhe "Traduzir para todos os idiomas", então a
  paleta mostra 3 traduções com o nome do idioma e um Copiar em cada.
- Dado a IA sem modelo configurado, quando ele escolhe uma ação de IA, então a paleta mostra
  "Configure a IA em Configurações" com um botão que abre as configurações.
- Dado a paleta aberta, quando ele escolhe "Pesquisar no Google", então o navegador abre em
  `https://www.google.com/search?q=<texto>` e a paleta fecha.
- Dado a paleta aberta, quando ele aperta Esc ou clica fora dela, então a paleta fecha.

## Como testar no fim
1. Rodar `Grifo.exe` gerado pelo PyInstaller (ou `uv run grifo` no Windows).
2. Ver o ícone na bandeja; abrir Configurações, preencher endereço, modelo e chave, clicar em
   Testar conexão: aparece "Conexão OK".
3. No Bloco de Notas, escrever "eu nao sabia que ia xover hoje" e selecionar.
4. Ctrl+Alt+Espaço, digitar "corr", Enter: aparece a frase corrigida. Clicar em Substituir: a
   frase no Bloco de Notas é trocada.
5. Selecionar de novo, Ctrl+Alt+Espaço, "Traduzir para todos os idiomas": aparecem as três
   traduções. Copiar uma e colar.
6. Selecionar de novo, Ctrl+Alt+Espaço, "maiu", Enter: texto em maiúsculas.
7. Selecionar de novo, Ctrl+Alt+Espaço, "Pesquisar no Google": abre o navegador.
8. Abrir a paleta e apertar Esc: ela fecha.

## Restrições
- Python 3.12, PySide6, Windows 10/11.
- Testes automáticos rodam no WSL/Linux (Qt em modo `offscreen`) e nunca chamam um serviço de
  IA de verdade nem tocam no teclado/área de transferência reais.
- Nenhuma chave de API no repositório.
- Textos da interface em português do Brasil.
- Licença GPL-3.0 (mantida do fork).
