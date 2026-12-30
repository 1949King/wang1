# -*- coding: utf-8 -*-
"""插件商店真实目录 × 僵尸「已安装」条目回归测试（2026-12-30）。

守的是什么
==========
`PluginStore` 把条目落盘走 `StoreItem.to_dict()`，而 `to_dict` **不包含
local_path**。于是进程重启后 items.json / installed.json 里的官方条目是
「is_installed=True + local_path=''」的形态：

  · `init_official_items` 只在文件存在时覆盖条目；
  · 文件缺失时旧实现只 warning + continue，残留条目原样留着；
  · 第 3 步 stale 清理又把 OFFICIAL_ITEMS 里的 id 放进白名单，残留免疫。

结果：本机没有插件文件，商店仍显示「已安装」，点卸载返回成功但磁盘上
根本没有文件可删。本文件锁两条行为：

  ① 文件缺失 → 缓存条目必须被清出 _items / _installed_items（并落盘）；
  ② 文件存在 → 条目保留、is_installed=True、local_path 为绝对真实路径。
"""
from __future__ import annotations

import json
import os

import pytest

from app.modules.lego import plugin_store as ps

pytestmark = pytest.mark.unit


def _make_detached_store(tmp_path):
    """构造一个不写真实 data/store 的 PluginStore（绕过单例与真实目录）。"""
    store = object.__new__(ps.PluginStore)
    store._initialized = True
    store._items = {}
    store._installed_items = {}
    store._data_dir = str(tmp_path)
    store._plugins_dir = str(tmp_path / "plugins")
    store._skills_dir = str(tmp_path / "skills")
    os.makedirs(store._plugins_dir, exist_ok=True)
    os.makedirs(store._skills_dir, exist_ok=True)
    return store


def _official_item(item_id: str, local_path: str) -> ps.StoreItem:
    """造一个官方目录条目（字段口径与 OFFICIAL_ITEMS 一致）。"""
    return ps.StoreItem(
        id=item_id,
        name=item_id,
        type=ps.ItemType.PLUGIN,
        category=ps.ItemCategory.EFFECT_TOOLS,
        version="1.0.0",
        author="官方",
        description="",
        is_official=True,
        is_installed=True,
        local_path=local_path,
    )


def _seed_stale_cache(store, item_id: str) -> None:
    """按 to_dict 落盘后的真实形态（无 local_path）预置历史残留。"""
    store._items[item_id] = _official_item(item_id, "")
    store._installed_items[item_id] = _official_item(item_id, "")


def test_missing_plugin_file_purges_stale_cache(tmp_path, monkeypatch):
    """本地缺插件文件 → 「已安装 + local_path 为空」的僵尸条目必须被清除。"""
    store = _make_detached_store(tmp_path)
    _seed_stale_cache(store, "transition-fade")
    missing = _official_item("transition-fade", "app/plugins/__not_exists__.py")
    monkeypatch.setattr(ps, "OFFICIAL_ITEMS", [missing])

    ps.init_official_items(store)

    assert "transition-fade" not in store._items
    assert "transition-fade" not in store._installed_items
    installed_file = tmp_path / "installed.json"
    ids = [i["id"] for i in json.loads(installed_file.read_text(encoding="utf-8"))["items"]]
    assert "transition-fade" not in ids


def test_existing_plugin_file_kept_installed(tmp_path, monkeypatch):
    """本地有插件文件 → 条目保留为已安装，local_path 为真实绝对路径。"""
    store = _make_detached_store(tmp_path)
    _seed_stale_cache(store, "transition-fade")
    plugin_file = tmp_path / "transition_fade.py"
    plugin_file.write_text("# fake plugin\n", encoding="utf-8")
    present = _official_item("transition-fade", str(plugin_file))
    monkeypatch.setattr(ps, "OFFICIAL_ITEMS", [present])

    ps.init_official_items(store)

    assert store._items["transition-fade"].is_installed is True
    assert store._installed_items["transition-fade"].is_installed is True
    assert store._installed_items["transition-fade"].local_path == str(plugin_file)
    installed_file = tmp_path / "installed.json"
    ids = [i["id"] for i in json.loads(installed_file.read_text(encoding="utf-8"))["items"]]
    assert "transition-fade" in ids


def test_real_catalog_keeps_all_official_items_installed(tmp_path):
    """真实目录：OFFICIAL_ITEMS 每条都能落到磁盘，同步后全部为已安装。"""
    store = _make_detached_store(tmp_path)

    ps.init_official_items(store)

    expected = {item.id for item in ps.OFFICIAL_ITEMS}
    assert len(expected) == 16
    assert set(store._items) == expected
    assert set(store._installed_items) == expected
    for item in store._installed_items.values():
        assert item.is_installed is True
        assert item.local_path and os.path.isabs(item.local_path)
        assert os.path.exists(item.local_path)


def test_one_missing_file_leaves_fifteen_installed(tmp_path, monkeypatch):
    """用户实证场景：16 条全在缓存里，本机缺 1 个插件文件 → 只剩 15 条已安装。"""
    store = _make_detached_store(tmp_path)
    for item in ps.OFFICIAL_ITEMS:
        _seed_stale_cache(store, item.id)
    real_resolve = ps._resolve_plugin_path
    monkeypatch.setattr(
        ps, "_resolve_plugin_path",
        lambda rel: str(tmp_path / "__gone__") if rel.endswith("transition_wipe.py") else real_resolve(rel),
    )

    ps.init_official_items(store)

    assert "transition-wipe" not in store._items
    assert "transition-wipe" not in store._installed_items
    assert len(store._installed_items) == 15
    for item in store._installed_items.values():
        assert item.is_installed is True
        assert item.local_path and os.path.exists(item.local_path)
