"""设置页「检查更新」的 Qt 控制器（2026-12-19 新增）。

检查/下载在后台线程里跑（网络不能卡界面），结果通过 Qt 信号回到主线程；
设置页监听 `state_changed` 刷新按钮 / 状态文本 / 进度条。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QTimer

from core import updater


class UpdateController(QObject):
    state_changed = Signal()
    # 自动检查（启动时）发现新版本 → 主窗口可以弹一次提示；手动检查不弹
    update_found = Signal(object)

    _checked = Signal(object, object)      # info | None, error | None
    _downloaded = Signal(object, object)   # path | None, error | None
    _progress = Signal(int, int)           # done, total

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "idle"     # idle|checking|up_to_date|available|downloading|ready|error|applying
        self.info: updater.UpdateInfo | None = None
        self.message = "尚未检查更新"
        self.error = ""
        self.progress = (0, 0)
        self.last_checked = ""
        self._path: Path | None = None
        self._auto = False
        self._busy = False
        self._checked.connect(self._on_checked)
        self._downloaded.connect(self._on_downloaded)
        self._progress.connect(self._on_progress)

    # ------------------------------------------------------------ 检查
    def check(self, manual: bool = True) -> None:
        if self._busy or self.state in ("checking", "downloading", "applying"):
            return
        self._busy = True
        self._auto = not manual
        self.state = "checking"
        self.error = ""
        self.message = "正在检查更新…"
        self.state_changed.emit()
        threading.Thread(target=self._thread_check, daemon=True).start()

    def _thread_check(self) -> None:
        info = None
        err = None
        try:
            info = updater.fetch_latest()
        except Exception as e:            # 网络失败 / 解析失败
            err = str(e) or type(e).__name__
        self._checked.emit(info, err)

    def _on_checked(self, info, err) -> None:
        self._busy = False
        self.last_checked = time.strftime("%Y-%m-%d %H:%M")
        if err:
            self.state = "error"
            self.error = str(err)
            self.message = f"检查更新失败（{self.error}）"
        elif info is not None:
            self.info = info
            self.state = "available"
            self.message = f"发现新版本 v{info.version}（当前 v{updater.APP_VERSION}）"
        else:
            self.info = None
            self.state = "up_to_date"
            self.message = f"已是最新版本（v{updater.APP_VERSION}）"
        self.state_changed.emit()
        if info is not None and self._auto:
            self.update_found.emit(info)

    # ------------------------------------------------------------ 下载
    def download(self) -> None:
        if self.state != "available" or self.info is None or self._busy:
            return
        if not self.info.can_auto_install:
            self.state = "error"
            self.error = "该版本未提供带 SHA-256 的 https 安装包"
            self.message = "无法自动安装，请打开发布页手动下载"
            self.state_changed.emit()
            return
        self._busy = True
        self.error = ""
        self.state = "downloading"
        self.progress = (0, self.info.size or 0)
        self.message = f"正在下载 v{self.info.version}…"
        self.state_changed.emit()
        info = self.info
        threading.Thread(target=self._thread_download, args=(info,), daemon=True).start()

    def _thread_download(self, info) -> None:
        try:
            path = updater.download_update(
                info, progress=lambda done, total: self._progress.emit(done, total))
            self._downloaded.emit(path, None)
        except Exception as e:
            self._downloaded.emit(None, str(e) or type(e).__name__)

    def _on_progress(self, done: int, total: int) -> None:
        self.progress = (int(done), int(total))
        self.state_changed.emit()

    def _on_downloaded(self, path, err) -> None:
        self._busy = False
        if err:
            self.state = "error"
            self.error = str(err)
            self.message = f"下载失败（{self.error}）"
        else:
            self._path = Path(path)
            self.state = "ready"
            self.message = f"v{self.info.version} 已下载并通过 SHA-256 校验，可以安装"
        self.state_changed.emit()

    # ------------------------------------------------------------ 安装
    def install(self) -> bool:
        """启动后台更新脚本并退出程序；返回 True 表示已安排更新。"""
        if self.state != "ready" or self._path is None:
            return False
        if not updater.is_frozen():
            # 源码运行：不能替换 python 解释器；让用户手动运行安装包
            self.state = "error"
            self.error = "源码运行模式不自动安装"
            self.message = f"已下载到 {self._path}，请手动运行安装包"
            self.state_changed.emit()
            return False
        exe = updater.target_exe_path()
        try:
            updater.apply_update(self._path, exe)
        except Exception as e:
            self.state = "error"
            self.error = str(e)
            self.message = f"启动更新失败（{e}）"
            self.state_changed.emit()
            return False
        self.state = "applying"
        self.message = "正在安装更新，程序即将重启…"
        self.state_changed.emit()
        QTimer.singleShot(300, self._quit_app)
        return True

    @staticmethod
    def _quit_app() -> None:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.quit()
