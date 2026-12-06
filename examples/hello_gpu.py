"""Tiny gpuflare demo: prove a GPU is attached, resume from /ckpt, write to /results."""
import os
import subprocess

step = int(open("/ckpt/step.txt").read()) if os.path.exists("/ckpt/step.txt") else 0
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
print("GPU:", gpu, "| resuming at step", step, flush=True)
for step in range(step, step + 3):
    open("/ckpt/step.txt", "w").write(str(step + 1))
    print("step", step, flush=True)
open("/results/out.txt", "w").write(f"ran on {gpu}, now at step {step + 1}\n")
