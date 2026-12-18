"""Save the OpenAPI document of each app to src/poly_ai_manager/openapi/.

The API explorer reads an app's live document while the app is running and these copies while it is
not, so run this after changing an app's API:

    python scripts/snapshot_openapi.py [chatterbox qwen-tts qwen-image qwen-chat framepack]

Each app is imported with the Python of its own repo's .venv. No models are loaded.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "poly_ai_manager" / "openapi"

# id -> (repo, code that leaves the FastAPI app in `app`)
APPS = {
    "chatterbox": ("poly-chatterbox", "from poly_chatterbox.api.app import create_app; app = create_app()"),
    "qwen-tts": ("poly-qwen-tts", "from poly_tts.api.app import create_app; app = create_app()"),
    "qwen-image": ("poly-qwen-image", "from qwen_image.api import create_app; app = create_app()"),
    "qwen-chat": ("poly-qwen-chat", "from poly_chat.app import create_app; app = create_app()"),
    # The API module only touches the queue and settings when a request arrives.
    "framepack": ("poly-framepack-studio", """
import sys, types
for name in ("modules.pipelines", "modules.pipelines.metadata_utils"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["modules.pipelines"].__path__ = []
sys.modules["modules.pipelines.metadata_utils"].create_metadata = None
from modules.api import create_api
app = create_api(None, None, {}, [])
"""),
}


def snapshot(app_id: str) -> None:
    repo, code = APPS[app_id]
    folder = ROOT.parent / repo
    python = next(p for p in (folder / ".venv/Scripts/python.exe", folder / ".venv/bin/python") if p.exists())
    target = OUT / f"{app_id}.json"
    with tempfile.TemporaryDirectory() as tmp:
        # A scratch working directory, in case creating the app creates data folders.
        env = os.environ | {"PYTHONPATH": str(folder), "PYTHONIOENCODING": "utf-8", "FRAMEPACK_DATA_DIR": tmp,
                            "POLY_CHATTERBOX_BACKEND": "mock", "POLY_TTS_BACKEND": "mock", "PYTHONDONTWRITEBYTECODE": "1"}
        out = Path(tmp) / "openapi.json"
        script = f"{code}\nimport json\njson.dump(app.openapi(), open({str(out)!r}, 'w', encoding='utf-8'))"
        subprocess.run([str(python), "-c", script], cwd=tmp, env=env, check=True)
        doc = json.loads(out.read_text(encoding="utf-8"))
    target.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{app_id}: {len(doc['paths'])} paths -> {target.relative_to(ROOT)}")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or APPS:
        snapshot(name)
