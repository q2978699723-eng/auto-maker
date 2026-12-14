"""auto-maker demo：把打包内的售后示例释放到当前目录，并跑完整门禁。

让第一次使用的人在 5 分钟内看到一个完整、可跑、可验收的业务 agent 产物。
"""

from __future__ import annotations

from .files import publish, unpack
import tarfile
import tempfile
from pathlib import Path

DEMO_NAME = "aftersales"
ARCHIVE = Path(__file__).resolve().parent / "data" / "auto-maker-demo.tar.gz"


class DemoError(Exception):
    pass


def release_demo(dest: Path, force: bool = False) -> Path:
    if not ARCHIVE.is_file():
        raise DemoError(f"打包内缺少 {ARCHIVE.name}；源码运行时先执行 scripts/sync_demo.py")
    dest = Path(dest).expanduser().resolve()
    target = dest / DEMO_NAME
    if target.exists() and not force:
        raise DemoError(f"已存在: {target}（加 --force 覆盖）")

    try:
        with tempfile.TemporaryDirectory(prefix="auto-maker-demo-") as tmp:
            src = unpack(ARCHIVE, Path(tmp), DEMO_NAME)
            if not (src / "cordis.patch.yml").is_file():
                raise DemoError("缺少示例配置")
            if target.exists() and not (target / "cordis.patch.yml").is_file():
                raise DemoError("同名目录非示例，已保留")
            publish(src, target, force)
    except (OSError, ValueError, tarfile.TarError) as exc:
        raise DemoError(str(exc)) from exc
    return target
