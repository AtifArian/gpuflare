# gpuflare

Use [Modal](https://modal.com) cloud GPUs from your own computer: render Blender animations on several GPUs at once, or run Python scripts and Kaggle notebooks. Install, log in once, run. No cloud expertise needed.

![The gpuflare dashboard following a render shared by four GPUs](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/dashboard-run.png)

*The dashboard, showing made-up sample runs.*

gpuflare is a front end for Modal: **anything you can do here, you can already do with Modal itself and its command line** (the commands are listed near the end of this page). gpuflare saves you writing the code and remembering them. It is free, it has no server of its own, and Modal bills you directly.

> **Status: early (v0.1).** Notebooks have been tested end to end on Modal with this release. Blender renders and plain scripts ran on Modal while gpuflare was being built; the latest change to how render frames are stored has only been tested on a local machine.

## What you can do with it

- **Render Blender animations on many GPUs at once** (Eevee or Cycles).
- **Run a Python script or a Kaggle notebook on a GPU:** inference, Whisper, TTS, diffusion, LLMs, training.
- **Stop and carry on:** what your code saves to `/ckpt` is still there the next time you run it.

Choose from Modal's GPUs (T4, L4, A10, L40S, A100, H100 and more).

## Install

### 1. Python and pipx

`pipx` installs command line apps without disturbing your other Python packages. Install [Python 3.11 or newer](https://www.python.org/downloads/) first.

Windows (PowerShell):

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
```

macOS:

```bash
brew install pipx
pipx ensurepath
```

Ubuntu or Debian:

```bash
sudo apt install pipx
pipx ensurepath
```

Then **close the terminal and open a new one**. Other systems: [how to install pipx](https://pipx.pypa.io/stable/how-to/install-pipx.html).

### 2. gpuflare

Create a free account at [modal.com](https://modal.com), then:

```powershell
pipx install gpuflare
gpuflare login
gpuflare doctor
```

`gpuflare login` runs Modal's own sign-in in your browser. gpuflare never reads, copies or stores your token. `gpuflare doctor` checks that everything is ready and tells you the next step if not. To update later: `pipx upgrade gpuflare`.

### 3. Add a payment method

Modal's free Starter plan includes **$30 of compute per month**, but Modal needs a payment method on file before you can use it. Usage beyond the free $30 is billed by the second, so **set a spending budget in your Modal workspace** before your first big run.

### Optional, on your own computer

- **Blender:** gpuflare opens your `.blend` with it to check resolution, frame range and unpacked textures before uploading. It looks on your `PATH`, in `C:\Program Files\Blender Foundation` on Windows and in Applications on macOS. Without it, renders still run and those checks are skipped.
- **ffmpeg:** needed only to join rendered frames into a video on your computer (`winget install ffmpeg`, `brew install ffmpeg` or `sudo apt install ffmpeg`).

## Your first run

This costs about a cent of GPU time. Download the small example script (use `curl` instead of `curl.exe` on macOS or Linux) and open the dashboard:

```powershell
curl.exe -O https://raw.githubusercontent.com/AtifArian/gpuflare/main/examples/hello_gpu.py
gpuflare ui
```

1. **New job > Python script**, priority **Lowest cost**.
2. Pick `hello_gpu.py` and continue. It needs no data.
3. Under **Compute**, choose **T4** and set the spend cap to **$0.50**.
4. Check the summary and press launch. The first start is slower while Modal sets up the cloud environment.

The log shows the name of the GPU, and `out.txt` is ready to download. Press **Repeat run** and it carries on from step 3, because it saved its place in `/ckpt`.

## The dashboard

```powershell
gpuflare ui
```

The first time, it asks how you want it to look. Then pick a job, a file and a GPU, and launch.

![Review and launch: the job, its GPU and its spend cap before anything starts](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/dashboard-review.png)

It can:

- check your `.blend` or script before anything is uploaded, and say what it will send and install
- take a public Kaggle dataset link as the data, with no Kaggle account
- run a short test render and estimate time and cost from it
- show live logs and cost so far, stop a run, and repeat it
- download the results you choose, and join frames into a video

It only listens on your own computer (`127.0.0.1`), behind a random token in the address. Settings and run history are kept in `.gpuflare` in your user folder. Downloads go to `gpuflare-out/JOB` there unless you choose another folder.

> **Before downloading a newer run of the same job**, move or delete the old files. Downloads skip anything with the same name and size, even if its contents differ, and a retrained `model.pt` is exactly the same size as the old one.

## The command line

```powershell
gpuflare new            # questions, then saves job.toml
gpuflare check          # free: checks the job without uploading anything
gpuflare run            # uploads and starts, then returns
gpuflare runs           # your runs and their IDs
gpuflare status         # progress and approximate GPU cost so far
gpuflare logs           # stream the log
gpuflare cancel         # stop the run
gpuflare pull FOLDER    # download the results (renders: offers to join a video)
```

Runs keep going in the cloud if you close your laptop. `status`, `logs`, `cancel` and `pull` act on your latest run; add `--run ID` for an earlier one.

`pull` saves into `FOLDER/results`, or a `frames` folder for renders. **Give each job its own folder**, and note the warning above about files that are already there.

`check` and `run` read `job.toml` unless you name another file. You can edit it by hand:

```toml
mode = "blender"              # or "script"
gpu = "L40S"
count = 4                     # GPUs working at the same time (renders)
max_cost = 5.0                # USD safety cap, see "Cost and safety"
entry = "scene.blend"         # .blend, or .py / .ipynb in script mode
frame_start = 1
frame_end = 1440
# scripts and notebooks only:
# data = "my_dataset/"        # a folder, or a public Kaggle dataset link
# requirements = "requirements.txt"
# project = "my_project/"     # upload this whole folder
```

## Python scripts and Kaggle notebooks

**Where things are.** Your code reads inputs from `/data` and writes outputs to `/results` and checkpoints to `/ckpt`. Kaggle paths work too: a dataset given by link appears under `/kaggle/input/<name>`, and `/kaggle/working` is `/results`. Files your code writes next to itself also come back as results.

**What is uploaded.** Your script or notebook (a notebook is turned into a script, without its saved outputs), the Python files it imports and the files it names that sit beside it or below, your `requirements.txt` if you give one, and the data folder you choose (sent again only when it changes). Nothing else in the folder goes up, unless you set `project` to send all of it (leaving out `.git`, virtual environments and what `.gitignore` lists; 500 MB at most).

**Packages.** Common ones your code imports (`torch`, `numpy`, `pandas`, `scikit-learn` and many more) are installed for you, and so is anything a notebook installs with `!pip install`. gpuflare warns you about imports it does not recognise. For those, add a `requirements.txt`. When you give one, only what it lists is installed.

**Adapting code.** A notebook given its dataset link often runs unchanged. If yours does not, `gpuflare prompt script` (or **AI prompts** in the dashboard) prints a prompt to paste into ChatGPT or Claude with your code. In notebooks, `%magic` and `!shell` lines are commented out, timing cells such as `%%time` keep their code, and the result is syntax-checked on your computer before upload.

Examples: [a Kaggle-style notebook with data](https://github.com/AtifArian/gpuflare/tree/main/examples/kaggle_demo) and [a U-Net training run](https://github.com/AtifArian/gpuflare/tree/main/examples/unet_demo).

## Blender renders

![Sample frames from a 1080x1920 Eevee animation](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/sample-renders.jpg)

*Frames from the kind of animation gpuflare was built for.*

Before gpuflare existed, the script it grew from rendered 1,392 frames (1080x1920, Eevee):

| | Time | Cost |
|---|---|---|
| Local RTX 3060 | 56 min | - |
| 10x L40S on Modal | about 6 min | about $1.50 |

The $1.50 included a 9-10 min video join on Modal's CPUs. At this release's prices, ten L40S for a full 6 minutes come to about $2, so expect your own figures to differ. gpuflare joins videos on your computer unless you ask for Modal.

- **Only the `.blend` is sent.** Pack your textures first (File > External Data > Pack Resources) or frames render pink. `gpuflare prompt blender` prints a short checklist.
- The Blender version is read from your file and the matching Linux build is used. If your file came from a newer patch release than `X.Y.0`, set `blender_build = "5.2.1"` in `job.toml`.
- Each GPU takes 1-2 minutes to load the file and compile shaders, so each gets at least 20 frames (`min_chunk`). Short animations are not worth many GPUs.
- Frames are numbered PNGs. Repeating a render skips the frames already done. If you have edited the scene, it renders again into a new folder, and the old frames stay on Modal until you delete the job.
- Your render engine and settings are used as saved in the file.

## A real run: a U-Net on a T4

A small U-Net that finds and names shapes in noisy pictures, trained for 30 epochs from a notebook. The pictures are made up by the notebook and easy, so the scores show that the pipeline works, not that the model is special.

![Six test pictures with their true masks, and the model's masks and labels](https://raw.githubusercontent.com/AtifArian/gpuflare/main/docs/img/unet-predictions.png)

| Result | |
|---|---|
| Mask overlap (IoU) on 2,000 unseen pictures | 0.994 |
| Shape named correctly | 99.95% |
| Time | 3 min 30 s until it was stopped, then 10 min 30 s after Repeat |
| GPU cost | about $0.13 (GPU time only, approximate) |

It was run from the dashboard on a **T4** with a **$0.50** cap. A public Kaggle dataset link was attached to try the download. **Stop** was pressed after four epochs, and **Repeat run** carried on at epoch 5 from the checkpoint. [How to run it, and the numbers in detail](https://github.com/AtifArian/gpuflare/tree/main/examples/unet_demo).

## Cost and safety

- Every job has a `max_cost` (default $5). It becomes a time limit that Modal enforces on each container, so a runaway job stops even if your computer is asleep. It is an approximate cap, not an exact bill: retries can go over it.
- The cost shown is GPU time only, from the prices on [modal.com/pricing](https://modal.com/pricing) as of 2026-12-06. Modal can change them, and bills CPU and memory separately.
- The dashboard estimates a render after a short test render, or from an earlier run of the same scene. Scripts show their spend cap until they have run once.
- Set a spending budget in your Modal workspace too.
- Modal's Starter plan runs 10 GPUs at once; more than that wait their turn.

## If something goes wrong

| What you see | What to do |
|---|---|
| `gpuflare` is not recognised | Run `py -m pipx ensurepath` (macOS and Linux: `pipx ensurepath`), then open a new terminal |
| Not signed in, or "No Modal token" | `gpuflare login`, then `gpuflare doctor` |
| The dashboard does not open by itself | `gpuflare ui --no-browser`, then open the address it prints |
| Rendered frames have pink materials | Pack your textures in Blender and save |
| `ModuleNotFoundError` in the log | Add a `requirements.txt` listing every package your code needs |
| "ffmpeg not found" | Install ffmpeg (see above) |
| A downloaded file is the old one | Move or delete the old copy, then download again |
| Training starts from an old checkpoint | Delete the job under Settings > Storage, or `modal volume rm -r gpuflare-files JOB` |

Anything else: run `gpuflare doctor`, read `gpuflare logs`, and [open an issue](https://github.com/AtifArian/gpuflare/issues). Don't paste tokens into it.

## Without gpuflare: plain Modal

| In gpuflare | With Modal directly |
|---|---|
| Sign in (`gpuflare login`) | `modal setup` |
| Switch account | `modal profile activate NAME` |
| Render or run a script | write a Python file with Modal's SDK, then `modal run` |
| Runs, logs, stop | `modal app list`, `modal app logs APP_ID`, `modal app stop APP_ID` |
| Download results | `modal volume ls gpuflare-files JOB`, then `modal volume get gpuflare-files JOB/results` (renders: the frames folder) |
| Join a video in the cloud (optional) | your own CPU function that runs ffmpeg |
| Delete stored files | `modal volume rm -r gpuflare-files JOB` |
| Prices and spending | `modal billing rates`, `modal billing summary` |

These `modal` commands come with Modal's own tool (`pipx install modal`). Neither has a log-out, because Modal has no such command: delete your computer's token at [modal.com/settings/tokens](https://modal.com/settings/tokens).

## Known limits (v0.1)

- Scripts and notebooks run on one GPU.
- A job can run for at most 24 hours, and is not restarted automatically after that.
- Downloads skip files with the same name and size as ones already there, and `pull` does not make a folder per job (see above).
- The dashboard runs on your computer. There is no hosted website and no desktop app.
- Kaggle: public dataset links work; competition data and private datasets you have to download yourself.
- Real runs have been made from Windows. On macOS and Linux only the automated tests have run so far.

## Development

```powershell
pip install -e ".[dev]"
pytest
```

Tests need no Modal account and cost nothing. The dashboard's source is in `ui/`; after changing it, rebuild and commit the built files in `src/gpuflare/web`:

```powershell
cd ui
npm ci
npm run build
```

## License

[MIT](https://github.com/AtifArian/gpuflare/blob/main/LICENSE). Bundled libraries and fonts are listed in the [third-party notices](https://github.com/AtifArian/gpuflare/blob/main/THIRD_PARTY_NOTICES.md).
