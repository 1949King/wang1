# -*- coding: utf-8 -*-
"""3D 导演台 · 模型库：前后端目录一致性 + Agent 动作接线守卫（2026-12-18）。"""
import re
from pathlib import Path

from app.core.agent_action_registry import (
    _CANVAS_ACTION_ROWS,
    canvas_action_effect_paid,
    canvas_action_to_capability,
)
from app.core.agent_policy import canvas_tools_prompt_block
from app.core.ai.stage3d_model_catalog import (
    MODEL_CATALOG_ROWS,
    MODEL_IDS,
    model_catalog_prompt_block,
)

ROOT = Path(__file__).resolve().parents[2]
TS_LIBRARY = ROOT / "vendor" / "packages" / "canvas-core" / "src" / "stage3dModelLibrary.tsx"
AGENT_PANEL = ROOT / "vendor" / "packages" / "canvas-core" / "src" / "AgentPanel.tsx"
STAGE3D = ROOT / "vendor" / "packages" / "canvas-core" / "src" / "Stage3D.tsx"


def _parse_ts_catalog():
    src = TS_LIBRARY.read_text(encoding="utf-8")
    start = src.index("export const MODEL_CATALOG")
    block = src[start:src.index("];", start)]
    rows = []
    pat = re.compile(
        r'\{ id: "([^"]+)", name: "([^"]+)", category: "([^"]+)", size: \[([^\]]+)\]'
    )
    for m in pat.finditer(block):
        mid, name, cat, size = m.group(1), m.group(2), m.group(3), m.group(4)
        dims = tuple(float(x.strip()) for x in size.split(","))
        rows.append((mid, name, cat, dims))
    return rows


def test_ts_and_python_catalog_are_in_sync():
    ts_rows = _parse_ts_catalog()
    assert len(ts_rows) == len(MODEL_CATALOG_ROWS) >= 30
    ts_by_id = {r[0]: r for r in ts_rows}
    py_by_id = {r[0]: r for r in MODEL_CATALOG_ROWS}
    assert set(ts_by_id) == set(py_by_id)
    assert tuple(ts_by_id) == MODEL_IDS  # 顺序也保持一致（提示词分组稳定）
    for mid, (t_id, t_name, t_cat, t_size) in ts_by_id.items():
        p_id, p_name, p_cat, p_size = py_by_id[mid]
        assert t_cat == p_cat, f"{mid} category mismatch"
        assert t_size == p_size, f"{mid} size mismatch: TS={t_size} PY={p_size}"
        assert t_name.replace(" ", "") == p_name.replace(" ", ""), f"{mid} name mismatch"


def test_catalog_includes_basic_rectangular_models():
    ts_ids = {r[0] for r in _parse_ts_catalog()}
    for required in ("cube", "cuboid", "plane", "panel", "beam", "column_square"):
        assert required in ts_ids
    # 基础矩形分类必须真的存在多个（不是空壳分类）
    basics = [r for r in _parse_ts_catalog() if r[2] == "basic"]
    assert len(basics) >= 6


def test_action_registered_and_capability_derived():
    row = next(r for r in _CANVAS_ACTION_ROWS if r[0] == "stage3dModelScene")
    assert row[1] == "safe"
    assert row[2] == "canvas_write"
    effect, paid = canvas_action_effect_paid()["stage3dModelScene"]
    assert effect == "canvas_write" and paid is False
    assert canvas_action_to_capability()["stage3dModelScene"] == "canvas.stage3d_model_scene"


def test_prompt_lists_action_and_compact_catalog():
    block = canvas_tools_prompt_block("collaborative")
    assert "stage3dModelScene" in block
    assert "stage3dTextPlan" in block  # 旧动作不能被顶掉
    for mid in ("cube", "cuboid", "wall", "table", "tree", "house"):
        assert mid in block
    assert "stage3dModelScene" in block.split("不要编造未列出的 action。")[0]
    cat_block = model_catalog_prompt_block()
    for mid in MODEL_IDS:
        assert mid in cat_block
    # 每个分类的中文标签都在
    for label in ("基础矩形", "建筑构件", "家具", "自然与户外", "场景道具"):
        assert label in cat_block
    assert "clear" in cat_block and "160" in cat_block


def test_frontend_and_stage_wired():
    panel_src = AGENT_PANEL.read_text(encoding="utf-8")
    assert 'case "stage3dModelScene":' in panel_src
    assert "requestStage3dModelScene(rawItems, { clear: Boolean(params.clear) })" in panel_src
    stage_src = STAGE3D.read_text(encoding="utf-8")
    assert "Stage3dModelLibraryPanel" in stage_src
    assert "useStage3dModelLibrary(" in stage_src
    assert 'kind === "model"' in stage_src
    assert "makeProp(a.kind, a.color, a.modelId, a.dims)" in stage_src
    prop_factory = (ROOT / "vendor" / "packages" / "canvas-core" / "src" / "stage3dPropFactory.ts").read_text(encoding="utf-8")
    assert 'if (kind === "model") return makeLibraryModel(modelId, color, dims);' in prop_factory
    assert len(stage_src.splitlines()) <= 4653, "Stage3D 突破单文件规模容差"
