# -*- coding: utf-8 -*-
"""编辑器预览轴与导入素材自动画幅 Mixin（从 editor_module.py 拆出，控制单文件规模）。"""
from __future__ import annotations

import logging

from app.core.sequence_format import SequenceFormat

logger = logging.getLogger("AI短剧编辑器.editor_module")


class EditorPreviewAxisMixin:

    def _probe_video_display_size(self, file_path):
        """探测视频真实显示尺寸（考虑旋转元数据），供首素材自动画幅使用。"""
        try:
            from app.modules.lego.video_processor import get_video_info
            info = get_video_info(file_path)
            if info is not None and int(info.width or 0) > 0 and int(info.height or 0) > 0:
                w, h = int(info.width), int(info.height)
                rotation = abs(int(round(float(getattr(info, "rotation", 0.0) or 0.0)))) % 180
                if rotation == 90:
                    w, h = h, w
                return (w, h)
        except Exception as e:
            logger.debug("ffprobe 探测视频尺寸失败: %s", e)
        try:
            import cv2
            cap = cv2.VideoCapture(file_path, cv2.CAP_FFMPEG)
            try:
                if cap.isOpened():
                    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                    if w > 0 and h > 0:
                        return (w, h)
            finally:
                cap.release()
        except Exception as e:
            logger.debug("OpenCV 探测视频尺寸失败: %s", e)
        return None

    def _adapt_sequence_format_to_video(self, file_path, *, force: bool = False) -> bool:
        """空工程首次导入视频：按素材真实宽高自动设置工程画幅。

        默认仅在尚无视频片段时生效；显式导入入口传 force=True，导入哪个
        视频就以该视频真实宽高为工程画幅，即使工程里已有旧片段。
        """
        clips = getattr(self, "_clips", None) or []
        if not force:
            for c in clips:
                if isinstance(c, dict) and str(c.get("type", "video") or "video").lower() != "audio":
                    return False
        size = self._probe_video_display_size(file_path)
        if not size:
            return False
        w, h = int(size[0]), int(size[1])
        if w <= 0 or h <= 0:
            return False
        old = getattr(self, "_sequence_format", None) or SequenceFormat.default()
        fit = old.fit_mode or "contain"
        sf = SequenceFormat.from_video_size(w, h, fit_mode=fit)
        self._sequence_format = sf
        self._apply_sequence_format_to_export_combos()
        self._refresh_preview_aspect_badge()
        logger.info(f"工程画幅自动匹配首个视频: {sf.width}x{sf.height} ({sf.aspect})")
        return True

    def _on_timeline_preview_hovered(self, position: float):
        """鼠标在时间线上悬停：节流预览对应帧，但不改正式播放头和音频。"""
        if getattr(self, "_timeline_playing", False) or getattr(
            self, "_preview_scrubbing", False
        ):
            return
        if not getattr(self, "_preview_hover_active", False):
            self._preview_hover_active = True
            pm = self._ensure_preview_manager()
            if pm is not None:
                self._preview_hover_quality_before = getattr(pm, "preview_quality", None)
                try:
                    pm.set_preview_quality("low")
                except Exception as e:
                    logger.debug("悬停预览降载失败: %s", e)
        self._preview_hover_pending = float(position)
        timer = getattr(self, "_preview_hover_timer", None)
        if timer is not None:
            if not timer.isActive():
                timer.start()
        else:
            self._flush_hover_preview()

    def _on_timeline_preview_hidden(self):
        """鼠标离开预览轴：恢复画质并重新展示正式播放头所在帧。"""
        self._preview_hover_pending = None
        timer = getattr(self, "_preview_hover_timer", None)
        if timer is not None:
            timer.stop()
        if not getattr(self, "_preview_hover_active", False):
            return
        self._preview_hover_active = False
        pm = getattr(self, "_preview_manager", None)
        quality = getattr(self, "_preview_hover_quality_before", None) or getattr(
            self, "_user_preview_quality", None
        )
        if pm is not None and quality and not getattr(self, "_timeline_playing", False):
            try:
                pm.set_preview_quality(quality)
            except Exception as e:
                logger.debug("恢复悬停预览画质失败: %s", e)
        self._preview_hover_quality_before = None
        if getattr(self, "_timeline_playing", False) or getattr(
            self, "_preview_scrubbing", False
        ):
            return
        try:
            self._render_scrub_preview_at(
                float(getattr(self, "_playhead_position", 0) or 0), sync_audio=False
            )
        except Exception as e:
            logger.debug("恢复播放头预览失败: %s", e)

    def _flush_hover_preview(self):
        """合并悬停预览请求；渲染忙时只保留最新 pending。"""
        if getattr(self, "_timeline_playing", False) or getattr(
            self, "_preview_scrubbing", False
        ) or not getattr(self, "_preview_hover_active", False):
            return
        pos = getattr(self, "_preview_hover_pending", None)
        if pos is None:
            return
        if getattr(self, "_preview_hover_busy", False):
            timer = getattr(self, "_preview_hover_timer", None)
            if timer is not None:
                timer.start()
            return
        self._preview_hover_pending = None
        self._preview_hover_busy = True
        try:
            self._render_hover_preview_at(float(pos))
        finally:
            self._preview_hover_busy = False
        if getattr(self, "_preview_hover_pending", None) is not None:
            timer = getattr(self, "_preview_hover_timer", None)
            if timer is not None:
                timer.start()

    def _render_hover_preview_at(self, position: float):
        """临时渲染悬停帧；保存并还原正式 playhead/选中片段/视频源等状态。"""
        saved_clip = getattr(self, "_current_clip", None)
        saved_playhead = float(getattr(self, "_playhead_position", 0) or 0)
        saved_time = getattr(self, "_current_time", 0.0)
        saved_source = getattr(self, "_video_source", None)
        saved_seg_key = getattr(self, "_preview_seg_key", None)
        self._preview_hovering = True
        try:
            self._render_timeline_frame(float(position), preview_only=True)
        finally:
            self._preview_hovering = False
            self._current_clip = saved_clip
            self._playhead_position = saved_playhead
            self._current_time = saved_time
            self._video_source = saved_source
            self._preview_seg_key = saved_seg_key
