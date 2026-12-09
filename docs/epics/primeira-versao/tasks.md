# Tarefas — Primeira versão do Grifo

Cada tarefa tem critérios verificáveis por teste. Marque `[x]` ao concluir.
Comandos de verificação (sempre): `uv run pytest` e `uv run ruff check .`.

## T1 — Esqueleto do projeto Python  ·  [x]
- `pyproject.toml` (uv, Python 3.12, PySide6, httpx, keyring; dev: pytest, pytest-qt, ruff),
  pacote `src/grifo`, entrypoint `grifo`, `python -m grifo --version`.
- Aceite:
  - `uv run grifo --version` imprime `grifo 0.1.0`.
  - `uv run pytest` e `uv run ruff check .` saem com código 0.

## T2 — Configurações (`config.py`)  ·  [ ]
- Aceite:
  - `load()` com arquivo ausente devolve `Settings()` com os padrões do plano.
  - `save()` + `load()` no mesmo caminho devolve os mesmos valores (inclui acentos em UTF-8).
  - JSON inválido ou com chaves desconhecidas → padrões / chaves ignoradas, sem exceção.
  - O JSON salvo não contém nenhuma chave de API.
  - `set_api_key("k")` / `get_api_key()` usam `keyring` com serviço `"Grifo"` (testado com
    backend falso); `set_api_key("")` apaga.
  - Com `GRIFO_AI_API_KEY=" env-k "` no ambiente, `get_api_key()` devolve `"env-k"` mesmo
    com outra chave no keyring; com a variável vazia ou ausente, usa o keyring.
  - `OPENAI_API_KEY` no ambiente é ignorada.
  - Keyring que lança exceção → `get_api_key()` devolve `""` sem propagar.

## T3 — Ações locais e filtro (`actions.py`, `textfilter.py`)  ·  [ ]
- Aceite:
  - `default_actions(["Inglês", "Espanhol"])` começa com `ai_fix`, `ai_translate:Inglês`,
    `ai_translate:Espanhol`, `ai_translate_all` e termina com `uppercase`, `lowercase`,
    `remove_line_breaks`, `web_search`.
  - `default_actions(["Inglês"])` não tem `ai_translate_all`.
  - `run_local("uppercase", "ação rápida") == TextResult("AÇÃO RÁPIDA")`.
  - `run_local("remove_line_breaks", "linha um\r\nlinha  dois\nfim ") == TextResult("linha um linha dois fim")`.
  - `run_local("web_search", "fibra & saúde")` → `OpenUrlResult` começando por
    `https://www.google.com/search?q=` sem espaço nem `&` literais no texto.
  - `filter_actions(acoes, "MAIU")` e `filter_actions(acoes, "maiú")` → só "Maiúsculas";
    `"navegador"` → "Pesquisar no Google"; `""` → todas na ordem.

## T4 — Cliente de IA e prompts (`ai.py`, `prompts.py`)  ·  [ ]
- Aceite (todos com `httpx.MockTransport`):
  - `validate` com modelo `"  "` → `ActionError("Configure a IA em Configurações")`; chave
    vazia é aceita.
  - `endpoint("https://api.openai.com/v1/")` → `.../v1/chat/completions`; já completo volta igual.
  - `build_body` tem `model`, `messages`, `temperature` 0.2 e `stream` False.
  - Resposta 200 com content `"  Olá "` → `"Olá"`; `{}` → "A IA devolveu uma resposta vazia";
    corpo não-JSON → "Resposta inválida da IA".
  - 401 com `{"error":{"message":"bad key"}}` → "A IA respondeu com erro 401: bad key".
  - Com chave `"k"` envia `Authorization: Bearer k`; com chave vazia não envia `Authorization`.
  - Timeout → "A IA não respondeu em 30 s"; erro de conexão → começa com
    "Não foi possível conectar à IA".
  - `messages_for("ai_translate:Inglês", "oi")` → 2 mensagens (system, user), user contém
    "Traduza o texto abaixo para Inglês" e "oi"; `messages_for("uppercase", "oi") is None`.
  - `test_connection` → "Conexão OK".

## T5 — Executor (`executor.py`)  ·  [ ]
- Aceite:
  - Texto `"   "` → `ActionError("Nenhum texto selecionado")`; chave `"xyz"` →
    `ActionError("Ação desconhecida: xyz")`.
  - `ai_fix` com mock respondendo "texto certo" → `TextResult("texto certo")`.
  - `ai_translate_all` com 3 idiomas → `MultiResult` com 3 itens na ordem e 3 requisições.
  - Um idioma com erro 500 → aquele item com valor começando por "Erro: ", os outros normais.
  - Modelo vazio → `ActionError("Configure a IA em Configurações")` sem nenhuma requisição.
  - `uppercase` continua indo para `run_local`.

## T6 — Camada do Windows e captura da seleção (`platform/`, `selection.py`, `replace.py`)  ·  [ ]
- Aceite (com `FakeDesktop`):
  - `parse_hotkey("ctrl+alt+space")` → `(MOD_CONTROL|MOD_ALT|MOD_NOREPEAT, VK_SPACE)`;
    `"ctrl+shift+F12"` e `"win+g"` válidos; `"ctrl+"`, `"foo+a"` → `ValueError`.
  - `capture_selection`: espera os modificadores soltarem antes de `send_copy`; com o
    clipboard "antigo" e a cópia "novo" devolve "novo" e termina com `set_clipboard("antigo")`.
  - Quando a sequência do clipboard não muda até o timeout, devolve `""` e restaura.
  - Clipboard original vazio (`None`) → termina com `clear_clipboard()`.
  - `replace_with` grava exatamente: get_clipboard, set_clipboard(texto), hide, sleep(150),
    send_paste, sleep(400), set_clipboard(antigo).
  - `replace_with(desktop, "")` → `ActionError("Nada para substituir")`.
  - `platform/windows.py` só é importado no Windows (import no Linux não quebra os testes).

## T7 — Paleta: lista, busca e navegação (`ui/palette.py`)  ·  [ ]
- Aceite (pytest-qt, offscreen):
  - Mostra o campo com placeholder "Buscar ação…" e todas as ações; primeiro item selecionado.
  - Texto de 80 caracteres → faixa com os 60 primeiros + "…" e "· 80 caracteres".
  - Digitar "xyz" → "Nenhuma ação encontrada para “xyz”".
  - Seta para baixo + Enter chama `run` com a segunda ação e o texto selecionado.
  - Ações de IA mostram a etiqueta "IA"; locais não.
  - Sem texto: mostra "Nenhum texto selecionado — …" e Enter não chama `run`.
  - Esc fecha a janela.

## T8 — Resultados na paleta (`ui/result_view.py`, `ui/worker.py`)  ·  [ ]
- Aceite (pytest-qt):
  - Enquanto o worker não termina, o item mostra "Pensando…" (IA) / "Executando…" (local) e
    um segundo Enter não chama `run` de novo.
  - `TextResult("AÇÃO RÁPIDA")` → título "Maiúsculas", texto, botões Copiar, Substituir, Voltar
    nessa ordem.
  - Copiar chama `copy("AÇÃO RÁPIDA")` e o botão mostra "Copiado".
  - Substituir e Ctrl+Enter chamam `replace("AÇÃO RÁPIDA")`.
  - Voltar mostra a lista de novo com a busca vazia.
  - `MultiResult` com Inglês/Espanhol → dois blocos, dois Copiar, nenhum Substituir; o segundo
    Copiar chama `copy("Hola")`.
  - `OpenUrlResult` chama `open_url(url)` e fecha a paleta.
  - Erro "Configure a IA em Configurações" mostra o botão "Abrir configurações" que chama
    `open_settings()`; outro erro mostra "Não foi possível executar: <erro>" e não fecha.

## T9 — Janela de configurações (`ui/settings_window.py`)  ·  [ ]
- Aceite (pytest-qt):
  - Campos "Endereço da API", "Modelo", "Chave da API", "Idiomas para tradução", "Atalho",
    "Iniciar com o Windows" carregados de `Settings`.
  - Chave é senha e vira texto ao clicar em mostrar.
  - Adicionar " Francês " inclui "Francês"; adicionar "inglês" com "Inglês" na lista ou vazio
    não muda; remover tira o item.
  - Atalho inválido desabilita Salvar e mostra "Atalho inválido".
  - Testar conexão mostra "Testando…" e depois "Conexão OK" (ou o erro).
  - Salvar chama `save()` com os novos valores e `set_api_key` com a chave.
  - Com `GRIFO_AI_API_KEY` definida, o campo da chave fica desabilitado com o texto
    "Usando a variável de ambiente GRIFO_AI_API_KEY" e Salvar não chama `set_api_key`.

## T10 — Bandeja, atalho global e app (`ui/tray.py`, `platform/hotkey.py`, `app.py`)  ·  [ ]
- Aceite:
  - Menu da bandeja tem "Abrir paleta", "Configurações", "Sair" (pytest-qt).
  - O sinal `triggered` do listener chama `capture_selection` e abre a paleta com o texto
    (listener e desktop falsos).
  - Falha ao registrar o atalho mostra uma mensagem da bandeja com o atalho.
  - Segunda instância detecta a primeira via `QLocalServer` e sai com código 0.
  - `uv run grifo --demo "texto"` abre a paleta no Linux (teste de fumaça offscreen).
  - Teste manual no Windows: Ctrl+Alt+Espaço no Bloco de Notas abre a paleta com o texto.

## T11 — Executável e início com o Windows  ·  [ ]
- `packaging/grifo.spec` (PyInstaller `--onedir --windowed`, ícone), script
  `scripts/build-windows.ps1`, opção Iniciar com o Windows via `HKCU\...\Run`.
- Aceite:
  - Teste: ligar/desligar "Iniciar com o Windows" grava/apaga o valor `Grifo` (registro falso).
  - Manual: `scripts/build-windows.ps1` gera `dist/Grifo/Grifo.exe` que roda o roteiro
    "Como testar no fim" do brief.
