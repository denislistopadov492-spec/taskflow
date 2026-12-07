#!/usr/bin/env bash
set -e

echo "Настройка окружения TaskFlow"
if command -v python >/dev/null 2>&1; then
  python -m venv venv
elif command -v python3 >/dev/null 2>&1; then
  python3 -m venv venv
else
  echo "Python 3 не найден. Установите Python и снова откройте терминал." >&2
  exit 1
fi

if [ -x "venv/Scripts/python.exe" ]; then
  PY="venv/Scripts/python.exe"
else
  PY="venv/bin/python"
fi

"$PY" -m pip install -r requirements.txt
echo "Окружение готово"
"$PY" -m pip list
