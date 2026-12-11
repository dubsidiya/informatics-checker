#!/bin/sh
set -e
cd "$(dirname "$0")"
export PATH="$HOME/sdk/go/bin:$HOME/go/bin:$PATH"
export CGO_ENABLED=0
python3 make_icon.py
if [ ! -f go.mod ]; then
  go mod init informatics-checker/desktop
fi
GOOS= GOARCH= go mod tidy
GOOS= GOARCH= go install github.com/tc-hib/go-winres@latest
go-winres make --in winres.json --arch amd64
python3 pack_offline.py
GOOS=windows GOARCH=amd64 go build -ldflags "-H windowsgui -s -w" -o "Проверяльщик.exe" .
file "Проверяльщик.exe"
