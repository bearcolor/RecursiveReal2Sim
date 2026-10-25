# RSI-Renovator

https://github.com/user-attachments/assets/22864275-10de-452b-a0a4-fb6a019af546

Rebuild PLY / 3D Gaussian room captures into editable Isaac Sim scenes, using OmniGibson assets and recursive self-improvement.

**[Download reconstructed scenes](https://huggingface.co/datasets/xuao575/RSI-Renovator-Scenes)**

## Quick start

Requires Linux, an NVIDIA GPU, Python 3.10+, and local BEHAVIOR assets. Follow the [runtime setup guide](skills/reconstruct-ply-scene/references/program.md) first.

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/xuao575/RSI-Renovator.git
cd RSI-Renovator
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[geometry,recording,usd]'
ply-scene --help
```

For agent-driven reconstruction, follow the [Codex skill guide](skills/reconstruct-ply-scene/SKILL.md).

[RSI workflow](skills/reconstruct-ply-scene/references/rsi_review.md) · [Isaac Sim](skills/reconstruct-ply-scene/references/isaac_runtime.md) · [Architecture](docs/architecture.md)

## License

[0BSD](LICENSE). Third-party assets and weights retain their [own licenses](THIRD_PARTY_NOTICES.md).
