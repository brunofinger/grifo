# Plano técnico — Primeira versão do Grifo

## Stack
| Parte | Escolha |
|---|---|
| Linguagem | Python 3.12 |
| Interface | PySide6 (Qt 6) |
| Projeto e dependências | uv (`pyproject.toml`, `uv.lock`) |
| HTTP (IA e OAuth) | httpx (inclui leitura de SSE com `client.stream`) |
| Validação do `id_token` | PyJWT + cryptography (RS256 pelo JWKS) |
| IA — provedor padrão | **ChatGPT**: "Sign in with ChatGPT" (OAuth 2.0 + PKCE, app open-source) e Responses API usando o plano do usuário |
| IA — provedor alternativo | **API compatível com OpenAI** (chat completions): OpenAI com chave, OpenRouter, Ollama, LM Studio |
| Segredos (tokens, chave) | arquivo cifrado com DPAPI do Windows (`CryptProtectData` via ctypes); chave da API também pela variável `GRIFO_AI_API_KEY` |
| Windows (atalho, teclado, foco) | ctypes sobre a API Win32 (`RegisterHotKey`, `SendInput`, `GetAsyncKeyState`) |
| Testes | pytest + pytest-qt (Qt `offscreen`) |
| Lint/format | ruff |
| Executável | PyInstaller (`--onedir`, `--windowed`) |

## Arquitetura
Um processo só (um `.exe`), em camadas. As dependências apontam para dentro:

```
ui  →  services  →  core  ←  adapters
app.py (raiz de composição) liga os adaptadores reais aos serviços
```

| Camada | O que tem | Não pode importar |
|---|---|---|
| `core/` | regras puras: ações, prompts, busca, executor, interfaces (`ports.py`) | PySide6, httpx, ctypes/winreg, adapters, services, ui |
| `adapters/` | disco (config, cofre), IA (ChatGPT, compatível), Windows | PySide6, services, ui; ctypes/winreg só em `adapters/windows/` |
| `services/` | o que a interface chama: rodar ação, copiar, substituir, login, modelos, salvar | ui, ctypes/winreg |
| `ui/` | janelas Qt: paleta (pop-up), configurações (painel de controle), bandeja | httpx, ctypes/winreg, adapters |
| `app.py` | monta tudo: escolhe os adaptadores reais e entrega aos serviços e à UI | — |

As regras são verificadas por `tests/test_architecture.py`, que também exige docstring em
todo módulo, classe e função.

## Estrutura
```
src/grifo/
  __init__.py, __main__.py
  app.py                    # raiz de composição + linha de comando
  core/
    ports.py                # Protocols: Cipher, Provider, Desktop
    actions.py              # Action, resultados, ActionError, default_actions, run_local
    prompts.py              # prompt_for
    textfilter.py           # normalize, filter_actions
    executor.py             # execute(key, text, languages, provider)
  adapters/
    storage/
      config.py             # Settings + JSON
      vault.py              # SecretStore (cofre cifrado)
    ai/
      factory.py            # get_provider(settings, store, client)
      compatible.py         # CompatibleProvider (chat completions)
      chatgpt_auth.py       # Sign in with ChatGPT (OAuth + PKCE)
      chatgpt.py            # ChatGPTProvider (Responses API)
    windows/                # só importado no Windows
      win32.py              # DPAPI, SendInput, clipboard, registro
      hotkey.py             # parse_hotkey + HotkeyListener
    selection.py            # capture_selection(desktop)
    replace.py              # replace_with(desktop, text, hide)
  services/
    palette_service.py      # ações, executar, copiar, substituir, abrir URL
    settings_service.py     # carregar/salvar, login/logout, modelos, testar conexão
    worker.py               # roda serviços no QThreadPool e devolve por sinal
  ui/
    common/                 # tema e widgets compartilhados
    palette/                # pop-up: window.py, action_list.py, result_view.py
    settings/               # painel de controle: window.py, ai_section.py,
                            #   general_section.py, chatgpt_welcome.py
    tray.py
tests/                      # espelha src/grifo: tests/core, tests/adapters, tests/services, tests/ui
  test_architecture.py      # camadas + docstrings
packaging/grifo.spec        # PyInstaller
scripts/test-windows.ps1    # testes que só rodam no Windows
```

Regras de ouro:
- **Tudo que toca no Windows fica em `adapters/windows/`**, atrás do Protocol `Desktop`. O
  resto recebe as implementações por parâmetro; os testes usam fakes. Assim tudo roda no WSL.
- **Rede só por um `httpx.Client` injetado.** Testes usam `httpx.MockTransport`; nenhum teste
  acessa a internet, abre navegador ou usa conta/chave real.

## Qualidade
- **Docstrings no estilo Google** em todo módulo, classe e função (inclusive privadas), com
  `Args`, `Returns`, `Raises` e `Attributes` quando couber. O ruff (`D` + `DOC`, convenção
  google) e o `test_architecture.py` falham se faltar.
- **Todo código novo vem com testes unitários.** Cobertura mínima de 90% (`pytest-cov`,
  `fail_under = 90`, com branches); só `adapters/windows/win32.py` fica fora da medição, e
  tem seus testes rodando no Windows (`scripts/test-windows.ps1`).
- **Todo bug encontrado ganha um teste de regressão** que falha antes da correção e passa
  depois, no mesmo commit da correção, com o nome `test_bug_<descrição>`.

## Fluxo principal
1. `HotkeyListener` recebe `WM_HOTKEY` e emite o sinal Qt `triggered` (vai para a thread
   principal).
2. `app.on_hotkey()`: `text = capture_selection(desktop)`; abre a `PaletteWindow` perto do
   cursor.
3. O usuário escolhe uma ação → `Worker` roda `executor.execute(...)` no `QThreadPool` com o
   provedor configurado → resultado por sinal → `ResultView`.
4. Copiar → `QGuiApplication.clipboard().setText`; Substituir → `replace_with(desktop, text)`;
   `OpenUrl` → `QDesktopServices.openUrl` e fecha.

## Módulos

### adapters/storage/config.py
```python
@dataclass
class Settings:
    ai_provider: str = "chatgpt"                    # "chatgpt" | "compatible"
    chatgpt_model: str = ""                          # slug escolhido da lista de modelos
    chatgpt_email: str = ""                          # só para exibir "Conectado como …"
    chatgpt_welcome_shown: bool = False
    ext_agent_host_id: str = ""                      # uuid4 gerado na primeira execução e nunca mais muda
    ai_base_url: str = "https://api.openai.com/v1"   # provedor compatível
    ai_model: str = ""                               # provedor compatível
    languages: list[str] = field(default_factory=lambda: ["Inglês", "Espanhol", "Português (Brasil)"])
    hotkey: str = "ctrl+alt+space"
    start_with_windows: bool = False

def config_path() -> Path            # %APPDATA%\Grifo\config.json (ou ~/.config/grifo fora do Windows)
def load(path: Path | None = None) -> Settings   # ausente/inválido → padrões; chaves desconhecidas ignoradas;
                                                 # ai_provider inválido → "chatgpt"; gera ext_agent_host_id se vazio
def save(s: Settings, path: Path | None = None) -> None   # cria a pasta; JSON UTF-8, indent 2, escrita atômica
```
Nenhum segredo vai para o `config.json`.

### adapters/storage/vault.py
Um único arquivo `%APPDATA%\Grifo\vault.bin` com um JSON cifrado pela DPAPI do Windows
(só o mesmo usuário do Windows consegue decifrar). Motivo de não usar o Gerenciador de
Credenciais: ele limita cada segredo a 2.560 bytes, e os tokens do ChatGPT (JWT) podem passar
disso.
```python
class Cipher(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...

@dataclass
class ChatGPTTokens:
    client_id: str          # o ID emitido (oaiapp_…), nunca "dynamic_agent_client"
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float       # epoch em segundos (agora + expires_in)
    scope: str

class SecretStore:
    def __init__(self, path: Path, cipher: Cipher): ...
    def get_api_key(self, environ=os.environ) -> str   # GRIFO_AI_API_KEY (strip) primeiro; senão a salva; senão ""
    def api_key_from_env(self, environ=os.environ) -> str | None
    def set_api_key(self, key: str) -> None            # vazio → apaga
    def get_chatgpt(self) -> ChatGPTTokens | None
    def set_chatgpt(self, tokens: ChatGPTTokens | None) -> None   # None → apaga
```
- Escrita atômica (arquivo temporário + `os.replace`). Arquivo corrompido ou que não decifra
  → trata como vazio e registra aviso, nunca exceção.
- Só `GRIFO_AI_API_KEY` é lida do ambiente (não `OPENAI_API_KEY`).
- `Cipher` real: `adapters/windows/win32.py` (DPAPI). Fora do Windows (só desenvolvimento):
  `PlainCipher` que não cifra e grava com permissão 0600. Testes usam um cipher falso
  reversível e conferem que o texto puro não aparece no arquivo.
- Tokens nunca aparecem em logs, mensagens de erro ou URLs.

### core/actions.py
```python
class Kind(StrEnum): LOCAL = "local"; AI = "ai"; OPEN_URL = "open_url"

@dataclass(frozen=True)
class Action: key: str; name: str; description: str; kind: Kind

@dataclass(frozen=True)
class TextResult: value: str
@dataclass(frozen=True)
class LabeledText: label: str; value: str
@dataclass(frozen=True)
class MultiResult: items: list[LabeledText]
@dataclass(frozen=True)
class OpenUrlResult: url: str

class ActionError(Exception):
    def __init__(self, message: str, kind: str = "generic"): ...
    # kind: "generic" | "not_configured" | "sign_in" | "usage_limit"
    # a UI usa kind para escolher o botão (Abrir configurações / Entrar / Gerenciar uso)

def default_actions(languages: list[str]) -> list[Action]
def run_local(key: str, text: str) -> TextResult | OpenUrlResult
def remove_line_breaks(text: str) -> str
def search_url(text: str) -> str
```
Ordem de `default_actions` (chave · nome · descrição):
1. `ai_fix` · Corrigir texto · Corrige ortografia e gramática
2. para cada idioma `L`: `ai_translate:L` · Traduzir para L · Tradução por IA
3. `ai_translate_all` · Traduzir para todos os idiomas · Uma tradução por idioma
   — só quando há 2 ou mais idiomas
4. `ai_improve` · Melhorar texto · Deixa o texto mais claro
5. `ai_formal` · Mais formal · Reescreve em tom formal
6. `ai_casual` · Mais informal · Reescreve em tom informal
7. `ai_summarize` · Resumir · Resumo curto
8. `ai_explain` · Explicar · Explica em linguagem simples
9. `uppercase` · Maiúsculas · Converte para MAIÚSCULAS (LOCAL)
10. `lowercase` · Minúsculas · Converte para minúsculas (LOCAL)
11. `remove_line_breaks` · Remover quebras de linha · Junta as linhas num parágrafo (LOCAL)
12. `web_search` · Pesquisar no Google · Abre a busca no navegador (OPEN_URL)

Regras: `remove_line_breaks` troca qualquer sequência de espaços em branco (`\r\n`, `\n`, `\r`, tabs, espaços) por um espaço e
faz `strip()`. `search_url` = `https://www.google.com/search?q=` + `urllib.parse.quote_plus`.

### core/prompts.py
```python
@dataclass(frozen=True)
class Prompt: instructions: str; user: str
def prompt_for(key: str, text: str) -> Prompt | None
```
`instructions` é sempre:
`"Você é um assistente de escrita. Responda somente com o texto pedido, sem explicações, sem aspas e sem markdown, a não ser que a instrução peça outra coisa."`
`user` = instrução da ação + `\n"""\n<texto>\n"""`:
- `ai_fix`: "Corrija ortografia, digitação, acentuação e gramática do texto abaixo. Mantenha o idioma, o tom, a formatação e as quebras de linha. Se não houver erros, devolva o texto igual."
- `ai_translate:L`: "Traduza o texto abaixo para L. Mantenha a formatação e as quebras de linha."
- `ai_improve`: "Reescreva o texto abaixo para ficar mais claro e fluido, no mesmo idioma e com o mesmo sentido."
- `ai_formal`: "Reescreva o texto abaixo num tom formal e profissional, no mesmo idioma."
- `ai_casual`: "Reescreva o texto abaixo num tom informal e amigável, no mesmo idioma."
- `ai_summarize`: "Resuma o texto abaixo em até 3 frases, no mesmo idioma do texto."
- `ai_explain`: "Explique o texto abaixo em linguagem simples, em português do Brasil, em até 5 frases."
- Outras chaves → `None`.

### core/ports.py (Provider) e adapters/ai/factory.py
```python
class Provider(Protocol):
    name: str                                   # "ChatGPT" | "API compatível"
    def check_ready(self) -> None: ...          # lança ActionError se não dá para chamar
    def complete(self, prompt: Prompt) -> str: ...
    def test_connection(self) -> str: ...       # "Conexão OK"

def get_provider(settings, store: SecretStore, client: httpx.Client | None = None) -> Provider
```

### adapters/ai/compatible.py — API compatível com OpenAI (chat completions)
`CompatibleProvider(base_url, model, api_key: Callable[[], str], client=None)` — a chave é
lida a cada chamada (variável de ambiente ou cofre); sem `client`, cada chamada cria e fecha
o seu `httpx.Client`. Funções puras: `endpoint`, `build_body(model, prompt)`, `parse_response`.
- `check_ready`: `ai_base_url` ou `ai_model` vazios →
  `ActionError("Configure a IA em Configurações", kind="not_configured")`. Chave vazia é
  aceita (Ollama).
- `endpoint(base_url)`: tira `/` do fim e soma `/chat/completions` (se já tiver, mantém).
- Corpo: `{"model", "messages": [{"role":"system","content":instructions},{"role":"user","content":user}], "temperature": 0.2, "stream": False}`.
- `Authorization: Bearer <chave>` só com chave não vazia (`api_key()`, que o factory liga a `store.get_api_key`).
- Resposta: 2xx → `choices[0].message.content.strip()`; vazio → "A IA devolveu uma resposta
  vazia"; não-JSON → "Resposta inválida da IA"; outro status → "A IA respondeu com erro
  <status>: <error.message ou 200 primeiros caracteres>".
- Timeout 30 s → "A IA não respondeu em 30 s"; conexão → "Não foi possível conectar à IA: <erro>".

### adapters/ai/chatgpt_auth.py — Sign in with ChatGPT (app open-source)
Baseado na documentação oficial (`developers.openai.com/siwc/token-sharing-open-source/…`):
```python
AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL     = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"   # revocation_endpoint
RESOURCE      = "https://api.openai.com/v1"
SCOPE         = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
APP_NAME      = "Grifo"
PLAN_SCOPE    = "chatgpt.tokens.use.direct"

@dataclass(frozen=True)
class Pkce: verifier: str; challenge: str
def make_pkce() -> Pkce                     # verifier aleatório (secrets.token_urlsafe(64)); challenge = base64url(sha256), sem "="
def authorize_url(*, client_id, redirect_uri, state, nonce, pkce, host_id, first_time: bool,
                  login_hint: str | None = None) -> str
def parse_callback(path: str, expected_state: str) -> str   # devolve o code; state diferente ou error=… → AuthError
def exchange_code(client, *, client_id, code, verifier, redirect_uri) -> tuple[ChatGPTTokens, str]  # (tokens, email do id_token)
def refresh(client, tokens: ChatGPTTokens) -> ChatGPTTokens
def revoke(client, tokens: ChatGPTTokens) -> None
def sign_in(client, store, settings, open_browser, timeout_s=300) -> ChatGPTTokens   # orquestra tudo

class AuthError(Exception): ...
class SessionExpired(AuthError): ...        # precisa entrar de novo
```
Regras:
- `authorize_url`: `response_type=code`, `client_id`, `redirect_uri`, `scope=SCOPE`,
  `resource=RESOURCE`, `state`, `nonce`, `code_challenge`, `code_challenge_method=S256`,
  `ext_agent_host_id=<settings.ext_agent_host_id>`; na **primeira vez**
  `client_id=dynamic_agent_client` e `agent_name_hint=Grifo`; depois, o `client_id` emitido,
  sem `agent_name_hint`, com `login_hint=<email>` quando houver.
- Callback local: `http.server` numa thread em `127.0.0.1` (nunca `localhost`), caminho
  `/auth/callback`. Porta preferida `1455`; se ocupada, porta livre (só a porta pode variar).
  O servidor sobe **antes** de abrir o navegador. Responde uma página simples "Pronto, pode
  voltar ao Grifo." e fecha. Timeout de 5 min → `AuthError("Tempo de login esgotado")`.
- `exchange_code`: POST form em `TOKEN_URL` com `grant_type=authorization_code`, `client_id`,
  `code`, `code_verifier`, o **mesmo** `redirect_uri` e `resource`. O `client_id` emitido
  (`oaiapp_…`) vem no callback do primeiro registro e é guardado em `ChatGPTTokens.client_id`.
  Se o `scope` devolvido não contiver `chatgpt.tokens.use.direct` →
  `AuthError("Você não autorizou o uso do plano do ChatGPT no Grifo")`.
  O `id_token` é **validado** (exigência da doc oficial): assinatura RS256 pelo JWKS do
  `jwks_uri` da descoberta, emissor, audiência = ID emitido, expiração e o `nonce` desta
  tentativa (PyJWT com `cryptography`). O e-mail sai das declarações validadas.
- O ID emitido fica em `Settings.chatgpt_client_id` (não é segredo), para sobreviver a um
  logout ou sessão expirada; o callback de reautorização pode omitir `client_id`, e um
  `client_id` diferente do pendente é rejeitado. `invalid_client` no refresh descarta o
  registro (`SessionExpired(reset_registration=True)`) e o próximo login recomeça com
  `dynamic_agent_client`.
- `Session(store, client)` mantém o `access_token` válido: `tokens()` renova quando faltam
  menos de 120 s; `force_refresh(token_recusado)` renova após um 401, sem renovar de novo se
  outra thread já renovou. Sessão expirada apaga os tokens; erro temporário os mantém.
- `refresh`: POST form `grant_type=refresh_token`, `client_id` emitido, `refresh_token`,
  `resource`; sem `scope`. Guarda **sempre** o novo `refresh_token`. Erros `invalid_grant`,
  `invalid_refresh_token`, `token_expired`, `refresh_token_expired`,
  `refresh_token_invalidated`, `refresh_token_reused` → `SessionExpired`; falha de rede ou 5xx
  → `AuthError` sem apagar os tokens.
- Um `threading.Lock` garante um refresh por vez (a rotação do token não tolera corrida).
- `revoke` (botão Sair): pega `revocation_endpoint` do discovery e faz POST form com
  `token=<refresh_token>`, `token_type_hint=refresh_token`, `client_id`. 200 vazio = ok. Depois
  apaga os tokens locais mesmo se a revogação falhar por rede (e registra aviso).

### adapters/ai/chatgpt.py — Responses API com o plano do ChatGPT
```python
class ChatGPTProvider:
    def __init__(self, model: str, session: Session, client: httpx.Client, sleep=time.sleep): ...
    def list_models(self) -> list[tuple[str, str]]   # [(slug, display_name)] com visibility == "list"
```
- Os tokens vêm da `Session` da T6 (renovação e lock ficam lá); `get_provider` monta
  `Session(store, client)`.
- `check_ready`: sem tokens → `ActionError("Entre com o ChatGPT em Configurações", kind="sign_in")`;
  sem `chatgpt_model` → `ActionError("Escolha um modelo do ChatGPT em Configurações", kind="not_configured")`.
- Antes de cada chamada: se `expires_at - now() < 120` → `refresh` e salva. `SessionExpired`
  → apaga os tokens e `ActionError("Sua sessão do ChatGPT expirou. Entre de novo em Configurações", kind="sign_in")`.
- `complete`: `POST https://api.openai.com/v1/responses`, `Authorization: Bearer <access>`,
  `Content-Type: application/json`, corpo
  `{"model": chatgpt_model, "instructions": prompt.instructions, "input": [{"role": "user", "content": prompt.user}], "store": False, "stream": True}`.
  **Não** mandar `temperature`, `max_output_tokens`, `metadata`, `user`, nem mensagens com
  `role: system`. Lê o SSE com `client.stream(...)`: junta os `delta` de
  `response.output_text.delta`; sucesso **só** com `response.completed`; `response.failed`,
  `response.incomplete` ou `error` → erro. Resposta vazia → "A IA devolveu uma resposta vazia".
  Timeout total 60 s.
- 401 na primeira tentativa → um refresh e uma nova tentativa; de novo 401 → sessão expirada.
- Mapa de erros (código em `error.code`, no HTTP ou no evento `response.failed`):
  - `subscription_sharing_usage_limit_exceeded` (429) →
    `ActionError("Limite de uso do seu plano do ChatGPT atingido", kind="usage_limit")`
  - `subscription_sharing_user_not_eligible` (403) → "Sua conta do ChatGPT não pode usar o plano no Grifo"
  - `subscription_sharing_usage_unavailable` / `subscription_sharing_user_unavailable` (503) →
    uma nova tentativa após 1 s; depois "O uso do plano do ChatGPT está indisponível agora. Tente de novo"
  - `subscription_sharing_unsupported_capability` (400) → "Recurso não suportado pelo plano: <error.param>"
  - `subscription_sharing_invalid_user` (401) → sessão expirada (kind="sign_in")
  - corpo `{"detail": "..."}` antes do stream → "O ChatGPT recusou o pedido: <detail>"
  - outros → "O ChatGPT respondeu com erro <status>: <mensagem>"
- `list_models`: `GET https://api.openai.com/v1/models` com o token; resposta tem `models`
  com `slug`, `display_name`, `visibility`; mantém só `visibility == "list"`. Nunca fixar um
  nome de modelo no código.
- `test_connection`: `complete(Prompt(instructions=..., user="Responda apenas: OK"))` → "Conexão OK".

### core/executor.py
`execute(key, text, languages, provider) -> TextResult | MultiResult | OpenUrlResult`
(recebe `languages` e não `Settings`, porque o núcleo não importa adaptadores; `provider`
pode ser `None`, e aí só as ações locais funcionam)
- Texto vazio/só espaços → `ActionError("Nenhum texto selecionado")`; chave desconhecida →
  `ActionError("Ação desconhecida: <chave>")`.
- Chaves com `prompt_for` → `provider.check_ready()` → `provider.complete` → `TextResult`.
- `ai_translate_all` → `check_ready()` uma vez; uma chamada por idioma em paralelo
  (`ThreadPoolExecutor`, no máximo 4 ao mesmo tempo), na ordem da lista; sem idiomas →
  `ActionError(kind="not_configured")`; exceção inesperada num idioma vira "Erro: falha inesperada"; falha de um idioma vira
  `"Erro: <mensagem>"` só naquele item. Se **todos** falharem com `usage_limit` ou `sign_in`,
  propaga esse `ActionError` (para a UI mostrar o botão certo).
- Demais → `run_local`.

### core/textfilter.py
`normalize(s)`: minúsculas + remove acentos (`unicodedata` NFD, tira categoria `Mn`).
`filter_actions(actions, query)`: query vazia → todas na ordem; senão as que têm
`normalize(query.strip())` dentro de `normalize(name + " " + description)`.

### adapters/windows/
```python
class Desktop(Protocol):
    def get_clipboard(self) -> str | None: ...
    def set_clipboard(self, text: str) -> None: ...
    def clear_clipboard(self) -> None: ...
    def clipboard_sequence(self) -> int: ...  # GetClipboardSequenceNumber
    def modifiers_down(self) -> bool: ...  # Ctrl/Alt/Shift/Win ainda pressionados?
    def send_copy(self) -> None: ...  # Ctrl+C via SendInput
    def send_paste(self) -> None: ...  # Ctrl+V via SendInput
    def sleep(self, ms: int) -> None: ...
```
`win32.py` também implementa `DpapiCipher` (`CryptProtectData`/`CryptUnprotectData` via
ctypes, escopo do usuário) e o registro `HKCU\...\Run` (via `winreg`).
- `hotkey.parse_hotkey("ctrl+alt+space") -> (modifiers, vk)`: aceita ctrl, alt, shift, win,
  letras, dígitos, F1–F24, space, enter, tab; inválido → `ValueError`. `MOD_NOREPEAT` sempre.
- `HotkeyListener(QObject)`: `start(hotkey)`, `stop()`, sinal `triggered`, sinal
  `failed(str)` quando `RegisterHotKey` falha (atalho ocupado → notificação na bandeja).

### adapters/selection.py
`capture_selection(desktop, timeout_ms=400) -> str`:
1. espera até 500 ms os modificadores serem soltos (senão o Ctrl+C vira Ctrl+Alt+C);
2. `old = get_clipboard()`; `seq = clipboard_sequence()`;
3. `send_copy()`; espera (passos de 20 ms) até `clipboard_sequence() != seq` ou timeout;
4. se mudou, `text = get_clipboard() or ""`, senão `""`;
5. restaura: `old` não-`None` → `set_clipboard(old)`, senão `clear_clipboard()`;
6. devolve `text`.

### adapters/replace.py
`replace_with(desktop, text, hide)`: `old = get_clipboard()`; `set_clipboard(text)`;
`hide()` (fecha a paleta); `sleep(150)`; `send_paste()`; `sleep(400)`; restaura `old` como
acima. Vazio → `ActionError("Nada para substituir")`.

### ui/palette/ (pop-up)
`PaletteWindow(QWidget)`: `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint`,
560×440, posicionada perto do cursor dentro da tela; fecha ao perder o foco ou com Esc.
- Estado lista: `QLineEdit` (foco, placeholder "Buscar ação…"), faixa do texto (60 primeiros
  caracteres + "…" e "· N caracteres"), `QListWidget` com nome + descrição + etiqueta "IA",
  primeiro item selecionado, setas/Enter/duplo clique, estado vazio
  "Nenhuma ação encontrada para “<busca>”", e sem texto:
  "Nenhum texto selecionado — selecione um texto e aperte o atalho de novo." (não executa).
- Rodapé: com o provedor ChatGPT conectado, "Usando plano do ChatGPT · Gerenciar uso"
  (link para `https://chatgpt.com/settings/usage`), exigência das diretrizes da OpenAI; com o
  provedor compatível, "IA: <modelo>".
- Executando: item mostra "Pensando…" (IA) ou "Executando…" e ignora novos cliques.
- Recebe por injeção: `actions`, `run(key, text)`, `copy(text)`, `replace(text)`,
  `open_url(url)`, `open_settings()`, `footer_text` — para testar sem Windows nem rede.

### ui/palette/result_view.py
- `TextResult`: título (nome da ação), texto em `QPlainTextEdit` somente leitura, botões
  **Copiar** (vira "Copiado" por 1,5 s), **Substituir**, **Voltar**; `Ctrl+Enter` substitui,
  `Backspace` volta.
- `MultiResult`: um bloco por item (label em negrito, texto, Copiar), Voltar no fim, sem
  Substituir.
- Erro: mostra a mensagem do `ActionError`; botão conforme `kind`:
  `not_configured` → "Abrir configurações"; `sign_in` → "Entrar com o ChatGPT" (abre as
  configurações); `usage_limit` → **"Gerenciar uso"** como ação principal (abre
  `https://chatgpt.com/settings/usage`). A paleta continua aberta.

### ui/settings/ (painel de controle)
- **Provedor de IA**: opção "ChatGPT (usa o seu plano)" ou "API compatível com OpenAI".
- Seção ChatGPT:
  - Desconectado: botão **"Continue with ChatGPT"** (texto do botão conforme as diretrizes
    da OpenAI) → `Worker` roda `chatgpt_auth.sign_in(...)` abrindo o navegador; enquanto
    espera, "Aguardando o login no navegador…" e botão Cancelar.
  - Conectado: "Conectado como <email>", lista de modelos (`list_models`, carregada ao
    conectar e no botão Atualizar), link "Gerenciar uso", botão "Sair" (revoga e apaga).
  - No primeiro login com o plano, abre `ChatGPTWelcome` (uma vez só,
    `chatgpt_welcome_shown`): título "Você está usando seu plano do ChatGPT", texto "Os pedidos
    do Grifo usam o seu plano do ChatGPT. Você pode limitar ou acompanhar esse uso nas
    configurações do ChatGPT.", botões "Entendi" e "Gerenciar uso".
- Seção API compatível: Endereço da API, Modelo, Chave da API (senha com mostrar/ocultar).
  Com `GRIFO_AI_API_KEY` definida, o campo da chave fica desabilitado com o texto "Usando a
  variável de ambiente GRIFO_AI_API_KEY" e Salvar não grava chave.
- Comum: Idiomas para tradução (adicionar/remover; sem vazio nem repetido ignorando
  maiúsculas), Atalho (validado com `parse_hotkey`), Iniciar com o Windows, Testar conexão
  (do provedor selecionado), Salvar, Cancelar. Salvar grava o JSON, a chave no `SecretStore`
  e re-registra o atalho.

### ui/tray.py, services/ e app.py
Bandeja com ícone, tooltip "Grifo — Ctrl+Alt+Espaço", menu "Abrir paleta", "Configurações",
"Sair". Instância única com `QLocalServer`/`QLocalSocket` (segunda execução só avisa e sai).
`app.main()` monta tudo; fora do Windows, roda só com a paleta de demonstração
(`--demo "texto"`) para desenvolver no WSLg.

## Decisões
| Decisão | Alternativas | Motivo |
|---|---|---|
| App novo em Python + PySide6 | Continuar o fork do Pot (Rust + React) | Linguagem preferida do Bruno; o núcleo do app é pequeno |
| PySide6 | Tkinter, Flet, PyQt6 | Qt é o mesmo do Crow Translate, tem bandeja e janelas sem borda; LGPL (PyQt é GPL/comercial) |
| ctypes direto na Win32 | pynput, keyboard, pywin32 | Sem dependência extra; `RegisterHotKey` não precisa de hook global de teclado |
| Captura por Ctrl+C simulado | UI Automation | Funciona em quase todo programa; a área de transferência é restaurada |
| ChatGPT (plano) como provedor padrão | Só chave de API | O Bruno já paga o ChatGPT; a OpenAI permite oficialmente apps open-source usarem o plano (DevDay 2026) |
| Manter o provedor compatível com OpenAI | Só ChatGPT | Permite Ollama/LM Studio (local, grátis) e chave de API quando o plano acabar |
| Dois provedores atrás de um `Provider` | Um cliente com `if` | Executor e UI não sabem qual provedor é; cada um é testado isolado |
| Streaming no ChatGPT, sem streaming no compatível | Streaming nos dois | O ChatGPT exige `stream: true`; no compatível, trechos curtos não precisam |
| Segredos em arquivo DPAPI | Gerenciador de Credenciais (keyring); JSON | Tokens JWT passam do limite de 2.560 bytes do Gerenciador; DPAPI é a mesma proteção, sem limite e sem dependência |
| Chave da API também por `GRIFO_AI_API_KEY` | Só digitada no app | Prático para quem já guarda chaves em variáveis |
| Protocol `Desktop` e `httpx.Client` injetados | Testar só no Windows | Testes rodam no WSL e em CI Linux, sem rede |
| PyInstaller `--onedir` | Nuitka, `--onefile` | Build simples e abre mais rápido que onefile |

## Riscos
- "Sign in with ChatGPT" ainda é **preview** → endpoints e regras podem mudar; tudo isolado em
  `adapters/ai/chatgpt*.py`, com o provedor compatível como alternativa.
- Significado de `earliest_refresh_at` não está documentado → ignorado nesta versão; refresh
  2 min antes de expirar.
- Limite semanal por app e janela de 5 h compartilhada (Plus) → erro `usage_limit` com
  "Gerenciar uso"; o Bruno pode trocar para o provedor compatível.
- Porta 1455 ocupada → usa outra porta livre (só a porta pode variar no `redirect_uri`).
- Login aberto num navegador que não volta para o Grifo → timeout de 5 min e botão Cancelar.
- Ctrl+C simulado com Ctrl/Alt ainda pressionados vira outro atalho → esperar os
  modificadores serem soltos (até 500 ms) antes de enviar.
- Programa que não copia nada (ou demora) → timeout de 400 ms e texto vazio, nunca trava.
- Programas que rodam como administrador não recebem `SendInput` de um processo comum → a
  paleta abre sem texto; documentado no README.
- Atalho ocupado por outro programa → `RegisterHotKey` falha → aviso na bandeja.
- Antivírus às vezes marca executáveis do PyInstaller → build `--onedir`, sem UPX.
- Modelos devolvem aspas/markdown → `instructions` pede só o texto; `strip()`.

## Ordem das tarefas
Ver `tasks.md`. Núcleo sem interface primeiro (T2–T8), depois Windows (T9), interface
(T10–T13) e empacotamento (T14).
