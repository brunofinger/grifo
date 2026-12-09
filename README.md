# Grifo

Ações rápidas sobre o texto selecionado, no Windows. Selecione um texto em qualquer
programa, aperte **Ctrl+Alt+Espaço** e escolha o que fazer: corrigir, traduzir para os seus
idiomas, reescrever, resumir, explicar, trocar maiúsculas/minúsculas ou pesquisar. O
resultado pode ser copiado ou colado direto no lugar da seleção.

> Em desenvolvimento. Planejamento em [`docs/epics/primeira-versao/`](docs/epics/primeira-versao/).

## Inspirações
- [Crow Translate](https://crow-translate.github.io) — tradução do texto selecionado por atalho.
- [Pot](https://github.com/pot-app/pot-desktop) — tradutor por seleção com suporte a LLMs.
  Este repositório começou como fork do Pot; o código atual foi escrito do zero em Python.
- Paletas de comando (VS Code, Raycast, PowerToys Run).

## Stack
Python 3.12 · PySide6 (Qt 6) · httpx · uv · pytest + pytest-qt · ruff · PyInstaller.

### IA
- **ChatGPT (padrão):** em Configurações, clique em **Continue with ChatGPT** e entre com a
  sua conta. O Grifo usa o uso incluído no seu plano (recurso oficial
  [Sign in with ChatGPT](https://developers.openai.com/siwc) para apps open-source), sem
  chave de API. Acompanhe ou limite o uso em
  [chatgpt.com/settings/usage](https://chatgpt.com/settings/usage).
- **API compatível com OpenAI:** OpenAI com chave, OpenRouter, Ollama, LM Studio… A chave vem
  da variável `GRIFO_AI_API_KEY` ou da que você digitar nas configurações.

```powershell
setx GRIFO_AI_API_KEY "sua-chave"
```

Tokens e chaves ficam num arquivo cifrado pela DPAPI do Windows (só o seu usuário do Windows
consegue ler), nunca no `config.json`.

## Desenvolvimento
```bash
uv sync
uv run pytest
uv run ruff check .
uv run grifo --version
```
Os testes rodam no Linux/WSL (Qt `offscreen`). Para usar de verdade (atalho global e
captura de seleção), rode no Windows: `uv run grifo` num terminal do Windows.

## Limitações conhecidas
- Programas abertos como administrador não recebem o Ctrl+C/Ctrl+V simulado do Grifo
  (a paleta abre sem texto).

## Licença
GPL-3.0 — veja [LICENSE](LICENSE).
