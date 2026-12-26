/**
 * 代码成片节点（V4.46 · 2026-10-20）
 *
 * 输入：一段分镜表 JSON（数组）或 CodeVideoSpec JSON（对象）；
 * 输出：Chromium frame(t)+ffmpeg 渲染的 mp4，落画布 inbox，节点内可播放。
 * 进度：优先 SSE（code_video.*），SSE 不通时 2s 轮询兜底。
 *
 * 边界：不伪造成功——失败显示 stage+error；未填输入直接提示。
 */
import { memo, useEffect, useRef, useState } from "react";
import type { NodeProps } from "@xyflow/react";
import { Handle, Position, NodeResizer } from "@xyflow/react";
import { useCanvasStore } from "./store";
import "./codeVideoNode.css";
import { useVideoBad, VideoUnplayable } from "./videoUnplayable";
import { fetchPrefs, sendBlobToEditor } from "./bridge";
import { looksLikeScenePatch, looksLikeSceneSpec, parseSceneCodeInput, parseScenePatchInput, summarizeSceneForHuman } from "./sceneCodeAdapter";
import { requestStage3dSceneApply, requestStage3dSceneExport, requestStage3dScenePatch, requestStage3dScenePreview } from "./stage3dSceneIO";
import type { ValidationIssue } from "./sceneSpec";
import {
  getCodeVideoJob,
  parseCodeVideoInput,
  startCodeVideoRender,
  subscribeCodeVideoJob,
  type CodeVideoJob,
} from "./codeVideoClient";

type CodeVideoData = {
  title?: string;
  storyboardText?: string;
  outputName?: string;
  qc?: boolean;
  videoUrl?: string;
  jobId?: string;
  status?: CodeVideoJob["status"];
  stage?: string;
  percent?: number;
  error?: string;
  lastIngest?: string;
};

const stop = (e: React.MouseEvent) => e.stopPropagation();

export const CodeVideoNode = memo(function CodeVideoNode({ id, data, selected }: NodeProps) {
  const d = data as CodeVideoData;
  const updateNodeData = useCanvasStore((s) => s.updateNodeData);
  const [busy, setBusy] = useState(false);
  const [ingesting, setIngesting] = useState(false);
  const [localError, setLocalError] = useState("");
  const unsubRef = useRef<null | (() => void)>(null);
  const pollRef = useRef<number | null>(null);

  const setJob = (patch: Partial<CodeVideoJob>) => {
    updateNodeData(id, {
      status: patch.status ?? d.status,
      stage: patch.stage ?? d.stage,
      percent: patch.percent ?? d.percent,
      error: patch.error ?? "",
      ...(patch.result
        ? {
            videoUrl:
              String((patch.result as Record<string, unknown>).url || "") ||
              String((patch.result as Record<string, unknown>).video_path || ""),
          }
        : {}),
    });
    if (patch.status === "done" || patch.status === "error") {
      setBusy(false);
      if (pollRef.current) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    }
  };

  const attach = (jobId: string) => {
    unsubRef.current?.();
    unsubRef.current = subscribeCodeVideoJob(jobId, (job) => {
      setJob(job as Partial<CodeVideoJob>);
    });
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      const job = await getCodeVideoJob(jobId);
      if (job) setJob(job);
    }, 2000);
  };

  useEffect(() => () => {
    unsubRef.current?.();
    if (pollRef.current) window.clearInterval(pollRef.current);
  }, []);

  const onRender = async () => {
    setLocalError("");
    const parsed = parseCodeVideoInput(d.storyboardText || "", {
      outputName: d.outputName,
      qc: d.qc !== false,
    });
    if (!parsed.payload) {
      setLocalError(parsed.error || "输入不合法");
      return;
    }
    setBusy(true);
    updateNodeData(id, {
      status: "queued", stage: "queued", percent: 0, error: "", videoUrl: "",
    });
    const started = await startCodeVideoRender(parsed.payload);
    if (!started.ok || !started.job) {
      setBusy(false);
      setLocalError(started.error || "提交失败");
      updateNodeData(id, { status: "error", error: started.error || "提交失败" });
      return;
    }
    updateNodeData(id, { jobId: started.job.id, status: started.job.status });
    attach(started.job.id);
  };

  const onIngest = async () => {
    if (!d.videoUrl) return;
    setLocalError("");
    setIngesting(true);
    try {
      const res = await fetch(d.videoUrl);
      if (!res.ok) throw new Error(`下载产物失败：HTTP ${res.status}`);
      const blob = await res.blob();
      const prefs = await fetchPrefs();
      const msg = await sendBlobToEditor(blob, `${d.outputName || "code_video"}.mp4`, prefs, {
        title: d.title || "代码成片",
        node_id: id,
        kind: "video",
      });
      updateNodeData(id, { lastIngest: msg });
    } catch (e: any) {
      setLocalError(`入轨失败：${e?.message || e}`);
    } finally {
      setIngesting(false);
    }
  };

  const [sceneMsg, setSceneMsg] = useState("");
  const [sceneIssues, setSceneIssues] = useState<ValidationIssue[]>([]);
  const [previewUrl, setPreviewUrl] = useState("");
  const patchMode = looksLikeScenePatch(d.storyboardText || "");
  const sceneMode = !patchMode && looksLikeSceneSpec(d.storyboardText || "");
  const onLoadStageScene = () => {
    setSceneIssues([]);
    const res = requestStage3dSceneExport();
    if (!res.ok || !res.scene) { setSceneMsg(res.message); setLocalError(res.message); return; }
    updateNodeData(id, { storyboardText: JSON.stringify(res.scene, null, 2) });
    setLocalError("");
    setSceneMsg("已读取 3D 场景 v" + res.scene.meta.revision + "（" + res.scene.entities.length + " 实体）；可复制给大模型修改");
  };
  const onExportPatch = () => {
    setSceneIssues([]);
    const res = requestStage3dScenePatch();
    if (!res.ok || !res.patch) { setSceneMsg(res.message); setLocalError(res.message); return; }
    updateNodeData(id, { storyboardText: JSON.stringify(res.patch, null, 2) });
    setLocalError("");
    setSceneMsg(res.patch.ops.length
      ? `已导出增量 patch（${res.patch.ops.length} 项变更，基线 v${res.patch.baseRevision}）；可交给大模型只改差异`
      : "相对上次导入/应用基线无变化");
  };
  const onPreviewScene = () => {
    setSceneMsg("");
    setLocalError("");
    const res = requestStage3dScenePreview(320);
    if (!res.ok || !res.dataUrl) {
      setLocalError(res.errors.map((e) => e.message).slice(0, 3).join("；") || res.message);
      setSceneMsg(res.message);
      return;
    }
    setPreviewUrl(res.dataUrl);
    setSceneMsg("已抓取当前 3D 画面预览帧（只读，不改场景）");
  };

  const onApplyScene = () => {
    setSceneMsg("");
    setLocalError("");
    const text = d.storyboardText || "";
    if (looksLikeScenePatch(text)) {
      const parsed = parseScenePatchInput(text);
      if (!parsed.ok || !parsed.patch) {
        setSceneIssues(parsed.errors);
        setLocalError(parsed.errors.map((e) => e.message).slice(0, 3).join("；") || "patch 解析失败");
        return;
      }
      const res = requestStage3dSceneApply({ patch: parsed.patch, source: "code2video" });
      setSceneIssues(res.errors);
      if (!res.ok) { setLocalError(res.errors.map((e) => e.message).slice(0, 3).join("；") || res.message); return; }
      setSceneMsg((res.applied ? "增量 patch 已应用到 3D 导演台" : res.queued ? "3D 导演台未打开，patch 已排队等待应用" : "patch 已校验（dry_run）") + ` · ${parsed.patch.ops.length} 项变更`);
      return;
    }
    const parsed = parseSceneCodeInput(text, { source: "code2video" });
    if (!parsed.ok || !parsed.spec) {
      setSceneIssues(parsed.errors);
      setLocalError(parsed.errors.map((e) => e.message).slice(0, 3).join("；") || "SceneSpec 解析失败");
      return;
    }
    const res = requestStage3dSceneApply({ scene: parsed.spec, source: "code2video" });
    setSceneIssues(res.errors);
    if (!res.ok) { setLocalError(res.errors.map((e) => e.message).slice(0, 3).join("；") || res.message); return; }
    setSceneMsg((res.applied ? "已应用到 3D 导演台" : res.queued ? "3D 导演台未打开，已排队等待应用" : "已校验（dry_run）") + " · " + summarizeSceneForHuman(parsed.spec));
  };

  const status = d.status || "idle";
  const percent = Math.max(0, Math.min(100, Number(d.percent || 0)));
  const vbad = useVideoBad();
  return (
    <div className={`sg-node sg-code-video${selected ? " selected" : ""}`} onMouseDown={stop}>
      <NodeResizer minWidth={300} minHeight={260} isVisible={!!selected} />
      <Handle type="target" position={Position.Left} />
      <div className="head">
        <span>🧩 {d.title || "代码成片"}</span>
        <span className={`sg-cv-badge ${status}`}>{status}</span>
      </div>
      <div className="body nodrag">
        <textarea
          className="sg-cv-input"
          placeholder='分镜表/CodeVideoSpec JSON，或 SceneSpec v0.1（AI 场景代码）'
          value={d.storyboardText || ""}
          onChange={(e) => updateNodeData(id, { storyboardText: e.target.value })}
          spellCheck={false}
        />
        <div className="sg-cv-row">
          <input
            className="sg-cv-name"
            placeholder="输出名（可选）"
            value={d.outputName || ""}
            onChange={(e) => updateNodeData(id, { outputName: e.target.value })}
          />
          <label className="sg-cv-qc">
            <input
              type="checkbox"
              checked={d.qc !== false}
              onChange={(e) => updateNodeData(id, { qc: e.target.checked })}
            />
            QC
          </label>
        </div>
        <button
          type="button"
          className="sg-node-mini-btn primary"
          disabled={busy}
          onClick={() => void onRender()}
        >
          {busy ? "渲染中…" : "▶ 渲染成片"}
        </button>
        <div className="sg-cv-row">
          <button
            type="button"
            className="sg-node-mini-btn"
            onClick={() => void onApplyScene()}
            title="解析上方 SceneSpec / patch JSON 并应用到 3D 导演台（不执行 JS）"
          >
            🧭 应用到 3D 场景
          </button>
          <button
            type="button"
            className="sg-node-mini-btn"
            onClick={() => void onLoadStageScene()}
            title="把当前 3D 导演台场景读取为 SceneSpec JSON"
          >
            ↙ 读取 3D 场景
          </button>
        </div>
        <div className="sg-cv-row">
          <button
            type="button"
            className="sg-node-mini-btn"
            onClick={() => void onExportPatch()}
            title="导出相对上次导入/应用基线的增量 patch，避免整份场景重发"
          >
            ⤴ 导出增量 patch
          </button>
          <button
            type="button"
            className="sg-node-mini-btn"
            onClick={() => void onPreviewScene()}
            title="抓取当前 3D 导演台画面作为预览帧（只读，不改场景）"
          >
            🖼 预览 3D 画面
          </button>
        </div>
        {previewUrl ? <img className="sg-cv-preview" src={previewUrl} alt="3D 场景预览帧" /> : null}
        {patchMode ? <div className="sg-cv-empty">识别为增量 patch：只改差异，应用失败整包不落地。</div> : null}
        {sceneMode ? <div className="sg-cv-empty">识别为 SceneSpec 场景 JSON：先校验再应用；修改后也可读回用于给大模型。</div> : null}
        {sceneMsg ? <div className="sg-cv-empty">{sceneMsg}</div> : null}
        {sceneIssues.length ? <div className="sg-cv-error">{sceneIssues.slice(0, 3).map((e) => e.message).join("；")}</div> : null}
        {(status === "running" || status === "queued") && (
          <div className="sg-cv-progress">
            <div className="sg-cv-bar" style={{ width: `${percent}%` }} />
            <span>{d.stage || status} {percent}%</span>
          </div>
        )}
        {(localError || d.error) && (
          <div className="sg-cv-error">{localError || d.error}</div>
        )}
        {d.videoUrl ? (
          <>
            {/* 画布内核没带 H.264 ⇒ mp4 的 <video> 报 error.code=4，退回一帧图 + 说清原因 */}
            {vbad.bad ? (
              <VideoUnplayable />
            ) : (
              <video className="sg-cv-video" src={d.videoUrl} controls preload="metadata"
                     onError={vbad.onError} />
            )}
            <button
              type="button"
              className="sg-node-mini-btn"
              disabled={ingesting}
              onClick={() => void onIngest()}
            >
              {ingesting ? "入轨中…" : "→ 加入时间线"}
            </button>
          </>
        ) : (
          <div className="sg-cv-empty">尚未渲染 · 分镜/契约 → mp4（失败会显示 stage）</div>
        )}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
});

export default CodeVideoNode;
