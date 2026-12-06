Checklist before rendering on gpuflare (no AI needed):
1. File > External Data > Pack Resources, then save (unpacked textures render pink).
2. Save with the same Blender version you will render with; gpuflare reads it from the file.
3. Set the frame range, output resolution and render engine in the file; gpuflare uses them as saved.
4. Use "Pack" or relative paths for caches/linked libraries, or they will be missing in the cloud.
