#!/usr/bin/env bash
# Publica el caso en GitHub
set -euo pipefail
REPO="${REPO:-https://github.com/CM1704/Caso2_SisOP.git}"
cd "$(dirname "$0")"

git init -b main 2>/dev/null || git init
git config user.name  "${GIT_NAME:-CM1704}"
git config user.email "${GIT_EMAIL:-$(git config --global user.email 2>/dev/null || echo 'CM1704@users.noreply.github.com')}"

git add -A
git commit -m "Analisis de caso 2: plataforma de IA para inferencia de modelos" \
  || echo "(sin cambios que confirmar)"
git branch -M main

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$REPO"
else
  git remote add origin "$REPO"
fi

git fetch origin main 2>/dev/null && git rebase origin/main 2>/dev/null || true
git push -u origin main
echo
echo "==> Publicado en: ${REPO%.git}"
