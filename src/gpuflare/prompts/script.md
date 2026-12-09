Adapt the code below so it runs unattended on a cloud GPU container (gpuflare). Rules:
1. Make it ONE plain Python script (no notebook magics like %matplotlib or !pip; list packages in requirements.txt instead).
2. Read all input data from /data. (A Kaggle dataset link given to gpuflare also appears at /kaggle/input/<name>, so such paths may stay.) Never download data inside the script.
3. Write every output (models, CSVs, plots) to /results.
4. Save a checkpoint to /ckpt at the end of every epoch, and at startup resume from the latest one in /ckpt if it exists.
5. Use the GPU (torch.device("cuda") / tf.config) and print progress with flush=True (print(..., flush=True)).
6. No input(), no GUI windows (plt.show), no hardcoded absolute local paths.
Return the full script plus a requirements.txt. Here is my code:
