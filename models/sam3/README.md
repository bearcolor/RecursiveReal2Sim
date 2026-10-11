# SAM 3 checkpoint

Meta SAM 3 checkpoint supplied locally by the repository owner, stored without changes as four Git LFS parts.

- Original filename: `sam3.pt`
- Original size: 3,450,062,241 bytes
- SHA-256: `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e`
- Upstream model: [facebook/sam3](https://huggingface.co/facebook/sam3)
- Tested source revision: `8f0b7f4d4e7eda2ed606ebde6702c93359ad01da` of [facebookresearch/sam3](https://github.com/facebookresearch/sam3)
- License: [SAM License](LICENSE), copyright Meta Platforms, Inc. and affiliates. These weights are distributed under that license.

Each part is at most 1,000,000,000 bytes, below GitHub Free/Pro's [2 GB per-file LFS limit](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-git-large-file-storage).
The split is lossless: no conversion, quantization, or parameter changes. `manifest.json` records the ordered parts, sizes and SHA-256 hashes.

After installing the base program, run from the repository root:

```bash
git lfs install --local
git lfs pull --include='models/sam3/sam3.pt.part-*'
python3 -m ply_scene_reconstructor checkpoint-parts restore \
  --manifest models/sam3/manifest.json --output models/sam3/sam3.pt
```

Restoration verifies every part and the complete checkpoint before publishing the output file. The assembled `.pt` is git-ignored. A failed restoration leaves a `.partial` file for diagnosis; remove that incomplete file before retrying. The command never overwrites an existing checkpoint.

Pass the restored path to `ply-scene segment-ply-views --checkpoint`. Inference loads this local checkpoint with Hub downloads disabled. Installing only the skill does not copy the weight files; an existing local `sam3.pt` can be supplied instead.
