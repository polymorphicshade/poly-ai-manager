"""Ready-to-send example requests for the API explorer.

The parameters themselves come from each app's OpenAPI document, so this file only adds what that
can't: friendly titles, grouping, and realistic values. An endpoint that isn't listed here still
shows up, under "More". tests/test_catalog.py checks every name used here against those documents.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Example:
    name: str
    values: dict[str, Any]  # a value of None shows the field, left empty (e.g. a file to choose)


@dataclass
class Op:
    title: str
    examples: list[Example] = field(default_factory=list)
    description: Optional[str] = None  # None: the app's own description


def ex(label: str, /, **values: Any) -> Example:  # positional only: "name" is also a parameter of some endpoints
    return Example(label, values)


Groups = dict[str, dict[str, Op]]  # group -> "METHOD /path" -> Op

VOICE = {"path": "/api/voices", "value": "id", "label": "name"}

# Fields whose choices a running app can list: GET `path`, take `at` from the answer (a list, or an
# object whose keys are the choices), then `value`/`label` of each item.
SUGGESTIONS: dict[str, dict[str, dict[str, str]]] = {
    "chatterbox": {
        "voice_id": VOICE, "target_voice_id": VOICE,
        "preset": {"path": "/api/presets", "value": "id", "label": "label"},
        "prompt_id": {"path": "/api/prompts", "value": "id", "label": "name"},
        **{name: {"path": "/api/info", "at": "languages"} for name in ("language", "translate_from", "source", "target", "source_language")},
    },
    "qwen-tts": {
        "voice_id": VOICE, "performer_voice_id": VOICE,
        **{name: {"path": "/api/info", "at": "languages"} for name in ("language", "target_language", "source_language")},
    },
    "qwen-image": {
        "variant": {"path": "/api/models", "at": "variants", "value": "name", "label": "label"},
        "control_type": {"path": "/api/controlnet/types", "at": "types"},
        "model": {"path": "/api/upscale/models", "at": "models", "value": "name", "label": "label"},
        "job_id": {"path": "/api/jobs", "value": "id", "label": "kind"},
    },
    "qwen-chat": {
        "chat_id": {"path": "/api/chats", "at": "chats", "value": "id", "label": "title"},
        "preset_id": {"path": "/api/presets", "at": "presets", "value": "id", "label": "name"},
    },
    "framepack": {
        "job_id": {"path": "/api/jobs", "value": "id", "label": "kind"},
        "source_job": {"path": "/api/jobs", "value": "id", "label": "kind"},
        "image_from_job": {"path": "/api/jobs", "value": "id", "label": "kind"},
    },
}

# ---------------------------------------------------------------------------------- Chatterbox

CHATTERBOX: Groups = {
    "Speech": {
        "POST /api/tts/turbo": Op("Turbo", [
            ex("Built-in voice", text="Oh, that's hilarious! [chuckle] Anyway, we do have a new model in store."),
            ex("Clone a clip", text="This is my own voice, reading a sentence I never said.", ref_audio=None),
            ex("Library voice", text="Welcome back to the show. [sigh] It has been a long week.", voice_id="podcast"),
            ex("Reproducible", text="The same seed gives the same take every time.", voice_id="podcast",
               generation={"temperature": 0.8, "seed": 42}),
        ]),
        "POST /api/tts/nano": Op("Nano", [
            ex("Built-in voice", text="Small model, quick answer. [laugh] What more could you want?"),
            ex("Library voice", text="Small model, quick answer.", voice_id="podcast"),
        ]),
        "POST /api/tts/multilingual": Op("Multilingual", [
            ex("French", text="Bonjour, comment allez-vous ? Ceci est un modèle de synthèse vocale multilingue.", language="fr"),
            ex("Translate, then speak", text="The weather is lovely today, so let's eat outside.", language="es", translate_from="en"),
            ex("Cloned voice in German", text="Guten Tag! Ich spreche jetzt auch Deutsch.", language="de", ref_audio=None,
               generation={"cfg_weight": 0.0}),
        ]),
        "POST /api/tts/original": Op("Original", [
            ex("Dramatic", text="I can't believe it. [pause 500ms] After all these years, you came back!",
               generation={"exaggeration": 0.8, "cfg_weight": 0.3}),
            ex("Emotion preset", text="We won! We actually won!", preset="excited"),
            ex("Three takes (ZIP)", text="Pick the take you like best.", voice_id="podcast", count=3),
        ]),
        "POST /api/vc": Op("Voice conversion", [
            ex("To a library voice", source_audio=None, target_voice_id="podcast"),
            ex("To a clip", source_audio=None, target_audio=None),
        ]),
        "POST /api/translate/speech": Op("Translate a recording", [
            ex("Keep the speaker's voice", source_audio=None, language="ja", keep_voice=True),
            ex("In a library voice", source_audio=None, language="fr", voice_id="podcast"),
        ]),
    },
    "Audio and text tools": {
        "POST /api/transcribe": Op("Transcribe", [ex("Detect the language", audio=None), ex("English", audio=None, language="en")]),
        "POST /api/translate": Op("Translate text", [ex("English to French", text="Good morning, how are you?", source="en", target="fr")]),
        "POST /api/denoise": Op("Remove background noise", [ex("Clean a recording", audio=None)]),
        "POST /api/vocals": Op("Isolate vocals", [ex("From a song", audio=None)]),
        "POST /api/watermark": Op("Check for a watermark", [ex("Check a clip", audio=None)]),
    },
    "Voices and prompts": {
        "GET /api/voices": Op("List voices", [ex("All"), ex("Saved clones", kind="cloned"), ex("French", language="fr")]),
        "POST /api/voices": Op("Save a voice", [ex("Clone", name="My voice", ref_audio=None, language="en", description="Recorded at my desk"),
                                                ex("From a noisy clip", name="My voice", ref_audio=None, denoise=True)]),
        "GET /api/voices/{voice_id}": Op("Get a voice", [ex("Podcast host", voice_id="podcast")]),
        "DELETE /api/voices/{voice_id}": Op("Delete a saved voice", [ex("Delete", voice_id=None)]),
        "GET /api/presets": Op("List emotion presets"),
        "GET /api/prompts": Op("List saved prompts"),
        "POST /api/prompts": Op("Save a prompt", [ex("Turbo prompt", name="Greeting", text="Hi there! [chuckle] Good to see you.",
                                                     mode="turbo", voice_id="podcast", generation={"temperature": 0.8})]),
        "GET /api/prompts/{prompt_id}": Op("Get a saved prompt", [ex("Get", prompt_id=None)]),
        "DELETE /api/prompts/{prompt_id}": Op("Delete a saved prompt", [ex("Delete", prompt_id=None)]),
    },
    "App": {
        "GET /api/info": Op("Models, languages and options"),
        "GET /api/health": Op("Health"),
        "POST /api/unload": Op("Free the memory", [ex("If idle"), ex("After running jobs", wait=True)]),
    },
}

# ---------------------------------------------------------------------------------- Qwen3-TTS

QWEN_TTS: Groups = {
    "Speech": {
        "POST /api/tts/voice": Op("Library voice", [
            ex("English", text="Hello! This is one of the voices in the library.", voice_id="ryan", language="English"),
            ex("Reproducible", text="The same seed gives the same take every time.", voice_id="aiden", language="English",
               generation={"temperature": 0.9, "seed": 42}),
        ]),
        "POST /api/tts/design": Op("Design a voice", [
            ex("Old storyteller", text="Gather round, and I will tell you how the mountain got its name.", language="English",
               voice_description="An elderly man with a deep, gravelly voice, warm and unhurried, like a grandfather telling a story."),
            ex("With controls", text="You will not believe what just happened!", language="English",
               voice_description="A young woman with a bright, clear voice.",
               controls={"emotion": "excitement", "intensity": "strong", "pace": "fast"}),
        ]),
        "POST /api/tts/control": Op("Emotion and delivery", [
            ex("Angry", text="I told you not to touch that!", voice_id="ryan", language="English",
               controls={"emotion": "anger", "intensity": "strong", "pace": "fast"}),
            ex("Whispered", text="Be quiet. They are in the next room.", voice_id="serena", language="English",
               controls={"emotion": "fear", "delivery": "whisper", "pace": "slow"}, instruct="Nervous, close to the microphone."),
            ex("Designed voice", text="And that concludes tonight's broadcast.", language="English",
               voice_description="A calm, authoritative middle-aged male news anchor.",
               controls={"emotion": "calm", "intonation": "falling"}),
        ]),
        "POST /api/tts/style": Op("Style instruction", [
            ex("Sports commentator", text="He shoots, he scores! What a finish!", voice_id="ryan", language="English",
               instruct="Speak like an excited sports commentator, fast and loud."),
        ]),
        "POST /api/tts/clone": Op("Clone a clip", [
            ex("With a transcript", text="This is my own voice, reading a sentence I never said.", ref_audio=None,
               ref_text="The exact words spoken in the reference clip.", language="English"),
            ex("Transcribe the clip for me", text="This is my own voice, reading a sentence I never said.", ref_audio=None),
        ]),
        "POST /api/tts/cross-lingual": Op("Speak another language", [
            ex("Library voice in Japanese", text="こんにちは。今日はとてもいい天気ですね。", target_language="Japanese", voice_id="ryan"),
            ex("Cloned voice in French", text="Bonjour, je parle maintenant français.", target_language="French", ref_audio=None),
        ]),
        "POST /api/tts/styled-clone": Op("Clone with emotion", [
            ex("Angry clone", text="I have had enough of this!", language="English", ref_audio=None, performer_voice_id="ryan",
               controls={"emotion": "anger", "intensity": "strong"}),
            ex("Whispering library voice", text="Follow me, and keep your voice down.", language="English", voice_id="serena",
               performer_voice_id="vivian", controls={"delivery": "whisper"}, converter="auto"),
        ]),
    },
    "Voices and tools": {
        "GET /api/voices": Op("List voices", [ex("All"), ex("English, male", language="English", gender="male")]),
        "POST /api/voices": Op("Save a voice", [ex("Clone", name="My voice", ref_audio=None, ref_text=None, language="English")]),
        "GET /api/voices/{voice_id}": Op("Get a voice", [ex("Ryan", voice_id="ryan")]),
        "DELETE /api/voices/{voice_id}": Op("Delete a saved voice", [ex("Delete", voice_id=None)]),
        "POST /api/transcribe": Op("Transcribe", [ex("Detect the language", audio=None)]),
    },
    "App": {
        "GET /api/info": Op("Models, languages and controls"),
        "GET /api/health": Op("Health"),
        "POST /api/unload": Op("Free the memory", [ex("If idle"), ex("After running jobs", wait=True)]),
    },
}

# ---------------------------------------------------------------------------------- Qwen Image

CAT = "A fluffy ginger cat asleep on a stack of old books, soft window light, shallow depth of field"

QWEN_IMAGE: Groups = {
    "Create": {
        "POST /api/generate": Op("Text to image", [
            ex("Photo", prompt=CAT, width=1024, height=1024),
            ex("Text in the image", prompt='A vintage travel poster of a lighthouse at dusk with the title "SOUTH COAST"', width=832, height=1216, seed=42),
            ex("Transparent background", prompt="A single red apple with a leaf", transparent=True),
            ex("With reference images", prompt="The character from image 1 riding a bicycle through a park", references=None),
        ]),
        "POST /api/controlnet": Op("ControlNet", [
            ex("Pose from a photo", prompt="An astronaut waving on the moon", control_type="pose", source=None),
            ex("Edges from a photo", prompt="A watercolour painting of a house", control_type="canny", source=None,
               detect_options={"low_threshold": 100, "high_threshold": 200}, strength=0.9),
            ex("Ready-made control map", prompt="A futuristic city street at night", control_type="depth", control=None),
        ]),
        "POST /api/combine": Op("Combine subjects", [
            ex("Two images", images=None, prompt="The person from image 1 and the dog from image 2 sitting on a park bench"),
        ]),
        "POST /api/compose": Op("Compose selected parts", [
            ex("Two whole images", images=None, components=[{"image": 0, "label": "the knight"}, {"image": 1, "label": "the castle"}],
               prompt="The knight standing in front of the castle at sunrise"),
            ex("Part of an image", images=None, components=[{"image": 0, "selection": {"boxes": [[100, 80, 420, 600]]}, "label": "the sword"}],
               prompt="The sword stuck in a mossy stone"),
        ]),
    },
    "Edit": {
        "POST /api/edit": Op("Edit an image", [
            ex("Whole image", image=None, prompt="Make it a snowy winter evening"),
            ex("Only inside a box", image=None, prompt="Replace it with a vase of sunflowers",
               selection={"boxes": [[100, 100, 400, 400]]}, mask_mode="annotate"),
            ex("Only inside a mask", image=None, mask=None, prompt="Replace it with a vase of sunflowers"),
        ]),
        "POST /api/face": Op("Face from a reference", [ex("Keep hair and expression", image=None, face=None, keep_hair=True, keep_expression=True)]),
        "POST /api/background": Op("Replace the background", [
            ex("Repaint the scene", image=None, background=None, method="model"),
            ex("Cut out and paste", image=None, background=None, method="composite", prompt="the person"),
        ]),
        "POST /api/isolate": Op("Cut out a subject", [
            ex("Inside a box", image=None, selection={"boxes": [[100, 100, 600, 800]]}, description="the dog"),
        ]),
        "POST /api/upscale": Op("Upscale", [
            ex("2x", image=None, scale=2),
            ex("To a width, with added detail", image=None, width=3840, enhance=True, prompt="a mountain landscape"),
        ]),
    },
    "Selections and control maps": {
        "POST /api/segment": Op("Select the object at a point", [
            ex("AI", image=None, points=[[512, 512]]),
            ex("Similar colours", image=None, points=[[512, 512]], method="color", tolerance=32),
        ]),
        "POST /api/controlnet/detect": Op("Extract a control map", [
            ex("Pose", image=None, control_type="pose", options={"hands": True, "face": True}),
            ex("Depth", image=None, control_type="depth"),
        ]),
        "POST /api/controlnet/pose/render": Op("Draw a pose", [
            ex("Standing figure", width=768, height=1024, pose={"width": 768, "height": 1024, "people": [{"body": [
                [0.5, 0.14], [0.5, 0.24], [0.42, 0.24], [0.39, 0.38], [0.37, 0.51], [0.58, 0.24], [0.61, 0.38], [0.63, 0.51],
                [0.45, 0.52], [0.45, 0.71], [0.45, 0.9], [0.55, 0.52], [0.55, 0.71], [0.55, 0.9],
                [0.48, 0.12], [0.52, 0.12], [0.46, 0.13], [0.54, 0.13]]}]}),
        ]),
        "GET /api/controlnet/types": Op("List control types"),
    },
    "Jobs": {
        "GET /api/jobs": Op("List jobs", [ex("Latest", limit=10)]),
        "GET /api/jobs/{job_id}": Op("Get a job", [ex("Now", job_id=None), ex("When it finishes", job_id=None, wait=True)]),
        "DELETE /api/jobs/{job_id}": Op("Cancel a job", [ex("Cancel", job_id=None)]),
        "GET /api/jobs/{job_id}/images/{index}": Op("Download a result", [ex("First image", job_id=None, index=0)]),
    },
    "Models": {
        "GET /api/models": Op("List models"),
        "POST /api/models/load": Op("Load a model", [ex("Default quantisation", variant="gguf-q4_k_m")]),
        "POST /api/models/download": Op("Download a model", [ex("Default quantisation", variant="gguf-q4_k_m")]),
        "GET /api/health": Op("Health"),
        "POST /api/unload": Op("Free the memory", [ex("If idle"), ex("After running jobs", wait=True)]),
    },
}

# ---------------------------------------------------------------------------------- FramePack Studio

WAVES = "The camera slowly pushes in as waves roll over the rocks and the clouds drift by"

FRAMEPACK: Groups = {
    "Generate": {
        "POST /api/generate": Op("Image to video", [
            ex("Animate an image", image=None, prompt="The person turns their head and smiles", model="original", seconds=5),
            ex("F1 model", image=None, prompt="The person waves at the camera, then laughs", model="f1", seconds=5),
            ex("Text to video", prompt=WAVES, model="original", seconds=4, width=640, height=640, latent_type="noise"),
            ex("Towards an end frame", image=None, end_frame=None, prompt="The flower slowly opens", model="original", seconds=5, end_frame_strength=0.8),
            ex("Timed prompts", image=None, prompt="[1s: The person waves hello] [3s: The person jumps up and down]", model="f1", seconds=5),
        ]),
        "POST /api/extend": Op("Extend a video", [
            ex("Upload", video=None, prompt="The car keeps driving into the sunset", model="original", seconds=4),
            ex("Continue a finished job", source_job=None, prompt="The car keeps driving into the sunset", model="f1", seconds=4),
        ]),
        "POST /api/sequence": Op("Video through keyframes", [
            ex("Three keyframes", images=None, prompts=["The sun rises over the hill", "Clouds gather and it starts to rain"],
               segment_seconds=[3, 4], chain=True),
        ]),
        "POST /api/batch": Op("One video per image", [ex("Same prompt for all", images=None, prompt="The person smiles", model="f1", seconds=3)]),
    },
    "Prompt helpers": {
        "POST /api/enhance": Op("Enhance a prompt", [ex("Short prompt", prompt="a fox running through snow")]),
        "POST /api/caption": Op("Describe an image", [ex("Caption", image=None)]),
    },
    "Post-processing": {
        "POST /api/postprocess": Op("Chain of steps", [
            ex("Upscale, smooth, export", video=None, operations=[
                {"op": "upscale", "model": "RealESRGAN_x2plus"}, {"op": "interpolate", "interpolation": "2x"},
                {"op": "export", "format": "mp4", "quality": 85}]),
            ex("Looping GIF of a finished job", source_job=None, operations=[
                {"op": "loop", "type": "ping-pong", "loops": 1}, {"op": "export", "format": "gif", "max_width": 512}]),
        ]),
        "POST /api/upscale": Op("Upscale", [ex("2x", video=None, model="RealESRGAN_x2plus", scale=2)]),
        "POST /api/interpolate": Op("Smooth or change speed", [ex("Double the frames", video=None, interpolation="2x"),
                                                               ex("Half speed", video=None, interpolation="2x", speed=0.5)]),
        "POST /api/filters": Op("Filters", [ex("Warmer and sharper", video=None, values={"temperature": 15, "sharpen": 0.8, "saturation": 1.1})]),
        "POST /api/loop": Op("Loop", [ex("Ping-pong", video=None, type="ping-pong", loops=2)]),
        "POST /api/join": Op("Join videos", [ex("In order", videos=None, name="joined")]),
        "POST /api/export": Op("Convert", [ex("GIF", video=None, format="gif", max_width=512), ex("WebM", video=None, format="webm", quality=80)]),
        "POST /api/analyze": Op("Analyse a video", [ex("Report", video=None)]),
    },
    "Jobs": {
        "GET /api/jobs": Op("List jobs", [ex("Latest", limit=10)]),
        "DELETE /api/jobs": Op("Cancel queued jobs"),
        "GET /api/jobs/{job_id}": Op("Get a job", [ex("Now", job_id=None), ex("When it finishes", job_id=None, wait=True)]),
        "DELETE /api/jobs/{job_id}": Op("Cancel a job", [ex("Cancel", job_id=None)]),
        "GET /api/jobs/{job_id}/videos/{index}": Op("Download a result", [ex("First video", job_id=None, index=0)]),
        "GET /api/jobs/{job_id}/videos/{index}/last-frame": Op("Last frame of a result", [ex("First video", job_id=None, index=0)]),
    },
    "App": {
        "GET /api/options": Op("Options, defaults and ranges"),
        "GET /api/models": Op("List models"),
        "GET /api/loras": Op("List LoRAs"),
        "GET /api/presets": Op("List presets"),
        "GET /api/health": Op("Health and memory"),
        "POST /api/unload": Op("Free the memory", [ex("If idle"), ex("After running jobs", wait=True)]),
    },
}

# ---------------------------------------------------------------------------------- Stable Diffusion WebUI
#
# Written out in full rather than read from its OpenAPI document: the webui has hundreds of endpoints,
# and these four are the ones worth an example. `inputs` are the form controls above the JSON: each
# sets the value at `path` in the body. "<image>" is replaced by the chosen file, as base64, on sending.

IMAGE = "<image>"
PROMPT = "a cosy cabin in a pine forest at dusk, warm light in the windows, highly detailed"
NEGATIVE = "lowres, blurry, text, watermark, worst quality"


def _unit(module: str, image: bool = True) -> dict[str, Any]:
    unit = {"enabled": True, "module": module, "model": "control_v11p_sd15_canny [d14c016b]", "weight": 1.0}
    if image:
        unit["image"] = IMAGE
    return unit | {"resize_mode": "Crop and Resize", "control_mode": "Balanced", "guidance_start": 0.0, "guidance_end": 1.0,
                   "pixel_perfect": True, "processor_res": 512, "threshold_a": 100, "threshold_b": 200}


def _body(**more: Any) -> dict[str, Any]:
    return {"prompt": PROMPT, "negative_prompt": NEGATIVE, "steps": 25, "cfg_scale": 7, "sampler_name": "DPM++ 2M",
            "scheduler": "Karras", "width": 512, "height": 512, "seed": -1, "batch_size": 1, "n_iter": 1} | more


_UNIT = ["alwayson_scripts", "controlnet", "args", 0]
_CHECKPOINT = {"label": "Checkpoint", "kind": "choice", "path": ["override_settings", "sd_model_checkpoint"],
               "suggest": {"path": "/sdapi/v1/sd-models", "value": "title"}, "optional": True,
               "help": "Leave empty to use the one selected in the webui."}
_SAMPLER = {"label": "Sampler", "kind": "choice", "path": ["sampler_name"], "suggest": {"path": "/sdapi/v1/samplers", "value": "name"}}
_INIT = {"label": "Start image", "kind": "image", "path": ["init_images", 0]}
_MODEL = {"label": "ControlNet model", "kind": "choice", "path": [*_UNIT, "model"],
          "suggest": {"path": "/controlnet/model_list", "at": "model_list"},
          "help": "Must be the exact name, hash included, of a model in models/ControlNet."}
_MODULE = {"label": "Preprocessor", "kind": "choice", "path": [*_UNIT, "module"],
           "suggest": {"path": "/controlnet/module_list", "at": "module_list"},
           "help": "Turns the control image into a control map; none if it already is one."}

QWEN_CHAT: Groups = {
    "Ask": {
        "POST /v1/chat/completions": Op("Ask (OpenAI-compatible)", [
            ex("Quick answer", messages=[{"role": "user", "content": "Why is the sky blue? Answer in two sentences."}], reasoning_effort="low"),
            ex("Without thinking", messages=[{"role": "user", "content": "Translate to French: The weather is lovely today."}],
               reasoning_effort="off", temperature=0.7, top_p=0.8, presence_penalty=1.5),
            ex("With instructions", messages=[{"role": "system", "content": "You write prompts for an image generator. Answer with the prompt only."},
                                              {"role": "user", "content": "A cosy bookshop on a rainy evening"}]),
            ex("About an image", messages=[{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "https://huggingface.co/datasets/huggingface/documentation-images/resolve/main/pipeline-cat-chonk.jpeg"}},
                {"type": "text", "text": "What is in this picture?"}]}]),
        ]),
        "POST /v1/messages": Op("Ask (Anthropic-compatible)", [
            ex("Quick answer", model="qwen", max_tokens=2000, messages=[{"role": "user", "content": "Why is the sky blue? Answer in two sentences."}]),
            ex("With thinking", model="qwen", max_tokens=8000, thinking={"type": "adaptive"}, output_config={"effort": "high"},
               system="You are a careful mathematician.", messages=[{"role": "user", "content": "Is 2027 a prime number?"}]),
            ex("Search the web", model="qwen", max_tokens=8000, tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}],
               messages=[{"role": "user", "content": "What is new in the latest llama.cpp release?"}]),
        ]),
        "POST /v1/messages/count_tokens": Op("Count tokens", [ex("Count", model="qwen", messages=[{"role": "user", "content": "Why is the sky blue?"}])]),
        "GET /v1/models": Op("List models"),
    },
    "Chats": {
        "GET /api/chats": Op("List or search chats", [ex("All"), ex("Search", q="holiday plans")]),
        "POST /api/chats": Op("Start a chat", [ex("Untitled"), ex("With a title", title="Holiday plans"), ex("With a preset", preset_id=None)]),
        "GET /api/chats/{chat_id}": Op("Read a chat", [ex("Read", chat_id=None)]),
        "PATCH /api/chats/{chat_id}": Op("Change a chat", [ex("Rename", chat_id=None, title="Holiday plans"), ex("Use a preset", chat_id=None, preset_id=None)]),
        "DELETE /api/chats/{chat_id}": Op("Delete a chat", [ex("Delete", chat_id=None)]),
        "POST /api/chats/{chat_id}/version": Op("Go to another version of a message", [ex("Go to", chat_id=None, message_id=None)]),
        "GET /api/chats/{chat_id}/export": Op("Download a chat", [ex("Markdown", chat_id=None), ex("Everything, as JSON", chat_id=None, format="json")]),
        "GET /api/export": Op("Download all chats"),
    },
    "Replies": {
        "POST /api/chats/{chat_id}/messages": Op("Send a message", [
            ex("Wait for the reply", chat_id=None, text="Suggest three day trips from Lisbon.", stream=False),
            ex("Search the web", chat_id=None, text="What is new in the latest llama.cpp release?", tools=True, stream=False),
            ex("Think harder", chat_id=None, text="How many times does the digit 7 appear in the numbers from 1 to 1000?", effort="xhigh", stream=False),
            ex("As events", chat_id=None, text="Tell me a short story.", effort="off", stream=True),
        ]),
        "POST /api/chats/{chat_id}/regenerate": Op("Regenerate the last reply", [ex("Again", chat_id=None, stream=False)]),
        "POST /api/chats/{chat_id}/stop": Op("Stop the reply", [ex("Stop", chat_id=None)]),
        "GET /api/chats/{chat_id}/stream": Op("Follow the reply", [ex("Follow", chat_id=None)]),
    },
    "Attachments": {
        "POST /api/files": Op("Upload an image, video or document", [ex("Upload", file=None)]),
    },
    "Settings": {
        "GET /api/presets": Op("List presets"),
        "POST /api/presets": Op("Add a preset", [ex("Short answers", name="Brief", text="Answer in at most three sentences.")]),
        "PUT /api/presets/{preset_id}": Op("Change a preset", [ex("Change", preset_id=None, name="Brief", text="Answer in one sentence.")]),
        "DELETE /api/presets/{preset_id}": Op("Delete a preset", [ex("Delete", preset_id=None)]),
        "GET /api/settings": Op("Settings"),
        "PATCH /api/settings": Op("Set the SearXNG address", [ex("Set", searxng_url="http://192.168.1.20:8080"), ex("Turn web search off", searxng_url="")]),
        "POST /api/settings/test-search": Op("Test web search", [ex("The address in use"), ex("Another address", searxng_url="http://192.168.1.20:8080")]),
    },
    "Model": {
        "GET /api/health": Op("Health"),
        "POST /api/load": Op("Load the model"),
        "POST /api/unload": Op("Free the memory", [ex("If idle"), ex("After the running reply", wait=True)]),
    },
}

WEBUI = [
    {
        "method": "POST", "path": "/sdapi/v1/txt2img", "title": "Text to image",
        "description": "The images come back as base64 PNGs in `images`; `info` is a JSON string with the seeds and settings used.",
        "inputs": [_CHECKPOINT, _SAMPLER],
        "examples": [{"name": "512 × 512", "body": _body()},
                     {"name": "With hires fix", "body": _body(enable_hr=True, hr_scale=2, hr_upscaler="Latent", denoising_strength=0.6)}],
    },
    {
        "method": "POST", "path": "/sdapi/v1/img2img", "title": "Image to image",
        "description": "`denoising_strength` sets how much of the start image is repainted: 0 keeps it, 1 ignores it.",
        "inputs": [_INIT, _CHECKPOINT, _SAMPLER],
        "examples": [{"name": "Restyle", "body": _body(init_images=[IMAGE], denoising_strength=0.55)}],
    },
    {
        "method": "POST", "path": "/sdapi/v1/txt2img", "title": "Text to image + ControlNet",
        "description": "ControlNet units go in `alwayson_scripts.controlnet.args`, one object each. "
                       "The control map used is returned as the last image.",
        "inputs": [{"label": "Control image", "kind": "image", "path": [*_UNIT, "image"]}, _MODEL, _MODULE, _CHECKPOINT],
        "examples": [{"name": "Canny edges", "body": _body(alwayson_scripts={"controlnet": {"args": [_unit("canny")]}})}],
    },
    {
        "method": "POST", "path": "/sdapi/v1/img2img", "title": "Image to image + ControlNet",
        "description": "A unit without an `image` takes its control map from the start image, which keeps the composition "
                       "while a high `denoising_strength` changes everything else.",
        "inputs": [_INIT, _MODEL, _MODULE, _CHECKPOINT],
        "examples": [
            {"name": "Control from the start image",
             "body": _body(init_images=[IMAGE], denoising_strength=0.75,
                           alwayson_scripts={"controlnet": {"args": [_unit("canny", image=False)]}})},
        ],
    },
]

GROUPS: dict[str, Groups] = {"chatterbox": CHATTERBOX, "qwen-tts": QWEN_TTS, "qwen-image": QWEN_IMAGE, "framepack": FRAMEPACK,
                              "qwen-chat": QWEN_CHAT}
