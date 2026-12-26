# -*- coding: utf-8 -*-
"""素材缺失条目留存回归（2026-12-13）。

原缺陷：``_load_metadata`` 启动时跳过缺失条目、``_save_metadata`` 只序列化内存
``_assets`` ⇒ 用户只要做过一次保存动作，缺失条目就被从 metadata.json 永久抹掉，
此后「检查缺失素材」也查不到，重定位更无从谈起。
"""
import json

from app.core.local_asset_manager import AssetInfo, LocalAssetManager


def _asset(asset_id: str, path: str) -> AssetInfo:
    return AssetInfo(
        id=asset_id,
        name=f"{asset_id}.mp4",
        type="video",
        path=path,
        size=1,
        duration=1.0,
        resolution="16x16",
        format="mp4",
        tags=[],
        category="",
        create_time="",
        update_time="",
    )


def _manager(metadata_file):
    """绕过单例与真实素材库目录，只测持久化语义。"""
    mgr = LocalAssetManager.__new__(LocalAssetManager)
    mgr._assets = {}
    mgr._metadata_file = str(metadata_file)
    return mgr


def _write(metadata_file, assets):
    metadata_file.write_text(
        json.dumps({a.id: a.to_dict() for a in assets}, ensure_ascii=False), encoding="utf-8"
    )


def _read_ids(metadata_file):
    return set(json.loads(metadata_file.read_text(encoding="utf-8")).keys())


def test_missing_asset_stays_registered(tmp_path):
    alive = tmp_path / "alive.mp4"
    alive.write_bytes(b"x")
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("ok", str(alive)), _asset("lost", str(tmp_path / "gone.mp4"))])

    mgr = _manager(meta)
    mgr._load_metadata()

    assert set(mgr._assets) == {"ok"}
    assert "lost" in mgr._orphan_map()


def test_save_does_not_erase_missing_asset(tmp_path):
    alive = tmp_path / "alive.mp4"
    alive.write_bytes(b"x")
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("ok", str(alive)), _asset("lost", str(tmp_path / "gone.mp4"))])

    mgr = _manager(meta)
    mgr._load_metadata()
    mgr._save_metadata()

    assert _read_ids(meta) == {"ok", "lost"}


def test_repeated_load_save_is_lossless(tmp_path):
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("lost1", str(tmp_path / "a.mp4")), _asset("lost2", str(tmp_path / "b.mp4"))])

    for _ in range(3):
        mgr = _manager(meta)
        mgr._load_metadata()
        mgr._save_metadata()

    assert _read_ids(meta) == {"lost1", "lost2"}


def test_delete_removes_registered_missing_asset(tmp_path):
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("lost", str(tmp_path / "gone.mp4"))])

    mgr = _manager(meta)
    mgr._load_metadata()
    assert mgr.delete_asset("lost") is True
    assert _read_ids(meta) == set()

    # 再次加载不应复活
    again = _manager(meta)
    again._load_metadata()
    assert "lost" not in again._orphan_map()


def test_restored_asset_clears_orphan_copy(tmp_path):
    alive = tmp_path / "back.mp4"
    alive.write_bytes(b"x")
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("lost", str(tmp_path / "gone.mp4"))])

    mgr = _manager(meta)
    mgr._load_metadata()
    # 模拟重定位成功：同一 id 以新路径回到可用素材
    mgr._assets["lost"] = _asset("lost", str(alive))
    mgr._save_metadata()

    data = json.loads(meta.read_text(encoding="utf-8"))
    assert data["lost"]["path"] == str(alive)
    assert "lost" not in mgr._orphan_map()


def test_relative_path_resolved_against_asset_dir(tmp_path):
    """登记为相对路径的素材不得被误判缺失（2026-12-13 缺陷）。"""
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    target = assets_dir / "clip.mp4"
    target.write_bytes(b"x")
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("rel", "clip.mp4")])

    mgr = _manager(meta)
    mgr._base_dir = str(assets_dir)
    mgr._load_metadata()

    assert set(mgr._assets) == {"rel"}
    assert mgr._assets["rel"].path == str(target)
    assert "rel" not in mgr._orphan_map()


def test_relink_clears_orphan_after_success(tmp_path):
    """重定位成功后必须清掉在册旧副本，否则旧路径可能被再次写回。"""
    meta = tmp_path / "metadata.json"
    _write(meta, [_asset("lost", str(tmp_path / "old" / "lost.mp4"))])
    found = tmp_path / "found"
    found.mkdir()
    (found / "lost.mp4").write_bytes(b"x")

    mgr = _manager(meta)
    mgr._base_dir = str(tmp_path)
    mgr._load_metadata()
    assert "lost" in mgr._orphan_map()

    result = mgr.relink_assets(str(found))
    assert result["relinked"] == 1
    assert "lost" not in mgr._orphan_map()

    mgr._save_metadata()
    saved = json.loads(meta.read_text(encoding="utf-8"))
    assert saved["lost"]["path"] == str(found / "lost.mp4")
