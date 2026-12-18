#!/usr/bin/env python3
"""Builds .env from .env.example, filling in the settings from the .env files in the apps' repos.

    python3 combine-env.py            # writes .env; stops if there already is one
    python3 combine-env.py --force    # replaces it (the old one is kept as .env.bak)

Needs only Python, no packages. The apps' ports and HTTPS settings are not copied: every app uses the
same ones in its own repo, so they would clash here.
"""

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOLDERS = {"PROMPTS_DIR", "LORAS_DIR"}

# repo -> {its variable: the variable here}
REPOS = {
    "poly-chatterbox": {
        "POLY_CHATTERBOX_SERVE_ARGS": "POLY_CHATTERBOX_SERVE_ARGS",
        "POLY_CHATTERBOX_MAX_LOADED_MODELS": "POLY_CHATTERBOX_MAX_LOADED_MODELS",
        "POLY_CHATTERBOX_MULTILINGUAL_VERSION": "POLY_CHATTERBOX_MULTILINGUAL_VERSION",
        "POLY_CHATTERBOX_MAX_CHUNK_CHARS": "POLY_CHATTERBOX_MAX_CHUNK_CHARS",
        "PROMPTS_DIR": "CHATTERBOX_PROMPTS_DIR",
    },
    "poly-qwen-tts": {
        "POLY_TTS_SERVE_ARGS": "POLY_TTS_SERVE_ARGS",
        "POLY_TTS_MAX_LOADED_MODELS": "POLY_TTS_MAX_LOADED_MODELS",
        "POLY_TTS_AUTO_TRANSCRIBE": "POLY_TTS_AUTO_TRANSCRIBE",
        "POLY_TTS_VC": "POLY_TTS_VC",
    },
    "poly-stable-diffusion-webui": {"COMMANDLINE_ARGS": "WEBUI_COMMANDLINE_ARGS"},
    "poly-framepack-studio": {
        "FRAMEPACK_SERVE_ARGS": "FRAMEPACK_SERVE_ARGS",
        "FRAMEPACK_OFFLINE": "FRAMEPACK_OFFLINE",
        "LORAS_DIR": "FRAMEPACK_LORAS_DIR",
        "ATTENTION": "FRAMEPACK_ATTENTION",
        "TORCH_CUDA_ARCH_LIST": "FRAMEPACK_TORCH_CUDA_ARCH_LIST",
        "MAX_JOBS": "FRAMEPACK_MAX_JOBS",
        "NVCC_THREADS": "FRAMEPACK_NVCC_THREADS",
    },
    "poly-qwen-image": {
        "QWEN_IMAGE_VARIANT": "QWEN_IMAGE_VARIANT",
        "QWEN_IMAGE_SERVE_ARGS": "QWEN_IMAGE_SERVE_ARGS",
    },
}
NOT_COPIED = {"PORT", "HTTPS_PORT", "TLS_COMMON_NAME", "TLS_SAN", "NGINX_CONF"}
ASSIGNMENT = re.compile(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=(.*)")


def read_env(path):
    """name -> the text after "=", quotes and all, so it means the same in the combined file."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = ASSIGNMENT.match(line)
        if match:
            values[match[1]] = match[2].strip()
    return values


def move_folder(repo, value):
    """A path relative to the app's repo, made relative to this one. A bare name is a Docker volume."""
    bare = value.strip("\"'")
    if bare == "prompts":
        return "chatterbox-prompts"
    return f"../{repo}/{bare[2:] if bare.startswith('./') else bare}" if bare.startswith(".") else value


def combine(root=ROOT):
    """The text of the combined .env, and notes on what was done."""
    values, notes = {}, []
    for repo, names in REPOS.items():
        path = root.parent / repo / ".env"
        if not path.is_file():
            notes.append(f"{repo}: no .env, using the defaults")
            continue
        theirs = read_env(path)
        copied = []
        for name, value in theirs.items():
            if name == "HF_TOKEN":
                if value and values.setdefault("HF_TOKEN", value) != value:
                    notes.append(f"{repo}: its HF_TOKEN differs from an earlier one and was not used; all apps share one here")
            elif name in names:
                values[names[name]] = move_folder(repo, value) if name in FOLDERS and value else value
                copied.append(name)
            elif name not in NOT_COPIED:
                notes.append(f"{repo}: {name} is not used by docker-compose.yml, skipped")
        notes.append(f"{repo}: copied {', '.join(copied) or 'nothing'}")
        if "--preload" in theirs.get("POLY_CHATTERBOX_SERVE_ARGS", "") + theirs.get("POLY_TTS_SERVE_ARGS", "") + theirs.get("QWEN_IMAGE_SERVE_ARGS", ""):
            notes.append(f"{repo}: its serve flags have --preload, which fills the GPU at startup; consider removing it")
    lines = []
    for line in (root / ".env.example").read_text(encoding="utf-8").splitlines():
        match = ASSIGNMENT.match(line)
        lines.append(f"{match[1]}={values[match[1]]}" if match and match[1] in values else line)
    return "\n".join(lines) + "\n", notes


def main(argv):
    target = ROOT / ".env"
    if target.exists():
        if "--force" not in argv:
            print(".env already exists. Use --force to replace it (it is kept as .env.bak).", file=sys.stderr)
            return 1
        shutil.copy2(target, ROOT / ".env.bak")
    text, notes = combine()
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("\n".join(notes))
    print("Wrote .env")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
