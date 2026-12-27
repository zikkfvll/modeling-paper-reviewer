"""Explicit, resumable installation. Downloads only pinned, hashed model data."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_model import MANIFEST, MODEL, digest


def install():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    MODEL.mkdir(parents=True, exist_ok=True)
    base = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}/"
    for name, spec in manifest["files"].items():
        if Path(name).name != name or not name.endswith((".json", ".safetensors", ".jinja")):
            raise ValueError("模型文件清单不合法。")
        target = MODEL / name
        if target.is_file() and digest(target) == spec["sha256"]:
            print("校验通过", name)
            continue
        part = MODEL / (name + ".part")
        if part.exists() and part.stat().st_size >= spec["size"]:
            if digest(part) == spec["sha256"]:
                part.replace(target)
                continue
            part.unlink()
        print("下载", name, flush=True)
        args = [
            "curl",
            "--disable",
            "--fail",
            "--location",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--retry",
            "3",
            "--connect-timeout",
            "30",
            "--output",
            str(part),
            "--progress-bar",
        ]
        url = base + name + "?download=true"
        try:
            subprocess.run(args + ["--continue-at", "-", url], check=True)
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 33:
                raise
            subprocess.run(args + [url], check=True)
        if digest(part) != spec["sha256"]:
            part.unlink()
            raise ValueError("下载校验未通过，已丢弃此部分。请重新运行安装程序。")
        part.replace(target)
    print("模型已就绪。审稿时使用本机文件，无需联网。")


if __name__ == "__main__":
    install()
