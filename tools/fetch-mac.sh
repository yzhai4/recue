#!/bin/sh
# Optional. Only downloads the two pinned public release files on request.
set -eu

[ "$(uname -s)-$(uname -m)" = Darwin-arm64 ] || {
    echo "This helper is for Apple Silicon. See notes/local.md for other hosts." >&2
    exit 1
}
mkdir -p "$HOME/.cache/recue"
cd "$HOME/.cache/recue"

verify() {
    printf '%s  %s\n' "$1" "$2" | shasum -a 256 -c -
}

fetch() {
    url=$1
    name=$2
    sha=$3
    if [ ! -e "$name" ]; then
        # Keep a partial download on network failure. Refuse corruption or an unexpected file.
        curl --fail --location --proto '=https' --proto-redir '=https' --retry 4 \
             --continue-at - --output "$name.download" "$url"
        verify "$sha" "$name.download"
        mv "$name.download" "$name"
    else
        verify "$sha" "$name"
    fi
}

archive=llama-b13797-bin-macos-arm64.tar.gz
fetch "https://github.com/ggml-org/llama.cpp/releases/download/b13797/$archive" "$archive" \
    1aedc922102c8a56ce7db5d12c144f62c01d05450e97b939f232d4ed0fa5bdb2
if [ ! -e llama-b13797 ]; then
    tar -xzf "$archive"
fi
verify b98ac18a32c1f421253cdf26b304884469a9f40f585d1bab8579544ca3a3108f llama-b13797/llama-server
file=Qwen3-4B-Instruct-2507-Q4_K_M.gguf
rev=a06e946bb6b655725eafa393f4a9745d460374c9
fetch "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/$rev/$file" "$file" \
    3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597
echo "ReCue local assets verified."
