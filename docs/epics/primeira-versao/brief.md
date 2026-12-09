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

As ações de IA usam, por padrão, o **plano do ChatGPT do Bruno**: ele clica em
**Continue with ChatGPT** nas configurações, entra no navegador e o Grifo passa a usar o uso
incluído no plano (recurso oficial "Sign in with ChatGPT" para apps open-source, lançado no
DevDay 2026), sem chave de API e sem cobrança à parte. A paleta mostra "Usando plano do
ChatGPT · Gerenciar uso".

Como alternativa, a IA pode ser qualquer API compatível com a OpenAI (OpenAI com chave,
OpenRouter, Ollama, LM Studio), com endereço, modelo e chave nas configurações ou a chave na
variável de ambiente `GRIFO_AI_API_KEY`.

## Escopo
- Incluído:
  - Projeto Python novo (uv, pytest, ruff) com o pacote `grifo`.
  - Configurações em JSON em `%APPDATA%\Grifo\config.json`; segredos (tokens do ChatGPT e
    chave da API) num arquivo cifrado com a DPAPI do Windows; chave da API também pela
    variável `GRIFO_AI_API_KEY`.
  - Login com o ChatGPT (OAuth no navegador), uso do plano pela Responses API, escolha do
    modelo, sair da conta, aviso de uso do plano e link "Gerenciar uso".
  - Atalho global, captura do texto selecionado e ícone na bandeja (Windows).
  - Paleta com busca, navegação por teclado e exibição de resultados.
  - Provedor alternativo: API compatível com OpenAI (chat completions, sem streaming).
  - As ações de IA, iguais nos dois provedores.
  - Ações locais (maiúsculas, minúsculas, remover quebras, pesquisar).
  - Substituir (cola o resultado no lugar da seleção).
  - Janela de configurações.
  - Executável para Windows (PyInstaller) e iniciar com o Windows (opcional, nas configurações).
- Fora de escopo:
  - macOS e Linux (o código isola o que é do Windows, mas só o Windows é suportado).
  - Barra de ícones flutuante sobre a seleção (só a paleta por atalho).
  - Tradutores sem IA (Google, DeepL, LibreTranslate), OCR e leitura em voz alta.
  - Criar ou editar ações e prompts pela interface.
  - Mostrar a resposta da IA aparecendo aos poucos (o texto aparece de uma vez, mesmo
    quando o ChatGPT responde em streaming).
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
- Dado o Grifo sem login no ChatGPT, quando ele clica em "Continue with ChatGPT" e entra no
  navegador, então as configurações mostram "Conectado como <email>", a lista de modelos e,
  só na primeira vez, o aviso "Você está usando seu plano do ChatGPT".
- Dado o provedor ChatGPT conectado, quando a paleta abre, então o rodapé mostra "Usando
  plano do ChatGPT · Gerenciar uso".
- Dado o limite de uso do plano atingido, quando ele escolhe uma ação de IA, então a paleta
  mostra "Limite de uso do seu plano do ChatGPT atingido" com o botão "Gerenciar uso".
- Dado o provedor ChatGPT sem login, quando ele escolhe uma ação de IA, então a paleta
  mostra "Entre com o ChatGPT em Configurações" com um botão para entrar.
- Dado o provedor compatível sem modelo configurado, quando ele escolhe uma ação de IA,
  então a paleta mostra "Configure a IA em Configurações" com um botão que abre as
  configurações.
- Dado a paleta aberta, quando ele escolhe "Pesquisar no Google", então o navegador abre em
  `https://www.google.com/search?q=<texto>` e a paleta fecha.
- Dado a paleta aberta, quando ele aperta Esc ou clica fora dela, então a paleta fecha.

## Como testar no fim
1. Rodar `Grifo.exe` gerado pelo PyInstaller (ou `uv run grifo` no Windows).
2. Ver o ícone na bandeja; abrir Configurações, clicar em "Continue with ChatGPT", entrar
   no navegador e voltar: aparece "Conectado como <email>" e o aviso do plano. Escolher um
   modelo e clicar em Testar conexão: aparece "Conexão OK".
3. No Bloco de Notas, escrever "eu nao sabia que ia xover hoje" e selecionar.
4. Ctrl+Alt+Espaço, digitar "corr", Enter: aparece a frase corrigida. Clicar em Substituir: a
   frase no Bloco de Notas é trocada.
5. Selecionar de novo, Ctrl+Alt+Espaço, "Traduzir para todos os idiomas": aparecem as três
   traduções. Copiar uma e colar.
6. Selecionar de novo, Ctrl+Alt+Espaço, "maiu", Enter: texto em maiúsculas.
7. Selecionar de novo, Ctrl+Alt+Espaço, "Pesquisar no Google": abre o navegador.
8. Abrir a paleta e apertar Esc: ela fecha.
9. Nas configurações, trocar para "API compatível com OpenAI" (ex.: Ollama em
   `http://localhost:11434/v1`), Testar conexão, e repetir o passo 4.
10. Voltar para ChatGPT, clicar em Sair: volta para "Continue with ChatGPT".

## Restrições
- Python 3.12, PySide6, Windows 10/11.
- Testes automáticos rodam no WSL/Linux (Qt em modo `offscreen`) e nunca chamam um serviço de
  IA de verdade nem tocam no teclado/área de transferência reais.
- Nenhuma chave de API ou token no repositório, em logs ou em mensagens de erro.
- Seguir as diretrizes de interface da OpenAI para "Sign in with ChatGPT" (botão, aviso do
  plano, "Gerenciar uso").
- Textos da interface em português do Brasil.
- Licença GPL-3.0 (mantida do fork).
