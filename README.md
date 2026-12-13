# gpuflare

Use [Modal](https://modal.com) cloud GPUs from your own computer. Install, log in once, run. No cloud expertise needed.

> **Status: early (v0.1).** Blender rendering and "run my script on a GPU" are working and tested on Modal. There is a command line, and a dashboard that runs on your computer and opens in your browser (`gpuflare ui`).

## It is all plain Modal

gpuflare is a front end for Modal. **Anything you can do here, you can already do with Modal itself and its command line.** gpuflare saves you writing the code and remembering the commands. It is free, it has no server of its own, and Modal bills you directly.

| In gpuflare | With Modal directly |
|---|---|
| Sign in (`gpuflare login`) | `modal setup` |
| Switch account | `modal profile activate NAME` |
| Render or run a script | write a Python file with Modal's SDK, then `modal run` |
| Runs, logs, stop | `modal app list`, `modal app logs APP_ID`, `modal app stop APP_ID` |
| Download results | `modal volume get gpuflare-files JOB/FRAMES-FOLDER` (`modal volume ls gpuflare-files JOB` lists them; scripts: `JOB/results`) |
| Join a video in the cloud (optional) | your own CPU function that runs ffmpeg |
| Delete stored files | `modal volume rm -r gpuflare-files JOB` |
| Prices and spending | `modal billing rates`, `modal billing summary` |

The `modal` commands in that table come with Modal's own tool (`pipx install modal`).

There is no log-out in either: Modal has no such command. Delete this computer's token at [modal.com/settings/tokens](https://modal.com/settings/tokens).

## What you can do with it

### 1. Render Blender animations on many GPUs at once
Blender (Eevee or Cycles) split across as many GPUs as you choose. Any renderer that runs headless on Linux can follow the same pattern.

A real benchmark, from the script this project grew out of:

| | Time | Cost |
|---|---|---|
| Local RTX 3060 | 56 min | - |
| 10x L40S on Modal | about 6 min | about $1.50 |

(1392 frames, 1080x1920, Eevee. The $1.50 included a 9-10 min CPU video join; gpuflare joins on your own PC, only if you ask, so no cloud time is spent on it. Joining on Modal's CPUs is there as an option.)

![Sample frames from a 1080x1920 Eevee animation](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/sample-renders.jpg)

*Sample frames from a 1080x1920 Eevee animation of the kind this was built for.*

### 2. Run AI models and any Python script on a GPU
Inference, Whisper, TTS, diffusion, LLMs, or a Kaggle notebook. Point gpuflare at a script or notebook, add a Kaggle dataset link or a data folder if it reads data, pick a GPU, and the results come back to your PC. The packages it imports are installed for you (or list them in `requirements.txt`).

### 3. Long training or research runs
Scripts get `/data` (inputs), `/results` (outputs) and `/ckpt` (checkpoints that persist between runs), so a run can resume where it stopped. Results are downloaded at the end. (A dedicated training template with automatic restarts for runs over 24 h is planned.)

Pick any GPU Modal offers (T4, L4, A10, L40S, A100, H100, ...) and how many.

## Install

Python 3.10+ is required.

```powershell
pipx install gpuflare
gpuflare login
gpuflare doctor
```

`gpuflare login` runs Modal's own sign-in, which logs you in to your own Modal account in the browser (create a free account at [modal.com](https://modal.com) first). gpuflare never reads, copies or stores your token. `gpuflare doctor` checks everything is ready and tells you the next step if not.

**About the free credit:** Modal's free Starter plan includes **$30 of compute per month**. You need to **add a payment method (card) to your Modal workspace** to run GPU jobs; usage beyond the free $30 is billed per second. `gpuflare doctor` reminds you of this. Add a spending limit in your Modal workspace settings before your first big run.

## Use it in your browser

```powershell
gpuflare ui
```

The first time, it asks how you want it to look. Then pick a job, a file and a GPU, and press launch. The dashboard can:

- check your `.blend` or script before anything is uploaded, and say what it will send and install
- take a public Kaggle dataset link as the data, with no Kaggle account
- run a short test render and estimate time and cost from it
- show live logs and cost so far, stop a run, and repeat it
- download the results you choose, and join frames into a video

It only listens on your own computer (`127.0.0.1`), behind a random token in the address.

Settings and run history are kept in `.gpuflare` in your user folder, and downloads go to `gpuflare-out` there unless you choose another folder.

## Or use the command line

```powershell
gpuflare new            # wizard: what do you want to do, which files, which GPU, how many
gpuflare run job.toml   # uploads inputs and starts; returns immediately
gpuflare status         # progress and approximate GPU cost so far
gpuflare logs           # stream logs
gpuflare cancel         # stop the run
gpuflare pull           # download results (renders: asks if you want to join an mp4 locally)
```

Runs keep going in the cloud if you close your laptop; `status`, `logs`, `cancel` and `pull` work later.

`gpuflare new` saves a small `job.toml`. You can edit it by hand:

```toml
mode = "blender"          # or "script"
gpu = "L40S"
count = 10                # parallel GPUs
max_cost = 5.0            # USD safety cap, see below
entry = "scene.blend"     # .blend, or .py / .ipynb in script mode
frame_start = 1
frame_end = 1392
# script mode only:
# data = "my_dataset/"
# requirements = "requirements.txt"
```

### Blender notes
- The Blender version is read from your `.blend` and the matching Linux build is installed in the cloud image. If your file came from a newer patch release than `X.Y.0`, set `blender_build = "5.2.1"` in `job.toml`.
- Pack your textures (File > External Data > Pack Resources) before saving, or frames render pink. `gpuflare prompt blender` prints a short checklist.
- Each chunk of frames pays 1-2 minutes to load the file and compile shaders, so gpuflare keeps chunks at least `min_chunk` (default 20) frames long. A short animation is not worth spreading over many GPUs.
- Frames land in a numbered PNG sequence. Re-running a job skips frames that already exist, so a retry doesn't redo finished work.
- Your render engine and settings are used as saved in the file.

### Running a Kaggle notebook or any script
Run `gpuflare prompt script` and paste the printed prompt, with your code, into ChatGPT or Claude. It adapts the code to read from `/data`, write to `/results`, checkpoint to `/ckpt`, and drop notebook-only lines. Then run it with gpuflare. Often you can skip that step: a Kaggle notebook given its dataset link finds the data at `/kaggle/input/<name>`, and files it saves come back as results. `.ipynb` files are converted automatically: `%magic` and `!shell` lines are commented out with a note, timing cells like `%%time` keep their code, and your script is syntax-checked on your PC before anything is uploaded. A complete example (notebook, data folder, `requirements.txt`) is in [examples/kaggle_demo](https://github.com/AtifArian/gpuflare/tree/main/examples/kaggle_demo).

To try a training run, use [examples/unet_demo](https://github.com/AtifArian/gpuflare/tree/main/examples/unet_demo): a small U-Net that does segmentation and classification on made-up shapes. It needs no dataset, saves a checkpoint after every epoch, carries on from it when run again, and saves the model. About 12 minutes on a T4.

Checkpoints live with the job, which is named after your file (two different files with the same name are kept apart). Running the same file again continues from them; to start over, delete the job under Settings > Storage.

### A real run: a Kaggle notebook on a T4

[examples/unet_demo/unet_shapes.ipynb](https://github.com/AtifArian/gpuflare/blob/main/examples/unet_demo/unet_shapes.ipynb) is a small U-Net (467,620 parameters) that does two jobs on noisy pictures: marks which pixels belong to a shape, and says whether it is a circle, a square or a triangle. It trained for 30 epochs on 20,000 pictures of 64x64 that the notebook draws itself. These are easy, made-up pictures, so the high scores show that the pipeline works, not that the model is special.

![Six test pictures with their true masks, and the model's masks and labels](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/unet-predictions.png)

| Result | |
|---|---|
| Mask overlap (IoU) on 2,000 unseen pictures | 0.994 |
| Shape named correctly | 99.95% |
| Time | 3 min 30 s until it was stopped, then 10 min 30 s after Repeat |
| GPU cost | about $0.13 (GPU time only, approximate) |
| Files that came back | `model.pt`, `best_model.pt`, `history.csv`, `predictions.png` |

| Epoch | Loss | IoU | Accuracy | |
|---|---|---|---|---|
| 1 | 0.2078 | 0.973 | 0.999 | |
| 4 | 0.0077 | 0.985 | 1.000 | stopped here |
| 5 | 0.0071 | 0.984 | 0.995 | resumed from the checkpoint |
| 6 | 0.0088 | 0.984 | 0.580 | a one-epoch dip, gone two epochs later |
| 30 | 0.0014 | 0.994 | 0.9995 | |

**How it was done**, all in the dashboard (`gpuflare ui`):

1. New job > **Kaggle notebook**, priority **Lowest cost**.
2. Picked the notebook. gpuflare converted it to a script, sent only the code, and listed the packages it would install (`matplotlib`, `numpy`, `torch`).
3. Pasted a public dataset link, `https://www.kaggle.com/datasets/uciml/iris`, to try the Kaggle download. It was fetched on a CPU container and appeared under `/kaggle/input/iris`. The notebook only lists those files; it trains on its own pictures.
4. Chose a **T4** and a spend cap of **$0.50**, then launched and watched the log.
5. Pressed **Stop** after four epochs, then **Repeat run**. It loaded `/ckpt/last.pt` and carried on at epoch 5.
6. Downloaded the four result files.

The same job as a `job.toml` for the command line:

```toml
mode = "script"
gpu = "T4"
max_cost = 0.5
entry = "examples/unet_demo/unet_shapes.ipynb"
data = "https://www.kaggle.com/datasets/uciml/iris"
```

## Cost and safety
- Every job has a `max_cost` (default $5). It becomes a time limit enforced by Modal on each container, so a runaway job is stopped even if your PC goes to sleep. It is an approximate cap, not an exact bill: retries can overshoot it.
- `gpuflare status` shows an approximate GPU-only cost so far. It uses the rates in `src/gpuflare/prices.toml` (copied from [modal.com/pricing](https://modal.com/pricing) on 2026-12-06; Modal can change them). CPU and memory are billed separately by Modal and are not included.
- The dashboard estimates a render's time and cost after a short test render, or from an earlier run of the same scene. Scripts show their spend cap until they have run once.
- Also set a spending limit in your Modal workspace settings.
- Modal's free Starter plan allows 10 GPUs at once; more chunks than that simply queue.

## Known limits (v0.1)
- Script mode runs one GPU container per job.
- The dashboard runs on your computer. There is no hosted website and no desktop app.
- Kaggle: public dataset links work as the data source; competition data and private datasets must be downloaded by you.
- Real runs have been made from Windows. On macOS and Linux only the automated tests have run so far.

## Development
```powershell
pip install -e ".[dev]"
pytest
```
Tests need no Modal account and cost nothing.

## License
MIT
