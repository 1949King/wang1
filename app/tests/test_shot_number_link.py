# -*- coding: utf-8 -*-
"""镜号进 clip 身份线（2026-12-13）。

跨线字段集合加「shot_number」后必须保证：
1. 两侧 LINK_KEYS 同值且含 shot_number（契约单一来源）；
2. 只认正整数 —— 缺失/0/负数/脏值一律不带，绝不落 0 冒充「第 0 镜」；
3. 落盘到 clip 时是 int，不是字符串（剪辑侧要对账排序）。
"""
import pytest

from app.core.editor_canvas_link import LINK_KEYS as ECL_KEYS
from app.core.editor_canvas_link import extra_from_material_payload, stamp_clip
from app.core.glue.convert import glue_to_clip_patch
from app.core.glue.schema import GLUE_SCHEMA_VERSION, LINK_KEYS as GLUE_KEYS


def test_link_keys_agree_and_include_shot_number():
    assert tuple(GLUE_KEYS) == tuple(ECL_KEYS)
    assert "shot_number" in GLUE_KEYS
    assert "generation" in GLUE_KEYS  # 旧键不能丢


def test_schema_version_bumped_to_3():
    assert GLUE_SCHEMA_VERSION == 3


@pytest.mark.parametrize("raw,expect", [
    ({"shot_number": 3}, 3),
    ({"shot_number": "7"}, 7),
    ({"shot": 2}, 2),  # 别名
    ({"shot_number": 0}, None),
    ({"shot_number": -5}, None),
    ({"shot_number": "abc"}, None),
    ({"shot_number": None}, None),
    ({}, None),
])
def test_extra_accepts_only_positive_int(raw, expect):
    extra = extra_from_material_payload(dict(raw, canvas_node_id="n1"))
    assert extra.get("shot_number") == expect


def test_stamp_clip_writes_int_not_str():
    clip = {}
    stamp_clip(clip, {"canvas_node_id": "n1", "shot_number": 4})
    assert clip["shot_number"] == 4
    assert isinstance(clip["shot_number"], int)


def test_stamp_clip_empty_does_not_overwrite():
    clip = {"shot_number": 9}
    stamp_clip(clip, {"canvas_node_id": "n1"})
    assert clip["shot_number"] == 9


def test_glue_patch_coerces_and_drops_bad():
    assert glue_to_clip_patch({"shot_number": "5"})["shot_number"] == 5
    assert "shot_number" not in glue_to_clip_patch({"shot_number": 0})
    assert "shot_number" not in glue_to_clip_patch({"shot_number": "x"})
    assert "shot_number" not in glue_to_clip_patch({})


def test_glue_patch_keeps_old_fields():
    patch = glue_to_clip_patch({
        "canvas_node_id": "n1",
        "canvas_kind": "shot",
        "canvas_title": "第3镜",
        "generation": {"prompt": "雨夜"},
    })
    assert patch["canvas_node_id"] == "n1"
    assert patch["canvas_kind"] == "shot"
    assert patch["canvas_title"] == "第3镜"
    assert patch["generation"] == {"prompt": "雨夜"}
    assert "shot_number" not in patch