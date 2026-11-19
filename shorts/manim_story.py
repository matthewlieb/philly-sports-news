"""Manim chart templates for the "By the Numbers" Short, rendered by shorts/numbers.py:

  STORY_SPEC=spec.json STORY_TIMELINE=timeline.json python -m manim render shorts/manim_story.py Story

The spec names a template (weekly_bars, weekly_line, before_after) and carries the numbers it draws. Each template has
one method per narration beat; the scene waits for each beat's start on the narration timeline, so picture and voice
stay in sync. Captions are timed per word group from the same timeline.
"""
import json
import math
import os
from pathlib import Path

import manimpango
from manim import (DOWN, LEFT, RIGHT, UP, Axes, Create, DashedLine, Dot, FadeIn, FadeOut, Flash, Group, GrowFromEdge,
                   Indicate, LaggedStart, Line, Rectangle, RoundedRectangle, Scene, Text, VGroup, VMobject, Write, config)

FONTS = Path(__file__).parent / "assets" / "fonts"
manimpango.register_font(str(FONTS / "Anton-Regular.ttf"))
manimpango.register_font(str(FONTS / "Montserrat.ttf"))
DISPLAY, SANS = "Anton", "Montserrat"

config.pixel_width, config.pixel_height = 1080, 1920
config.frame_width, config.frame_height = 9, 16
config.frame_rate = 30

DARK, DEEP = "#00343A", "#001F23"
GREEN, SILVER, WHITE, RED, TEAL = "#69BE28", "#A5ACAF", "#FFFFFF", "#E8505B", "#7FD3DB"
GROUP_COLORS = [GREEN, SILVER, WHITE, TEAL]


def _fit(mob, width):
    if mob.width > width:
        mob.scale_to_fit_width(width)
    return mob


def _label(text, size=24, color=SILVER):
    return Text(text, font=SANS, weight="BOLD", font_size=size, color=color)


def _num(v):
    return f"{v:+.2f}".replace("0.", ".")


def _dim():
    """A dark sheet over the chart while a big number takes the screen (the tag and captions stay visible)."""
    return Rectangle(width=9, height=12.4, stroke_width=0).set_fill(DEEP, 0.88).move_to([0, 0.4, 0])


class Story(Scene):
    def setup(self):
        self.spec = json.loads(Path(os.environ["STORY_SPEC"]).read_text())
        self.timeline = json.loads(Path(os.environ["STORY_TIMELINE"]).read_text())
        self.data = self.spec["data"]
        self.camera.background_color = DEEP
        bg = Rectangle(width=9, height=16, stroke_width=0).set_fill(DARK, 1)
        bg.set_sheen_direction(UP).set_color([DEEP, DARK])
        self.add(bg)
        pill = RoundedRectangle(corner_radius=0.22, width=7.2, height=0.55, stroke_width=0).set_fill(GREEN, 1)
        tag = _fit(_label(self.spec["tag"], 24, DEEP), 6.8)
        self.add(VGroup(pill, tag.move_to(pill)).move_to([0, 7.0, 0]))
        self._captions()

    def _captions(self):
        texts = []
        for beat in self.timeline:
            words = beat["words"]
            for i in range(0, len(words), 4):
                group = words[i:i + 4]
                t = _fit(Text(" ".join(w for w, _, _ in group).upper(), font=DISPLAY, font_size=58, color=WHITE), 8.2)
                t.move_to([0, -6.1, 0]).set_opacity(0)
                t.window = (group[0][1], group[-1][2] + 0.08)
                texts.append(t)
        for t, nxt in zip(texts, texts[1:]):  # never two caption chunks on screen at once
            t.window = (t.window[0], min(t.window[1], nxt.window[0]))
        captions = Group(*texts)

        def show(g):
            now = self.renderer.time
            for t in g:
                t.set_opacity(1 if t.window[0] <= now < t.window[1] else 0)
        captions.add_updater(show)
        self.add(captions)

    def until(self, seconds):
        left = seconds - self.renderer.time
        if left > 0.02:
            self.wait(left)

    def start(self, i):
        return self.timeline[i]["start"] if i < len(self.timeline) else self.timeline[-1]["end"]

    def construct(self):
        beats = getattr(self, self.spec["template"])()
        for i, beat in enumerate(self.timeline):
            self.until(beat["start"])
            if i < len(beats):
                beats[i](i)
        self.until(self.timeline[-1]["end"] + 0.6)

    # ---- pieces shared by the templates ----
    def hook_title(self, i):
        lines = self.spec["hook"]
        top = _fit(Text(lines[0], font=DISPLAY, font_size=150, color=WHITE), 8.2)
        parts = [top]
        if len(lines) > 1:
            parts.append(_fit(Text(lines[1], font=DISPLAY, font_size=190, color=GREEN), 8.2))
        if self.spec.get("hook_sub"):
            parts.append(_fit(_label(self.spec["hook_sub"], 34), 8))
        group = VGroup(*parts).arrange(DOWN, buff=0.3).move_to([0, 1.2, 0])
        self.play(FadeIn(top, shift=UP * 0.4), run_time=0.6)
        self.play(*[FadeIn(p, scale=1.4) for p in parts[1:]], run_time=0.5)
        self.until(self.start(i + 1) - 0.35)
        self.play(FadeOut(group), run_time=0.35)

    def big_number(self, i):
        big = _fit(Text(self.data["big"], font=DISPLAY, font_size=420, color=RED), 8.2)
        sub = _fit(Text(self.data["big_detail"], font=DISPLAY, font_size=70, color=WHITE), 8.2)
        group = VGroup(big, sub).arrange(DOWN, buff=0.1).move_to([0, 1.3, 0])
        self.play(FadeIn(big, scale=2), run_time=0.5)
        self.play(FadeIn(sub, shift=UP * 0.3), run_time=0.4)
        self.until(self.start(i + 1) - 0.35)
        self.play(FadeOut(group), run_time=0.35)

    def rank_card(self, i):
        self.shade = _dim()
        self.play(FadeIn(self.shade), run_time=0.4)
        parts = [_fit(Text(self.data["rank"], font=DISPLAY, font_size=300, color=RED), 8.2),
                 _fit(_label(self.data["rank_detail"], 36, WHITE), 8.2)]
        if self.data.get("rank_sub"):
            parts.append(_fit(_label(self.data["rank_sub"], 34), 8.2))
        self.card = VGroup(*parts).arrange(DOWN, buff=0.3).move_to([0, 1.5, 0])
        self.play(FadeIn(parts[0], scale=1.6), run_time=0.5)
        self.play(*[FadeIn(p, shift=UP * 0.2) for p in parts[1:]], run_time=0.4)

    def question(self, i, y=-4.6):
        anims = [FadeOut(self.card), FadeOut(self.shade)] if getattr(self, "card", None) else []
        if anims:
            self.play(*anims, run_time=0.5)
        q = _fit(Text(self.spec["question"], font=DISPLAY, font_size=80, color=GREEN), 8.4).move_to([0, y, 0])
        self.play(*[FadeOut(m) for m in getattr(self, "clear_for_question", [])], Write(q), run_time=0.8)

    # ---- weekly_bars: one bar per game, colored by group (e.g. quarterback), a turning point, a rank ----
    def weekly_bars(self):
        d = self.data
        values, weeks, n = d["values"], d["weeks"], len(d["values"])
        groups = d.get("groups") or [""] * n
        names = list(dict.fromkeys(g for g in groups if g))
        color = {g: GROUP_COLORS[k % len(GROUP_COLORS)] for k, g in enumerate(names)}
        top, bottom = 4.9, -3.0
        pos, neg = max(max(values), 0), max(-min(values), 0)
        scale = (top - bottom - 1.2) / max(pos + neg, 0.01)
        zero_y = top - 0.5 - pos * scale
        step = min(0.9, 8.0 / n)
        xs = [(k - (n - 1) / 2) * step for k in range(n)]
        small = 24 if n <= 10 else 18
        self.axis = Line([-4.2, zero_y, 0], [4.2, zero_y, 0], stroke_width=4, color=SILVER)
        self.bars, self.values, self.weeklabels = [], [], VGroup()
        for k, v in enumerate(values):
            h = max(abs(v) * scale, 0.06)
            bar = Rectangle(width=step * 0.7, height=h, stroke_width=0).set_fill(color.get(groups[k], GREEN), 1)
            bar.move_to([xs[k], zero_y + (h / 2 if v > 0 else -h / 2), 0])
            self.bars.append(bar)
            self.values.append(_label(_num(v), small - 2, WHITE).next_to(bar, UP if v > 0 else DOWN, buff=0.12))
            self.weeklabels.add(_label(f"W{weeks[k]}", small).move_to([xs[k], zero_y + (0.35 if v < 0 else -0.35), 0]))
        self.legend = VGroup(*[VGroup(Rectangle(width=0.3, height=0.3, stroke_width=0).set_fill(color[g], 1),
                                      _label(g.upper(), 24, WHITE)).arrange(RIGHT, buff=0.15) for g in names])
        self.legend.arrange(RIGHT, buff=0.5).move_to([0, -3.9, 0])
        if len(names) < 2:
            self.legend = VGroup()
        self.head = Text(d["title"], font=DISPLAY, font_size=64, color=WHITE).move_to([0, 5.9, 0])
        split, turn = d["split_index"], d.get("turn_weeks", 3)

        def grow(idx, run_time):
            if not idx:
                return
            self.play(LaggedStart(*[GrowFromEdge(self.bars[k], DOWN if values[k] > 0 else UP) for k in idx], lag_ratio=0.3),
                      run_time=run_time)
            legend_new = [self.legend[names.index(groups[k])] for k in idx if groups[k] and len(self.legend)]
            self.play(*[FadeIn(self.values[k]) for k in idx], *[FadeIn(m) for m in dict.fromkeys(legend_new)], run_time=0.4)

        def before(i):
            self.play(FadeIn(self.head), Create(self.axis), FadeIn(self.weeklabels), run_time=0.8)
            grow(list(range(split)), 0.8)
            self.callout = Text(d["callout"], font=DISPLAY, font_size=54, color=GREEN).move_to([1.6, 4.6, 0])
            self.until(self.timeline[i]["end"] - 1.6)
            self.play(FadeIn(self.callout, shift=DOWN * 0.3), run_time=0.4)

        def turning(i):
            self.play(FadeOut(self.callout), run_time=0.3)
            idx = list(range(split, min(n, split + turn)))
            grow(idx, 1.4)
            if idx:
                self.play(Indicate(VGroup(*[self.bars[k] for k in idx]), color=RED, scale_factor=1.05), run_time=0.9)

        def rest(i):
            grow(list(range(min(n, split + turn), n)), 1.4)

        return [self.hook_title, before, turning, rest, self.rank_card, self.question]

    # ---- weekly_line: a rate per game against the league average, latest game highlighted, a rank ----
    def weekly_line(self):
        d = self.data
        values, weeks, n = d["values"], d["weeks"], len(d["values"])
        ymax = max(max(values), d["league"]) * 1.1
        ystep = next(s for s in (2, 4, 5, 10, 20, 25) if ymax / s <= 5)
        ymax = math.ceil(ymax / ystep) * ystep
        ax = Axes(x_range=[0, n - 1, 1], y_range=[0, ymax, ystep], x_length=7.4, y_length=8.4, tips=False,
                  axis_config={"color": SILVER, "stroke_width": 3}).move_to([0.3, 0.9, 0])
        small = 22 if n <= 10 else 17
        ylabels = VGroup(*[_label(f"{v:g}%", 22).next_to(ax.c2p(0, v), LEFT, buff=0.2) for v in range(ystep, ymax + 1, ystep)])
        xlabels = VGroup(*[_label(f"W{w}", small).next_to(ax.c2p(k, 0), DOWN, buff=0.2) for k, w in enumerate(weeks)])
        head = _fit(Text(d["title"], font=DISPLAY, font_size=60, color=WHITE), 8.4).move_to([0, 6.0, 0])
        pts = [ax.c2p(k, v) for k, v in enumerate(values)]
        line = VMobject(color=GREEN, stroke_width=7).set_points_as_corners(pts)
        dots = VGroup(*[Dot(p, radius=0.09, color=GREEN) for p in pts])

        def chart(i):
            self.play(FadeIn(head), Create(ax), FadeIn(ylabels), FadeIn(xlabels), run_time=0.8)
            self.play(Create(line), LaggedStart(*[FadeIn(dt, scale=2) for dt in dots], lag_ratio=0.3), run_time=2.6)

        def league(i):
            y = ax.c2p(0, d["league"])[1]
            avg = DashedLine([ax.c2p(0, 0)[0], y, 0], [ax.c2p(n - 1, 0)[0], y, 0], color=WHITE, dash_length=0.15, stroke_width=4)
            lab = _label(f"NFL AVG {d['league']}%", 26, WHITE).next_to(avg, UP, buff=0.1).align_to(avg, RIGHT)
            self.play(Create(avg), FadeIn(lab), run_time=0.9)

        def latest(i):
            last = dots[-1]
            high = values[-1] >= ymax * 0.6
            call = Text(d["last_label"], font=DISPLAY, font_size=80, color=RED).next_to(last, LEFT, buff=0.35)
            call.shift(DOWN * 0.55 if high else UP * 0.55)
            self.play(last.animate.set_color(RED).scale(2.2), Flash(last, color=RED, line_length=0.35), run_time=0.7)
            self.play(FadeIn(call, shift=RIGHT * 0.3), run_time=0.4)
            if d.get("one_in"):
                icons = VGroup(*[Rectangle(width=0.5, height=0.5, stroke_width=0).set_fill(RED if k == 0 else SILVER, 1)
                                 for k in range(d["one_in"])]).arrange(RIGHT, buff=0.16).move_to([0, -4.3, 0])
                _fit(icons, 8.2)
                self.play(LaggedStart(*[FadeIn(s, scale=1.5) for s in icons], lag_ratio=0.15), run_time=1.0)
                self.clear_for_question = [icons]

        return [self.big_number, chart, league, latest, self.rank_card, lambda i: self.question(i, -4.4)]

    # ---- before_after: two stats, each in two periods, side by side ----
    def before_after(self):
        d = self.data
        allv = d["a"] + d["b"]
        pos, neg = max(max(allv), 0), max(-min(allv), 0)
        top, bottom = 4.2, -2.6
        scale = (top - bottom - 1.4) / max(pos + neg, 0.01)
        zero_y = top - 0.6 - pos * scale
        axis = Line([-4.2, zero_y, 0], [4.2, zero_y, 0], stroke_width=4, color=SILVER)
        head = Text(d["title"], font=DISPLAY, font_size=64, color=WHITE).move_to([0, 5.9, 0])
        legend = VGroup(*[VGroup(Rectangle(width=0.3, height=0.3, stroke_width=0).set_fill(c, 1), _label(t, 24, WHITE))
                          .arrange(RIGHT, buff=0.15) for c, t in ((GREEN, d["labels"][0]), (RED, d["labels"][1]))])
        legend.arrange(RIGHT, buff=0.6).move_to([0, -4.2, 0])

        def pair(center, vals, name):
            bars, labels = [], []
            for k, (v, c) in enumerate(zip(vals, (GREEN, RED))):
                h = max(abs(v) * scale, 0.06)
                bar = Rectangle(width=1.4, height=h, stroke_width=0).set_fill(c, 1)
                bar.move_to([center + (k - 0.5) * 1.7, zero_y + (h / 2 if v > 0 else -h / 2), 0])
                bars.append(bar)
                labels.append(Text(_num(v), font=DISPLAY, font_size=56, color=WHITE).next_to(bar, UP if v > 0 else DOWN, buff=0.15))
            title = Text(name, font=DISPLAY, font_size=52, color=SILVER).move_to([center, -3.35, 0])
            return bars, labels, title

        ab, al, at = pair(-2.1, d["a"], d["a_name"])
        bb, bl, bt = pair(2.1, d["b"], d["b_name"])

        def show(bars, labels, k):
            self.play(GrowFromEdge(bars[k], DOWN if labels[k].get_center()[1] > bars[k].get_center()[1] else UP), run_time=0.7)
            self.play(FadeIn(labels[k]), run_time=0.3)

        def a_before(i):
            self.play(FadeIn(head), Create(axis), FadeIn(at), FadeIn(legend[0]), run_time=0.8)
            show(ab, al, 0)

        def a_after(i):
            self.play(FadeIn(legend[1]), run_time=0.3)
            show(ab, al, 1)
            swing = Text(f"{d['swing']} SWING", font=DISPLAY, font_size=60, color=RED).move_to([-2.1, top + 0.85, 0])
            self.play(FadeIn(swing, shift=DOWN * 0.3), run_time=0.4)

        def b_both(i):
            self.play(FadeIn(bt), run_time=0.3)
            show(bb, bl, 0)
            show(bb, bl, 1)

        return [self.hook_title, a_before, a_after, b_both, lambda i: self.question(i, -5.0)]
