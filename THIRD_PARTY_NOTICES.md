# Third-party notices

Code from other projects that is vendored into this repository rather than
installed from a package index, with the licence each one carries. Everything
else this project depends on is installed by `uv` and carries its own licence in
site-packages.

## AutoShot — `third_party/AutoShot/`

Shot-boundary detection network, used by Scene Cut's AutoShot detector.

- Upstream: https://github.com/wentaozhu/AutoShot
- Licence: MIT — `third_party/AutoShot/LICENSE`
- Vendored because it is not published to PyPI and its model file imports its
  own modules by bare name.
- Only the two files inference needs are kept (`linear.py` and the supernet
  definition); the training, evaluation and benchmark data are not.
- Its checkpoint (`ckpt_0_200_0.pth`, unchanged) is in `dependency/models/SceneCut/`, with the licence beside it.

## OmniShotCut — `third_party/OmniShotCut/`

Shot-Query Transformer for shot boundary and transition detection, used by Scene
Cut's OmniShotCut detector.

- Upstream: https://github.com/UVA-Computer-Vision-Lab/OmniShotCut
- Licence: MIT — `third_party/OmniShotCut/LICENSE`
- Vendored rather than installed because upstream's `requirements.txt` pins
  `transformers==4.57.3`, which would downgrade the version the DINOv3
  validation and the rest of this suite depend on.
- Carries the local edits SceneCutGUI made, marked in the source: the ResNet
  backbone is built with `pretrained=False` (the checkpoint overwrites every
  backbone weight anyway, so the download is wasted and breaks offline loading),
  and the two hardcoded `.to("cuda")` calls are replaced so the device selector
  works.

## SAM 3 — `third_party/sam3/`

Meta's Segment Anything Model 3, used by the Depth Map Editor to select and track
objects.

- Upstream: https://github.com/facebookresearch/sam3 (commit `2345a4a`,
  2026-09-18)
- Licence: SAM License — `third_party/sam3/LICENSE`. Redistribution must carry
  that agreement, which it does.
- Only the inference half is kept: the 66 modules `Sam3VideoPredictor` imports
  plus the BPE vocabulary. Training, evaluation and agent code are left out.
  Files are byte-identical to upstream so a later release can be re-synced by
  diffing; everything Studio-side lives in `core/depthedit/sam3_backend.py`.
- Vendored rather than installed because upstream's package pins `numpy<2`,
  while this suite runs numpy 2.x; the code itself runs on numpy 2.
- The model weights are not included. They are downloaded separately from
  https://huggingface.co/facebook/sam3 under the same licence.

## SceneCutGUI

The Scene Cut tool itself (`studio/stages/scenecut/`, `core/scenecut/`) is ported
from enoky's SceneCutGUI, MIT licensed.

- Upstream: https://github.com/enoky/SceneCutGUI

## M2S warp and mask -- `dependency_R/m2s_backend/`

Splatting's M2S warp and mask options (`core/splatting/m2s_backends.py`).

- Adapted from M2SVID (google-research/m2svid; research by Nina Shvetsova et al., 3DV 2026), by way of
  Archit's M2S GUI.
- Licence: Apache License 2.0 -- the source headers name Google LLC; the licence text is in
  `dependency_R/notices/LICENSE`, with the bundle's notes in `dependency_R/notices/`.
- Studio falls back to its standard warp if this folder is missing.

## Auto Convergence -- `dependency/convergence_estimator.py`, `dependency/u2net.py`, `dependency/iw3_sod_v1_20260122.pth`

Splatting's Auto Convergence (the salient-object estimate), added by enoky.

- The estimator and its model, `iw3_sod_v1_20260122.pth`, are from nagadomi's nunif / iw3
  (https://github.com/nagadomi/nunif; the model is its release asset of 2026-01-22). MIT licence,
  Copyright (C) 2019-2023 nagadomi.
- `u2net.py` is U²-Net's model code (https://github.com/xuebinqin/U-2-Net; Xuebin Qin et al., Pattern
  Recognition 2020). Apache License 2.0 -- the licence text is in `dependency_R/notices/LICENSE`.

## Forward warp -- `dependency/forward_warp_pytorch/`

Splatting's standard warp.

- From Forward-Warp (https://github.com/lizhihao6/Forward-Warp), as Tencent's StereoCrafter uses it; ported to
  plain PyTorch by irgadget (2025). MIT licence, Copyright (c) 2019 lizhihao6.

## AllTracker — `alltracker/`

Dense long-range point tracking for Edge Fill's Copy From Other Frames (`core/removal/track_fill.py`).

- Upstream: https://github.com/aharley/alltracker (commit e755313)
- Licence: MIT, Copyright (c) 2025 Adam W. Harley — `alltracker/LICENSE`
- Only the network (`alltracker.py`, `blocks.py`) and the one helper it uses (`misc.py`); training, datasets,
  the demo and evaluation are not kept. Edits, marked at the top of each file: package imports, the ConvNeXt
  encoder built without its ImageNet start by default (the checkpoint overwrites it, and it would be a
  download), `posenc` (only for options the released model leaves off) not vendored.
- Its weights (`alltracker.pth`, `aharley/alltracker` on Hugging Face, MIT, unchanged) are in
  `dependency/models/AllTracker/`, with the licence beside them.

## SEA-RAFT — `sea_raft/`

Optical flow for Edge Fill's Copy From Other Frames (`core/removal/flow_fill.py`) and Splatting's Rain.

- Upstream: https://github.com/princeton-vl/SEA-RAFT
- Licence: BSD 3-Clause, Copyright (c) 2024 Princeton Vision & Learning Lab — `sea_raft/LICENSE`
- Only the model's own files (`raft.py`, `extractor.py`, `layer.py`, `corr.py`, `update.py`, `utils.py`);
  training, datasets and evaluation are not kept. Edits, marked at the top of each file: package imports, no
  Hugging Face mixin (Studio loads the checkpoint itself), the encoders built without their ImageNet start
  (the checkpoint overwrites it, and it would be a download), no scipy.
- Its weights (the spring-M checkpoint, `MemorySlices/Tartan-C-T-TSKH-spring540x960-M`, BSD 3-Clause,
  unchanged) are in `dependency/models/SEA-RAFT/`, with the licence beside them.

## DVD — `dvd_depth/`

Depth Map's DVD tab (`core/dvd/model.py`): Deterministic Video Depth Estimation with Generative Priors.

- Upstream: https://github.com/Billynom8/DVD (a fork of https://github.com/EnVision-Research/DVD), built on
  DiffSynth-Studio's Wan 2.1 code (https://github.com/modelscope/DiffSynth-Studio)
- Licence: Apache 2.0 — `dvd_depth/LICENSE`
- Only the four files inference needs, untouched: the Wan 2.1 DiT and video VAE (`wan_video_dit.py`,
  `wan_video_vae.py`) and the two modules they import (`utils.py`, `wan_video_camera_controller.py`). The
  pipeline, text encoder, datasets and training code are not kept; `core/dvd/model.py` runs DVD's one forward
  pass and window stitching itself.
- Its weights (`FayeHongfeiZhang/DVD`, `dvd_1.1.safetensors`) are CC-BY-NC-4.0, **non-commercial use only**,
  and download from Settings > Studio > Models.

## Models

None of these model weights are in this repository (the only one that is: Auto Convergence's, above): the installer or Studio downloads them, each under its own
licence. **The StereoCrafter, StereoCrafter2 and DepthCrafter models -- and the StereoCrafter inference code -- are
for academic, research and education purposes only, with no commercial or production use.**

| Model | Source | Licence |
| ----- | ------ | ------- |
| DepthCrafter | https://huggingface.co/tencent/DepthCrafter (https://github.com/Tencent/DepthCrafter) | Tencent's terms, academic / research / education only -- `LICENSE` in `weights/DepthCrafter`. Fine-tuned with Stable Video Diffusion. Studio's `depthcrafter/` inference code comes from it by way of Billynom8's DepthCrafter GUI Seg. |
| StereoCrafter | https://huggingface.co/TencentARC/StereoCrafter | `License-Code.txt` (inference code and weights): academic / research / education only. |
| StereoCrafter2 | https://huggingface.co/TencentARC/StereoCrafter2 | Tencent's terms, academic / research / education only -- `LICENSE` in `weights/StereoCrafter2`. Built on Wan 2.1 VACE (Apache 2.0). |
| Stable Video Diffusion img2vid-xt 1.1 | https://huggingface.co/stabilityai/stable-video-diffusion-img2vid-xt-1-1 (gated) | Stability AI Community License -- `LICENSE.md` in its folder. |
| Wan 2.1 VACE 14B (diffusers) | https://huggingface.co/Wan-AI | Apache 2.0. |
| SAM 3 | https://huggingface.co/facebook/sam3 (gated) | SAM License (see SAM 3 above). |
| DVD v1.1 | https://huggingface.co/FayeHongfeiZhang/DVD | CC-BY-NC-4.0: non-commercial use only. Wan 2.1 T2V 1.3B (Apache 2.0) with DVD's LoRA. |
| MiniMax H3 (int8, and its video VAE) | https://huggingface.co/Comfy-Org/MiniMax-H3, from https://huggingface.co/MiniMaxAI/MiniMax-H3 | MiniMax H3 Community License: not licensed for use in the EU, the UK, South Korea or the US without MiniMax's permission, its outputs included; no training of other AI models. |
| H3Depth D10 (depth LoRA and depth heads) | https://huggingface.co/Rowan3D/H3Depth, by Rowan, made from MiniMax H3 | MiniMax H3 Community License -- `LICENSE` and `NOTICE` in `weights/H3Depth`. |
| ROSE | https://github.com/Kunbyte-AI/ROSE, fetched by *Set Up ROSE* into its own environment | Apache 2.0 -- `LICENSE` in `weights/ROSE`. |
| TransNetV2, OmniShotCut, DINOv3, SSCD checkpoints | the SceneCutGUI checkpoint bundle (see the README) | each under its own project's terms. |

## H3's environment

*Set Up H3* downloads these into `weights/H3Depth`, for Depth Map's H3 tab. None of their files are in this repository, and
Studio runs them as a separate program:

- ComfyUI (https://github.com/Comfy-Org/ComfyUI): GPL-3.0.
- Rowan's `h3_depth_tools` nodes (https://huggingface.co/Rowan3D/H3Depth): GPL-3.0, with MIT parts of nunif / iw3 by nagadomi
  and U2-Net-p (Apache 2.0).

Two files here run inside that program and import both, so they are GPL-3.0 as well (`studio/stages/h3/LICENSE-GPL-3.0.txt`):
`h3_worker.py`, `speed.py` and `layers.py` in `studio/stages/h3/`.

## Installed, not included

Installed by `uv` (licences in site-packages) or by the user, named here because their terms differ from the rest:
PySide6 / Qt (LGPL v3), mmgp (GPL v3; only Inpainting V2's optional MMGP streaming mode uses it), SageAttention
(installed from its GitHub release), and FFmpeg (installed by the user; not distributed with Studio).
