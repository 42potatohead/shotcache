"""Declared resource accounting, not a hardware monitor or OS quota."""
from __future__ import annotations

from dataclasses import dataclass

from .model import Node, require


@dataclass(frozen=True)
class Budget:
    cpu: int
    gpu: int | None
    expensive: int

    def __post_init__(self):
        require(type(self.cpu) is int and 1 <= self.cpu <= 256, "CPU slots must be 1–256.")
        require(self.gpu is None or type(self.gpu) is int and 0 <= self.gpu <= 1048576,
                "GPU budget must be 0–1048576 MiB.")
        require(type(self.expensive) is int and 1 <= self.expensive <= 32, "Expensive slots must be 1–32.")
        require(self.expensive == 1 or self.gpu is not None,
                "Multiple expensive slots require a declared GPU budget.")

    def allocation(self, node: Node) -> tuple[int, int, int]:
        kind = node.action["type"]
        expensive = int(not kind.startswith("ffmpeg."))
        # Unknown GPU demand is treated as the entire budget. For zero budget
        # require explicit zero to claim a potentially GPU-using action is CPU-only.
        potential_gpu = kind in {"comfyui", "blender.frame", "piper.tts", "command", "adapter"}
        gpu = node.resources.get("gpu_mib")
        if gpu is None:
            if potential_gpu and self.gpu is not None:
                gpu = self.gpu or 1
            else:
                gpu = 0
        return node.resources.get("cpu", 1), gpu, expensive

    def fits(self, used: tuple[int, int, int], requested: tuple[int, int, int]) -> bool:
        cpu, gpu, expensive = (a+b for a, b in zip(used, requested))
        return cpu <= self.cpu and (self.gpu is None or gpu <= self.gpu) and expensive <= self.expensive

    def validate(self, node: Node) -> None:
        require(self.fits((0, 0, 0), self.allocation(node)),
                f"{node.id}: declared resources exceed the build budget.")
        require(self.gpu is not None or not node.resources.get("gpu_mib"),
                f"{node.id}: positive GPU allocation requires --gpu-mib.")

    def as_dict(self):
        return {"cpu_slots": self.cpu, "gpu_mib": self.gpu, "expensive_slots": self.expensive}
