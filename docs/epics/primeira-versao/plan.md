# Plano técnico — Primeira versão do Grifo

## Stack
| Parte | Escolha |
|---|---|
| Linguagem | Python 3.12 |
| Interface | PySide6 (Qt 6) |
| Projeto e dependências | uv (`pyproject.toml`, `uv.lock`) |
| HTTP (IA) | httpx |
| Chave da IA | variável `GRIFO_AI_API_KEY`; senão keyring (Gerenciador de Credenciais do Windows) |
| Windows (atalho, teclado, foco) | ctypes sobre a API Win32 (`RegisterHotKey`, `SendInput`, `GetAsyncKeyState`) |
| Testes | pytest + pytest-qt (Qt `offscreen`) |
| Lint/format | ruff |
| Executável | PyInstaller (`--onedir`, `--windowed`) |

## Estrutura
```
src/grifo/
  __init__.py        # __version__
  __main__.py        # python -m grifo → app.main()
  app.py             # QApplication, bandeja, liga atalho → captura → paleta
  config.py          # Settings (dataclass), load/save JSON, chave via env ou keyring
  actions.py         # Action, resultados, default_actions(), run_local()
  ai.py              # AiConfig, endpoint, build_body, parse_response, complete()
  prompts.py         # messages_for(key, text)
  executor.py        # execute(key, text, settings, client) → Result
  textfilter.py      # normalize(), filter_actions()
  platform/
    __init__.py      # get_desktop(): escolhe a implementação real ou falha fora do Windows
    base.py          # Protocol Desktop (clipboard, send_copy, send_paste, modifiers_down, sleep)
    windows.py       # implementação Win32 via ctypes (só importada no Windows)
    hotkey.py        # parse_hotkey() puro + HotkeyListener (thread com RegisterHotKey)
  selection.py       # capture_selection(desktop) — Ctrl+C e restaura a área de transferência
  replace.py         # replace_with(desktop, text) — Ctrl+V e restaura a área de transferência
  ui/
    palette.py       # PaletteWindow
    result_view.py   # ResultView (texto único / múltiplo / erro)
    settings_window.py
    tray.py
    worker.py        # Worker (QRunnable) para rodar ações sem travar a UI
tests/               # um arquivo de teste por módulo
packaging/grifo.spec # PyInstaller
```

Regra de ouro: **tudo que toca no Windows fica atrás do Protocol `Desktop`** (`platform/`).
O resto do código recebe um `Desktop` por parâmetro, e os testes usam um `FakeDesktop` que
grava as chamadas. Assim todos os testes rodam no WSL.

## Fluxo principal
1. `HotkeyListener` (thread com loop de mensagens Win32) recebe `WM_HOTKEY` e emite um sinal
   Qt `triggered` (cruza para a thread principal).
2. `app.on_hotkey()`: `text = capture_selection(desktop)`; abre `PaletteWindow` perto do
   cursor com o texto.
3. O usuário escolhe uma ação → `Worker` roda `executor.execute(...)` no `QThreadPool` → o
   resultado volta por sinal → `ResultView`.
4. Copiar → `QGuiApplication.clipboard().setText`; Substituir → `replace_with(desktop, text)`;
   `OpenUrl` → `QDesktopServices.openUrl` e fecha.

## Módulos

### config.py
```python
@dataclass
class Settings:
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = ""
    languages: list[str] = field(default_factory=lambda: ["Inglês", "Espanhol", "Português (Brasil)"])
    hotkey: str = "ctrl+alt+space"
    start_with_windows: bool = False

def config_path() -> Path            # %APPDATA%\Grifo\config.json (ou ~/.config/grifo fora do Windows)
def load(path: Path | None = None) -> Settings   # arquivo ausente ou inválido → padrões; chaves desconhecidas ignoradas
def save(s: Settings, path: Path | None = None) -> None   # cria a pasta; JSON UTF-8 com indent 2
API_KEY_ENV = "GRIFO_AI_API_KEY"
def api_key_from_env(environ=os.environ) -> str | None   # valor com strip(); ausente/vazio → None
def get_api_key(environ=os.environ) -> str           # variável de ambiente primeiro; senão keyring.get_password("Grifo", "ai_api_key") or ""
def set_api_key(key: str) -> None    # grava no keyring; vazio → apaga a credencial
```
A chave **nunca** vai para o JSON. Ordem de leitura: `GRIFO_AI_API_KEY` (se definida e não
vazia) → Gerenciador de Credenciais → `""`. Só a variável `GRIFO_AI_API_KEY` é lida
(não `OPENAI_API_KEY`, para não mandar a chave da OpenAI a outro endereço sem querer).
Erros do keyring (sem backend, etc.) viram `""` com log de aviso, nunca exceção.

### actions.py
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

class ActionError(Exception): ...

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

Regras: `remove_line_breaks` troca `\r\n`, `\n`, `\r` por espaço, colapsa espaços repetidos e
faz `strip()`. `search_url` = `https://www.google.com/search?q=` + `urllib.parse.quote_plus`.

### ai.py
```python
@dataclass(frozen=True)
class AiConfig: base_url: str; model: str; api_key: str

def validate(cfg) -> None              # base_url/model vazios → ActionError("Configure a IA em Configurações")
def endpoint(base_url) -> str          # tira "/" do fim e soma "/chat/completions" (se já tiver, mantém)
def build_body(cfg, messages) -> dict  # {"model", "messages", "temperature": 0.2, "stream": False}
def parse_response(status, body) -> str
def complete(cfg, messages, client: httpx.Client | None = None) -> str   # timeout 30 s
def test_connection(cfg, client=None) -> str   # mensagem "Responda apenas: OK" → "Conexão OK"
```
- `Authorization: Bearer <chave>` só quando a chave não é vazia (Ollama não usa).
- `parse_response`: 2xx → `choices[0].message.content.strip()`; vazio →
  `"A IA devolveu uma resposta vazia"`; JSON inválido → `"Resposta inválida da IA"`; outro
  status → `"A IA respondeu com erro <status>: <error.message ou 200 primeiros caracteres>"`.
- `httpx.TimeoutException` → `"A IA não respondeu em 30 s"`; `httpx.ConnectError` →
  `"Não foi possível conectar à IA: <erro>"`. Todos como `ActionError`.
- Testes com `httpx.MockTransport` (sem rede).

### prompts.py
`messages_for(key, text) -> list[dict] | None`. Mensagem de sistema única:
`"Você é um assistente de escrita. Responda somente com o texto pedido, sem explicações, sem aspas e sem markdown, a não ser que a instrução peça outra coisa."`
Mensagem de usuário: instrução + `\n"""\n<texto>\n"""`.
- `ai_fix`: "Corrija ortografia, digitação, acentuação e gramática do texto abaixo. Mantenha o idioma, o tom, a formatação e as quebras de linha. Se não houver erros, devolva o texto igual."
- `ai_translate:L`: "Traduza o texto abaixo para L. Mantenha a formatação e as quebras de linha."
- `ai_improve`: "Reescreva o texto abaixo para ficar mais claro e fluido, no mesmo idioma e com o mesmo sentido."
- `ai_formal`: "Reescreva o texto abaixo num tom formal e profissional, no mesmo idioma."
- `ai_casual`: "Reescreva o texto abaixo num tom informal e amigável, no mesmo idioma."
- `ai_summarize`: "Resuma o texto abaixo em até 3 frases, no mesmo idioma do texto."
- `ai_explain`: "Explique o texto abaixo em linguagem simples, em português do Brasil, em até 5 frases."
- Outras chaves → `None`.

### executor.py
`execute(key, text, settings, api_key, client=None) -> TextResult | MultiResult | OpenUrlResult`
- Texto vazio/só espaços → `ActionError("Nenhum texto selecionado")`; chave desconhecida →
  `ActionError("Ação desconhecida: <chave>")`.
- Chaves com `messages_for` → `ai.complete` → `TextResult`.
- `ai_translate_all` → valida a config uma vez; uma chamada por idioma em paralelo
  (`ThreadPoolExecutor`), resultado na ordem da lista; falha de um idioma vira
  `"Erro: <mensagem>"` só naquele item.
- Demais → `run_local`.

### textfilter.py
`normalize(s)`: minúsculas + remove acentos (`unicodedata` NFD, tira categoria `Mn`).
`filter_actions(actions, query)`: query vazia → todas na ordem; senão as que têm
`normalize(query.strip())` dentro de `normalize(name + " " + description)`.

### platform/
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
- `hotkey.parse_hotkey("ctrl+alt+space") -> (modifiers, vk)`: aceita ctrl, alt, shift, win,
  letras, dígitos, F1–F24, space, enter, tab; inválido → `ValueError`. `MOD_NOREPEAT` sempre.
- `HotkeyListener(QObject)`: `start(hotkey)`, `stop()`, sinal `triggered`, sinal
  `failed(str)` quando `RegisterHotKey` falha (atalho ocupado → notificação na bandeja).

### selection.py
`capture_selection(desktop, timeout_ms=400) -> str`:
1. espera até 500 ms os modificadores serem soltos (senão o Ctrl+C vira Ctrl+Alt+C);
2. `old = get_clipboard()`; `seq = clipboard_sequence()`;
3. `send_copy()`; espera (passos de 20 ms) até `clipboard_sequence() != seq` ou timeout;
4. se mudou, `text = get_clipboard() or ""`, senão `""`;
5. restaura: `old` não-`None` → `set_clipboard(old)`, senão `clear_clipboard()`;
6. devolve `text`.

### replace.py
`replace_with(desktop, text, hide)`: `old = get_clipboard()`; `set_clipboard(text)`;
`hide()` (fecha a paleta); `sleep(150)`; `send_paste()`; `sleep(400)`; restaura `old` como
acima. Vazio → `ActionError("Nada para substituir")`.

### ui/palette.py
`PaletteWindow(QWidget)`: `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint`,
560×440, posicionada perto do cursor dentro da tela; fecha ao perder o foco ou com Esc.
- Estado lista: `QLineEdit` (foco, placeholder "Buscar ação…"), faixa do texto (60 primeiros
  caracteres + "…" e "· N caracteres"), `QListWidget` com nome + descrição + etiqueta "IA",
  primeiro item selecionado, setas/Enter/duplo clique, estado vazio
  "Nenhuma ação encontrada para “<busca>”", e sem texto:
  "Nenhum texto selecionado — selecione um texto e aperte o atalho de novo." (não executa).
- Executando: item mostra "Pensando…" (IA) ou "Executando…" e ignora novos cliques.
- Recebe por injeção: `actions`, `run(key, text) -> Future/Worker`, `copy(text)`,
  `replace(text)`, `open_url(url)`, `open_settings()` — para testar sem Windows nem rede.

### ui/result_view.py
- `TextResult`: título (nome da ação), texto em `QPlainTextEdit` somente leitura, botões
  **Copiar** (vira "Copiado" por 1,5 s), **Substituir**, **Voltar**; `Ctrl+C` com nada
  selecionado copia tudo, `Ctrl+Enter` substitui, `Backspace` volta.
- `MultiResult`: um bloco por item (label em negrito, texto, Copiar), Voltar no fim, sem
  Substituir.
- Erro: "Não foi possível executar: <erro>"; se o erro for "Configure a IA em
  Configurações", botão "Abrir configurações".

### ui/settings_window.py
Campos: Endereço da API, Modelo, Chave da API (senha com mostrar/ocultar), Idiomas para
tradução (lista + adicionar/remover; sem vazio nem repetido ignorando maiúsculas), Atalho
(validado com `parse_hotkey`), Iniciar com o Windows. Botões Testar conexão
("Testando…" → resultado em verde ou erro em vermelho, rodando no `QThreadPool`), Salvar,
Cancelar. Salvar grava o JSON, a chave no keyring e re-registra o atalho.
Com `GRIFO_AI_API_KEY` definida, o campo Chave da API fica desabilitado e mostra
"Usando a variável de ambiente GRIFO_AI_API_KEY"; Salvar não mexe no keyring.
Iniciar com o Windows: valor `Grifo` em `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
(via `winreg`, atrás do `Desktop`/módulo do Windows).

### ui/tray.py e app.py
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
| IA no formato OpenAI chat completions | Anthropic, Gemini nativos | Um formato cobre OpenAI, OpenRouter, Ollama, LM Studio e outros |
| Sem streaming | Streaming | Trechos curtos; fica para depois |
| Chave pela variável `GRIFO_AI_API_KEY`, com o keyring como alternativa | Só keyring; chave no JSON | A variável é prática para quem já guarda chaves assim; o keyring permite digitar a chave no app sem deixá-la em texto puro no disco |
| Protocol `Desktop` com fake nos testes | Testar só no Windows | Testes rodam no WSL e no CI Linux |
| PyInstaller `--onedir` | Nuitka, `--onefile` | Build simples e abre mais rápido que onefile |

## Riscos
- Ctrl+C simulado com Ctrl/Alt ainda pressionados vira outro atalho → esperar os
  modificadores serem soltos (até 500 ms) antes de enviar.
- Programa que não copia nada (ou demora) → timeout de 400 ms e texto vazio, nunca trava.
- Programas que rodam como administrador não recebem `SendInput` de um processo comum → a
  paleta abre sem texto; documentado no README.
- Atalho ocupado por outro programa → `RegisterHotKey` falha → aviso na bandeja e o atalho
  pode ser trocado nas configurações.
- Antivírus às vezes marca executáveis do PyInstaller → build `--onedir`, sem UPX.
- Modelos devolvem aspas/markdown → mensagem de sistema pede só o texto; `strip()`.
- A IA é um serviço pago → nenhum teste usa rede (`httpx.MockTransport`); nenhuma chave no repo.

## Ordem das tarefas
Ver `tasks.md`. T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9 → T10 → T11, com T2–T5 (núcleo
sem interface) podendo ser feitas antes de qualquer UI.
