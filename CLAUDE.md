# Grifo — guia para o Claude

App de Windows em Python 3.12 + PySide6: atalho global → captura do texto selecionado →
paleta de ações (IA pelo plano do ChatGPT ou API compatível com OpenAI + ações locais) →
Copiar/Substituir.

- Planejamento: `docs/epics/primeira-versao/{brief,plan,tasks}.md`. Siga o `plan.md`
  (nomes de módulos, funções, mensagens) e marque a tarefa como `[x]` em `tasks.md` ao concluir.
- Verificação antes de concluir qualquer tarefa: `uv run pytest` e `uv run ruff check .`.
- Tudo que toca no Windows (Win32 via ctypes, registro, teclado, clipboard do sistema) fica
  em `src/grifo/platform/` atrás do Protocol `Desktop`. O resto recebe o `Desktop` por
  parâmetro; testes usam fakes. `platform/windows.py` só é importado no Windows.
- Testes nunca acessam rede (use `httpx.MockTransport`), nunca usam chave real e nunca
  tocam no teclado ou na área de transferência reais.
- IA sempre atrás do Protocol `Provider` (`providers/`); "Sign in with ChatGPT" segue a doc
  oficial em https://developers.openai.com/siwc (preview — confira lá antes de mudar algo).
- Tokens e chaves só no `SecretStore` (`vault.py`); nunca em logs, erros, URLs ou no JSON.
- Interface e mensagens de erro em português do Brasil.
- Desenvolvimento no WSL; teste manual no Windows com `uv run grifo` (Python do Windows).
