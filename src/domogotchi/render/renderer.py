"""Production rendering engine shared by hardware and the simulator."""

from __future__ import annotations

from typing import Optional

from PIL import Image

from domogotchi.config.model import Config
from domogotchi.render.canvas import Canvas
from domogotchi.render.context import RenderContext
from domogotchi.render.font import DEFAULT_FONT
from domogotchi.render.icons import draw_battery, draw_icon, draw_wifi, icon_size
from domogotchi.render.layout import Rect
from domogotchi.render.props import draw_prop

MODES = ("pet", "dashboard", "notification", "night", "offline")


class Renderer:
    def __init__(self, config: Config):
        self.config = config
        self.width = config.display.effective_width
        self.height = config.display.effective_height

    def render(self, context: RenderContext) -> Image.Image:
        """Render one exact frame as a Pillow 1-bit image."""
        canvas = Canvas(self.width, self.height)
        mode = context.mode if context.mode in MODES else "pet"
        draw = {
            "pet": self._pet,
            "dashboard": self._dashboard,
            "notification": self._notification,
            "night": self._night,
            "offline": self._offline,
        }[mode]
        draw(canvas, context)
        return canvas.image

    # ------------------------------------------------------------------
    # Layout primitives
    # ------------------------------------------------------------------

    def _scale(self) -> int:
        return max(1, min(self.width // 250, self.height // 122))

    def _margin(self) -> int:
        return max(2, min(6, self.width // 50, self.height // 30))

    def _chrome(self, canvas: Canvas, context: RenderContext, *, left: str | None = None) -> Rect:
        margin = self._margin()
        scale = self._scale()
        header_height = DEFAULT_FONT.height * scale
        header = Rect(margin, margin, max(0, self.width - margin * 2), header_height)
        if not header.empty:
            title = (left or context.device_name).upper()
            canvas.text(
                DEFAULT_FONT.truncate(title, header.w // 2, scale),
                header.x,
                header.y,
                scale=scale,
            )
            if self.config.display.show_clock:
                timestamp = context.now.strftime("%H:%M")
                canvas.text(timestamp, header.right, header.y, scale=scale, anchor="right")
            rule_y = min(self.height - 1, header.bottom + max(1, scale // 2))
            canvas.hline(margin, rule_y, self.width - margin * 2, dash=3 * scale)
        footer_height = DEFAULT_FONT.height * scale
        footer = Rect(
            margin,
            max(0, self.height - margin - footer_height),
            max(0, self.width - margin * 2),
            footer_height,
        )
        content_top = margin + header_height + 2 * scale + 1
        content_bottom = footer.y - 2 * scale
        content = Rect(
            margin,
            content_top,
            max(0, self.width - margin * 2),
            max(0, content_bottom - content_top),
        )
        return content

    def _footer(
        self,
        canvas: Canvas,
        context: RenderContext,
        rect: Rect,
        *,
        show_metrics: bool = True,
    ) -> None:
        if rect.empty:
            return
        scale = self._scale()
        if show_metrics:
            self._metrics_line(canvas, context, rect)
        else:
            scene = context.scene.upper()
            canvas.text(
                DEFAULT_FONT.truncate(scene, rect.w, scale),
                rect.x,
                rect.y,
                scale=scale,
            )
            health = f"{context.health.display_score}"
            label = self._label(context, "health")
            self._right_text(canvas, rect, f"{label} {health}", scale)

    def _metrics_line(self, canvas: Canvas, context: RenderContext, rect: Rect) -> None:
        scale = self._scale()
        x = rect.x
        gap = 4 * scale
        icon_gap = 1 * scale
        metrics = [
            ("temperature", self._temperature_text(context)),
            ("humidity", self._humidity_text(context)),
            ("co2", self._co2_text(context)),
        ]
        for icon, value in metrics:
            if value is None:
                continue
            width = icon_size(icon, scale)[0] + icon_gap + DEFAULT_FONT.measure(value, scale)
            if x + width > rect.right - 40 * scale:
                break
            draw_icon(canvas, icon, x, rect.y, scale=scale)
            canvas.text(value, x + icon_size(icon, scale)[0] + icon_gap, rect.y, scale=scale)
            x += width + gap
        if self.config.display.show_weather:
            weather = self._weather_text(context)
            if weather and x + DEFAULT_FONT.measure(weather, scale) < rect.right - 30 * scale:
                canvas.text(weather, x, rect.y, scale=scale)

        # Right side: health, Wi-Fi and battery.  Values are aligned from the
        # right edge so the footer stays balanced at every resolution.
        right_items: list[tuple[str, str, str]] = []
        health_text = context.health.display_score
        right_items.append(("heart", health_text, "right"))
        if context.telemetry.battery_percent is not None:
            right_items.append(("battery", f"{context.telemetry.battery_percent}%", "right"))
        elif context.telemetry.charging:
            right_items.append(("battery", "", "right"))
        right_x = rect.right
        for icon, value, _ in reversed(right_items):
            icon_width = icon_size(icon, scale)[0]
            value_width = DEFAULT_FONT.measure(value, scale) if value else 0
            item_width = icon_width + (icon_gap + value_width if value else 0)
            right_x -= item_width
            if right_x < x - gap:
                break
            if icon == "battery":
                draw_battery(
                    canvas, right_x, rect.y, context.telemetry.battery_percent, scale=scale
                )
            else:
                draw_icon(canvas, icon, right_x, rect.y, scale=scale)
            if value:
                canvas.text(
                    value,
                    right_x + icon_width + icon_gap,
                    rect.y,
                    scale=scale,
                )
            right_x -= gap
        if context.telemetry.wifi_rssi is not None and right_x - 9 * scale > x:
            draw_wifi(
                canvas,
                right_x - 7 * scale,
                rect.y + max(0, scale),
                context.telemetry.wifi_rssi,
                scale=scale,
            )

    def _right_text(self, canvas: Canvas, rect: Rect, text: str, scale: int) -> None:
        if not text:
            return
        canvas.text(
            DEFAULT_FONT.truncate(text, rect.w, scale),
            rect.right,
            rect.y,
            scale=scale,
            anchor="right",
        )

    def _label(self, context: RenderContext, key: str) -> str:
        return context.translator.ui(key, default=key.upper())

    # ------------------------------------------------------------------
    # Modes
    # ------------------------------------------------------------------

    def _pet(self, canvas: Canvas, context: RenderContext) -> None:
        content = self._chrome(canvas, context)
        if content.empty:
            return
        scale = self._scale()
        creature_area, message_area = content.split_v((70, 30), gap=2 * scale)
        creature_box = creature_area.inset(max(1, scale), max(1, scale))
        self._draw_creature(canvas, context, creature_box, scale)
        message = context.emotion.message
        if message:
            canvas.text_block(
                message,
                message_area,
                scale=scale,
                align="center",
                valign="middle",
                max_lines=2,
            )
        footer = Rect(
            self._margin(),
            max(0, self.height - self._margin() - DEFAULT_FONT.height * scale),
            self.width - self._margin() * 2,
            DEFAULT_FONT.height * scale,
        )
        self._footer(canvas, context, footer)

    def _dashboard(self, canvas: Canvas, context: RenderContext) -> None:
        content = self._chrome(canvas, context)
        if content.empty:
            return
        scale = self._scale()
        gap = 4 * scale
        left, right = content.split_h((34, 66), gap=gap)
        creature_area, message_area = left.split_v((64, 36), gap=scale)
        self._draw_creature(canvas, context, creature_area, scale)
        message = context.emotion.message
        if message:
            canvas.text_block(
                message,
                message_area,
                scale=scale,
                align="left",
                valign="middle",
                max_lines=2,
            )
        metrics = [
            (self._label(context, "temperature"), self._temperature_text(context)),
            (self._label(context, "humidity"), self._humidity_text(context)),
            (self._label(context, "co2"), self._co2_text(context)),
            (self._label(context, "health"), context.health.display_score),
            (self._label(context, "activity"), self._activity_text(context)),
        ]
        rows = right.split_v(tuple(1 for _ in metrics), gap=scale)
        for (label, value), row in zip(metrics, rows):
            label_width = max(1, int(row.w * 0.44))
            label_rect = Rect(row.x, row.y, label_width, row.h)
            value_rect = Rect(row.x + label_width, row.y, row.w - label_width, row.h)
            canvas.text(
                DEFAULT_FONT.truncate(label, label_rect.w, scale),
                label_rect.x,
                label_rect.y,
                scale=scale,
            )
            canvas.text(
                DEFAULT_FONT.truncate(value or "--", value_rect.w, scale),
                value_rect.right,
                value_rect.y,
                scale=scale,
                anchor="right",
            )
        footer = Rect(
            self._margin(),
            max(0, self.height - self._margin() - DEFAULT_FONT.height * scale),
            self.width - self._margin() * 2,
            DEFAULT_FONT.height * scale,
        )
        self._footer(canvas, context, footer, show_metrics=False)
        self._right_text(
            canvas,
            footer,
            f"{self._label(context, 'now')} {self._age_text(context)}",
            scale,
        )

    def _notification(self, canvas: Canvas, context: RenderContext) -> None:
        content = self._chrome(
            canvas,
            context,
            left=self._label(context, "notification"),
        )
        if content.empty:
            return
        scale = self._scale()
        gap = 4 * scale
        left, right = content.split_h((32, 68), gap=gap)
        self._draw_creature(canvas, context, left, scale)
        notification = context.notification
        severity = notification.severity.value if notification else "info"
        severity_text = context.translator.severity_label(severity)
        icon = "warning" if severity != "info" else "co2"
        icon_width = draw_icon(canvas, icon, right.x, right.y, scale=scale)
        canvas.text(
            severity_text,
            right.x + icon_width + 2 * scale,
            right.y,
            scale=scale,
        )
        title = notification.title if notification else context.emotion.emotion.value.title()
        message = (
            notification.message
            if notification and notification.message
            else context.emotion.message
        )
        title_y = right.y + DEFAULT_FONT.height * scale + scale
        available = Rect(right.x, title_y, right.w, max(0, right.bottom - title_y))
        title_scale = 2 * scale
        title_lines = DEFAULT_FONT.wrap(title, available.w, title_scale, max_lines=2)
        title_height = len(title_lines) * DEFAULT_FONT.line_height(title_scale, 1)
        # If a large title leaves too little room for the message, fall back to
        # the small bitmap size; never clip the message entirely.
        if title_height > available.h * 0.55:
            title_scale = scale
            title_lines = DEFAULT_FONT.wrap(title, available.w, title_scale, max_lines=2)
            title_height = len(title_lines) * DEFAULT_FONT.line_height(title_scale, 1)
        canvas.text_block(
            title,
            Rect(available.x, available.y, available.w, title_height),
            scale=title_scale,
            align="left",
            valign="top",
            max_lines=2,
            line_gap=1,
        )
        message_rect = Rect(
            available.x,
            available.y + title_height + scale,
            available.w,
            max(0, available.bottom - available.y - title_height - scale),
        )
        max_lines = max(1, message_rect.h // DEFAULT_FONT.line_height(scale, 2))
        canvas.text_block(
            message,
            message_rect,
            scale=scale,
            align="left",
            valign="top",
            max_lines=min(4, max_lines),
        )
        footer = Rect(
            self._margin(),
            max(0, self.height - self._margin() - DEFAULT_FONT.height * scale),
            self.width - self._margin() * 2,
            DEFAULT_FONT.height * scale,
        )
        if footer.h > 0:
            ack = (
                self._label(context, "acknowledged")
                if notification and notification.acknowledged
                else ""
            )
            hint = "ACK" if notification and not notification.acknowledged else ack
            if hint:
                canvas.text(hint, footer.x, footer.y, scale=scale)
            expiry = ""
            if notification and notification.expires_at:
                expiry = notification.expires_at.astimezone(context.now.tzinfo).strftime("%H:%M")
            canvas.text(expiry, footer.right, footer.y, scale=scale, anchor="right")

    def _night(self, canvas: Canvas, context: RenderContext) -> None:
        margin = self._margin()
        scale = self._scale()
        top = Rect(margin, margin, self.width - margin * 2, DEFAULT_FONT.height * 3 * scale + scale)
        if self.config.display.show_clock:
            canvas.text(
                context.now.strftime("%H:%M"),
                top.center[0],
                top.y + scale,
                scale=3 * scale,
                anchor="center",
            )
        canvas.hline(margin, top.bottom + scale, self.width - margin * 2, dash=3 * scale)
        body = Rect(
            margin,
            top.bottom + 2 * scale,
            self.width - margin * 2,
            max(0, self.height - top.bottom - margin - DEFAULT_FONT.height * scale - 2 * scale),
        )
        self._draw_creature(canvas, context, body, scale)
        footer = Rect(
            margin,
            max(0, self.height - margin - DEFAULT_FONT.height * scale),
            self.width - margin * 2,
            DEFAULT_FONT.height * scale,
        )
        if context.telemetry.battery_percent is not None:
            draw_battery(
                canvas,
                footer.right - 7 * scale,
                footer.y,
                context.telemetry.battery_percent,
                scale=scale,
            )
        if context.sleep_mode:
            canvas.text("z z z", footer.x, footer.y, scale=scale)

    def _offline(self, canvas: Canvas, context: RenderContext) -> None:
        content = self._chrome(canvas, context, left=self._label(context, "offline"))
        if content.empty:
            return
        scale = self._scale()
        left, right = content.split_h((40, 60), gap=4 * scale)
        self._draw_creature(canvas, context, left, scale)
        canvas.text(
            self._label(context, "offline"),
            right.x,
            right.y,
            scale=2 * scale,
        )
        if not context.mqtt_connected:
            status = self._label(context, "disconnected")
        elif context.home_data_age is None or context.home_data_age > self.config.mqtt.stale_after:
            status = self._label(context, "waiting")
        else:
            status = self._label(context, "connected")
        status_y = right.y + DEFAULT_FONT.height * 2 * scale + scale
        canvas.text(status, right.x, status_y, scale=scale)
        last_seen = self._last_seen_text(context)
        canvas.text_block(
            f"{self._label(context, 'last_seen')} {last_seen}",
            Rect(right.x, status_y + DEFAULT_FONT.line_height(scale, 1), right.w, right.h),
            scale=scale,
            align="left",
            valign="top",
            max_lines=2,
        )

    # ------------------------------------------------------------------
    # Shared drawing helpers
    # ------------------------------------------------------------------

    def _draw_creature(
        self, canvas: Canvas, context: RenderContext, rect: Rect, scale: int
    ) -> None:
        if rect.empty:
            return
        inner = rect.inset(max(1, scale), max(1, scale))
        context.character.render(canvas, inner, context.emotion.emotion)
        prop = (
            context.notification.prop
            if context.notification and context.notification.prop
            else None
        )
        if prop is None:
            prop = context.emotion.props[0] if context.emotion.props else context.emotion.spec.prop
        draw_prop(canvas, inner, prop, scale=scale)

    def _temperature_text(self, context: RenderContext) -> Optional[str]:
        reading = context.home.reading("temperature")
        value = reading.numeric
        if value is None:
            return None
        return f"{value:.0f}°"

    def _humidity_text(self, context: RenderContext) -> Optional[str]:
        reading = context.home.reading("humidity")
        value = reading.numeric
        if value is None:
            return None
        return f"{value:.0f}%"

    def _co2_text(self, context: RenderContext) -> Optional[str]:
        reading = context.home.reading("co2")
        value = reading.numeric
        if value is None:
            return None
        return f"{value:.0f}"

    def _weather_text(self, context: RenderContext) -> Optional[str]:
        temperature = context.home.numeric("weather_temperature")
        condition = context.home.reading("weather").text
        if temperature is not None:
            return f"{temperature:.0f}°"
        if condition:
            return str(condition).upper()[:6]
        return None

    def _activity_text(self, context: RenderContext) -> str:
        activities = context.home.activities
        tasks = context.home.tasks
        for key in ("vacuum", "washing_machine", "dishwasher"):
            value = activities.get(key) or tasks.get(key)
            if value:
                return str(value).upper().replace("_", " ")[:12]
        if context.scene:
            return context.scene.upper().replace("_", " ")[:12]
        return "--"

    def _age_text(self, context: RenderContext) -> str:
        if context.home_data_age is None:
            return "--"
        seconds = int(context.home_data_age)
        if seconds < 60:
            return f"{seconds}s"
        if seconds < 3600:
            return f"{seconds // 60}m"
        return f"{seconds // 3600}h"

    def _last_seen_text(self, context: RenderContext) -> str:
        moment = context.last_home_update
        if moment is None:
            return self._label(context, "unknown")
        local = moment.astimezone(context.now.tzinfo)
        return local.strftime("%d/%m %H:%M")
