"""Safe PyInstaller hook for onnxruntime on Windows (collects DLLs/PYDs directly without triggering isolated subprocess crash)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

datas = []
binaries = []
hiddenimports = ["onnxruntime.capi._pybind_state", "onnxruntime.capi.onnxruntime_pybind11_state"]

spec = importlib.util.find_spec("onnxruntime")
if spec and spec.origin:
    root = Path(spec.origin).resolve().parent
    capi = root / "capi"
    if capi.is_dir():
        for ext in ("*.dll", "*.pyd"):
            for fp in capi.glob(ext):
                binaries.append((str(fp), "onnxruntime/capi"))
