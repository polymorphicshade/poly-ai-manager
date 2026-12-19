# poly-ai-manager

Run the poly-* AI apps on one machine with one GPU (made for about 24 GB of VRAM):

* **One command** that builds and runs every app from its own repo's `docker-compose.yml`, side by side.
* **A hub** (web UI, REST API and CLI) that shows what is in GPU memory, frees an app's memory with a click, and has an API explorer with ready-to-send examples.
* **GPU turns**: before a request sent through the hub uses the GPU, the hub waits for the other apps to finish and unloads their models.

| App | Repo, next to this one | Its UI | Through the hub |
|---|---|---|---|
| AI Manager (the hub) | `poly-ai-manager` | `http://<host>:8080` | |
| Chatterbox | `poly-chatterbox` | `http://<host>:8000` | `/apps/chatterbox/` |
| Qwen3-TTS | `poly-qwen-tts` | `http://<host>:8001` | `/apps/qwen-tts/` |
| Stable Diffusion WebUI | `poly-stable-diffusion-webui` | `http://<host>:7860` | `/apps/webui/` |
| FramePack Studio | `poly-framepack-studio` | `http://<host>:7861` | `/apps/framepack/` |
| Qwen Image | `poly-qwen-image` | `http://<host>:7862` | `/apps/qwen-image/` |
| Qwen Chat | `poly-qwen-chat` | `http://<host>:8002` | `/apps/qwen-chat/` |

## Setup with Docker (Linux server)

The host needs Python 3, Docker Compose 2.24 or newer, the NVIDIA driver (570 or newer) and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Clone the repos side by side, then in this one:

```bash
cp .env.example .env     # optional: ports, a password for the hub, HTTPS
python3 manage.py up
```

This builds and runs the hub and every app in Docker; the hub is then at `http://<host>:8080`. `manage.py` itself runs on the host, not in a container. The first build takes a while, and each app downloads its models when first used. Set up each app as its own README says, including its `.env`.

| | |
|---|---|
| `python3 manage.py up` | Build and start everything. Run it again after changing a `.env` or updating a repo |
| `python3 manage.py up chatterbox webui` | Only these, and the hub |
| `python3 manage.py up manager` | Only the hub. `docker compose up -d --build` does the same, but ignores `HTTPS=1` |
| `python3 manage.py stop framepack` | Stop one app (no name: everything) |
| `python3 manage.py logs qwen-image` | Follow an app's log |
| `python3 manage.py ps` | List the containers |
| `python3 manage.py down` | Remove all containers; models, outputs and settings stay |

`manage.py` runs `docker compose` in each app's repo with that repo's own `docker-compose.yml` and `.env`, so an app has the same containers, volumes and settings as when you start it there. It changes only three things:

* **The port**, which would clash otherwise. The apps' ports are in this repo's `.env`, and `PORT` in theirs is ignored.
* **The network**: the app also joins the hub's ([docker/app.yml](docker/app.yml)). An app started from its own repo isn't on it, so the hub shows it as not running; `python3 manage.py up <app>` fixes that and keeps its data.
* **The webui** starts with `--skip-load-model-at-start`, so it uses no VRAM until it is needed ([docker/webui.yml](docker/webui.yml)).

To keep VRAM free at startup, avoid `--preload` in the other apps' serve flags. If you used an app's HTTPS stack before, stop that first with `docker compose -f docker-compose.https.yml down` in its repo.

### Passwords

Set `MANAGER_AUTH=user:password` if other people can reach the machine. The hub has no password by default, and it signs in to the webui for you with the `--api-auth` from the webui's `.env`, so anyone who can open the hub can use the webui's API.

### HTTPS

Browsers only allow microphone recording on HTTPS pages or `localhost`. In `.env`, set `HTTPS=1` and list every address you will type in the browser in `TLS_SAN`, then run `python3 manage.py up`. The hub is at `https://<host>:8443`, and the apps are on the ports after it (8444 to 8449, see `.env.example`). The plain HTTP ports then only answer on the machine itself.

The certificate is self-signed, so the browser warns once per port. To use your own, put `fullchain.pem` and `privkey.pem` in `./certs`.

## The hub

**Apps and memory** shows the GPU's memory and, for each app, whether it is running and what it has loaded.

* **Clear memory** unloads one app's models. They load again when next used. If the app is busy, nothing is interrupted: you can choose to clear it when it finishes.
* **Clear the others** makes room for an app before you use its own UI, which doesn't go through the hub.
* **Clear all memory** unloads every app that isn't busy.

A running app keeps a few hundred MB of VRAM after clearing. Only stopping it (`python3 manage.py stop <app>`) frees that; the hub can't start or stop containers.

**API explorer** lists each app's endpoints with example requests, every parameter, and the answer as JSON, audio, images or video. Jobs are followed until they finish. Lists such as voices, presets, models and recent jobs come from the app while it is running. Each request is also shown as a `curl` command. For the webui there are four examples: text to image and image to image, each with and without ControlNet.

## API

The hub's own API is documented at `/docs`:

| | |
|---|---|
| `GET /api/status` | GPU memory, and what each app has loaded |
| `POST /api/apps/<app>/unload` | Free one app's memory. 409 if it is busy; `?wait=true` lets it finish first |
| `POST /api/unload` | Free every app's memory. `?keep=<app>` leaves one alone; `?wait=true` as above |
| `GET /api/apps/<app>/catalog` | An app's endpoints, parameters and examples |
| `/apps/<app>/...` | The app's own API |

Put `/apps/<app>` before any path of an app to call it through the hub:

```bash
curl -X POST http://localhost:8080/apps/chatterbox/api/tts/turbo -F text="Hello there. [chuckle]" -o hello.wav
curl -X POST http://localhost:8080/apps/qwen-image/api/generate -F prompt="A red fox in the snow" -F wait=true
curl -X POST http://localhost:8080/api/apps/qwen-image/unload
```

Claude Code can use Qwen Chat through the hub, so that its requests free the GPU first. Follow the Claude Code part of `poly-qwen-chat`'s README, with `http://<host>:8080/apps/qwen-chat` as `ANTHROPIC_BASE_URL`. This needs a hub without a password.

### GPU turns

Requests that need the GPU take turns by app. Requests for the same app run together. A request for another app waits until they finish, including jobs queued inside the app and chat replies still being written, then the others' models are unloaded and it starts. Waiting requests go first come, first served, so a request can take a long time while FramePack works through a queue. Clients should allow for that with a long timeout.

* Send the header `X-Free-GPU: 0` to skip this for one request, when you know two apps fit in memory together. `MANAGER_FREE_GPU=0` turns it off by default, and `X-Free-GPU: 1` turns it on for one request.
* The response header `X-GPU-Freed` names the apps that were unloaded. `X-GPU-Warning` says when one could not be, in which case the request ran anyway.
* Only requests through the hub take turns. Work started in an app's own UI doesn't free the other apps, but hub requests do wait for it.

## CLI

In this repo:

```bash
docker compose exec manager poly-ai-manager status
docker compose exec manager poly-ai-manager unload chatterbox      # no name: every app
docker compose exec manager poly-ai-manager unload --wait
```

## Without Docker

The hub runs on its own too, with [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run poly-ai-manager serve     # http://127.0.0.1:8080, or START.bat / START.sh
```

It looks for the apps on `127.0.0.1` at the ports in the table above. The apps' own start scripts all use port 8000 or 7860, so give each one its port, e.g. `START.bat --port 8001` for Qwen3-TTS. To look elsewhere, set `<APP>_PORT` or `<APP>_URL`, e.g. `QWEN_TTS_URL=http://192.168.1.50:8001`. The names are `CHATTERBOX`, `QWEN_TTS`, `WEBUI`, `FRAMEPACK`, `QWEN_IMAGE` and `QWEN_CHAT`. For the webui's password, set `COMMANDLINE_ARGS` to the flags it was started with. The hub reads these from the environment, not from `.env`.

## Development

```sh
uv run pytest      # fake apps; no GPU, Docker or models needed
```

* `src/poly_ai_manager/apps.py` lists the apps, `examples.py` holds the example requests, `gpu.py` the GPU turns, `api.py` the server and `web/` the UI.
* The explorer reads an app's OpenAPI document live while the app runs, and the copy in `src/poly_ai_manager/openapi/` while it doesn't. After changing an app's API, run `python scripts/snapshot_openapi.py`.
* The tests check the examples against those copies, and `manage.py` against the apps' compose files when they are checked out next to this one.
* To add an app, give it `POST /api/unload?wait=` (409 while busy), a `docker-compose.yml` whose service is called `app` and published on `PORT`, then add it to `apps.py`, `examples.py`, `.env.example`, `docker-compose.https.yml`, `docker/nginx/` and `scripts/snapshot_openapi.py`.
