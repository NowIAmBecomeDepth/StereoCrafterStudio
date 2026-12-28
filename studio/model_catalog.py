"""model_catalog.py -- every model Studio can download, whether it's here, and the downloader
(user, 2026-10-20: "an in-app way to get each missing weight", in Settings > Studio > Models).

Each model is a list of Parts: a repository at a pinned revision, the folder it goes in under the
models folder (core.weights_paths), and the files Studio loads from it with their sizes -- not the
whole repository. Stable Video Diffusion is the big case: DepthCrafter and Inpainting read only
its fp16 VAE and image encoder and a few configs (depthcrafter_logic, pipelines/
stereo_video_inpainting: variant="fp16", their own UNet passed in), 1.5 GB of its 18. A Part's
`extras` (licence, notice) come with it but aren't needed to run.

A part is installed in a folder when every file is there and isn't empty -- not by size, so a
copy from another revision still counts. It is looked for in the models folder, then in
<repo>/weights (weights_paths.roots()); a download goes to the models folder.

The download runs in a child process (huggingface_hub's own hf_hub_download, one file at a time;
urllib for the one file not on the Hub) so a Stop ends it at once; the next Download picks up the
part-files it left. Progress is the bytes on disk -- finished files plus the part-files -- read
every couple of seconds. Moved here from Inpainting V2's weights.py, which still names its parts.

A "package" row (TensorRT, user 2026-10-29: "download and install tensorrt from studio like we do
the weights") is Python packages, not weights: Install runs `uv pip install` into Studio's own
environment at the versions uv.lock pins for the extra (what `uv sync --extra tensorrt` would put
there; the updater keeps them once they're here). Nothing it installs is imported before it's used.

No Qt and no torch here.
"""

from __future__ import annotations

import glob
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from core import weights_paths

from . import sage1
from .sage1 import SAGE1_PINS

on_change = weights_paths.on_change


@dataclass(frozen=True)
class Part:
    name: str                               # as the page says it
    repo: str
    revision: str                           # pinned: the sizes below are this revision's
    folder: str                             # under the models folder
    files: Tuple[Tuple[str, int], ...]      # (path in the repo, bytes): what Studio loads
    key: str = ""                           # model_dir(key)
    extras: Tuple[Tuple[str, int], ...] = ()    # downloaded with it (licence, notice), not needed to run
    alt_folders: Tuple[str, ...] = ()       # other names an older install used
    url: str = ""                           # a plain HTTPS file instead of the Hub (one file)
    sha256: str = ""                        # ...checked after the download

    @property
    def size(self) -> int:
        return sum(n for _p, n in self.files)


@dataclass(frozen=True)
class Model:
    """A row of the Models window: one or more parts, or a model got some other way (kind)."""
    key: str
    name: str
    used_by: str
    parts: Tuple[Part, ...] = ()
    gated: bool = False                     # the account must be granted access on the model page
    page: str = ""
    kind: str = "download"                  # "download" | "rose" (Set Up ROSE) | "bundled" | "manual" | "package" | "setup" (H3)
    note: str = ""
    tip: str = ""                           # on hovering its name
    manual_file: str = ""                   # kind "manual": the file to put in the folder (under SceneCut/)
    extra: str = ""                         # kind "package": the pyproject extra it installs
    modules: Tuple[str, ...] = ()           # ...and the modules that must import for it to count as here
    installed_size: str = ""                # ...as the page says it
    licence: Optional[Dict[str, str]] = None    # asked before its first download: title, text, url, agree
    gpus: Tuple[str, ...] = ()              # listed only on a PC with one of these compute capabilities


# ---- the parts ------------------------------------------------------------------------------

#: Stable Video Diffusion 1.1: only what DepthCrafter and Inpainting load (their own UNets replace its)
SVD = Part("Stable Video Diffusion 1.1 (VAE, image encoder)", "stabilityai/stable-video-diffusion-img2vid-xt-1-1",
           "043843887ccd51926e3efed36270444a838e7861", "stable-video-diffusion-img2vid-xt-1-1", (
               ("model_index.json", 496),
               ("feature_extractor/preprocessor_config.json", 518),
               ("scheduler/scheduler_config.json", 533),
               ("image_encoder/config.json", 685),
               ("image_encoder/model.fp16.safetensors", 1264217240),
               ("vae/config.json", 607),
               ("vae/diffusion_pytorch_model.fp16.safetensors", 195531910),
           ), key="svd", extras=(("LICENSE.md", 11852), ("README.md", 16069)),
           # the -xt base's VAE and image encoder are byte-identical (depthcrafter runner)
           alt_folders=("stable-video-diffusion-img2vid-xt",))

DEPTHCRAFTER = Part("DepthCrafter", "tencent/DepthCrafter", "f2207fa67e799d3cac41b0a051bb051401137a5b",
                    "DepthCrafter", (("config.json", 891), ("diffusion_pytorch_model.safetensors", 3049435868)),
                    key="depthcrafter", extras=(("LICENSE", 2115), ("NOTICE", 8167)))

STEREOCRAFTER = Part("StereoCrafter", "TencentARC/StereoCrafter", "512bbe01ceda2c76facc7d598f5d7be69ccad6bc",
                     "StereoCrafter", (("config.json", 984), ("diffusion_pytorch_model.safetensors", 3049441596)),
                     key="stereocrafter", extras=(("LICENSE", 1883), ("NOTICE", 7940)))

#: Wan 2.1 VACE: only what Inpainting V2 loads from it (its 59 GB transformer is StereoCrafter2's job)
WAN_VACE = Part("Wan 2.1 VACE (text encoder, VAE, tokenizer)", "Wan-AI/Wan2.1-VACE-14B-diffusers",
                "db79b90c60bbb45ceec9e41b9d5a4df934538ac4", "Wan2.1-VACE-14B-diffusers", (
                    ("model_index.json", 408),
                    ("scheduler/scheduler_config.json", 751),
                    ("text_encoder/config.json", 850),
                    ("text_encoder/model.safetensors.index.json", 22476),
                    ("text_encoder/model-00001-of-00003.safetensors", 4935812536),
                    ("text_encoder/model-00002-of-00003.safetensors", 4983103192),
                    ("text_encoder/model-00003-of-00003.safetensors", 1442935480),
                    ("tokenizer/special_tokens_map.json", 7079),
                    ("tokenizer/spiece.model", 4548313),
                    ("tokenizer/tokenizer.json", 16837459),
                    ("tokenizer/tokenizer_config.json", 61786),
                    ("vae/config.json", 724),
                    ("vae/diffusion_pytorch_model.safetensors", 507591892),
                ), key="wan_vace")

#: StereoCrafter2: the fine-tuned VACE transformer Inpainting V2 runs (its licence and notice come along)
STEREOCRAFTER2 = Part("StereoCrafter2", "TencentARC/StereoCrafter2", "7cc4b0f6d95b841cdee6da8a635a739cd23fa165",
                      "StereoCrafter2", (
                          ("config.json", 685),
                          ("diffusion_pytorch_model.safetensors", 34675325472),
                          ("LICENSE", 1845),
                          ("NOTICE", 13211),
                          ("README.md", 827),
                      ), key="stereocrafter2")

#: StereoCrafter2 pre-quantized to FP8, for Inpainting V2's FP8 resident mode only (~20 GB VRAM)
STEREOCRAFTER2_FP8 = Part("StereoCrafter2 FP8 (for FP8 resident)", "enoky/StereoCrafter2-FP8",
                          "436d5e3e399db51ce4083aea5009deba978c3d9e", "StereoCrafter2-FP8", (
                              ("config.json", 688),
                              ("diffusion_pytorch_model_fp8.pt", 17362409053),
                              ("LICENSE", 1845),
                              ("README.md", 3153),
                          ), key="stereocrafter2_fp8")

SAM3 = Part("SAM 3", "facebook/sam3", "3c879f39826c281e95690f02c7821c4de09afae7", "SAM3",
            (("sam3.pt", 3450062241),), key="sam3")

OMNISHOTCUT = Part("OmniShotCut", "uva-cv-lab/OmniShotCut", "7b59cc525168ea13d36dcf08db6885fd7edc2215", "SceneCut",
                   (("OmniShotCut_ckpt.pth", 164149963),), key="omnishotcut")

DINOV3 = Part("DINOv3 ViT-L/16", "facebook/dinov3-vitl16-pretrain-lvd1689m", "ea8dc2863c51be0a264bab82070e3e8836b02d51",
              "SceneCut/DINOv3", (("config.json", 745), ("model.safetensors", 1212559808),
                                  ("preprocessor_config.json", 585)),
              key="dinov3", extras=(("LICENSE.md", 7503),))

#: Meta's release of SSCD (facebookresearch/sscd-copy-detection) -- not on the Hub
SSCD = Part("SSCD", "", "", "SceneCut", (("sscd_disc_large.torchscript.pt", 178141104),), key="sscd",
            url="https://dl.fbaipublicfiles.com/sscd-copy-detection/sscd_disc_large.torchscript.pt",
            sha256="16a196359f91e5fc4e774d5679244c8a661c182309ad4ede0c7e83f6a9861fa0")

#: Video Depth Anything (DepthCrafter's VDA tab; user, 2026-10-25): one checkpoint per size, all in one folder
VDA_S = Part("Video Depth Anything Small", "depth-anything/Video-Depth-Anything-Small",
             "256875362cff76724b920335dfb4b29dd611f66e", "VideoDepthAnything",
             (("video_depth_anything_vits.pth", 116440756),), key="vda_s")
VDA_B = Part("Video Depth Anything Base", "depth-anything/Video-Depth-Anything-Base",
             "7231d0c6e260f54f103eba5005d01f6efa4f43db", "VideoDepthAnything",
             (("video_depth_anything_vitb.pth", 458247082),), key="vda_b")
VDA_L = Part("Video Depth Anything Large", "depth-anything/Video-Depth-Anything-Large",
             "7aafbcb5c6af0bac741aad2b6471894fb4761afa", "VideoDepthAnything",
             (("video_depth_anything_vitl.pth", 1538392012),), key="vda_l")

#: DVD (Depth Map's DVD tab; user, 2026-11-07): one checkpoint holding the Wan 2.1 1.3B DiT with DVD's LoRA
#: and the VAE -- nothing else is needed (no Wan base weights, no T5: the prompt is always empty)
DVD = Part("DVD v1.1", "FayeHongfeiZhang/DVD", "769534dec2d77f8da3667719568fbe57fe69cd9b", "DVD",
           (("dvd_1.1.safetensors", 4491827302),), key="dvd")

#: SEA-RAFT optical flow, its spring-M checkpoint (Edge Fill's Copy From Other Frames; user, 2026-11-02)
SEA_RAFT = Part("SEA-RAFT (spring-M)", "MemorySlices/Tartan-C-T-TSKH-spring540x960-M",
                "eb97ef34ba5d856c3fa2cdcd073150c057ac8b69", "SEA-RAFT",
                (("model.safetensors", 78778760),), key="sea_raft", extras=(("README.md", 517),))

#: MiniMax-Remover (Edge Fill's other inpainter; user, 2026-11-03): its weights, and the authors' two code
#: files from their GitHub at a pinned commit -- downloaded, not shipped (the repository states no licence)
MINIMAX = Part("MiniMax-Remover", "zibojia/minimax-remover", "889e41651d903bcef2d2aea307155812b6d326fd",
               "MiniMax-Remover", (("scheduler/scheduler_config.json", 751), ("transformer/config.json", 422),
                                  ("transformer/diffusion_pytorch_model.safetensors", 2254157576),
                                  ("vae/config.json", 724), ("vae/diffusion_pytorch_model.safetensors", 507591892)),
               key="minimax_remover", extras=(("README.md", 3603),))
MINIMAX_PIPE = Part("MiniMax-Remover pipeline", "", "", "MiniMax-Remover",
                    (("pipeline_minimax_remover.py", 6857),), key="minimax_pipeline",
                    url="https://raw.githubusercontent.com/zibojia/MiniMax-Remover/28e12b450d8a72a7547b86940a4985e6ad90d75b/pipeline_minimax_remover.py",
                    sha256="311ce5c4806f8252d87dc06108ac657c79baa51a0f5c8803bed35c9283791cff")
MINIMAX_NET = Part("MiniMax-Remover transformer code", "", "", "MiniMax-Remover",
                   (("transformer_minimax_remover.py", 10677),), key="minimax_transformer",
                   url="https://raw.githubusercontent.com/zibojia/MiniMax-Remover/28e12b450d8a72a7547b86940a4985e6ad90d75b/transformer_minimax_remover.py",
                   sha256="251aa2de588c9716ee1629270f079ca67cde72dc5948990cf6ddf6920ee769b1")

#: Inpainting V2's Fewer-Steps LoRA (user, 2026-11-22; core/common/wan_lora.py): lightx2v's Wan2.1 T2V 14B step
#: distillation, v2 rank 128, from Kijai's repo at the commit that uploaded it -- downloaded, not shipped (that repo
#: states no licence). A plain file, so it lands beside the others in lightx2v-distill, not in a Lightx2v/ subfolder.
DISTILL_LORA = Part("Fewer-Steps LoRA (rank 128)", "", "", "lightx2v-distill",
                    (("lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank128_bf16.safetensors", 1253192432),),
                    key="distill_lora",
                    url="https://huggingface.co/Kijai/WanVideo_comfy/resolve/6714d2392c4a3a2119834b8d45c5666c9bf9328c/"
                        "Lightx2v/lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank128_bf16.safetensors",
                    sha256="ef33de1ae634c5f583920b38748553cb2e68f4b811be2ccabde20aa9affb5e21")

#: Inpainting V2's Clean Edges LoRA (user, 2026-12-08; core/common/wan_edge_lora.py): trained on this PC, folded in
#: after the Fewer-Steps LoRA; on the user's own Hugging Face page since 2026-12-27
EDGE_LORA = Part("Clean Edges LoRA (rank 16)", "subtlewubs/stereocrafter2-clean-edges-lora",
                 "f79df97f1cd06a04b97041194792909817ce1265", "v2-clean-edges",
                 (("v2_clean_edges_r16.safetensors", 201899584),), key="edge_lora",
                 extras=(("LICENSE", 1845), ("NOTICE", 13437), ("README.md", 3799)))

#: LightVAE (user, 2026-12-04; core/common/light_vae.py): lightx2v's faster Wan 2.1 VAE decoders, Apache-2.0 --
#: Pro for Inpainting V2 and Edge Fill's MiniMax-Remover, Lite behind their LightVAE Lite box
LIGHTVAE = Part("LightVAE (Pro, Lite)", "lightx2v/LightVAE", "33cd518b3308cda8850f6e97b24acc5f8c5e8040", "LightVAE",
                (("lightvae-pro-wan21-decoder.safetensors", 179047668),
                 ("lightvae-lite-wan21-decoder_v2.safetensors", 70876308)), key="lightvae")

#: AllTracker (aharley/alltracker, MIT), Edge Fill's Copy From Other Frames (user, 2026-11-07; core/removal/track_fill)
ALLTRACKER = Part("AllTracker", "aharley/alltracker", "c8ba31225828cab9ec512d0627f0f826e641a877", "AllTracker",
                  (("alltracker.pth", 66005722),), key="alltracker", extras=(("README.md", 238),))

#: CLIP ViT-B/32 (open_clip's laion400m_e32 release), Splatting's Auto 3D (Thomas's patch; user, 2026-11-07):
#: core/splatting/auto_estimate reads its image half
AUTO3D = Part("CLIP ViT-B/32 (laion400m)", "", "", "AutoStrength",
              (("vit_b_32-quickgelu-laion400m_e32-46683a32.pt", 605159845),), key="auto3d",
              url="https://github.com/mlfoundations/open_clip/releases/download/v0.2-weights/"
                  "vit_b_32-quickgelu-laion400m_e32-46683a32.pt",
              sha256="46683a32721d5c68911153698992361285d20ca690bb4f317c11e45c03d798fa")

PARTS: Dict[str, Part] = {p.key: p for p in (SVD, DEPTHCRAFTER, STEREOCRAFTER, WAN_VACE, STEREOCRAFTER2,
                                             STEREOCRAFTER2_FP8, SAM3, OMNISHOTCUT, DINOV3, SSCD,
                                             VDA_S, VDA_B, VDA_L, DVD, SEA_RAFT, MINIMAX, MINIMAX_PIPE, MINIMAX_NET,
                                             AUTO3D, ALLTRACKER, DISTILL_LORA, EDGE_LORA, LIGHTVAE)}

#: H3Depth (Depth Map's H3 tab; MiniMax approved its release, user, 2026-12-27): everything goes in H3Depth/, which
#: studio/stages/h3/h3_env.py turns into H3's own environment. MiniMax H3's own two files first...
H3_BASE = Part("MiniMax H3", "Comfy-Org/MiniMax-H3", "7361244d1a5a44bb6d1b3e72b9b2fe3d7bba968e", "H3Depth/models", (
    ("diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors", 20970379616),
    ("vae/minimax_h3_video_vae_fp16.safetensors", 5207808496)), key="h3_base")
#: ...then what Rowan made from it...
H3_DEPTH = Part("H3Depth", "Rowan3D/H3Depth", "72aa494d644929f89dd3fd1d79f924da500695af", "H3Depth/models", (
    ("loras/minimax_h3_depth_d10_step40000.safetensors", 1192944008),
    ("depth_heads/h3_depth_head_c_d10.safetensors", 150158196),
    ("depth_heads/h3_depth_head_2x_d10.safetensors", 3282356)), key="h3_depth")
#: ...and the GPL-3.0 code that runs it (without its ComfyUI panel's web files; h3_env.EMPTY: its empty files)
H3_NODES = Part("H3Depth's code", "Rowan3D/H3Depth", "72aa494d644929f89dd3fd1d79f924da500695af", "H3Depth", (
    ("LICENSE", 17604), ("NOTICE", 757),
    ("custom_nodes/h3_depth_tools/LICENSE", 35823),
    ("custom_nodes/h3_depth_tools/__init__.py", 3281),
    ("custom_nodes/h3_depth_tools/app_node.py", 29342),
    ("custom_nodes/h3_depth_tools/app_routes.py", 21584),
    ("custom_nodes/h3_depth_tools/auto3d.py", 17234),
    ("custom_nodes/h3_depth_tools/auto3d_data/LICENSE.U-2-Net", 11564),
    ("custom_nodes/h3_depth_tools/auto3d_data/autodiv_prompts.pt", 15397),
    ("custom_nodes/h3_depth_tools/auto3d_data/u2netp.py", 14707),
    ("custom_nodes/h3_depth_tools/cond_cache/h3_cond_02e8e740796e7871.pt", 370949),
    ("custom_nodes/h3_depth_tools/depth_head.py", 7824),
    ("custom_nodes/h3_depth_tools/downloads.py", 10130),
    ("custom_nodes/h3_depth_tools/example_workflows/H3Depth.app.json", 2504),
    ("custom_nodes/h3_depth_tools/export3d.py", 20748),
    ("custom_nodes/h3_depth_tools/fast_decoder.py", 2716),
    ("custom_nodes/h3_depth_tools/fast_head.py", 3282),
    ("custom_nodes/h3_depth_tools/head_2x.py", 6671),
    ("custom_nodes/h3_depth_tools/head_c.py", 8293),
    ("custom_nodes/h3_depth_tools/long_video.py", 40893),
    ("custom_nodes/h3_depth_tools/nodes_video.py", 32699),
    ("custom_nodes/h3_depth_tools/owl3d.ps1", 8755),
    ("custom_nodes/h3_depth_tools/rowan3d/dibr.py", 6214),
    ("custom_nodes/h3_depth_tools/rowan3d/edges.py", 3597),
    ("custom_nodes/h3_depth_tools/rowan_inpaint.py", 12743),
    ("custom_nodes/h3_depth_tools/shift3d.py", 11282),
    ("custom_nodes/h3_depth_tools/stats.py", 3838),
    ("custom_nodes/h3_depth_tools/vendor/LICENSE.nunif", 1126),
    ("custom_nodes/h3_depth_tools/vendor/README.txt", 270),
    ("custom_nodes/h3_depth_tools/vendor/iw3/dilation.py", 5555),
    ("custom_nodes/h3_depth_tools/vendor/nt_iw3/models/inpaint_v2.py", 13839),
    ("custom_nodes/h3_depth_tools/vendor/nt_iw3/models/video_inpaint_v2.py", 18476),
    ("custom_nodes/h3_depth_tools/vendor/nunif/models/__init__.py", 400),
    ("custom_nodes/h3_depth_tools/vendor/nunif/models/model.py", 4341),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/attention.py", 38425),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/attention_bias.py", 10238),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/compile_wrapper.py", 666),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/gaussian_filter.py", 7317),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/init.py", 1591),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/norm.py", 9268),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/permute.py", 10603),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/replication_pad2d.py", 6093),
    ("custom_nodes/h3_depth_tools/vendor/nunif/modules/rope.py", 6161),
    ("custom_nodes/h3_depth_tools/video_io.py", 15300),
), key="h3_nodes")
H3_PARTS = (H3_BASE, H3_DEPTH, H3_NODES)

#: Rowan's Community tab: questions, and reports of misuse
H3_REPORT = "https://huggingface.co/Rowan3D/H3Depth/discussions"

#: Asked before the first download (the licence's own terms, in short; its page has all of it)
H3_LICENCE = {
    "title": "Before you set up H3",
    "text": "H3Depth is made from MiniMax H3 and comes under the MiniMax H3 Community License. In short:\n\n"
            "\u2022 Where: the licence doesn't cover the European Union, the United Kingdom, South Korea or the United "
            "States. If you are there, you need MiniMax's permission first (platform.minimax.io/h3-license).\n"
            "\u2022 The depth maps come under it too. Don't use them, or H3, to train other AI models.\n"
            "\u2022 Its Acceptable Use Policy applies: nothing unlawful, harmful or deceptive.\n\n"
            "This is a summary: the licence itself is what counts.",
    "url": "https://huggingface.co/Rowan3D/H3Depth/blob/72aa494d644929f89dd3fd1d79f924da500695af/LICENSE",
    #: who made it, and where to thank him (user, 2026-12-28): on the same card, under the terms
    "thanks": "H3Depth was made by Rowan, a member of the 3D community who gave it months of work, training it on his own consumer PC with a single graphics card. It's free: if it helps you, please think about supporting him on Ko-fi.",
    "support": "https://ko-fi.com/rowan3d",
    "permission": "https://platform.minimax.io/h3-license",
    "tick": "I'm not in the European Union, the United Kingdom, South Korea or the United States, or I have MiniMax's permission.",
    "agree": "I Agree, Set Up H3",
}

#: Every model Studio uses (the Models window's rows; STAGES below groups and orders them).
_ALL: Tuple[Model, ...] = (
    Model("depthcrafter", "DepthCrafter", "DepthCrafter", (DEPTHCRAFTER,),
          page="https://huggingface.co/tencent/DepthCrafter"),
    Model("vda_s", "Video Depth Anything Small", "DepthCrafter (VDA)", (VDA_S,),
          page="https://huggingface.co/depth-anything/Video-Depth-Anything-Small", note="Apache-2.0."),
    Model("vda_b", "Video Depth Anything Base", "DepthCrafter (VDA)", (VDA_B,),
          page="https://huggingface.co/depth-anything/Video-Depth-Anything-Base",
          note="CC-BY-NC-4.0: non-commercial use only."),
    Model("vda_l", "Video Depth Anything Large", "DepthCrafter (VDA)", (VDA_L,),
          page="https://huggingface.co/depth-anything/Video-Depth-Anything-Large",
          note="CC-BY-NC-4.0: non-commercial use only."),
    Model("dvd", "DVD", "DepthCrafter (DVD)", (DVD,), page="https://huggingface.co/FayeHongfeiZhang/DVD",
          note="CC-BY-NC-4.0: non-commercial use only."),
    Model("h3", "H3Depth (MiniMax H3)", "DepthCrafter (H3)", H3_PARTS, kind="setup", licence=H3_LICENCE,
          page="https://huggingface.co/Rowan3D/H3Depth",
          note="By Rowan, powered by MiniMax H3. Builds its own environment: about 5 GB of packages besides the download.",
          tip="Depth maps with fine detail (hair, sparks, wires) that hold steady over long clips. Needs an NVIDIA card "
              "with 8 GB or more and a lot of RAM."),
    Model("svd", "Stable Video Diffusion 1.1", "DepthCrafter, Inpainting", (SVD,), gated=True,
          page="https://huggingface.co/stabilityai/stable-video-diffusion-img2vid-xt-1-1",
          tip="Studio uses only its VAE and image encoder: 1.5 GB of the repository's 18 GB. DepthCrafter and "
              "Inpainting bring their own UNet, so the rest is never loaded."),
    Model("stereocrafter", "StereoCrafter", "Inpainting", (STEREOCRAFTER,),
          page="https://huggingface.co/TencentARC/StereoCrafter"),
    Model("inpainting_v2", "Wan 2.1 VACE + StereoCrafter2", "Inpainting V2", (WAN_VACE, STEREOCRAFTER2),
          page="https://huggingface.co/TencentARC/StereoCrafter2",
          note="Only the files V2 loads -- not VACE's own 59 GB transformer."),
    Model("stereocrafter2_fp8", "StereoCrafter2 FP8", "Inpainting V2 (FP8 resident)", (STEREOCRAFTER2_FP8,),
          page="https://huggingface.co/enoky/StereoCrafter2-FP8"),
    Model("distill_lora", "Fewer-Steps LoRA", "Inpainting V2", (DISTILL_LORA,),
          page="https://huggingface.co/Kijai/WanVideo_comfy",
          note="lightx2v's step distillation for Wan 2.1, from Kijai's repository, which states no licence.",
          tip="Lets Inpainting V2 fill in 4 steps instead of 10-15, on any graphics card: a 103-frame clip took "
              "about 9 minutes instead of 33, with the same picture. Without it V2 runs 15 steps."),
    Model("edge_lora", "Clean Edges LoRA", "Inpainting V2", (EDGE_LORA,),
          page="https://huggingface.co/subtlewubs/stereocrafter2-clean-edges-lora",
          note="Trained for Studio on StereoCrafter2: academic, research and education use only.",
          tip="Goes in with the Fewer-Steps LoRA: Inpainting V2 fills a hole beside a person or thing with what's "
              "behind it, without the thin line traced along hair or a glow off a face. Without it V2 still runs."),
    Model("lightvae", "LightVAE", "Inpainting V2, Edge Fill (MiniMax-Remover)", (LIGHTVAE,),
          page="https://huggingface.co/lightx2v/LightVAE", note="Apache-2.0.",
          tip="A faster decoder for the Wan VAE that Inpainting V2 and MiniMax-Remover turn their result into "
              "frames with: about 2.9x faster and a third of the graphics memory, with the same picture. Their "
              "LightVAE Lite box (Edge Fill) uses its smaller, softer sibling. Without it they use Wan's own decoder."),
    Model("sam3", "SAM 3", "Depth Map Editor", (SAM3,), gated=True, page="https://huggingface.co/facebook/sam3"),
    Model("rose", "ROSE", "Erase from Clip, Edge Fill", kind="rose", page="https://github.com/Kunbyte-AI/ROSE",
          note="Builds its own environment: Set Up ROSE in the Depth Map Editor's Erase panel."),
    Model("auto3d", "CLIP ViT-B/32", "Splatting (Auto 3D)", (AUTO3D,),
          page="https://github.com/mlfoundations/open_clip", note="open_clip's laion400m_e32 release (MIT).",
          tip="Auto 3D: looks at each clip and says how close its shot is, so a wide shot gets less 3D and a "
              "close-up more. Without it Auto 3D uses a rougher estimate from the depth map."),
    Model("alltracker", "AllTracker", "Edge Fill (Copy From Other Frames)", (ALLTRACKER,),
          page="https://github.com/aharley/alltracker", note="Comes with Studio (MIT).",
          tip="Edge Fill's Copy With: follows every pixel of the frames that show the strip's picture into the "
              "strip. Sharper and steadier than SEA-RAFT on the test pans; needs about 6 GB of graphics memory."),
    Model("sea_raft", "SEA-RAFT", "Edge Fill (Copy From Other Frames)", (SEA_RAFT,),
          page="https://github.com/princeton-vl/SEA-RAFT", note="Comes with Studio (BSD 3-Clause).",
          tip="Optical flow: Edge Fill copies the real picture into the strip from frames where a pan or a move "
              "shows it, and ROSE fills only what no frame shows."),
    Model("minimax_remover", "MiniMax-Remover", "Edge Fill (Inpainter)", (MINIMAX, MINIMAX_PIPE, MINIMAX_NET),
          page="https://github.com/zibojia/MiniMax-Remover",
          note="CC-BY-NC-4.0: non-commercial use only. Its two code files come from the authors' GitHub, "
               "which states no licence.",
          tip="Edge Fill's other inpainter: tested against ROSE on eight shots with their edge hidden, its fill "
              "met the picture beside it more closely and flickered less, in about 2.6x less time."),
    Model("omnishotcut", "OmniShotCut", "Scene Cut", (OMNISHOTCUT,), page="https://huggingface.co/uva-cv-lab/OmniShotCut"),
    Model("transnetv2", "TransNetV2", "Scene Cut", kind="bundled", page="https://github.com/soCzech/TransNetV2",
          note="Comes with Studio's packages (transnetv2-pytorch)."),
    Model("autoshot", "AutoShot", "Scene Cut", kind="bundled", page="https://github.com/wentaozhu/AutoShot",
          note="Comes with Studio (MIT)."),
    Model("dinov3", "DINOv3", "Scene Cut (cut validation)", (DINOV3,), gated=True,
          page="https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m"),
    Model("sscd", "SSCD", "Scene Cut (cut validation)", (SSCD,),
          page="https://github.com/facebookresearch/sscd-copy-detection"),
    Model("tensorrt", "NVIDIA TensorRT", "DepthCrafter, Inpainting (their TensorRT boxes)", kind="package",
          extra="tensorrt", modules=("tensorrt", "onnx", "onnxscript"), installed_size="2.3 GB",
          page="https://developer.nvidia.com/tensorrt",
          note="Python packages, installed into Studio's own environment.",
          tip="Makes DepthCrafter, DVD and Inpainting up to twice as fast when their TensorRT box is on. Each "
              "builds its engines the first time it meets a new size (kept in trt_engines)."),
    # An RTX 20 user (2026-10-30): SageAttention 2 doesn't run there, Sage 1 with Triton 3.2 does. Sage 2
    # sends a 20 series card to the same Triton kernels anyway; Triton 3.6 is what fails on it.
    Model("sage1", "SageAttention 1 (RTX 20 Series)", "DepthCrafter, Inpainting (their SageAttention switch)",
          kind="package", extra="sage1", modules=("sageattention", "triton"), installed_size="0.3 GB",
          page="https://github.com/thu-ml/SageAttention", gpus=("7.5",),
          note="Replaces SageAttention 2 and Triton 3.6 with SageAttention 1 and Triton 3.2. Torch Compile "
               "is off while it's installed.",
          tip="For RTX 20 series cards, where SageAttention 2 doesn't run: the SageAttention switch speeds "
              "up DepthCrafter and Inpainting again. Updates keep it."),
)
MODELS_BY_KEY: Dict[str, Model] = {m.key: m for m in _ALL}

#: The Models window's headings (user, 2026-12-27: "organize each download by stage"): a model under the stage that
#: uses it, the ones several stages use first; under each, what the stage can't run without comes first
STAGES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Used by Several Stages", ("svd", "rose", "lightvae", "tensorrt", "sage1")),
    ("Scene Cut", ("omnishotcut", "transnetv2", "autoshot", "dinov3", "sscd")),
    ("Depth Map", ("depthcrafter", "vda_s", "vda_b", "vda_l", "dvd", "h3")),
    ("Depth Map Editor", ("sam3",)),
    ("Splatting", ("auto3d",)),
    ("Inpainting", ("stereocrafter",)),
    ("Inpainting V2", ("inpainting_v2", "stereocrafter2_fp8", "distill_lora", "edge_lora")),
    ("Edge Fill", ("minimax_remover", "alltracker", "sea_raft")),
)
_STAGE_OF: Dict[str, str] = {k: stage for stage, keys in STAGES for k in keys}

#: The rows of the Models window, under STAGES' headings in their order.
MODELS: Tuple[Model, ...] = tuple(MODELS_BY_KEY[k] for _stage, keys in STAGES for k in keys)


#: A row's line under its name (user, 2026-12-27): Required -- the main pipeline or Auto Mode uses it ("any models used in
#: auto mode will be considered required"; V2's, picked there or not, say they're for V2 only) -- or Optional,
#: and exactly what it has to be downloaded for. TensorRT is Strongly recommended: optional, but the speed-up of most stages (user, 2026-12-28)
NEED: Dict[str, str] = {
    "svd": "Required: DepthCrafter and Inpainting both load it.",
    "depthcrafter": "Required: makes the depth maps.",
    "stereocrafter": "Required: fills the holes in Inpainting.",
    "rose": "Optional. Only needed for Erase from Clip in the Depth Map Editor, or for Edge Fill with ROSE as its inpainter.",
    "lightvae": "Optional. Makes Inpainting V2 and MiniMax-Remover faster; only needed for DVD's LightVAE Pro box.",
    "tensorrt": "Strongly recommended: DepthCrafter, DVD and Inpainting run up to twice as fast with their "
                "TensorRT box on. SAM 3 and ROSE get faster too. Studio works without it.",
    "sage1": "Optional. Only needed to use the SageAttention switch on an RTX 20 series card.",
    "omnishotcut": "Optional. Only needed for Scene Cut with OmniShotCut as its detector.",
    "transnetv2": "Nothing to download: a Scene Cut detector that's always there.",
    "autoshot": "Nothing to download: Auto Mode finds the scenes with it, and it's Scene Cut's default detector.",
    "dinov3": "Optional. Only needed for Scene Cut's AI cut validation.",
    "sscd": "Optional. Makes Scene Cut's AI cut validation more reliable; it runs on DINOv3 alone without it.",
    "vda_s": "Required for Auto Mode, which draws its Convergence and Depth pictures with it. Otherwise only needed for Depth Map's VDA tab with Small.",
    "vda_b": "Optional. Only needed for Depth Map's VDA tab, when you pick this size.",
    "vda_l": "Optional. Only needed for Depth Map's VDA tab, when you pick this size.",
    "dvd": "Optional. Only needed for Depth Map's DVD tab.",
    "h3": "Optional. Only needed for Depth Map's H3 tab.",
    "sam3": "Optional. Only needed for the Depth Map Editor's SAM 3 selection (the Segment page).",
    "auto3d": "Required for Auto Mode, which sets each clip's 3D strength with it. Optional for Splatting: Auto 3D makes a rougher guess without it.",
    "inpainting_v2": "Required for Inpainting V2, in Auto Mode too when you pick V2 there. Not needed if you only use V1.",
    "stereocrafter2_fp8": "Optional. Only for cards with 20 GB of VRAM or more, with V2's Offload mode on FP8 resident. Smaller cards don't need it: V2 streams the normal model instead.",
    "distill_lora": "Required to run Inpainting V2 in 3 to 6 steps, as Auto Mode does with V2; without it V2 takes 15 or more. Not needed if you only use V1.",
    "edge_lora": "Required for clean fills beside people and things in Inpainting V2, in Auto Mode too. Not needed if you only use V1.",
    "minimax_remover": "Optional. Only needed for Edge Fill with MiniMax-Remover as its inpainter (the default).",
    "alltracker": "Nothing to download: Edge Fill's Copy From Other Frames uses it (the default).",
    "sea_raft": "Nothing to download: Splatting's Rain can use it, and Edge Fill's Copy From Other Frames.",
}


def stage_of(key: str) -> str:
    """The heading model `key` is under in the Models window."""
    return _STAGE_OF.get(key, "")


def gb(n: int) -> str:
    """Bytes as the page says them: decimal GB, as Hugging Face lists them (Windows' "GB" is GiB)."""
    return f"{n / 1e9:.1f} GB" if n >= 1e9 or n == 0 else f"{n / 1e6:.0f} MB"


# ---- what's here ----------------------------------------------------------------------------

def _absent(folder: Path, files: Sequence[Tuple[str, int]]) -> List[Tuple[str, int]]:
    out = []
    for path, size in files:
        try:
            if (folder / path).stat().st_size > 0:
                continue
        except OSError:
            pass
        out.append((path, size))
    return out


def part_dir(part: Part, root: Optional[Path] = None) -> Path:
    """The folder that holds all of `part`: the first complete one in the models folder, then
    <repo>/weights (or only `root` when given); none complete: where it would be downloaded."""
    bases = [Path(root)] if root is not None else weights_paths.roots()
    for base in bases:
        for folder in (part.folder, *part.alt_folders):
            if not _absent(base / folder, part.files):
                return base / folder
    return (Path(root) if root is not None else weights_paths.root()) / part.folder


def model_dir(key: str) -> str:
    """The folder of the part named `key` (PARTS), as the engines load it."""
    return str(part_dir(PARTS[key]))


def fp8_dir_for(transformer_path: str) -> str:
    """Inpainting V2's FP8 transformer for the transformer at `transformer_path`: the catalog's
    when that is StereoCrafter2's own folder, else the folder beside it (its old rule)."""
    if os.path.normcase(os.path.abspath(transformer_path)) == os.path.normcase(os.path.abspath(model_dir("stereocrafter2"))):
        return model_dir("stereocrafter2_fp8")
    return transformer_path.rstrip("/\\") + "-FP8"


def label(part: Part) -> str:
    """The Models window's name for the row a part is in, without its bracket."""
    row = next((m for m in MODELS if part in m.parts), None)
    return (row.name if row is not None else part.name).split(" (")[0]


def missing_message(keys: Sequence[str], root: Optional[Path] = None) -> str:
    """"" when every part named is here; else what a stage tells the user before it loads."""
    lacking = list(dict.fromkeys(label(PARTS[k]) for k in keys if not installed([PARTS[k]], root)))
    if not lacking:
        return ""
    one = len(lacking) == 1
    where = Path(root) if root is not None else weights_paths.root()
    return (f"{' and '.join(lacking)} {'is' if one else 'are'} not in your models folder ({where}). Download "
            f"{'it' if one else 'them'} in Settings > Studio > Models, or point Studio at the folder that has "
            f"{'it' if one else 'them'} there.")


def missing(parts: Sequence[Part], root: Optional[Path] = None) -> List[Tuple[Part, str, int]]:
    """The files not on disk yet: (part, path, bytes)."""
    out = []
    for part in parts:
        folder = part_dir(part, root)
        out.extend((part, path, size) for path, size in _absent(folder, part.files))
    return out


def installed(parts: Sequence[Part], root: Optional[Path] = None) -> bool:
    return not missing(parts, root)


def to_download(parts: Sequence[Part], root: Optional[Path] = None) -> int:
    """Bytes still to come for these parts."""
    return sum(n for _p, _f, n in missing(parts, root))


def free_space(root: Optional[Path] = None) -> int:
    probe = Path(root) if root is not None else weights_paths.root()
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(str(probe)).free


def _bundled_transnetv2() -> Optional[Path]:
    try:
        spec = importlib.util.find_spec("transnetv2_pytorch")
    except Exception:
        return None
    if spec is None or not spec.origin:
        return None
    f = Path(spec.origin).parent / "transnetv2-pytorch-weights.pth"
    return f if f.is_file() else None


def _bundled_autoshot() -> Optional[Path]:
    """AutoShot's checkpoint, in the repository (core/scenecut/detection.AUTOSHOT_BUNDLED; not imported from there: torch)."""
    f = weights_paths.REPO / "dependency" / "models" / "SceneCut" / "ckpt_0_200_0.pth"
    return f if f.is_file() else None


#: kind "bundled": the file's name under SceneCut/ in the models folder, and the copy that comes with Studio
_BUNDLED = {"transnetv2": ("transnetv2-pytorch-weights.pth", _bundled_transnetv2),
            "autoshot": ("ckpt_0_200_0.pth", _bundled_autoshot)}


def status(model: Model) -> Dict[str, object]:
    """A row of the Models window: state "installed" | "missing" | "partial", where it is, the size
    and what's left to download."""
    row: Dict[str, object] = {"key": model.key, "name": model.name, "usedBy": model.used_by, "gated": model.gated,
                              "page": model.page, "kind": model.kind, "note": model.note, "tip": model.tip,
                              "need": NEED.get(model.key, ""), "where": "",
                              "size": "", "left": "", "leftBytes": 0}
    if model.kind == "rose":
        from core.removal import rose_env
        row["state"] = "installed" if rose_env.ready() else "missing"
        row["where"] = str(rose_env.ROSE_DIR)
        row["size"] = f"{rose_env.DOWNLOAD_GB:.1f} GB"
        return row
    row["licence"] = model.licence or {}
    if model.kind == "setup":               # H3: its models and an environment of its own
        from studio.stages.h3 import h3_env
        base = h3_env.folder()
        todo = missing(model.parts, base.parent)
        left = sum(n for _p, _f, n in todo)
        total = sum(p.size for p in model.parts)
        row["state"] = "installed" if h3_env.ready() else "partial" if left < total else "missing"
        row.update(where=str(base), size=gb(total), left=gb(left) if left else "Packages", leftBytes=left)
        return row
    if model.kind == "package":
        row["state"] = "installed" if packages_ready(model) else "missing"
        row["where"] = _site_packages() if row["state"] == "installed" else ""
        row["size"] = model.installed_size
        return row
    if model.kind == "bundled":
        name, bundled = _BUNDLED[model.key]
        own = weights_paths.find("SceneCut", name)
        f = own if own.is_file() else bundled()
        row["state"] = "installed" if f is not None else "missing"
        row["where"] = str(f) if f is not None else ""
        return row
    if model.kind == "manual":
        f = weights_paths.find("SceneCut", model.manual_file)
        row["state"] = "installed" if f.is_file() else "missing"
        row["where"] = str(f if f.is_file() else f.parent)
        return row
    todo = missing(model.parts)
    left = sum(n for _p, _f, n in todo)
    total = sum(p.size for p in model.parts)
    row["state"] = "installed" if not todo else ("partial" if left < total or _any_there(model) else "missing")
    row["where"] = "; ".join(dict.fromkeys(str(part_dir(p)) for p in model.parts))
    row["size"] = gb(total)
    row["left"] = gb(left)
    row["leftBytes"] = left
    return row


def _any_there(model: Model) -> bool:
    return any((part_dir(p) / f).is_file() for p in model.parts for f, _n in p.files)


# ---- the download ---------------------------------------------------------------------------

def _part_files_dir(folder: Path) -> Path:
    return folder / ".cache" / "huggingface" / "download"


def _on_disk(todo: Sequence[Tuple[Part, str, int]], dirs: Dict[str, Path]) -> int:
    """Bytes of these files on disk: the finished ones, plus every part-file in their folders."""
    done = 0
    for part, path, _size in todo:
        try:
            done += (dirs[part.key or part.folder] / path).stat().st_size
        except OSError:
            pass
    for folder in {dirs[part.key or part.folder] for part, _p, _s in todo}:
        for f in glob.glob(os.path.join(glob.escape(str(_part_files_dir(folder))), "**", "*.incomplete"),
                           recursive=True):
            try:
                done += os.path.getsize(f)
            except OSError:
                pass
    return done


_FETCH = (
    "import sys\n"
    "from huggingface_hub import hf_hub_download\n"
    "repo, rev, folder, *files = sys.argv[1:]\n"
    "for f in files:\n"
    "    print('Downloading ' + f, flush=True)\n"
    "    hf_hub_download(repo, f, revision=rev, local_dir=folder)\n"
)

#: one file over HTTPS, resumed from its part-file with a Range request
_FETCH_URL = (
    "import os, sys, urllib.request\n"
    "url, dest, part = sys.argv[1:4]\n"
    "os.makedirs(os.path.dirname(part), exist_ok=True)\n"
    "have = os.path.getsize(part) if os.path.exists(part) else 0\n"
    "req = urllib.request.Request(url, headers={'Range': 'bytes=%d-' % have} if have else {})\n"
    "print('Downloading ' + url, flush=True)\n"
    "with urllib.request.urlopen(req, timeout=60) as r:\n"
    "    with open(part, 'ab' if have and r.status == 206 else 'wb') as f:\n"
    "        while True:\n"
    "            b = r.read(1 << 20)\n"
    "            if not b:\n"
    "                break\n"
    "            f.write(b)\n"
    "os.replace(part, dest)\n"
)


class Stopped(Exception):
    pass


def download(parts: Sequence[Part], progress: Callable[[float, str], None], stop: threading.Event,
             root: Optional[Path] = None, python: Optional[str] = None, poll_s: float = 2.0,
             procs: Optional[list] = None, wait: Optional[Callable[[], str]] = None) -> None:
    """Fetch every missing file of `parts` (and their extras) into the models folder (or `root`).
    progress(0..1, text) every `poll_s`. `wait()` returning a reason (a job running) holds each
    part back until it returns "". Raises Stopped on a Stop (the part-files stay for the next
    run), RuntimeError on a failure."""
    dirs = {p.key or p.folder: part_dir(p, root) for p in parts}
    todo = missing(parts, root)
    for part in parts:
        if any(p is part for p, _f, _n in todo):
            todo.extend((part, path, size) for path, size in _absent(dirs[part.key or part.folder], part.extras))
    total = sum(n for _p, _f, n in todo) or 1
    start_bytes = _on_disk(todo, dirs)
    began = time.monotonic()
    for part in parts:
        files = [path for p, path, _n in todo if p is part]
        if not files:
            continue
        while wait is not None:
            why = wait()
            if not why:
                break
            progress(min(1.0, _on_disk(todo, dirs) / total), f"Waiting: {why}")
            if stop.wait(poll_s):
                raise Stopped()
            began = time.monotonic()
            start_bytes = _on_disk(todo, dirs)
        folder = dirs[part.key or part.folder]
        folder.mkdir(parents=True, exist_ok=True)
        if part.url:
            dest = folder / files[0]
            args = [_FETCH_URL, part.url, str(dest), str(_part_files_dir(folder) / (files[0] + ".incomplete"))]
        else:
            args = [_FETCH, part.repo, part.revision, str(folder), *files]
        env = dict(os.environ, HF_HUB_DISABLE_PROGRESS_BARS="1", PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([python or sys.executable, "-c", *args],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if procs is not None:
            procs.append(proc)
        lines: List[str] = []
        reader = threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True)
        reader.start()
        try:
            while proc.poll() is None:
                if stop.wait(poll_s):
                    proc.kill()
                    proc.wait()
                    raise Stopped()
                done = _on_disk(todo, dirs)
                rate = max(0, done - start_bytes) / max(1e-6, time.monotonic() - began)
                left = f", about {_eta((total - done) / rate)} left" if rate > 1e6 else ""
                progress(min(1.0, done / total), f"{part.name}: {gb(done)} of {gb(total)}{left}")
        finally:
            if proc.poll() is None:
                proc.kill()
            reader.join(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()
            if procs is not None and proc in procs:
                procs.remove(proc)
        if proc.returncode != 0:
            tail = "".join(lines[-6:]).strip()
            raise RuntimeError(f"Downloading {part.name} failed (exit {proc.returncode}).\n\n{_explain(tail)}")
        if part.url and part.sha256:
            _check_sha256(folder / files[0], part.sha256)
    still = missing(parts, root)
    if still:
        raise RuntimeError("Still missing after the download: " + ", ".join(f"{p.folder}/{f}" for p, f, _n in still))
    weights_paths.refresh()
    progress(1.0, "Downloaded.")


def _check_sha256(path: Path, want: str) -> None:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    if h.hexdigest() != want:
        try:
            path.unlink()
        except OSError:
            pass
        raise RuntimeError(f"{path.name} came down damaged (its checksum doesn't match). Download it again.")


def _explain(tail: str) -> str:
    """The child's last lines, with what to do about the usual Hugging Face refusals."""
    low = tail.lower()
    if "gatedrepo" in low or "403" in low or "awaiting a review" in low or "restricted" in low:
        return (tail + "\n\nThis model is gated: open its page, request access, and make sure you are signed "
                "in to Hugging Face (Settings > Studio > Models).")
    if "401" in low:
        return tail + "\n\nHugging Face wants a signed-in account for this one: sign in in Settings > Studio > Models."
    return tail


def _eta(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else (f"{m} min" if m else "a minute")


# ---- packages (kind "package") --------------------------------------------------------------

_REPO = Path(__file__).resolve().parents[1]


_GPU_CAPS: Optional[Tuple[str, ...]] = None


def gpu_caps() -> Tuple[str, ...]:
    """This PC's NVIDIA compute capabilities ("7.5", "12.0"), from nvidia-smi once (no torch here)."""
    global _GPU_CAPS
    if _GPU_CAPS is None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            _GPU_CAPS = tuple(s.strip() for s in out.splitlines() if s.strip())
        except (OSError, subprocess.SubprocessError):
            _GPU_CAPS = ()
    return _GPU_CAPS


_GPU_TOTAL_GB: Optional[float] = None


def gpu_total_gb() -> Optional[float]:
    """The first NVIDIA card's memory in GB (GiB, as CUDA reports it), from nvidia-smi once (no torch, no CUDA
    context); None without one."""
    global _GPU_TOTAL_GB
    if _GPU_TOTAL_GB is None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            first = next((s.strip() for s in out.splitlines() if s.strip()), "")
            _GPU_TOTAL_GB = float(first) / 1024 if first else 0.0
        except (OSError, subprocess.SubprocessError, ValueError):
            _GPU_TOTAL_GB = 0.0
    return _GPU_TOTAL_GB or None


def listed(model: Model) -> bool:
    """In the Models window on this PC: a row for some cards only (Sage 1: RTX 20) shows on those, and
    wherever it is installed already."""
    if not model.gpus:
        return True
    return any(c in model.gpus for c in gpu_caps()) or (model.kind == "package" and packages_ready(model))


def packages_ready(model: Model) -> bool:
    """Every module of `model` importable in Studio's environment (found, not imported)."""
    importlib.invalidate_caches()      # a folder listed before the install would hide what it put there
    if model.extra == "sage1":
        return sage1.installed()
    try:
        return all(importlib.util.find_spec(m) is not None for m in model.modules)
    except (ImportError, ValueError):
        return False


def _site_packages() -> str:
    import sysconfig
    return sysconfig.get_paths().get("purelib", "")


def pins(extra: str, lock: Optional[Path] = None) -> List[str]:
    """The extra's packages at the versions uv.lock pins ("name==version"); bare names without a lock."""
    import tomllib
    try:
        with open(lock or _REPO / "uv.lock", "rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError):
        data = {}
    pkgs = data.get("package", [])
    versions = {p.get("name"): p.get("version") for p in pkgs}
    for p in pkgs:
        names = [d.get("name") for d in p.get("optional-dependencies", {}).get(extra, [])]
        if names and (p.get("source", {}).get("editable") or p.get("source", {}).get("virtual")):
            return [f"{n}=={versions[n]}" if versions.get(n) else n for n in names]
    if extra == "tensorrt":
        return ["tensorrt-cu13", "onnx", "onnxscript"]
    if extra == "sage1":
        return list(SAGE1_PINS)
    raise RuntimeError(f"No packages known for '{extra}'.")


def _uv() -> List[str]:
    """uv: on PATH, or where its installer puts it."""
    found = shutil.which("uv")
    if found is None:
        cand = Path.home() / ".local" / "bin" / ("uv.exe" if os.name == "nt" else "uv")
        found = str(cand) if cand.is_file() else None
    if found is None:
        raise RuntimeError("Installing needs uv, the tool Studio's installer and updater use, and it isn't on "
                           "this PC's PATH. Run the Studio installer again, or install uv from "
                           "https://docs.astral.sh/uv/ and try once more.")
    return [found]


def install_packages(model: Model, progress: Callable[[float, str], None], stop: threading.Event,
                     python: Optional[str] = None, poll_s: float = 2.0, procs: Optional[list] = None,
                     wait: Optional[Callable[[], str]] = None) -> None:
    """`uv pip install` the model's extra into Studio's environment (or `python`'s). progress(-1, text):
    uv says no sizes, so the bar has no fraction. `wait()` holds it back while a job runs. Raises
    Stopped on a Stop (uv's cache keeps what came down), RuntimeError on a failure."""
    while wait is not None:
        why = wait()
        if not why:
            break
        progress(-1.0, f"Waiting: {why}")
        if stop.wait(poll_s):
            raise Stopped()
    cmd = [*_uv(), "pip", "install", "--python", python or sys.executable, *pins(model.extra)]
    logger_line = " ".join(cmd)
    progress(-1.0, f"{model.name}: starting")
    env = dict(os.environ, NO_COLOR="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if procs is not None:
        procs.append(proc)
    lines: List[str] = []
    reader = threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True)
    reader.start()
    began = time.monotonic()
    try:
        while proc.poll() is None:
            if stop.wait(poll_s):
                proc.kill()
                proc.wait()
                raise Stopped()
            said = next((s.strip() for s in reversed(lines) if s.strip()), "working")
            took = int(time.monotonic() - began)
            progress(-1.0, f"{model.name}: {said[:90]} ({took // 60}:{took % 60:02d})")
    finally:
        if proc.poll() is None:
            proc.kill()
        reader.join(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
        if procs is not None and proc in procs:
            procs.remove(proc)
    if proc.returncode != 0:
        tail = "".join(lines[-8:]).strip()
        raise RuntimeError(f"Installing {model.name} failed (exit {proc.returncode}).\n\n> {logger_line}\n{tail}")
    if not packages_ready(model):
        raise RuntimeError(f"uv finished, but {', '.join(model.modules)} still can't be found in "
                           f"{_site_packages()}.")
    progress(1.0, "Installed.")
