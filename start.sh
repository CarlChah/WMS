#!/bin/bash
# Runs Gehirn WMS on a Mac (or Linux) with nothing installed first. In Terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/CarlChah/WMS/main/start.sh | bash
#
# Everything goes into one folder, ~/Gehirn-WMS: app (the program), tools (its own Python and Node) and data (what you
# enter). The same line starts it again later and first brings the program up to date; data is kept. To remove it all,
# delete that folder. Written for the old bash that comes with macOS.
set -euo pipefail

REPO="CarlChah/WMS"
BRANCH="${WMS_BRANCH:-main}"
HOME_DIR="${WMS_HOME:-$HOME/Gehirn-WMS}"
NODE="22.24.0"
UV="0.11.32"
API_PID=""
WEB_PID=""

say() { printf '\n%s\n' "$*"; }
fail() { printf '\nIt could not start: %s\n' "$*" >&2; exit 1; }
get() { curl -fsSL --retry 3 "$1" -o "$2" || fail "could not download $1. Check the internet connection and try again."; }
sum() { if command -v shasum >/dev/null; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }
in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

stop() {
  trap - EXIT HUP INT TERM
  [ -n "$WEB_PID" ] && kill "$WEB_PID" 2>/dev/null
  [ -n "$API_PID" ] && kill "$API_PID" 2>/dev/null
  rm -rf "${TMP:?}"
}

# Python comes through uv, Node as it is; both are checked against the published checksums.
tools() {
  local os cpu
  case "$(uname -s)" in Darwin) os=darwin ;; Linux) os=linux ;; *) fail "this works on a Mac or Linux." ;; esac
  case "$(uname -m)" in arm64 | aarch64) cpu=arm64 ;; x86_64) cpu=x64 ;; *) fail "unknown processor $(uname -m)." ;; esac
  if [ ! -x "tools/node-$NODE/bin/node" ]; then
    local file="node-v$NODE-$os-$cpu.tar.gz"
    say "Getting Node (once)"
    get "https://nodejs.org/dist/v$NODE/$file" "$TMP/$file"
    get "https://nodejs.org/dist/v$NODE/SHASUMS256.txt" "$TMP/node.sums"
    [ "$(grep " $file\$" "$TMP/node.sums" | cut -d' ' -f1)" = "$(sum "$TMP/$file")" ] || fail "the Node download was damaged. Try again."
    mkdir "$TMP/node" && tar -xzf "$TMP/$file" -C "$TMP/node" --strip-components 1
    rm -rf "tools/node-$NODE" && mv "$TMP/node" "tools/node-$NODE"
  fi
  if [ ! -x "tools/uv-$UV/uv" ]; then
    local arch=x86_64 kind=apple-darwin
    [ "$cpu" = arm64 ] && arch=aarch64
    [ "$os" = linux ] && kind=unknown-linux-gnu
    local file="uv-$arch-$kind.tar.gz" from="https://github.com/astral-sh/uv/releases/download/$UV"
    say "Getting Python (once)"
    get "$from/$file" "$TMP/$file"
    get "$from/$file.sha256" "$TMP/uv.sum"
    [ "$(cut -d' ' -f1 "$TMP/uv.sum")" = "$(sum "$TMP/$file")" ] || fail "the Python download was damaged. Try again."
    mkdir "$TMP/uv" && tar -xzf "$TMP/$file" -C "$TMP/uv" --strip-components 1
    rm -rf "tools/uv-$UV" && mv "$TMP/uv" "tools/uv-$UV"
  fi
  export PATH="$HOME_DIR/tools/node-$NODE/bin:$PATH"
  export UV_PYTHON_INSTALL_DIR="$HOME_DIR/tools/python" UV_CACHE_DIR="$HOME_DIR/tools/cache/uv" UV_PYTHON_PREFERENCE=only-managed
  export npm_config_cache="$HOME_DIR/tools/cache/npm" npm_config_update_notifier=false NEXT_TELEMETRY_DISABLED=1
}

# The newest version of the program, built next to the old one and swapped in only when it is complete.
program() {
  local newest have
  have="$(cat app/.version 2>/dev/null || true)"
  newest="$(curl -fsSL -m 15 -H 'Accept: application/vnd.github.sha' "https://api.github.com/repos/$REPO/commits/$BRANCH" 2>/dev/null || true)"
  if [ -n "$have" ] && { [ -z "$newest" ] || [ "$have" = "$newest" ]; }; then return; fi
  local from="${newest:-refs/heads/$BRANCH}" # GitHub limits how often it says which version is newest
  if [ -n "$have" ]; then say "Updating to the newest version (about two minutes)"; else say "Setting up the WMS (a few minutes, only this once)"; fi
  rm -rf app.new && mkdir app.new
  get "https://codeload.github.com/$REPO/tar.gz/$from" "$TMP/app.tar.gz"
  tar -xzf "$TMP/app.tar.gz" -C app.new --strip-components 1
  local log="$HOME_DIR/setup.log"
  {
    "tools/uv-$UV/uv" venv --python 3.12 --relocatable app.new/.venv &&
      "tools/uv-$UV/uv" pip install --python app.new/.venv/bin/python -r app.new/api/requirements.txt ./app.new/engine &&
      (cd app.new/web && npm ci --no-audit --no-fund && npx next build && cp -R .next/static .next/standalone/.next/ && { [ ! -d public ] || cp -R public .next/standalone/; })
  } >"$log" 2>&1 </dev/null || { tail -15 "$log" >&2; fail "the setup stopped. The whole report is in $log"; }
  echo "$from" >app.new/.version
  rm -rf app && mv app.new app
}

main() {
  mkdir -p "$HOME_DIR/tools" "$HOME_DIR/data"
  cd "$HOME_DIR"
  TMP="$(mktemp -d)"
  trap stop EXIT
  trap 'exit 0' HUP INT TERM
  if in_use 3000 || in_use 8000; then
    if curl -fs -m 3 http://localhost:8000/api/health >/dev/null 2>&1 && curl -fs -m 3 http://localhost:3000/signin 2>/dev/null | grep -q "Gehirn WMS"; then
      say "The WMS is already running: http://localhost:3000"
      command -v open >/dev/null && open http://localhost:3000
      exit 0
    fi
    fail "another program uses port 3000 or 8000 on this computer. Close it and run this again."
  fi
  tools
  program
  say "Starting"
  (cd app/api && exec env DATABASE_URL="sqlite:///$HOME_DIR/data/wms.db" ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000) >data/api.log 2>&1 </dev/null &
  API_PID=$!
  (cd app/web/.next/standalone && exec env PORT=3000 HOSTNAME=127.0.0.1 node server.js) >data/web.log 2>&1 </dev/null &
  WEB_PID=$!
  local i
  for i in $(seq 1 90); do
    if curl -fs -m 2 http://localhost:8000/api/health >/dev/null 2>&1 && curl -fs -m 2 http://localhost:3000/signin >/dev/null 2>&1; then
      say "The WMS is running: http://localhost:3000"
      echo "Keep this window open while you use it. To stop, press Control and C here."
      command -v open >/dev/null && open http://localhost:3000
      while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do sleep 2; done
      fail "it stopped by itself. The reports are in $HOME_DIR/data"
    fi
    kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null || break
    sleep 1
  done
  tail -8 data/api.log data/web.log >&2
  fail "it did not come up. The reports are in $HOME_DIR/data"
}

main
