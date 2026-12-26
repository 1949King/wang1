"""素材缺失检测与批量重新定位的回归测试。

用 tmp_path 造真实文件 / 缺失文件，覆盖：全在、部分缺失、空路径、相对路径、
重定位成功、同名歧义、非法根目录。
"""

import json
from pathlib import Path

import pytest

from app.core.local_asset_manager import AssetInfo, LocalAssetManager


def _make_asset(asset_id: str, name: str, path: str,
                asset_type: str = "video", fmt: str = "mp4") -> AssetInfo:
    """构造一条已登记素材记录。"""
    return AssetInfo(
        id=asset_id,
        name=name,
        type=asset_type,
        path=path,
        size=1024,
        duration=1.0,
        resolution="1280x720",
        format=fmt,
        tags=[],
        category="未分类",
        create_time="2026-01-01 00:00:00",
        update_time="2026-01-01 00:00:00",
    )


def _write_metadata(manager: LocalAssetManager, assets: dict) -> None:
    """把素材记录直接写进隔离后的 metadata.json（模拟历史登记数据）。"""
    data = {asset_id: asset.to_dict() for asset_id, asset in assets.items()}
    with open(manager._metadata_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


@pytest.fixture
def manager(tmp_path, monkeypatch):
    """把单例素材库重定向到 tmp_path，避免读写真实 app/data/assets。"""
    mgr = LocalAssetManager()
    original_assets = mgr._assets
    base_dir = tmp_path / "assets"
    base_dir.mkdir()
    monkeypatch.setattr(mgr, "_base_dir", str(base_dir))
    monkeypatch.setattr(mgr, "_metadata_file", str(base_dir / "metadata.json"))
    mgr._assets = {}
    mgr._index_by_type = {}
    mgr._index_by_category = {}
    mgr._index_by_tag = {}
    mgr._index_by_project = {}
    mgr._recently_used = []
    yield mgr
    # 单例是进程级的，还原内存状态，避免污染其他测试
    mgr._assets = original_assets
    mgr._build_indexes()


def test_find_missing_assets_all_present(manager, tmp_path):
    """全部文件都在 → 返回空列表。"""
    present = tmp_path / "present.mp4"
    present.write_bytes(b"x")
    manager._assets["a1"] = _make_asset("a1", "present", str(present))

    assert manager.find_missing_assets() == []


def test_find_missing_assets_partial(manager, tmp_path):
    """部分缺失 + 空路径 → 只报缺失条目，并带 id/name/path/type。"""
    present = tmp_path / "ok.mp4"
    present.write_bytes(b"x")
    manager._assets["ok"] = _make_asset("ok", "ok", str(present))
    manager._assets["gone"] = _make_asset("gone", "gone", str(tmp_path / "gone.mp4"))
    manager._assets["empty"] = _make_asset("empty", "empty", "")

    missing = {item["id"]: item for item in manager.find_missing_assets()}

    assert set(missing) == {"gone", "empty"}
    assert missing["gone"]["reason"] == "file_not_found"
    assert missing["empty"]["reason"] == "empty_path"
    assert set(missing["gone"]) >= {"id", "name", "path", "type"}


def test_find_missing_assets_relative_path(manager):
    """相对路径按素材库根目录解析 → 文件在则不报缺失。"""
    relative_target = Path(manager._base_dir) / "video" / "rel.mp4"
    relative_target.parent.mkdir(parents=True)
    relative_target.write_bytes(b"x")
    manager._assets["rel"] = _make_asset("rel", "rel", "video/rel.mp4")

    assert manager.find_missing_assets() == []


def test_relink_assets_success(manager, tmp_path):
    """重定位成功：更新内存与磁盘，仍缺失条目保留在元数据里。"""
    _write_metadata(manager, {
        "lost1": _make_asset("lost1", "lost1", str(tmp_path / "old" / "lost1.mp4")),
        "lost2": _make_asset("lost2", "lost2", str(tmp_path / "old" / "lost2.mp4")),
    })
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    new1 = root / "sub" / "LOST1.MP4"  # 大小写不敏感匹配
    new1.write_bytes(b"x")

    result = manager.relink_assets(str(root))

    assert result["relinked"] == 1
    assert result["still_missing"] == 1
    assert manager._assets["lost1"].path == str(new1)
    with open(manager._metadata_file, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["lost1"]["path"] == str(new1)
    assert saved["lost2"]["path"].endswith("lost2.mp4")  # 仍缺失条目未被丢弃


def test_relink_assets_ambiguous_same_name(manager, tmp_path):
    """同名文件多处命中 → 取第一个并记录歧义说明。"""
    _write_metadata(manager, {
        "dup": _make_asset("dup", "dup", str(tmp_path / "missing" / "dup.mp4")),
    })
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir(parents=True)
    first = root / "a" / "dup.mp4"
    second = root / "b" / "dup.mp4"
    first.write_bytes(b"x")
    second.write_bytes(b"y")

    result = manager.relink_assets(str(root))

    assert result["relinked"] == 1
    detail = result["detail"][0]
    assert detail["ambiguous"] is True
    assert "2 处" in detail["note"]
    assert manager._assets["dup"].path in {str(first), str(second)}


def test_relink_assets_empty_path_uses_name_and_format(manager, tmp_path):
    """路径为空时用 name + format 拼出文件名做匹配。"""
    _write_metadata(manager, {
        "empty1": _make_asset("empty1", "emptyclip", "", fmt="mp4"),
    })
    root = tmp_path / "root"
    root.mkdir()
    target = root / "emptyclip.mp4"
    target.write_bytes(b"x")

    result = manager.relink_assets(str(root))

    assert result["relinked"] == 1
    assert manager._assets["empty1"].path == str(target)


def test_relink_assets_invalid_root_raises(manager, tmp_path):
    """根目录不存在 → 抛 ValueError，不静默失败。"""
    with pytest.raises(ValueError):
        manager.relink_assets(str(tmp_path / "nope"))
