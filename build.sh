#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
revision="$(cat model-revision)"
if [[ ! -f model/.revision ]]; then
  temporary="$(mktemp -d)"
  trap 'rm -rf "$temporary"' EXIT
  if [[ $# -eq 1 ]]; then
    source_repo="$1"
  else
    source_repo="$temporary/source"
    git init --quiet "$source_repo"
    git -C "$source_repo" fetch --depth=1 https://github.com/richardsondx/lean-canadian-law.git "$revision"
  fi
  mkdir -p "$temporary/model"
  git -C "$source_repo" archive "$revision" CaLaw CaLaw.lean CaLawSemantics.lean Rules vendor lean-toolchain lakefile.toml |
    tar -x -C "$temporary/model"
  git -C "$source_repo" ls-tree -r --name-only "$revision" |
    awk '/^(CaLaw\/|Rules\/|Gen\/|semantic\/)/' > "$temporary/model/sources.txt"
  printf '%s\n' "$revision" > "$temporary/model/.revision"
  mv "$temporary/model" model
fi
if [[ "$(cat model/.revision)" != "$revision" ]]; then
  echo 'Move the existing model directory before building a different model revision.' >&2
  exit 1
fi
python3 prepare.py
cd model
targets=()
while IFS= read -r module; do
  targets+=("+$module")
done < <(sed -n 's/^import \(CaLaw\.Rules\..*\)$/\1/p' ApiEngine.lean)
for ((offset=0; offset<${#targets[@]}; offset+=6)); do
  lake build "${targets[@]:offset:6}"
done
lake env lean -o .lake/build/lib/lean/ApiEngine.olean ApiEngine.lean
cp ../Run.lean Run.lean
lake env lean --run Run.lean catalog > catalog.tmp
python3 -c 'import json; assert json.load(open("catalog.tmp"))'
mv catalog.tmp catalog.json
