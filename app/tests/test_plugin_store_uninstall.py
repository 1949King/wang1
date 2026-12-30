"""
PluginStore.uninstall_item 卸载保护单元测试
==========================================
背景（P0-3）：卸载入口此前直接 ``shutil.rmtree(local_path)``：
  · 内置插件（``is_official=True``）点一下就真删内置目录，开发机上删的是源码；
  · 单文件 ``.py`` 插件对文件调 rmtree 抛 NotADirectoryError，被兜成「卸载失败」；
  · ``local_path`` 为空时跳过删除却仍返回「卸载成功」，用户以为文件已删。

本文件锁住修复后的五条行为：内置插件拒卸 / 外部目录可删 / 单文件可删 /
空路径失败 / 越界路径拒删。
"""

import os
import sys
from pathlib import Path

# 项目根入 sys.path（复用 app/tests/conftest.py 的约定）
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.modules.lego.plugin_store import (
    ItemCategory,
    ItemType,
    PluginStore,
    StoreItem,
)


def _make_store(tmp_path: Path) -> PluginStore:
    """构造隔离的商店实例：不读写生产 data/store，也不碰真实插件目录。"""
    # 用 object.__new__ 绕过 PluginStore.__new__ 的单例逻辑——
    # 后者会直接返回进程内单例，改写其属性能污染同进程的其他用例。
    store = object.__new__(PluginStore)
    store._initialized = True
    store._items = {}
    store._installed_items = {}
    store._data_dir = str(tmp_path / "data")
    store._plugins_dir = str(tmp_path / "plugins" / "external")
    store._skills_dir = str(tmp_path / "skills" / "custom")
    for d in (store._data_dir, store._plugins_dir, store._skills_dir):
        os.makedirs(d, exist_ok=True)
    return store


def _add_item(
    store: PluginStore, item_id: str, local_path: str = "", is_official: bool = False
) -> StoreItem:
    """往商店实例里塞一个「已安装」商品，返回该商品。"""
    item = StoreItem(
        id=item_id,
        name=f"插件-{item_id}",
        type=ItemType.PLUGIN,
        category=ItemCategory.OTHER,
        version="1.0.0",
        author="pytest",
        description="",
        local_path=local_path,
        is_installed=True,
        is_official=is_official,
    )
    store._items[item_id] = item
    store._installed_items[item_id] = item
    return item


def test_official_item_refused(tmp_path):
    """内置插件必须拒绝卸载，且安装目录原样保留。"""
    store = _make_store(tmp_path)
    official_dir = tmp_path / "app_plugins" / "official_plugin"
    official_dir.mkdir(parents=True)
    (official_dir / "plugin.py").write_text("", encoding="utf-8")
    _add_item(store, "official-1", str(official_dir), is_official=True)

    ok, msg = store.uninstall_item("official-1")

    assert ok is False
    assert "内置插件" in msg
    assert official_dir.exists(), "内置插件目录被删了，等于删源码"
    assert "official-1" in store._installed_items


def test_external_plugin_dir_removed(tmp_path):
    """插件目录内的外部插件：目录被删，安装记录同步清理。"""
    store = _make_store(tmp_path)
    plugin_dir = Path(store._plugins_dir) / "my-plugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "main.py").write_text("", encoding="utf-8")
    item = _add_item(store, "my-plugin", str(plugin_dir))

    ok, msg = store.uninstall_item("my-plugin")

    assert ok is True, msg
    assert not plugin_dir.exists()
    assert "my-plugin" not in store._installed_items
    assert item.is_installed is False


def test_single_file_plugin_removed(tmp_path):
    """单文件 .py 插件走 os.remove，不再因 rmtree 抛 NotADirectoryError。"""
    store = _make_store(tmp_path)
    plugin_file = Path(store._plugins_dir) / "single.py"
    plugin_file.write_text("# demo\n", encoding="utf-8")
    _add_item(store, "single", str(plugin_file))

    ok, msg = store.uninstall_item("single")

    assert ok is True, msg
    assert not plugin_file.exists()
    assert "single" not in store._installed_items


def test_empty_local_path_fails(tmp_path):
    """local_path 为空必须返回失败，不能假报「卸载成功」。"""
    store = _make_store(tmp_path)
    _add_item(store, "no-path", "")

    ok, msg = store.uninstall_item("no-path")

    assert ok is False
    assert "路径" in msg
    assert "no-path" in store._installed_items


def test_path_outside_plugin_dirs_refused(tmp_path):
    """越界路径（插件目录之外、以及插件根目录自身）一律拒绝删除。"""
    store = _make_store(tmp_path)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "keep.txt").write_text("keep", encoding="utf-8")
    _add_item(store, "outside", str(outside_dir))
    _add_item(store, "root", store._plugins_dir)

    ok_outside, msg_outside = store.uninstall_item("outside")
    ok_root, msg_root = store.uninstall_item("root")

    assert ok_outside is False
    assert "越界" in msg_outside
    assert (outside_dir / "keep.txt").exists()
    assert ok_root is False
    assert Path(store._plugins_dir).is_dir()
