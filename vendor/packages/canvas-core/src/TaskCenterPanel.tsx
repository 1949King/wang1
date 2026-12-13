/**
 * 任务中心浮动面板（2026-12-13，§40.44 X4 收尾）。
 *
 * 只做一件事：把 `listGenerationJobs()` 的结果列出来 —— 谁在跑、谁在排队、排第几、能不能取消。
 * 挂载点选在 App.tsx 的兄弟位置（CanvasShell 是冻结区，不能往里塞）。
 */
import { useCallback, useEffect, useState } from "react";

import { cancelGeneration, listGenerationJobs, type GenJob } from "./generationQueue";
import {
  KIND_LABEL,
  STATUS_TEXT,
  canCancel,
  elapsedText,
  progressText,
  sortJobs,
  summarize,
} from "./taskCenter";
import "./taskCenter.css";

const POLL_MS = 2000;

export function TaskCenterPanel() {
  const [open, setOpen] = useState(false);
  const [jobs, setJobs] = useState<GenJob[]>([]);
  const [err, setErr] = useState("");
  const [busyId, setBusyId] = useState("");

  const refresh = useCallback(async () => {
    try {
      const { jobs: list } = await listGenerationJobs(30);
      setJobs(sortJobs(list || []));
      setErr("");
    } catch (e) {
      // 后端没起来时不要假装有任务：如实显示错误
      setErr(String((e as Error)?.message || e));
    }
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    void refresh();
    const t = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(t);
  }, [open, refresh]);

  const sum = summarize(jobs);

  const onCancel = async (job: GenJob) => {
    setBusyId(job.job_id);
    try {
      await cancelGeneration(job.job_id);
    } finally {
      setBusyId("");
      void refresh();
    }
  };

  return (
    <>
      <button
        type="button"
        className={`sg-task-fab${open ? " on" : ""}`}
        title="任务中心：查看生成队列（谁在跑、谁在排队）"
        onClick={() => setOpen((v) => !v)}
      >
        <span aria-hidden>▤</span>
        {sum.running + sum.queued > 0 ? <span className="sg-task-badge">{sum.running + sum.queued}</span> : null}
      </button>

      {open ? (
        <div className="sg-task-panel" role="dialog" aria-label="任务中心">
          <div className="sg-task-head">
            <b>任务中心</b>
            <span className="sg-task-meta">
              {sum.running} 在跑 · {sum.queued} 排队
              {sum.nextLabel ? ` · 下一个：${sum.nextLabel}` : ""}
            </span>
            <button type="button" onClick={() => void refresh()}>刷新</button>
            <button type="button" onClick={() => setOpen(false)}>关闭</button>
          </div>

          {sum.kinds.length ? (
            <div className="sg-task-kinds">
              {sum.kinds.map((k) => (
                <span key={k.kind} className="sg-task-kind">
                  {KIND_LABEL[k.kind] || k.kind} {k.running}跑/{k.queued}等
                </span>
              ))}
            </div>
          ) : null}

          {err ? <div className="sg-task-err">读取队列失败：{err}</div> : null}

          <div className="sg-task-list">
            {jobs.length === 0 && !err ? <div className="sg-task-empty">没有任务</div> : null}
            {jobs.map((j) => {
              const pr = Number((j as unknown as { priority?: number }).priority ?? 0);
              const prog = progressText(j.progress);
              const el = elapsedText(j.elapsed_ms);
              return (
                <div key={j.job_id} className={`sg-task-row st-${j.status}`}>
                  <span className={`sg-task-status st-${j.status}`}>{STATUS_TEXT[j.status] || j.status}</span>
                  <span className="sg-task-label" title={j.label}>{j.label || j.job_id}</span>
                  <span className="sg-task-kind-tag">{KIND_LABEL[j.kind] || j.kind}</span>
                  {pr !== 0 ? <span className="sg-task-prio">P{pr}</span> : null}
                  <span className="sg-task-stage">{j.stage_label || j.stage}</span>
                  {prog ? <span className="sg-task-prog">{prog}</span> : null}
                  {el ? <span className="sg-task-elapsed">{el}</span> : null}
                  {j.max_attempts > 1 ? (
                    <span className="sg-task-attempts">{j.attempts}/{j.max_attempts}</span>
                  ) : null}
                  {canCancel(j) ? (
                    <button
                      type="button"
                      className="sg-task-cancel"
                      disabled={busyId === j.job_id}
                      onClick={() => void onCancel(j)}
                    >
                      {busyId === j.job_id ? "…" : "取消"}
                    </button>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
    </>
  );
}