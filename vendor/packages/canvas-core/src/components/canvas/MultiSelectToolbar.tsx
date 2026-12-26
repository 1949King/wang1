/**
 * MultiSelectToolbar — 多选工具栏（tenney95 风格融合）
 *
 * 选中 ≥2 个节点时悬浮在选中区域上方，支持：
 * - 批量生成（onBatchGenerate，只跑选中的节点）
 * - 复制节点
 * - 6 种对齐（左/中/右/上/中/下）
 * - 2 种分布（横/纵）
 */
import { memo, useCallback, useMemo, useState } from "react";
import { useReactFlow, useViewport } from "@xyflow/react";
import { useCanvasStore } from "../../store";

type AlignKey = "left" | "center" | "right" | "top" | "middle" | "bottom";
type DistributeKey = "distribute-h" | "distribute-v";

interface ActionItem {
  icon: string;
  label: string;
  key: AlignKey | DistributeKey;
}

const ALIGN_ACTIONS: ActionItem[] = [
  { icon: "◀◀", label: "左对齐", key: "left" },
  { icon: "◀▶", label: "水平居中", key: "center" },
  { icon: "▶▶", label: "右对齐", key: "right" },
  { icon: "▲▲", label: "顶对齐", key: "top" },
  { icon: "▲▼", label: "垂直居中", key: "middle" },
  { icon: "▼▼", label: "底对齐", key: "bottom" },
];

const DISTRIBUTE_ACTIONS: ActionItem[] = [
  { icon: "⇔", label: "横向平均分布", key: "distribute-h" },
  { icon: "⇕", label: "纵向平均分布", key: "distribute-v" },
];

interface Props {
  /** 批量生成：只生成传入的选中节点；queued/progress/终态由 App.onBatchGenerate 统一负责。 */
  onBatchGenerate?: (targetIds?: Set<string>) => void | Promise<void>;
}

function MultiSelectToolbar({ onBatchGenerate }: Props) {
  const selectedId = useCanvasStore((s) => s.selectedId);
  const nodes = useCanvasStore((s) => s.nodes);
  const alignSelected = useCanvasStore((s) => s.alignSelected);
  const copySelected = useCanvasStore((s) => s.copySelected);
  const setStatus = useCanvasStore((s) => s.setStatus);

  // 必须渲染在 <ReactFlow> 内：flowToScreenPosition 用真实视口，useViewport 让平移/缩放时重算。
  const viewport = useViewport();
  const { flowToScreenPosition } = useReactFlow();

  // 选中节点（包括 selected 标记和 selectedId）
  const selectedNodeIds = useMemo(() => {
    const ids = new Set(nodes.filter((n) => n.selected).map((n) => n.id));
    if (selectedId) ids.add(selectedId);
    return ids;
  }, [nodes, selectedId]);

  const selectedCount = selectedNodeIds.size;
  const [batchRunning, setBatchRunning] = useState(false);

  // 计算工具栏位置：选中区域上方居中 → 世界坐标转浏览器视口坐标
  const toolbarPos = useMemo(() => {
    if (selectedCount < 2) return null;
    const sel = nodes.filter((n) => selectedNodeIds.has(n.id));
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const node of sel) {
      const w = node.measured?.width || 180;
      const h = node.measured?.height || 120;
      if (node.position.x < minX) minX = node.position.x;
      if (node.position.y < minY) minY = node.position.y;
      if (node.position.x + w > maxX) maxX = node.position.x + w;
      if (node.position.y + h > maxY) maxY = node.position.y + h;
    }
    if (!Number.isFinite(minX) || !Number.isFinite(minY)) return null;
    const point = flowToScreenPosition({ x: (minX + maxX) / 2, y: minY });
    return { x: point.x, y: point.y };
  }, [
    selectedNodeIds,
    selectedCount,
    nodes,
    flowToScreenPosition,
    viewport.x,
    viewport.y,
    viewport.zoom,
  ]);

  // 批量生成：按钮运行态覆盖整段异步任务（失败/取消也归位），只把选中节点交给 App
  const handleBatchGenerate = useCallback(async () => {
    if (!onBatchGenerate) {
      setStatus("请先关联批量生成回调");
      return;
    }
    if (batchRunning) return;
    setBatchRunning(true);
    try {
      await onBatchGenerate(new Set(selectedNodeIds));
    } catch (e) {
      setStatus(`批量生成异常：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBatchRunning(false);
    }
  }, [onBatchGenerate, batchRunning, selectedNodeIds, setStatus]);

  // 复制
  const handleCopy = useCallback(() => {
    copySelected();
    setStatus(`已复制 ${selectedCount} 个节点`);
  }, [copySelected, selectedCount, setStatus]);

  if (selectedCount < 2 || !toolbarPos) return null;

  return (
    <div
      className="multi-select-toolbar"
      style={{
        left: toolbarPos.x,
        top: toolbarPos.y,
        position: "fixed",
      }}
    >
      {/* 批量生成 */}
      <button
        type="button"
        className="multi-select-btn multi-select-btn-primary"
        title="批量生成选中的节点"
        disabled={batchRunning}
        onClick={handleBatchGenerate}
      >
        ▶ {batchRunning ? "…" : ""}
      </button>

      <div className="multi-select-sep" />

      {/* 复制 */}
      <button
        type="button"
        className="multi-select-btn"
        title="复制节点"
        onClick={handleCopy}
      >
        ⧉
      </button>

      <div className="multi-select-sep" />

      {/* 对齐 */}
      {ALIGN_ACTIONS.map((act) => (
        <button
          key={act.key}
          type="button"
          className="multi-select-btn"
          title={act.label}
          onClick={() => {
            alignSelected(act.key as AlignKey);
            setStatus(act.label);
          }}
        >
          {act.icon}
        </button>
      ))}

      {/* 分布（需要 ≥3 节点） */}
      {selectedCount >= 3 && (
        <>
          <div className="multi-select-sep" />
          {DISTRIBUTE_ACTIONS.map((act) => (
            <button
              key={act.key}
              type="button"
              className="multi-select-btn"
              title={act.label}
              onClick={() => {
                alignSelected(act.key as DistributeKey);
                setStatus(act.label);
              }}
            >
              {act.icon}
            </button>
          ))}
        </>
      )}
    </div>
  );
}

export default memo(MultiSelectToolbar);
