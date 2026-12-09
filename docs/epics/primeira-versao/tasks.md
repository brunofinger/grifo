# Tarefas — Primeira versão do Grifo

Cada tarefa tem critérios verificáveis por teste. Marque `[x]` ao concluir.
Comandos de verificação (sempre): `uv run pytest` (inclui cobertura ≥ 90% e as regras de
arquitetura/docstrings) e `uv run ruff check .`. Tarefas que mexem em `adapters/windows/`
também rodam `scripts/test-windows.ps1` no Windows.

Regras para toda tarefa: docstrings Google em tudo, testes unitários para todo código novo
e, para todo bug encontrado, um teste de regressão `test_bug_<descrição>` no mesmo commit da
correção.
Nenhum teste acessa rede, abre navegador, usa conta/chave real ou toca no teclado e na área
de transferência reais.

## T1 — Esqueleto do projeto Python  ·  [x]
- `pyproject.toml` (uv, Python 3.12, PySide6, httpx; dev: pytest, pytest-qt, ruff), pacote
  `src/grifo`, entrypoint `grifo`, `python -m grifo --version`.
- Aceite:
  - `uv run grifo --version` imprime `grifo 0.1.0`.
  - `uv run pytest` e `uv run ruff check .` saem com código 0.

## T2 — Configurações (`adapters/storage/config.py`)  ·  [x]
- Aceite:
  - `load()` com arquivo ausente devolve os padrões do plano, com `ai_provider == "chatgpt"`
    e um `ext_agent_host_id` UUID gerado.
  - `save()` + `load()` no mesmo caminho devolve os mesmos valores (acentos em UTF-8) e o
    mesmo `ext_agent_host_id`.
  - JSON inválido ou com chaves desconhecidas → padrões / chaves ignoradas, sem exceção;
    `ai_provider: "xyz"` vira `"chatgpt"`.
  - O JSON salvo não tem nenhum campo de chave ou token.

## T3 — Cofre de segredos (`adapters/storage/vault.py`)  ·  [x]
- Aceite (cipher falso reversível, pasta temporária):
  - `set_api_key("k")` → `get_api_key()` devolve `"k"`; o texto `k`/tokens não aparecem em
    claro no `vault.bin`; `set_api_key("")` apaga.
  - Com `GRIFO_AI_API_KEY=" env-k "`, `get_api_key()` devolve `"env-k"` mesmo com outra chave
    salva; variável vazia/ausente → usa a salva; `OPENAI_API_KEY` é ignorada.
  - `set_chatgpt(tokens)` → `get_chatgpt()` devolve os mesmos campos; `set_chatgpt(None)` apaga
    sem perder a chave da API.
  - Arquivo corrompido ou que não decifra → `get_chatgpt() is None` e `get_api_key() == ""`,
    sem exceção.
  - A escrita é atômica (nada de arquivo pela metade se `os.replace` não rodar).

## T4 — Ações locais e filtro (`core/actions.py`, `core/textfilter.py`)  ·  [x]
- Aceite:
  - `default_actions(["Inglês", "Espanhol"])` começa com `ai_fix`, `ai_translate:Inglês`,
    `ai_translate:Espanhol`, `ai_translate_all` e termina com `uppercase`, `lowercase`,
    `remove_line_breaks`, `web_search`.
  - `default_actions(["Inglês"])` não tem `ai_translate_all`.
  - `run_local("uppercase", "ação rápida") == TextResult("AÇÃO RÁPIDA")`.
  - `run_local("remove_line_breaks", "linha um\r\nlinha  dois\nfim ") == TextResult("linha um linha dois fim")`.
  - `run_local("web_search", "fibra & saúde")` → `OpenUrlResult` começando por
    `https://www.google.com/search?q=` sem espaço nem `&` literais no texto.
  - `filter_actions(acoes, "MAIU")` e `"maiú"` → só "Maiúsculas"; `"navegador"` →
    "Pesquisar no Google"; `""` → todas na ordem.
  - `ActionError("x", kind="usage_limit").kind == "usage_limit"`; padrão `"generic"`.

## T4.1 — Arquitetura em camadas, docstrings e cobertura  ·  [x]
- Mover os módulos para `core/` e `adapters/`, `tests/` espelhando `src/grifo`.
- Aceite:
  - `tests/test_architecture.py` falha se uma camada importar o que não pode ou se faltar
    docstring em qualquer módulo, classe ou função.
  - ruff com `D` + `DOC` (convenção google) sem erros.
  - `uv run pytest` falha com cobertura abaixo de 90%.
  - `scripts/test-windows.ps1` roda os testes da DPAPI no Windows.

## T5 — Prompts e provedor compatível (`core/prompts.py`, `core/ports.py`, `adapters/ai/compatible.py`)  ·  [x]
- Aceite (`httpx.MockTransport`):
  - `prompt_for("ai_translate:Inglês", "oi")` → `Prompt` com as `instructions` do plano e
    `user` contendo "Traduza o texto abaixo para Inglês" e "oi"; `prompt_for("uppercase", "oi") is None`.
  - `check_ready` com modelo `"  "` → `ActionError(kind="not_configured")`; chave vazia aceita.
  - `endpoint("https://api.openai.com/v1/")` → `.../v1/chat/completions`; já completo volta igual.
  - O corpo enviado tem `model`, mensagens system+user, `temperature` 0.2 e `stream` False.
  - 200 com content `"  Olá "` → `"Olá"`; `{}` → "A IA devolveu uma resposta vazia"; não-JSON
    → "Resposta inválida da IA"; 401 `{"error":{"message":"bad key"}}` → "A IA respondeu com
    erro 401: bad key".
  - Chave `"k"` → `Authorization: Bearer k`; chave vazia → sem `Authorization`.
  - Timeout → "A IA não respondeu em 30 s"; conexão → começa com "Não foi possível conectar à IA".

## T6 — Login com o ChatGPT (`adapters/ai/chatgpt_auth.py`)  ·  [x]
- Aceite (`httpx.MockTransport`, navegador falso):
  - `make_pkce()`: `challenge == base64url(sha256(verifier))` sem `=`; dois PKCE diferentes.
  - `authorize_url(first_time=True)` tem `client_id=dynamic_agent_client`,
    `agent_name_hint=Grifo`, `ext_agent_host_id`, `response_type=code`, `scope` exato do plano,
    `resource=https://api.openai.com/v1`, `code_challenge_method=S256`, `state`, `nonce` e
    `redirect_uri` com `127.0.0.1` e `/auth/callback`.
  - `authorize_url(first_time=False, client_id="oaiapp_x", login_hint="a@b.c")` não tem
    `agent_name_hint` e tem `client_id=oaiapp_x` e `login_hint`.
  - `parse_callback` com `state` diferente ou `error=access_denied` → `AuthError`.
  - `exchange_code` envia form com `grant_type=authorization_code`, `code_verifier`, mesmo
    `redirect_uri` e `resource`; devolve tokens com `expires_at = agora + expires_in` e o
    e-mail do `id_token`.
  - Scope devolvido sem `chatgpt.tokens.use.direct` → `AuthError("Você não autorizou o uso do plano do ChatGPT no Grifo")`.
  - `refresh` envia `grant_type=refresh_token` com o `client_id` emitido (nunca
    `dynamic_agent_client`), sem `scope`, e devolve o **novo** `refresh_token`.
  - `refresh` com `invalid_grant` ou `refresh_token_reused` → `SessionExpired`; 503 ou falha
    de rede → `AuthError` (não `SessionExpired`).
  - Duas threads chamando o refresh protegido ao mesmo tempo fazem **uma** requisição.
  - `revoke` lê o `revocation_endpoint` do discovery e envia `token`, `token_type_hint`,
    `client_id`; falha de rede ainda apaga os tokens locais.
  - `sign_in` de ponta a ponta: servidor local sobe antes de `open_browser` ser chamado; o
    navegador falso faz GET no `redirect_uri` com `code` e `state` certos; os tokens vão para
    o cofre; porta 1455 ocupada → usa outra porta.
  - Nenhum token aparece em mensagens de erro (verificar o texto das exceções).
  - `id_token` com `nonce`, audiência, emissor, assinatura ou expiração errados → `AuthError`.
  - Callback de reautorização sem `client_id` usa o pendente; com outro `client_id` → `AuthError`.
  - `invalid_client` no refresh → `SessionExpired(reset_registration=True)`.
  - `Settings.chatgpt_client_id` guarda o ID emitido entre logins.

## T7 — Provedor ChatGPT na Responses API (`adapters/ai/chatgpt.py`, `adapters/ai/factory.py`)  ·  [x]
- Aceite (`httpx.MockTransport` devolvendo SSE):
  - Sem tokens → `ActionError(kind="sign_in")`; sem modelo → `ActionError(kind="not_configured")`.
  - O corpo enviado tem `model`, `instructions`, `input` com 1 mensagem user, `store` False e
    `stream` True, e **não** tem `temperature`, `max_output_tokens`, `metadata` nem
    `role: system`.
  - SSE com deltas "Olá", ", mundo" e `response.completed` → `"Olá, mundo"`.
  - SSE que termina sem `response.completed` → erro; `response.failed` com
    `subscription_sharing_usage_limit_exceeded` → `ActionError(kind="usage_limit")`.
  - HTTP 429 com esse código → `ActionError(kind="usage_limit")`; 403 `not_eligible` →
    "Sua conta do ChatGPT não pode usar o plano no Grifo"; 503 `usage_unavailable` → tenta de
    novo uma vez e então dá a mensagem de indisponível; `{"detail": "x"}` → "O ChatGPT recusou
    o pedido: x".
  - Token a 60 s de expirar → faz refresh antes da chamada e salva os novos tokens.
  - 401 na primeira chamada → refresh e nova tentativa; 401 de novo → `kind="sign_in"` e
    tokens apagados.
  - `list_models` devolve só os `visibility == "list"`, como `(slug, display_name)`.
  - `get_provider` (em `adapters/ai/factory.py`) devolve `CompatibleProvider` com `ai_provider="compatible"` e
    `ChatGPTProvider` com `"chatgpt"`.

## T8 — Executor (`core/executor.py`)  ·  [x]
- Aceite (provedor falso):
  - Texto `"   "` → `ActionError("Nenhum texto selecionado")`; chave `"xyz"` →
    `ActionError("Ação desconhecida: xyz")`.
  - `ai_fix` com provedor respondendo "texto certo" → `TextResult("texto certo")`.
  - `ai_translate_all` com 3 idiomas → `MultiResult` com 3 itens na ordem; o provedor recebe
    3 chamadas.
  - Um idioma com erro → aquele item começa com "Erro: ", os outros normais.
  - Todos com `usage_limit` → propaga `ActionError(kind="usage_limit")`.
  - `check_ready` falhando → erro antes de qualquer `complete`.
  - `uppercase` vai para `run_local` sem chamar o provedor.

## T9 — Camada do Windows e captura da seleção (`adapters/windows/`, `adapters/selection.py`, `adapters/replace.py`)  ·  [ ]
- Aceite (com `FakeDesktop`):
  - `parse_hotkey("ctrl+alt+space")` → `(MOD_CONTROL|MOD_ALT|MOD_NOREPEAT, VK_SPACE)`;
    `"ctrl+shift+F12"` e `"win+g"` válidos; `"ctrl+"`, `"foo+a"` → `ValueError`.
  - `capture_selection` espera os modificadores soltarem antes de `send_copy`; clipboard
    "antigo" e cópia "novo" → devolve "novo" e termina com `set_clipboard("antigo")`.
  - Sequência do clipboard não muda até o timeout → devolve `""` e restaura.
  - Clipboard original `None` → termina com `clear_clipboard()`.
  - `replace_with` grava exatamente: get_clipboard, set_clipboard(texto), hide, sleep(150),
    send_paste, sleep(400), set_clipboard(antigo); vazio → `ActionError("Nada para substituir")`.
  - `adapters/windows/win32.py` só é importado no Windows (os testes no Linux não quebram).
  - Manual no Windows: `DpapiCipher().unprotect(DpapiCipher().protect(b"x")) == b"x"`.

## T10 — Paleta: lista, busca e navegação (`ui/palette/`, `services/palette_service.py`)  ·  [ ]
- Aceite (pytest-qt, offscreen):
  - Campo com placeholder "Buscar ação…" e todas as ações; primeiro item selecionado.
  - Texto de 80 caracteres → faixa com os 60 primeiros + "…" e "· 80 caracteres".
  - Digitar "xyz" → "Nenhuma ação encontrada para “xyz”".
  - Seta para baixo + Enter chama `run` com a segunda ação e o texto selecionado.
  - Ações de IA mostram a etiqueta "IA"; locais não.
  - Sem texto: mostra "Nenhum texto selecionado — …" e Enter não chama `run`.
  - Rodapé mostra "Usando plano do ChatGPT" e o link "Gerenciar uso" quando `footer_text`
    é do ChatGPT; clicar no link chama `open_url("https://chatgpt.com/settings/usage")`.
  - Esc fecha a janela.

## T11 — Resultados na paleta (`ui/palette/result_view.py`, `services/worker.py`)  ·  [ ]
- Aceite (pytest-qt):
  - Enquanto o worker não termina, o item mostra "Pensando…" (IA) / "Executando…" (local) e
    um segundo Enter não chama `run` de novo.
  - `TextResult("AÇÃO RÁPIDA")` → título "Maiúsculas", texto, botões Copiar, Substituir, Voltar
    nessa ordem; Copiar chama `copy` e mostra "Copiado"; Substituir e Ctrl+Enter chamam
    `replace`; Voltar volta à lista com a busca vazia.
  - `MultiResult` Inglês/Espanhol → dois blocos, dois Copiar, nenhum Substituir; o segundo
    Copiar chama `copy("Hola")`.
  - `OpenUrlResult` chama `open_url(url)` e fecha a paleta.
  - Erro `kind="not_configured"` → botão "Abrir configurações"; `kind="sign_in"` → "Entrar
    com o ChatGPT"; `kind="usage_limit"` → "Gerenciar uso" (abre a página de uso); outro erro
    → só a mensagem. Em todos, a paleta continua aberta.

## T12 — Janela de configurações (`ui/settings/`, `services/settings_service.py`)  ·  [ ]
- Aceite (pytest-qt, provedores e login falsos):
  - Escolher "API compatível com OpenAI" mostra Endereço/Modelo/Chave e esconde a seção
    ChatGPT; e vice-versa.
  - Desconectado: botão "Continue with ChatGPT"; clicar roda o login no worker e mostra
    "Aguardando o login no navegador…"; Cancelar interrompe.
  - Login ok → "Conectado como a@b.c", lista de modelos preenchida pelo `list_models`, link
    "Gerenciar uso" e botão "Sair".
  - Primeiro login abre o aviso "Você está usando seu plano do ChatGPT" uma vez só
    (`chatgpt_welcome_shown` vira True); no segundo login não abre.
  - "Sair" chama `revoke` e volta ao estado desconectado.
  - Chave é senha e vira texto ao clicar em mostrar; com `GRIFO_AI_API_KEY` definida o campo
    fica desabilitado com "Usando a variável de ambiente GRIFO_AI_API_KEY" e Salvar não grava chave.
  - Idiomas: adicionar " Francês " inclui "Francês"; "inglês" repetido ou vazio não muda;
    remover tira o item.
  - Atalho inválido desabilita Salvar e mostra "Atalho inválido".
  - Testar conexão mostra "Testando…" e depois "Conexão OK" (ou o erro) do provedor escolhido.
  - Salvar chama `save()` com os novos valores.

## T13 — Bandeja, atalho global e app (`ui/tray.py`, `adapters/windows/hotkey.py`, `app.py`)  ·  [ ]
- Aceite:
  - Menu da bandeja tem "Abrir paleta", "Configurações", "Sair" (pytest-qt).
  - O sinal `triggered` do listener chama `capture_selection` e abre a paleta com o texto
    (listener e desktop falsos).
  - Falha ao registrar o atalho mostra uma mensagem da bandeja com o atalho.
  - Segunda instância detecta a primeira via `QLocalServer` e sai com código 0.
  - `uv run grifo --demo "texto"` abre a paleta no Linux (teste de fumaça offscreen).
  - Manual no Windows: Ctrl+Alt+Espaço no Bloco de Notas abre a paleta com o texto.

## T14 — Executável e início com o Windows  ·  [ ]
- `packaging/grifo.spec` (PyInstaller `--onedir --windowed`, ícone), script
  `scripts/build-windows.ps1`, opção Iniciar com o Windows via `HKCU\...\Run`.
- Aceite:
  - Ligar/desligar "Iniciar com o Windows" grava/apaga o valor `Grifo` (registro falso).
  - Manual: `scripts/build-windows.ps1` gera `dist/Grifo/Grifo.exe`, que passa no roteiro
    "Como testar no fim" do brief, incluindo login com o ChatGPT e Corrigir texto usando o plano.
