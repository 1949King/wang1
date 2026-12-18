# -*- coding: utf-8 -*-
"""3D 导演台 · 模型库目录（后端单一事实源：给 Agent 提示词用，TS 侧实现见 stage3dModelLibrary.tsx）。

只保留 id / 中文名 / 分类 / 大致尺寸（米）。前端验证未知 id 并逐条报错，不会静默造模型。
与前端 MODEL_CATALOG 的一致性由 app/tests/test_stage3d_model_library.py 守卫。
"""

from typing import Dict, List, Tuple

MODEL_CATEGORY_LABELS: Dict[str, str] = {
    "basic": "基础矩形",
    "architecture": "建筑构件",
    "furniture": "家具",
    "outdoor": "自然与户外",
    "props": "场景道具",
}

# (id, 中文名, category, (w, h, d))
MODEL_CATALOG_ROWS: List[Tuple[str, str, str, Tuple[float, float, float]]] = [
    ("cube", "立方体", "basic", (1, 1, 1)),
    ("cuboid", "长方体", "basic", (1.6, 0.9, 0.8)),
    ("plane", "平面/地台", "basic", (4, 0.04, 4)),
    ("panel", "薄板", "basic", (2, 1.2, 0.06)),
    ("beam", "横梁/长条", "basic", (3, 0.18, 0.18)),
    ("column_square", "方柱", "basic", (0.45, 2.6, 0.45)),
    ("cylinder", "圆柱体", "basic", (0.8, 1.2, 0.8)),
    ("sphere", "球体", "basic", (0.8, 0.8, 0.8)),
    ("cone", "圆锥体", "basic", (1.1, 1.2, 1.1)),
    ("pyramid", "四棱锥", "basic", (1.4, 1.0, 1.4)),
    ("wall", "墙体", "architecture", (4, 2.8, 0.2)),
    ("wall_door", "门洞墙", "architecture", (4, 2.8, 0.2)),
    ("wall_window", "窗墙", "architecture", (4, 2.8, 0.2)),
    ("floor_slab", "地台/楼板", "architecture", (5, 0.2, 4)),
    ("roof_gable", "双坡屋顶", "architecture", (4.5, 1.4, 4.2)),
    ("stairs", "楼梯", "architecture", (1.4, 1.5, 2.0)),
    ("railing", "栏杆", "architecture", (2, 1.0, 0.08)),
    ("round_column", "罗马柱", "architecture", (0.5, 2.6, 0.5)),
    ("door", "门扇", "architecture", (1, 2.1, 0.12)),
    ("arch", "拱门", "architecture", (2, 2.4, 0.45)),
    ("table", "餐桌", "furniture", (1.4, 0.76, 0.8)),
    ("chair", "椅子", "furniture", (0.5, 0.95, 0.5)),
    ("stool", "凳子", "furniture", (0.4, 0.46, 0.4)),
    ("sofa", "沙发", "furniture", (1.8, 0.9, 0.85)),
    ("bed", "床", "furniture", (1.5, 0.9, 2.0)),
    ("shelf", "置物架", "furniture", (1.0, 1.8, 0.35)),
    ("cabinet", "柜子", "furniture", (0.9, 1.8, 0.5)),
    ("counter", "吧台/柜台", "furniture", (2.0, 1.05, 0.7)),
    ("floor_lamp", "落地灯", "furniture", (0.56, 1.66, 0.56)),
    ("tree", "树", "outdoor", (1.6, 2.6, 1.6)),
    ("rock", "岩石", "outdoor", (1.2, 0.7, 1.0)),
    ("bush", "灌木", "outdoor", (1.2, 0.72, 0.9)),
    ("bench", "长椅", "outdoor", (1.5, 0.9, 0.55)),
    ("streetlight", "路灯", "outdoor", (0.86, 2.98, 0.32)),
    ("house", "小屋", "outdoor", (4.5, 3.15, 4.2)),
    ("crate", "木箱", "props", (0.7, 0.7, 0.7)),
    ("barrel", "圆桶", "props", (0.62, 0.9, 0.62)),
    ("barrier", "路障", "props", (1.2, 0.9, 0.4)),
    ("signpost", "路牌", "props", (0.9, 2.0, 0.12)),
    ("screen", "立式屏幕", "props", (1.4, 1.3, 0.45)),
]

MODEL_IDS: Tuple[str, ...] = tuple(row[0] for row in MODEL_CATALOG_ROWS)


def model_catalog_prompt_block() -> str:
    """给 Agent 的紧凑模型目录（约 800 字；比让模型先调生成便宜得多）。"""
    groups: Dict[str, List[str]] = {k: [] for k in MODEL_CATEGORY_LABELS}
    for mid, name, cat, size in MODEL_CATALOG_ROWS:
        dims = "×".join(str(int(v)) if float(v).is_integer() else str(v) for v in size)
        groups.setdefault(cat, []).append(f"{mid}({name},{dims}m)")
    lines = [
        "\n[3D 模型库 · 用 stage3dModelScene 搭白模预演（省视频生成 token）]",
        "3D 导演台内置程序化模型库。先用模型库搭白模/构图做预演，需要时再生成视频，"
        "比直接生成视频更省 token；没有对应模型时用基础矩形自行组合。",
        '调用格式：{"canvas_tools":[{"action":"stage3dModelScene","params":{"items":['
        '{"modelId":"wall","pos":[0,1.4,-2],"rot":0,"scale":1,"color":"#e2e8f0"},'
        '{"modelId":"table","pos":[0,0,0],"rot":0}]}}]}',
        "坐标单位米，y 向上、0=地面；rot 绕 Y 度（默认 0）；scale 0.1–6（默认 1）；"
        "color 可选 #rrggbb；每次最多 160 个。可选 clear:true 只清空旧模型库实例（不动人模和机位）。"
        "配描述用 stage3dTextPlan 生成机位。",
        "模型目录（id(中文名,宽×高×深m)）：",
    ]
    for cat, label in MODEL_CATEGORY_LABELS.items():
        lines.append(f"- {label}：" + "；".join(groups.get(cat, [])))
    return "\n".join(lines) + "\n"
