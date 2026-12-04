#!/usr/bin/env bash
# Supply a new, operator-owned scratch directory, not a project checkout.
set -euo pipefail
umask 077
target="$1"
mkdir -- "$target"
here="$(cd -- "$(dirname -- "$0")" && pwd)"
cp -- "$here/Dockerfile" "$here/analyze.cjs" "$target/"
curl --silent --show-error --fail --proto '=https' --max-time 60 \
    https://registry.npmjs.org/typescript/-/typescript-5.9.3.tgz -o "$target/compiler.tgz"
expected='jl1vZzPDinLr9eUt3J/t7V6FgNEw9QjvBPdysz9KfQDD41fQrC2Y4vKQdiaUpFT4bXlb1RHhLpp8wtm6M5TgSw=='
actual="$(openssl dgst -sha512 -binary "$target/compiler.tgz" | openssl base64 -A)"
test "$actual" = "$expected"
mkdir -- "$target/typescript"
tar -xzf "$target/compiler.tgz" --strip-components=1 --no-same-owner --no-same-permissions -C "$target/typescript"
rm -- "$target/compiler.tgz"
# Only the trusted package is added. Ensure the non-root container user can read it.
chmod -R a+rX "$target/typescript"
chmod a+r "$target/analyze.cjs"
