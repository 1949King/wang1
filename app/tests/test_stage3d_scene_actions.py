# -*- coding: utf-8 -*-
"""3D 场景 SceneSpec v0.1 的 Agent 动作接线守卫（2026-12-18）。"""
from pathlib import Path

from app.core.agent_action_registry import _CANVAS_ACTION_ROWS, canvas_action_effect_paid, canvas_action_to_capability
from app.core.agent_policy import canvas_tools_prompt_block

ROOT = Path(__file__).resolve().parents[2]
CANVAS = ROOT / "vendor" / "packages" / "canvas-core" / "src"


def test_scene_actions_registered_with_correct_effect():
    rows = {r[0]: r for r in _CANVAS_ACTION_ROWS}
    assert "stage3dSceneExport" in rows and rows["stage3dSceneExport"][2] == "read"
    assert "stage3dSceneExportPatch" in rows and rows["stage3dSceneExportPatch"][2] == "read"
    assert "stage3dSceneApply" in rows and rows["stage3dSceneApply"][2] == "canvas_write"
    assert rows["stage3dSceneApply"][1] == "safe"
    eff = canvas_action_effect_paid()
    assert eff["stage3dSceneExport"] == ("read", False)
    assert eff["stage3dSceneExportPatch"] == ("read", False)
    assert eff["stage3dSceneApply"] == ("canvas_write", False)
    cap = canvas_action_to_capability()
    assert cap["stage3dSceneExport"] == "canvas.stage3d_scene_export"
    assert cap["stage3dSceneExportPatch"] == "canvas.stage3d_scene_export_patch"
    assert cap["stage3dSceneApply"] == "canvas.stage3d_scene_apply"
    # 旧动作保留
    assert "stage3dModelScene" in rows and "stage3dTextPlan" in rows


def test_prompt_has_scene_workflow_and_example():
    block = canvas_tools_prompt_block("collaborative")
    for token in ("stage3dSceneExport", "stage3dSceneExportPatch", "stage3dSceneApply", "stage3dModelScene", "stage3dTextPlan"):
        assert token in block
    assert "SceneSpec v0.1" in block
    assert "dry_run" in block
    assert "expectedRevision" in block
    assert "baseRevision" in block
    assert "model:wall" in block
    # Plan 模式仍只回答不输出 canvas_tools
    assert canvas_tools_prompt_block("plan").strip() == "不要输出 canvas_tools JSON。"


def test_frontend_wiring_and_stage_line_guard():
    stage = (CANVAS / "Stage3D.tsx").read_text(encoding="utf-8")
    assert "useStage3dSceneIO({ actors, cameras" in stage
    assert "<Stage3dSceneIOSection />" in stage
    assert "from './stage3dPropFactory'" in stage or 'from "./stage3dPropFactory"' in stage
    assert len(stage.splitlines()) <= 4653
    factory = (CANVAS / "stage3dPropFactory.ts").read_text(encoding="utf-8")
    assert "makeLibraryModel(modelId, color, dims)" in factory
    panel = (CANVAS / "AgentPanel.tsx").read_text(encoding="utf-8")
    for name in ("stage3dSceneExport", "stage3dSceneExportPatch", "stage3dSceneApply"):
        assert f'case "{name}":' in panel
    spec = (CANVAS / "sceneSpec.ts").read_text(encoding="utf-8")
    assert "SCENE_SPEC_VERSION = \"0.1\"" in spec
    assert "applyScenePatch" in spec and "diffSceneSpec" in spec and "normalizeSceneSpec" in spec
