/**
 * 模型能力表面板（E1/E2 · 2026-12-19）
 *
 * 只读：数据全部来自 `GET /host/model-capabilities` / `GET /host/model-route`。
 * 面板不下载权重、不触发生成、不替用户做最终路由。
 */
import { useCallback, useState } from "react";

import {
  availabilityLabel,
  constraintSummary,
  fetchModelCapabilities,
  groupModelsByCapability,
  modesLabel,
  summarizeSnapshot,
  verifiedLabel,
  violationsHeadline,
  wiredLabel,
  type ModelCapabilitiesSnapshot,
  type ModelCapabilityRecord,
} from "./modelCapabilities";
import { describeRouteResult, routeModelCandidates } from "./modelRouter";

function ModelGroup({
  title,
  records,
  labels,
}: {
  title: string;
  records: ModelCapabilityRecord[];
  labels: Record<string, string>;
}) {
  if (!records.length) return null;
  return (
    <div className="mcap__group">
      <div className="mcap__gtitle">
        {title} · {records.length}
      </div>
      {records.map((rec) => (
        <div className="mcap__row" key={rec.id} title={rec.id}>
          <div className="mcap__name">{rec.label || rec.raw_id || rec.id}</div>
          <div className="mcap__meta">
            <span className={`mcap__tag mcap__tag--${rec.runtime}`}>{availabilityLabel(rec)}</span>
            <span className={`mcap__wired${rec.availability?.wired === false ? " mcap__wired--off" : ""}`}>
              {wiredLabel(rec)}
            </span>
            <span>{verifiedLabel(rec)}</span>
            <span>{modesLabel(rec, labels)}</span>
            <span>{constraintSummary(rec)}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function ModelCapabilityPanel({ bias }: { bias: number }) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [snapshot, setSnapshot] = useState<ModelCapabilitiesSnapshot | null>(null);
  const [error, setError] = useState("");
  const [routing, setRouting] = useState(false);
  const [routeMsg, setRouteMsg] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    const res = await fetchModelCapabilities();
    if (res.ok) {
      setSnapshot(res.snapshot);
    } else {
      setSnapshot(null);
      setError(res.message);
    }
    setLoading(false);
  }, []);

  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next && !snapshot && !loading) void load();
  };

  const trial = async (mode: string, capability: "image" | "video") => {
    setRouting(true);
    setRouteMsg("");
    const res = await routeModelCandidates({
      mode,
      capability,
      requireInstalled: bias <= 24,
      limit: 5,
    });
    setRouteMsg(describeRouteResult(res));
    setRouting(false);
  };

  const groups = snapshot ? groupModelsByCapability(snapshot.models) : null;
  const hasUnwiredCloud = snapshot
    ? snapshot.models.some((m) => m.runtime === "cloud" && m.availability?.wired === false)
    : false;

  return (
    <div className="mcap">
      <button type="button" className="mcap__toggle" onClick={toggle} aria-expanded={open}>
        <span>{open ? "▾" : "▸"}</span>
        <span>模型能力表（只读）</span>
      </button>
      {open ? (
        <div className="mcap__body">
          {loading ? <div className="mcap__hint">读取中…</div> : null}
          {error ? <div className="mcap__err">{error}</div> : null}
          {snapshot && groups ? (
            <>
              <div className="mcap__head">
                <div className="mcap__summary">{summarizeSnapshot(snapshot)}</div>
                <button
                  type="button"
                  className="mcap__refresh"
                  disabled={loading}
                  onClick={() => void load()}
                  title="重新读取后端注册表（只读，不下载）"
                >
                  刷新
                </button>
              </div>
              <div className={snapshot.violations.length ? "mcap__err" : "mcap__hint"}>
                {violationsHeadline(snapshot)}
              </div>
              {hasUnwiredCloud ? (
                <div className="mcap__hint">
                  标「未接线」的云端渠道在当前仓库没有客户端模块，执行时会跳过，不会假成功。
                </div>
              ) : null}
              <div className="mcap__actions">
                <button
                  type="button"
                  className="mcap__btn"
                  disabled={routing}
                  onClick={() => void trial("i2v", "video")}
                  title="按注册表筛选支持图生视频的候选，不触发生成"
                >
                  {routing ? "试算中…" : "试算图生视频"}
                </button>
                <button
                  type="button"
                  className="mcap__btn"
                  disabled={routing}
                  onClick={() => void trial("t2i", "image")}
                  title="按注册表筛选支持文生图的候选，不触发生成"
                >
                  {routing ? "试算中…" : "试算文生图"}
                </button>
              </div>
              <div className="mcap__hint">
                {bias <= 24 ? "本地优先：试算只看已下载的本地权重" : "混合/云端：试算保留未下载候选"}
                ；最终选谁仍由执行规划器决定
              </div>
              {routeMsg ? <div className="mcap__route">{routeMsg}</div> : null}
              <ModelGroup title="视频" records={groups.video} labels={snapshot.mode_labels} />
              <ModelGroup title="图像" records={groups.image} labels={snapshot.mode_labels} />
              <ModelGroup title="其它" records={groups.other} labels={snapshot.mode_labels} />
            </>
          ) : null}
        </div>
      ) : null}
      <style>{CSS}</style>
    </div>
  );
}

const CSS = [
  ".mcap { margin-top: 2px; }",
  ".mcap__toggle { display: flex; gap: 6px; align-items: center; width: 100%; padding: 4px 6px; border-radius: 7px; border: 1px solid #2a3342; background: #172033; color: #d6dde8; cursor: pointer; font-size: 11px; }",
  ".mcap__body { margin-top: 6px; padding: 8px; border-radius: 8px; border: 1px solid #2a3342; background: rgba(10,15,22,.6); display: flex; flex-direction: column; gap: 6px; max-height: 320px; overflow: auto; }",
  ".mcap__summary { font-size: 11px; color: #9fb0c6; line-height: 1.5; }",
  ".mcap__head { display: flex; align-items: flex-start; gap: 6px; }",
  ".mcap__refresh { flex: none; padding: 2px 6px; border-radius: 6px; border: 1px solid #2a3342; background: #1b2636; color: #cbd5e1; cursor: pointer; font-size: 10px; }",
  ".mcap__refresh:disabled { opacity: .55; cursor: default; }",
  ".mcap__hint { font-size: 10px; color: #7f8fa6; line-height: 1.5; }",
  ".mcap__err { font-size: 10px; color: #fca5a5; line-height: 1.5; }",
  ".mcap__actions { display: flex; gap: 6px; }",
  ".mcap__btn { flex: 1; padding: 4px 6px; border-radius: 6px; border: 1px solid #2a3342; background: #1b2636; color: #d6dde8; cursor: pointer; font-size: 10px; }",
  ".mcap__btn:disabled { opacity: .55; cursor: default; }",
  ".mcap__route { font-size: 10px; color: #93c5fd; line-height: 1.5; }",
  ".mcap__group { display: flex; flex-direction: column; gap: 4px; }",
  ".mcap__gtitle { font-size: 10px; color: #8b9bb0; text-transform: uppercase; letter-spacing: .04em; }",
  ".mcap__row { padding: 4px 6px; border-radius: 6px; background: rgba(30,41,59,.55); }",
  ".mcap__name { font-size: 11px; color: #e2e8f0; }",
  ".mcap__meta { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; font-size: 9px; color: #94a3b8; }",
  ".mcap__tag { padding: 0 4px; border-radius: 999px; border: 1px solid #334155; }",
  ".mcap__tag--local { color: #86efac; border-color: #14532d; }",
  ".mcap__tag--cloud { color: #93c5fd; border-color: #1e3a8a; }",
  ".mcap__wired { color: #9fb0c6; }",
  ".mcap__wired--off { color: #fca5a5; }",
  "html[data-theme='light'] .mcap__toggle, html[data-theme='light'] .mcap__btn { border-color: #cdd5e3; background: #f6f7fb; color: #172033; }",
  "html[data-theme='light'] .mcap__refresh { border-color: #cdd5e3; background: #ffffff; color: #172033; }",
  "html[data-theme='light'] .mcap__body { border-color: #cdd5e3; background: #ffffff; }",
  "html[data-theme='light'] .mcap__summary { color: #3f4a5c; }",
  "html[data-theme='light'] .mcap__hint, html[data-theme='light'] .mcap__meta { color: #6b7790; }",
  "html[data-theme='light'] .mcap__row { background: #f1f4f9; }",
  "html[data-theme='light'] .mcap__name { color: #172033; }",
].join("\n");
