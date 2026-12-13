# U-Net: segmentation and classification

[`unet_shapes.ipynb`](unet_shapes.ipynb) trains a small U-Net (467,620 parameters) that does two jobs on noisy 64x64 pictures: it marks which pixels belong to a shape, and says whether the shape is a circle, a square or a triangle.

The notebook draws its own 20,000 training pictures, so there is nothing to download. It saves a checkpoint after every epoch, carries on from the last one when run again, and saves the model at the end. It runs as it is on Kaggle, with gpuflare, or on your own computer.

## Run it with gpuflare

If you installed with `pipx`, download the notebook first (use `curl` instead of `curl.exe` on macOS or Linux):

```powershell
curl.exe -O https://raw.githubusercontent.com/AtifArian/gpuflare/main/examples/unet_demo/unet_shapes.ipynb
```

In the dashboard (`gpuflare ui`): **New job > Kaggle notebook**, pick the file, choose a **T4** and a spend cap of **$0.50**, and launch. A full run takes about 12 minutes.

Or from the command line, save this as `job.toml` next to the notebook and run `gpuflare run`:

```toml
mode = "script"
gpu = "T4"
max_cost = 0.5
entry = "unet_shapes.ipynb"
```

What comes back: `model.pt`, `best_model.pt`, `history.csv` and `predictions.png`.

To train from the beginning again, delete the job under **Settings > Storage**. Otherwise it carries on from the finished checkpoint and has nothing left to do. Before downloading the new results, move or delete the old ones: a new `model.pt` is the same size as the old one, and downloads skip files that look the same.

## A real run

![Six test pictures with their true masks, and the model's masks and labels](../../docs/img/unet-predictions.png)

| Result | |
|---|---|
| Mask overlap (IoU) on 2,000 unseen pictures | 0.994 |
| Shape named correctly | 99.95% |
| Time | 3 min 30 s until it was stopped, then 10 min 30 s after Repeat |
| GPU cost | about $0.13 (GPU time only, approximate) |

| Epoch | Loss | IoU | Accuracy | |
|---|---|---|---|---|
| 1 | 0.2078 | 0.973 | 0.999 | |
| 4 | 0.0077 | 0.985 | 1.000 | stopped here |
| 5 | 0.0071 | 0.984 | 0.995 | resumed from the checkpoint |
| 6 | 0.0088 | 0.984 | 0.580 | a one-epoch dip, gone two epochs later |
| 30 | 0.0014 | 0.994 | 0.9995 | |

These are easy, made-up pictures, so the high scores show that the pipeline works, not that the model is special.

How it was done, in the dashboard:

1. **New job > Kaggle notebook**, priority **Lowest cost**.
2. Picked the notebook. gpuflare converted it to a script, sent only the code, and listed the packages it would install (`matplotlib`, `numpy`, `torch`).
3. Pasted a public dataset link, `https://www.kaggle.com/datasets/uciml/iris`, to try the Kaggle download. It was fetched on a CPU container and appeared under `/kaggle/input/iris`. The notebook only lists those files; it trains on its own pictures.
4. Chose a **T4** and a spend cap of **$0.50**, then launched and watched the log.
5. Pressed **Stop** after four epochs, then **Repeat run**. It loaded `/ckpt/last.pt` and carried on at epoch 5.
6. Downloaded the four result files.
