# Changelog

## 0.1.0 (not yet released)

First release.

- Render Blender animations across several GPUs, with a short test render for time and cost.
- Run a Python script or Kaggle notebook on one GPU, with packages installed from its imports.
- Public Kaggle dataset links as the data source.
- `/ckpt` keeps checkpoints between runs of the same job.
- Spend cap per job, enforced by Modal as a time limit.
- Dashboard in your browser (`gpuflare ui`) and a command line that does the same jobs.
