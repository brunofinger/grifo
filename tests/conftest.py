import os

# Os testes de interface rodam sem tela (WSL/CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
