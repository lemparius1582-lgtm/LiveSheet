# -*- coding: utf-8 -*-
"""
Прототип "Живой лист" (M1–M5, с патчами M4, M5 и классификатора).
Рисуем пальцем/мышью -> отпускаем -> линия сглаживается ~180 мс ->
форма оживает -> петляет -> уползает в случайный угол -> касание будит.
Отказ: линия гаснет ~300 мс.
Без звука/голоса (хуки помечены TODO).
"""
import math
import random

from kivy.config import Config
Config.set('input', 'mouse', 'mouse,disable_multitouch')

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, Ellipse, Rectangle
from kivy.uix.widget import Widget

# --- настройки ---------------------------------------------------------
LINE_COLOR = (0.85, 0.55, 0.35, 1)      # тёплый нейтральный
BG_COLOR = (1, 1, 1, 1)                  # белый
LINE_WIDTH = 6
ALIVE_SECONDS = 4.0                      # сколько живёт до уползания
CORNER_RADIUS = 60                       # зона угла
SPEED = 160.0                            # px/сек
WIGGLE = 40.0                            # амплитуда петляния
MIN_POINTS = 6                           # слишком короткое — не форма
SETTLE_TIME = 0.18                       # длительность анимации сглаживания, сек
SMOOTH_ITERS = 3                         # итераций сглаживания для отрисовки
FADE_TIME = 0.30                         # длительность затухания отказа, сек


class Sfx:
    """Заглушка звука. Потом тело методов заменим на реальное
    воспроизведение сэмплов; интерфейс не изменится."""
    def wake(self):
        print("[SFX] wake")          # TODO: «вау» при пробуждении в углу

    def born(self, kind):
        print(f"[SFX] born: {kind}") # TODO: «Я <kind>» при оживлении

    def dissolve(self):
        print("[SFX] dissolve")      # TODO: случайный из 10–15 при вытеснении

    def reject(self):
        print("[SFX] reject")        # TODO: «Что-то не получается…» + «Попробуй ещё раз»


SFX = Sfx()


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _corners(pts, angle_thresh=0.9):
    """Грубый счёт «углов» по резким поворотам.
    angle_thresh в радианах: ~0.9 рад ≈ 51°, ловит мягкие углы."""
    n = 0
    step = max(1, len(pts) // 60)   # мельче шаг, точнее
    for i in range(step, len(pts) - step, step):
        ax, ay = pts[i][0] - pts[i - step][0], pts[i][1] - pts[i - step][1]
        bx, by = pts[i + step][0] - pts[i][0], pts[i + step][1] - pts[i][1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if la < 1e-3 or lb < 1e-3:
            continue
        cosv = (ax * bx + ay * by) / (la * lb)
        cosv = max(-1.0, min(1.0, cosv))
        if math.acos(cosv) > angle_thresh:
            n += 1
    return n


def classify(pts):
    """Мягкая эвристика: сначала углы, потом aspect.
    Возвращает (kind, confidence) или (None, 0)."""
    if len(pts) < MIN_POINTS:
        return None, 0.0
    x0, y0, x1, y1 = bbox(pts)
    w, h = x1 - x0, y1 - y0
    if w < 20 or h < 20:
        return None, 0.0
    closed = dist(pts[0], pts[-1]) < 0.25 * max(w, h)
    aspect = w / h if h else 9
    corners = _corners(pts)

    if closed:
        # 1) много углов — звезда/многоугольник
        if corners >= 5:
            return "star", 0.7
        # 2) четыре угла — квадрат (хвостик игнорируем, Б)
        if corners >= 3:
            if 0.7 < aspect < 1.4:
                return "square", 0.75
            # вытянутый четырёхугольник — тоже квадрат, просто «прямоугольник»
            return "square", 0.6
        # 3) три угла — треугольник
        if corners == 2:
            return "triangle", 0.7
        # 4) углов мало — круг/овал
        if 0.75 < aspect < 1.35:
            return "ball", 0.9
        if 0.4 < aspect <= 0.75:
            return "oval", 0.7
        # вытянутый замкнутый — овал
        return "oval", 0.6

    # не замкнуто — червяк/кривая
    if w > 60:
        return "worm", 0.8
    return None, 0.0


def centroid(pts):
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def smooth(pts, iters=SMOOTH_ITERS):
    """Лёгкое сглаживание: усреднение точки с соседями.
    Концы не двигаем, чтобы линия не 'съезжала'."""
    if len(pts) < 3:
        return list(pts)
    cur = list(pts)
    for _ in range(iters):
        nxt = [cur[0]]
        for i in range(1, len(cur) - 1):
            x = (cur[i - 1][0] + 2 * cur[i][0] + cur[i + 1][0]) / 4
            y = (cur[i - 1][1] + 2 * cur[i][1] + cur[i + 1][1]) / 4
            nxt.append((x, y))
        nxt.append(cur[-1])
        cur = nxt
    return cur


class Shape:
    def __init__(self, points, kind, conf):
        self.kind = kind
        self.conf = conf
        self.cx, self.cy = centroid(points)
        self.local = [(x - self.cx, y - self.cy) for x, y in points]
        self.state = "alive"
        self.t = 0.0
        self.vx = random.choice([-1, 1]) * SPEED * 0.6
        self.vy = random.choice([-1, 1]) * SPEED * 0.6
        self.phase = random.random() * math.tau
        self.corner = None

    def update(self, dt, bounds):
        self.t += dt
        if self.state == "alive":
            self.phase += dt * 3.0
            self.cx += self.vx * dt
            self.cy += self.vy * dt
            if self.cx < 40 or self.cx > bounds[0] - 40:
                self.vx *= -1
            if self.cy < 40 or self.cy > bounds[1] - 40:
                self.vy *= -1
            if self.t > ALIVE_SECONDS:
                self.state = "leaving"
                self._pick_corner(bounds)
        elif self.state == "leaving":
            self._steer_to_corner(dt)
        elif self.state == "corner":
            self.phase += dt * 2.0

    def _pick_corner(self, bounds):
        w, h = bounds
        self.corner = random.choice([
            (CORNER_RADIUS, CORNER_RADIUS),
            (w - CORNER_RADIUS, CORNER_RADIUS),
            (CORNER_RADIUS, h - CORNER_RADIUS),
            (w - CORNER_RADIUS, h - CORNER_RADIUS),
        ])

    def _steer_to_corner(self, dt):
        tx, ty = self.corner
        dx, dy = tx - self.cx, ty - self.cy
        d = math.hypot(dx, dy)
        if d < 8:
            self.cx, self.cy = tx, ty
            self.state = "corner"
            return
        self.cx += (dx / d) * SPEED * dt
        self.cy += (dy / d) * SPEED * dt

    def draw(self):
        pts = []
        wob = math.sin(self.phase) * (WIGGLE if self.kind == "worm" else 4)
        for lx, ly in self.local:
            pts += [self.cx + lx + wob, self.cy + ly + wob * 0.5]
        return pts


class Settling:
    """Линия в процессе сглаживания. Хранит сырые точки (для классификации)
    и сглаженные (для отрисовки)."""
    def __init__(self, raw):
        self.raw = list(raw)
        self.smooth = smooth(raw)
        self.t = 0.0
        self.done = False

    def update(self, dt):
        self.t += dt
        if self.t >= SETTLE_TIME:
            self.done = True

    def draw_points(self):
        """Интерполяция сырые -> сглаженные по прогрессу."""
        if self.done or self.t >= SETTLE_TIME:
            return self.smooth
        k = self.t / SETTLE_TIME
        out = []
        n = min(len(self.raw), len(self.smooth))
        for i in range(n):
            rx, ry = self.raw[i]
            sx, sy = self.smooth[i]
            out += [rx + (sx - rx) * k, ry + (sy - ry) * k]
        return out

    def finish_now(self):
        self.t = SETTLE_TIME
        self.done = True


class Fading:
    """Линия, которая гаснет после отказа. Хранит точки и прогресс."""
    def __init__(self, pts):
        self.pts = list(pts)
        self.t = 0.0

    def update(self, dt):
        self.t += dt

    def done(self):
        return self.t >= FADE_TIME

    def alpha(self):
        k = min(1.0, self.t / FADE_TIME)
        return 1.0 - k          # 1 -> 0


class Canvas(Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.strokes = []
        self.shapes = []
        self.current = []
        self.settling = []      # линии в процессе сглаживания
        self.fading = []        # гаснущие линии отказа
        self.drawing = False
        self._active_touch = None
        self._bind()
        Clock.schedule_interval(self._tick, 1 / 60)

    def _bind(self):
        Window.bind(on_touch_down=self.on_down,
                    on_touch_move=self.on_move,
                    on_touch_up=self.on_up)

    @staticmethod
    def _is_left_or_touch(touch):
        return touch.button in (None, 'left')

    def on_down(self, win, touch):
        if not self._is_left_or_touch(touch):
            return False
        if self.drawing:
            return False

        # новое касание: все незавершённые сглаживания — доводим мгновенно
        if self.settling:
            for st in self.settling:
                st.finish_now()
                self._finalize(st)
            self.settling.clear()

        if not self.collide_point(*touch.pos):
            return False

        # 1) будим объект в углу
        for s in self.shapes:
            if s.state == "corner" and dist((s.cx, s.cy), touch.pos) < 70:
                s.state = "alive"
                s.t = 0.0
                s.vx = random.choice([-1, 1]) * SPEED * 0.6
                s.vy = random.choice([-1, 1]) * SPEED * 0.6
                SFX.wake()
                return True

        # 2) новый рисунок
        self.current = [tuple(touch.pos)]
        self.drawing = True
        self._active_touch = touch
        touch.grab(self)
        return True

    def on_move(self, win, touch):
        if self.drawing and touch is self._active_touch:
            self.current.append(tuple(touch.pos))
            return True
        return False

    def on_up(self, win, touch):
        if not self.drawing or touch is not self._active_touch:
            return False

        touch.ungrab(self)
        self.drawing = False
        self._active_touch = None
        pts = self.current
        self.current = []
        if len(pts) < MIN_POINTS:
            return True
        self.settling.append(Settling(pts))
        return True

    def _finalize(self, st):
        pts = st.raw
        kind, conf = classify(pts)          # классификация по СЫРЫМ точкам
        if kind is None or conf < 0.5:
            SFX.reject()
            self.fading.append(Fading(st.smooth))   # гаснет сглаженная линия
            return
        SFX.born(kind)                      # голос в конце анимации
        self.shapes.append(Shape(st.smooth, kind, conf))  # геометрия — сглаженная
        in_corners = [s for s in self.shapes if s.state == "corner"]
        if len(in_corners) >= 4:
            victim = random.choice(in_corners)
            self.shapes.remove(victim)
            SFX.dissolve()

    def _tick(self, dt):
        w, h = self.size
        for s in self.shapes:
            s.update(dt, (w, h))

        # сглаживание
        done = []
        for st in self.settling:
            st.update(dt)
            if st.done:
                done.append(st)
        for st in done:
            self.settling.remove(st)
            self._finalize(st)

        # затухание отказа
        for f in list(self.fading):
            f.update(dt)
            if f.done():
                self.fading.remove(f)

        self.canvas.clear()
        with self.canvas:
            Color(*BG_COLOR)
            self._bg()
            Color(*LINE_COLOR)
            if self.current:
                for i in range(len(self.current) - 1):
                    Line(points=[*self.current[i], *self.current[i + 1]],
                         width=LINE_WIDTH)
            for st in self.settling:
                pts = st.draw_points()
                if len(pts) >= 4:
                    Line(points=pts, width=LINE_WIDTH)
            for s in self.shapes:
                pts = s.draw()
                if len(pts) >= 4:
                    Line(points=pts, width=LINE_WIDTH)
            # гаснущие линии — последними, с прозрачностью
            for f in self.fading:
                a = f.alpha()
                Color(LINE_COLOR[0], LINE_COLOR[1], LINE_COLOR[2], a)
                pts = []
                for x, y in f.pts:
                    pts += [x, y]
                if len(pts) >= 4:
                    Line(points=pts, width=LINE_WIDTH)

    def _bg(self):
        Rectangle(pos=self.pos, size=self.size)


class LiveSheet(App):
    def build(self):
        Window.clearcolor = BG_COLOR
        return Canvas()


if __name__ == "__main__":
    LiveSheet().run()