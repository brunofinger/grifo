# Grifo — guia para o Claude

App de Windows em Python 3.12 + PySide6: atalho global → captura do texto selecionado →
paleta de ações (IA pelo plano do ChatGPT ou API compatível com OpenAI + ações locais) →
Copiar/Substituir. Empacotado num `.exe` com PyInstaller.

## Planejamento
`docs/epics/primeira-versao/{brief,plan,tasks}.md`. Siga o `plan.md` (camadas, nomes de
módulos, funções e mensagens) e marque a tarefa como `[x]` em `tasks.md` ao concluir.

## Arquitetura (verificada por `tests/test_architecture.py`)
- `core/` regras puras · `adapters/` disco, IA e Windows · `services/` o que a UI chama ·
  `ui/` janelas Qt (`palette/` = pop-up, `settings/` = painel de controle) · `app.py` monta tudo.
- Dependências apontam para dentro: `ui → services → core ← adapters`. A UI nunca importa
  adapters, httpx ou ctypes; o core não importa Qt, httpx, ctypes nem outras camadas.
- Windows só em `adapters/windows/` (só importado no Windows), atrás do Protocol `Desktop`.
- IA atrás do Protocol `Provider`. "Sign in with ChatGPT" segue a doc oficial em
  https://developers.openai.com/siwc (preview — confira lá antes de mudar algo).
- Tokens e chaves só no `SecretStore`; nunca em logs, erros, URLs ou no JSON.

## Regras de qualidade (obrigatórias)
- **Docstrings no estilo Google** em todo módulo, classe e função, inclusive privadas:
  resumo de uma linha, depois `Args:`, `Returns:`, `Raises:` (e `Attributes:` em classes)
  quando couber. Em português.
- **Todo código novo tem teste unitário.** Cobertura mínima de 90% com branches
  (`uv run pytest` falha abaixo disso).
- **Todo bug encontrado ganha um teste de regressão** antes da correção: escreva o teste,
  veja falhar, corrija, veja passar, e faça commit do teste junto com a correção. Nome:
  `test_bug_<descrição_curta>`.
- Testes nunca acessam rede (use `httpx.MockTransport`), nunca usam chave real e nunca
  tocam no teclado ou na área de transferência reais.
- Interface e mensagens de erro em português do Brasil.

## Verificação antes de concluir qualquer tarefa
```bash
uv run pytest        # testes + cobertura + arquitetura/docstrings
uv run ruff check .  # lint + docstrings
uv run ruff format --check .
```
Se mexer em `adapters/windows/`, rode também `scripts/test-windows.ps1` no Windows.
