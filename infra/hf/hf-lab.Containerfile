# hf-lab — ROCm PyTorch with the Hugging Face libraries, for the catalog's batch
# models and ADR 0022's adapter training (docs/HUGGINGFACE.md#hf-lab).
#
#   podman build -t localhost/hf-lab -f infra/hf/hf-lab.Containerfile infra/hf
#   podman run --rm --device /dev/kfd --device /dev/dri --security-opt label=disable \
#     --network none -v /var/mnt/llm/models/hf:/hf:ro -v "$PWD":/work -w /work \
#     localhost/hf-lab python3 job.py
#
# --network none and HF_HUB_OFFLINE=1: a job reads only what `tools/dash hf pull`
# put in the store, and sends nothing anywhere (constitution § 30.6 c). It holds
# the card alone: stop the servers' models first (docs/HUGGINGFACE.md#the-card).
#
# AMD's image is the one AMD validates for this card (LOCAL-MODEL.md § 2). Its
# digest on 2026-12-20; building is a deploy step that has not run yet.
FROM docker.io/rocm/pytorch@sha256:fe66c7b7b2d746d028471685eab44b399c8a31b89a66bf5ca6c6473cd5432fb1

COPY hf-lab.requirements.txt /tmp/requirements.txt
# Latest of each, as the fleet's dependency rule asks (docs/DEPENDENCIES.md);
# torch comes from the base image and is never reinstalled from PyPI, which
# would replace the ROCm build with a CUDA one.
RUN python3 -m pip install --no-cache-dir -r /tmp/requirements.txt \
 && python3 -c "import torch; print('torch', torch.__version__, 'hip', torch.version.hip)"

ENV HF_HOME=/hf \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1
