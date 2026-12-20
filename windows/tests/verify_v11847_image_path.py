# -*- coding: utf-8 -*-
"""v1.18.47 验收：历史图片 path 缺失导致单设备视图空白（串视图假象）

真因：真实 history 里所有接收图片 state=started/path=None（传输中断时
终态事件丢失），重启后 _image_source() 返回 None → 气泡只剩头像；
"全部设备"显示的是另一批有 path 的消息，看起来像"串了"。
文件其实全在 <save_dir>/<设备名>/<文件名>。

A 组 静态（win + android 双侧修复点）
B 组 运行时：用真实历史数据复现 → 修复后所有图片气泡恢复缩略图

运行：python windows/tests/verify_v11847_image_path.py
"""
import gc
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WIN = os.path.dirname(HERE)
ROOT = os.path.dirname(WIN)
for p in (WIN,):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FLASHDROP_DATA_DIR"] = tempfile.mkdtemp(prefix="fd_v11847_")

FAILS = []
N = 0


def ck(name, cond, extra=""):
    global N
    N += 1
    if not cond:
        FAILS.append(f"{name} | {extra}")
    print(("  ok  " if cond else " FAIL ") + name +
          ((" | " + str(extra)) if extra and not cond else ""), flush=True)


def rd(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def group_a():
    mw = rd(os.path.join(WIN, "app", "ui", "main_window.py"))
    ma = rd(os.path.join(ROOT, "android", "app", "src", "main", "java",
                         "com", "flashdrop", "app", "MainActivity.java"))
    ck("A1 win 有 _repair_msg_path 兜底搜索",
       "def _repair_msg_path" in mw
       and "util.safe_folder(peer_name)" in mw
       and "os.listdir(base)" in mw)
    ck("A2 win 三处接线（on_peers / ensure_loaded / on_transfer）",
       mw.count("self._repair_msg_path(") >= 3)
    ck("A3 android hasThumbSource 对图片放宽",
       "FdUtil.isImageMime(m.mime) && !TextUtils.isEmpty(m.file)" in ma)
    ck("A4 android 已有按文件名兜底解码",
       "decodeSampled(null, 1024, m.file)" in ma)
    ver = re.search(r'__version__ = "(1\.18\.\d+)"',
                    rd(os.path.join(WIN, "app", "__init__.py")))
    ck("A5 版本 >= 1.18.47", bool(ver) and
       tuple(int(x) for x in ver.group(1).split(".")) >= (1, 18, 47),
       ver and ver.group(1))


def group_b():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer, QEventLoop, Qt
    from PySide6.QtGui import QImage, QColor
    from app.config import Config
    from app.node import FlashNode
    from app.ui.main_window import MainWindow
    from app.ui.widgets import BubbleFrame

    app = QApplication.instance() or QApplication(sys.argv)
    tmp = tempfile.mkdtemp(prefix="fd_v11847_cfg_")
    save_dir = os.path.join(tmp, "save")
    peer_name = "SM-S9180（安卓）"
    folder = os.path.join(save_dir, peer_name)
    os.makedirs(folder, exist_ok=True)

    # 造 3 张真实图片落到"设备名文件夹"
    paths = []
    for i, color in enumerate((QColor(200, 80, 80), QColor(80, 200, 80),
                               QColor(80, 80, 200))):
        img = QImage(400, 700, QImage.Format_RGB32)
        img.fill(color)
        p = os.path.join(folder, f"img{i}.jpg")
        img.save(p, "JPEG", quality=85)
        paths.append(p)

    cfg = Config(os.path.join(tmp, "a.json"))
    cfg.data.update({"device_id": "aaaaaaaaaaaaaaaa", "name": "A",
                     "port": 59261, "save_dir": save_dir,
                     "cache_dir": os.path.join(tmp, "c"),
                     "notify_on_receive": False, "offline_chat": True})
    cfg.save()
    node = FlashNode(cfg)
    win = MainWindow(cfg, node)
    win.resize(1000, 760)
    win.show()
    for _ in range(4):
        app.processEvents()

    pid = "bbbbbbbbbbbbbbbb"
    # 模拟 history 脏数据：path=None / state=started
    msgs = []
    for i, p in enumerate(paths):
        msgs.append({"kind": "file", "dir": "in", "peer_id": pid,
                     "peer_name": peer_name, "tid": f"tid{i}",
                     "file": os.path.basename(p), "size": os.path.getsize(p),
                     "mime": "image/jpeg", "state": "started",
                     "path": None, "ts": 1700000000000 + i * 1000})
    win.msgs[pid] = msgs
    before = sum(1 for m in msgs if m.get("path"))
    ck("B1 修复前 path 全缺失（真实脏数据形态）", before == 0,
       str(before))

    win._on_peers([{"id": pid, "name": peer_name, "platform": "android",
                    "ips": ["192.168.31.246"], "online": False,
                    "connected": False}])
    for _ in range(4):
        app.processEvents()

    # 选中单设备视图渲染
    for k in range(win.device_list.count()):
        it = win.device_list.item(k)
        if it.data(Qt.UserRole) == pid:
            win.device_list.clearSelection()
            it.setSelected(True)
            win.device_list.itemClicked.emit(it)
            break
    win._render_chat(force=True)
    for _ in range(4):
        app.processEvents()

    repaired = sum(1 for m in win.msgs[pid] if m.get("path") and
                   os.path.isfile(m["path"]))
    ck("B2 单设备视图：3 张图片 path 全部恢复",
       repaired == 3, f"{repaired}/3")

    import shiboken6
    def live_bubbles():
        out=[]
        for o in gc.get_objects():
            try:
                if isinstance(o, BubbleFrame) and shiboken6.isValid(o)                         and o.isVisible() and "image" in (o.msg.get("mime") or ""):
                    out.append(o)
            except Exception: pass
        return out
    visible = live_bubbles()
    with_src = sum(1 for w in visible if w._image_source() is not None)
    ck("B3 单设备视图：图片气泡全部有缩略图源",
       len(visible) == 3 and with_src == 3,
       f"可见={len(visible)} 有源={with_src}")

    # 切到全部设备视图再切回，确认不回归
    for target in ("__all__", pid):
        for k in range(win.device_list.count()):
            it = win.device_list.item(k)
            if it.data(Qt.UserRole) == target:
                win.device_list.clearSelection()
                it.setSelected(True)
                win.device_list.itemClicked.emit(it)
                break
        win._render_chat(force=True)
        for _ in range(4):
            app.processEvents()
    visible2 = live_bubbles()
    with_src2 = sum(1 for w in visible2 if w._image_source() is not None)
    ck("B4 视图切换后图片仍正常（不串、不丢）",
       with_src2 == 3, f"可见={len(visible2)} 有源={with_src2}")


def main():
    print("=" * 66)
    print("v1.18.47 图片 path 缺失修复验收")
    print("=" * 66)
    group_a()
    group_b()
    print("\n===== 结果: %d/%d %s =====" %
          (N - len(FAILS), N, "ALL PASS" if not FAILS else "FAIL"))
    for f in FAILS:
        print("  FAIL:", f)
    if FAILS:
        sys.exit(1)


if __name__ == "__main__":
    main()
