# Changelog

## 0.1.1 (2026-12-14)

- Fixed: a newer file with the same name and size as one you already had was not downloaded, for example a retrained `model.pt`.
- Changed: `gpuflare pull` saves each job into its own folder (`FOLDER/JOB/results`), like the dashboard. Without a folder it uses `gpuflare-out` in your user folder, so the first pull after upgrading downloads again.
- Changed: the README now covers a first run and troubleshooting, and shows the dashboard.

## 0.1.0 (2026-12-14)

First release.

- Render Blender animations across several GPUs, with a short test render for time and cost.
- Run a Python script or Kaggle notebook on one GPU, with packages installed from its imports.
- Public Kaggle dataset links as the data source.
- `/ckpt` keeps checkpoints between runs of the same job.
- Spend cap per job, enforced by Modal as a time limit.
- Dashboard in your browser (`gpuflare ui`) and a command line that does the same jobs.
