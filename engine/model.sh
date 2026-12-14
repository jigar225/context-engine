#!/bin/sh
# Optional: installs the small local model for meaning search (about 90 MB model + its runner). Never sends anything out.
# Undo: rm -rf ~/.orka-context/model   (ctx then searches by words again)
set -e
D="${CTX_MODEL_DIR:-$HOME/.orka-context/model}"
U=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/main
mkdir -p "$D"
[ -x "$D/venv/bin/python" ] || python3 -m venv "$D/venv"
"$D/venv/bin/python" -c 'import onnxruntime, tokenizers, numpy' 2>/dev/null || "$D/venv/bin/pip" install -q onnxruntime tokenizers numpy
get() { [ -s "$D/$2" ] || { curl -fL --retry 5 -C - -o "$D/$2.part" "$U/$1" && mv "$D/$2.part" "$D/$2"; }; }
get tokenizer.json tokenizer.json
get onnx/model.onnx model.onnx
echo "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452  $D/model.onnx" | shasum -a 256 -c - || { echo "model file is damaged: delete $D/model.onnx and run again"; exit 1; }
echo "meaning search ready in $D; run: ctx build"
