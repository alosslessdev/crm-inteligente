#!/usr/bin/env python3
"""Genera docs/PRESENTACION.pptx con el mismo diseño que docs/presentacion.html.

Lienzo 16:9 (1280 x 720 px CSS a 96 dpi = 13.333 x 7.5 pulgadas). Todas las
coordenadas del diseño están en píxeles CSS y se convierten a pulgadas; los
tamaños de fuente se convierten a puntos (px * 0.75).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from lxml import etree
from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

# --------------------------------------------------------------------------- #
# Constantes de diseño
# --------------------------------------------------------------------------- #
W, H = 1280, 720
PADX, PADY = 56, 28
CONTENT_W = W - 2 * PADX  # 1168

FONT = "Segoe UI"
MONO = "Consolas"
FONT_FILES = {
    (False, False): "/usr/share/fonts/TTF/DejaVuSans.ttf",
    (True, False): "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    (False, True): "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    (True, True): "/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf",
}

BG = "F4F7FB"
TEXT = "132033"
SUB = "475569"
MUTED = "64748B"
ITEM = "334155"
LIGHT = "475569"
FAINT = "64748B"
BLUE = "2563EB"
BLUE_LIGHT = "1D4ED8"
GREEN = "0B8A55"
GREEN_LIGHT = "166534"
RED = "DC2626"
RED_LIGHT = "B91C1C"
AMBER = "D97706"
AMBER_LIGHT = "92400E"
PANEL = "FFFFFF"
PANEL_BORDER = "D6DEEA"
CARD = "FFFFFF"
STRIP_BG = "EEF4FF"
STRIP_BORDER = "C7DBFA"
CHIP_BORDER = "CBD5E1"
LANE = "EEF3F9"
LANE_HEAD = "475569"
BOX = "FFFFFF"
BOX_LINE = "CBD5E1"
BOX_HI = "EAF2FF"
BOX_HI_LINE = "60A5FA"
BOX_AMBER = "FFF7E6"
BOX_AMBER_LINE = "D97706"
EDGE_LABEL = "64748B"
TOOL = "1D4ED8"

TOKEN_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")


def C(value: str) -> RGBColor:
    return RGBColor.from_string(value.lstrip("#").upper())


def E(px: float):
    return Inches(px / 96.0)


def PT(px: float):
    return Pt(round(px * 0.75, 2))


def LS(css_line_height: float) -> float:
    """CSS line-height (múltiplo) -> múltiplo de PowerPoint (single ~ 1.2 em)."""
    return round(css_line_height / 1.2, 3)


# --------------------------------------------------------------------------- #
# Medición de texto (DejaVu Sans = fuente del HTML original, la más ancha)
# --------------------------------------------------------------------------- #
_FONT_CACHE: dict[tuple[int, bool, bool], ImageFont.FreeTypeFont] = {}


def _pil_font(size_px: float, bold: bool = False, mono: bool = False):
    key = (int(round(size_px * 4)), bold, mono)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(FONT_FILES[(bold, mono)], key[0])
    return _FONT_CACHE[key]


def text_width(text: str, size_px: float, bold: bool = False, mono: bool = False) -> float:
    return _pil_font(size_px, bold, mono).getlength(text) / 4.0


def wrap_count(text: str, size_px: float, width_px: float, bold: bool = False) -> int:
    words = text.split()
    if not words:
        return 1
    lines = 1
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if text_width(candidate, size_px, bold) <= width_px or not current:
            current = candidate
        else:
            lines += 1
            current = word
    return lines


# --------------------------------------------------------------------------- #
# Primitivas de dibujo
# --------------------------------------------------------------------------- #
def new_slide(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = C(BG)
    return slide


def rect(slide, x, y, w, h, fill=None, line=None, lw=1.0, radius=None, shape=None):
    if shape is None:
        shape = MSO_SHAPE.ROUNDED_RECTANGLE if radius is not None else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape, E(x), E(y), E(w), E(h))
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = max(0.0, min(0.5, radius / max(1e-6, min(w, h))))
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = C(fill)
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = C(line)
        shp.line.width = PT(lw)
    shp.shadow.inherit = False
    return shp


def text_frame(slide, x, y, w, h, anchor="top", wrap=True):
    box = slide.shapes.add_textbox(E(x), E(y), E(w), E(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE if anchor == "middle" else MSO_ANCHOR.TOP
    return tf


def para(tf, first=False, align=PP_ALIGN.LEFT, line_spacing=None,
         space_before=0, space_after=0):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.alignment = align
    if line_spacing is not None:
        p.line_spacing = line_spacing
    p.space_before = PT(space_before)
    p.space_after = PT(space_after)
    return p


def add_run(p, text, size_px, color, bold=False, font=FONT, spacing=None,
            italic=False):
    run = p.add_run()
    run.text = text
    f = run.font
    f.size = PT(size_px)
    f.bold = bold
    f.italic = italic
    f.name = font
    f.color.rgb = C(color)
    if spacing is not None:
        run._r.get_or_add_rPr().set("spc", str(int(round(spacing * 75))))
    return run


def add_rich(p, text, size_px, color, bold=False, code_color=BLUE_LIGHT,
             spacing=None, font=FONT, code_font=MONO):
    for token in TOKEN_RE.split(text):
        if not token:
            continue
        if token.startswith("**") and token.endswith("**"):
            add_run(p, token[2:-2], size_px, color, True, font, spacing)
        elif token.startswith("`") and token.endswith("`"):
            add_run(p, token[1:-1], size_px * 0.96, code_color, bold, code_font, spacing)
        else:
            add_run(p, token, size_px, color, bold, font, spacing)


def connector(slide, x1, y1, x2, y2, color, lw=1.0, dashed=False):
    conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, E(x1), E(y1), E(x2), E(y2))
    conn.line.color.rgb = C(color)
    conn.line.width = PT(lw)
    if dashed:
        conn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    return conn


def set_arrow(conn, head=False, tail=False):
    ln = conn.line._get_or_add_ln()
    for tag in ("a:headEnd", "a:tailEnd"):
        for el in ln.findall(qn(tag)):
            ln.remove(el)
    if head:
        el = etree.SubElement(ln, qn("a:headEnd"))
        el.set("type", "triangle")
        el.set("w", "med")
        el.set("len", "med")
    if tail:
        el = etree.SubElement(ln, qn("a:tailEnd"))
        el.set("type", "triangle")
        el.set("w", "med")
        el.set("len", "med")


def arrow_path(slide, points, color, dashed=False, both=False, lw=1.6):
    segments = list(zip(points, points[1:]))
    for idx, ((x1, y1), (x2, y2)) in enumerate(segments):
        conn = connector(slide, x1, y1, x2, y2, color, lw=lw, dashed=dashed)
        head = both and idx == 0
        tail = idx == len(segments) - 1
        if head or tail:
            set_arrow(conn, head=head, tail=tail)


# --------------------------------------------------------------------------- #
# Cabecera / pie comunes
# --------------------------------------------------------------------------- #
def header(slide, kicker, title_lines, content_top=112, title_size=30):
    tf = text_frame(slide, PADX, PADY - 1, CONTENT_W, 16)
    p = para(tf, first=True)
    add_rich(p, kicker.upper(), 12, BLUE, bold=True, spacing=2.4)
    title_height = content_top - 50 - 14  # margen inferior de 14 px
    tf2 = text_frame(slide, PADX, 50, CONTENT_W, max(34, title_height))
    for idx, line in enumerate(title_lines):
        p = para(tf2, first=(idx == 0), line_spacing=None, space_after=0)
        add_rich(p, line, title_size, TEXT, bold=True)


def footer(slide, left_text, page_text):
    line_y = 666
    connector(slide, PADX, line_y, PADX + CONTENT_W, line_y, "D6DEEA", lw=1)
    tf = text_frame(slide, PADX, 675, 900, 14)
    p = para(tf, first=True)
    add_rich(p, left_text, 11, FAINT)
    tf2 = text_frame(slide, PADX + CONTENT_W - 200, 675, 200, 14)
    p = para(tf2, first=True, align=PP_ALIGN.RIGHT)
    add_rich(p, page_text, 11, FAINT)


# --------------------------------------------------------------------------- #
# Lámina 1 · Portada
# --------------------------------------------------------------------------- #
def slide_cover(prs):
    slide = new_slide(prs)
    kicker = "PROYECTO FINAL · TÓPICOS DE INTELIGENCIA ARTIFICIAL"
    title = "CRM Inteligente"
    subtitle = ("Atención al cliente centralizada, automatizada y medible con clasificación por IA, "
                "agentes que ejecutan acciones y colaboración humano–máquina.")
    chips = [
        ("JEV", " Clef-Flash 9B local"),
        ("Agentes", " 10 herramientas"),
        ("FastAPI", " + WebSockets"),
        ("PostgreSQL", " + pgvector"),
        ("Redis", " cola + pub/sub"),
        ("Ollama", " embeddings y agentes"),
    ]
    repo = "github.com/alosslessdev/crm-inteligente · Documentación en docs/"

    # Medidas verticales (px CSS)
    h_kicker = 12 * 1.2
    h_title = 72 * 1.08
    sub_lines = wrap_count(subtitle, 22, 960)
    h_sub = sub_lines * 22 * 1.4
    # chips: medir y repartir en filas
    chip_specs = []
    for bold_part, rest in chips:
        width = text_width(bold_part, 12.5, bold=True) + text_width(rest, 12.5) + 29
        chip_specs.append((bold_part, rest, round(width)))
    rows = []
    row, used = [], 0
    for spec in chip_specs:
        w = spec[2]
        if row and used + 10 + w > CONTENT_W:
            rows.append(row)
            row, used = [], 0
        row.append(spec)
        used += (10 if len(row) > 1 else 0) + w
    if row:
        rows.append(row)
    chip_h = 31
    chips_h = len(rows) * chip_h + (len(rows) - 1) * 10
    h_repo = 13 * 1.2
    total = h_kicker + 8 + h_title + 14 + h_sub + 30 + chips_h + 26 + h_repo
    y = PADY + (H - 2 * PADY - total) / 2

    tf = text_frame(slide, PADX, y, CONTENT_W, 16)
    add_rich(para(tf, first=True), kicker, 12, BLUE, bold=True, spacing=2.4)
    y += h_kicker + 8
    tf = text_frame(slide, PADX, y, CONTENT_W, h_title + 10)
    add_rich(para(tf, first=True, line_spacing=LS(1.08)), title, 72, TEXT, bold=True)
    y += h_title + 14
    tf = text_frame(slide, PADX, y, 960, h_sub + 4)
    add_rich(para(tf, first=True, line_spacing=LS(1.4)), subtitle, 22, LIGHT)
    y += h_sub + 30
    for r_idx, row in enumerate(rows):
        cx = PADX
        cy = y + r_idx * (chip_h + 10)
        for bold_part, rest, width in row:
            pill = rect(slide, cx, cy, width, chip_h, fill=CARD, line=CHIP_BORDER,
                        lw=1, radius=chip_h / 2, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
            tf = text_frame(slide, cx + 14, cy, width - 28, chip_h, anchor="middle", wrap=False)
            p = para(tf, first=True)
            add_run(p, bold_part, 12.5, TEXT, bold=True)
            add_run(p, rest, 12.5, LIGHT)
            cx += width + 10
    y += chips_h + 26
    tf = text_frame(slide, PADX, y, CONTENT_W, 16)
    add_rich(para(tf, first=True), repo, 13, MUTED)
    slide.notes_slide.notes_text_frame.text = (
        "Proyecto final de Tópicos de IA: CRM Inteligente. Resume la propuesta en una frase: "
        "atención centralizada, automatizada y medible con JEV local, agentes y colaboración humano–máquina."
    )
    return slide


# --------------------------------------------------------------------------- #
# Lámina 2 · Problema y outcome
# --------------------------------------------------------------------------- #
def slide_problem(prs):
    slide = new_slide(prs)
    header(slide, "01 · Problema y resultado esperado",
           ["De canales dispersos a una atención medible"], content_top=112)

    content_top = 112
    footer_top = 666
    strip_h = 38
    strip_y = footer_top - strip_h
    cols_bottom = strip_y - 14
    cols_h = cols_bottom - content_top
    gap = 22
    panel_w = (CONTENT_W - gap) / 2

    panels = [
        (PADX, "PROBLEMA", RED, RED_LIGHT, [
            ("Canales fragmentados",
             "WhatsApp, correo, redes y web por separado: sin historial centralizado ni seguimiento consistente."),
            ("Procesos manuales",
             "Tareas repetitivas consumen al equipo, aumentan los tiempos de respuesta y limitan el volumen atendido."),
            ("Datos sin aprovechar",
             "La información de clientes se recopila pero no se transforma en tendencias ni decisiones comerciales."),
        ]),
        (PADX + panel_w + gap, "OUTCOME", GREEN, GREEN_LIGHT, [
            ("Centralización multi-canal",
             "Un historial por cliente en contactos + conversaciones, con integración de WhatsApp, Gmail y web."),
            ("Automatización con agentes",
             "JEV clasifica cada mensaje y los agentes ejecutan acciones sobre pedidos, datos, solicitudes y conocimiento."),
            ("Colaboración IA–humano",
             "Cuando el caso lo exige, se deriva a la bandeja humana y la respuesta vuelve al cliente en tiempo real."),
            ("Análisis para decidir",
             "Dashboards con 8 KPIs: tiempos de respuesta, % resuelto por IA, escalado, CSAT y latencia de JEV."),
        ]),
    ]
    for px_x, title, accent, title_color, items in panels:
        rect(slide, px_x, content_top, panel_w, cols_h, fill=PANEL, line=PANEL_BORDER,
             lw=1, radius=14)
        rect(slide, px_x + 0.5, content_top + 14, 3, cols_h - 28, fill=accent)
        tf = text_frame(slide, px_x + 22, content_top + 20, panel_w - 44, cols_h - 40)
        p = para(tf, first=True, space_after=14)
        add_rich(p, title, 17, title_color, bold=True, spacing=1.0)
        for idx, (h3, body) in enumerate(items):
            p = para(tf, space_after=3)
            add_rich(p, h3, 15, TEXT, bold=True)
            p = para(tf, space_after=(16 if idx < len(items) - 1 else 0), line_spacing=LS(1.45))
            add_rich(p, body, 13, ITEM)

    strip = rect(slide, PADX, strip_y, CONTENT_W, strip_h, fill=STRIP_BG,
                 line=STRIP_BORDER, lw=1, radius=12)
    tf = text_frame(slide, PADX + 18, strip_y, CONTENT_W - 36, strip_h, anchor="middle", wrap=False)
    p = para(tf, first=True)
    stats = [
        ("1–2 s", " respuesta en el chat"),
        ("40 casos", " etiquetados para evaluar JEV"),
        ("120", " pruebas pasando (7 opt-in)"),
        ("4", " procesos locales supervisados"),
    ]
    for idx, (value, desc) in enumerate(stats):
        add_run(p, value, 12.5, BLUE, bold=True)
        add_run(p, desc, 12.5, LIGHT)
        if idx < len(stats) - 1:
            add_run(p, "\u2003\u2003", 12.5, LIGHT)
    footer(slide, "CRM Inteligente", "2 / 6")
    slide.notes_slide.notes_text_frame.text = (
        "Problema: canales fragmentados, trabajo manual y datos sin aprovechar. "
        "Outcome: centralización, automatización con agentes, colaboración IA–humano y análisis medible."
    )
    return slide


# --------------------------------------------------------------------------- #
# Lámina 3 · Arquitectura
# --------------------------------------------------------------------------- #
class SvgMap:
    def __init__(self, x0, y0, svg_w=1040.0, render_w=CONTENT_W, scale=None):
        self.x0 = x0
        self.y0 = y0
        self.s = scale if scale is not None else render_w / svg_w

    def x(self, v):
        return self.x0 + v * self.s

    def y(self, v):
        return self.y0 + v * self.s

    def w(self, v):
        return v * self.s

    def h(self, v):
        return v * self.s


def svg_label(slide, text, x_svg, baseline_svg, sm: SvgMap, size_svg=10.0,
              color=EDGE_LABEL, bold=False, anchor="start", spacing=None):
    size = size_svg * sm.s
    x_css = sm.x(x_svg)
    baseline = sm.y(baseline_svg)
    width = 420
    if anchor == "middle":
        left = x_css - width / 2
        align = PP_ALIGN.CENTER
    elif anchor == "end":
        left = x_css - width
        align = PP_ALIGN.RIGHT
    else:
        left = x_css
        align = PP_ALIGN.LEFT
    tf = text_frame(slide, left, baseline - size * 0.95, width, size * 1.6, wrap=False)
    p = para(tf, first=True, align=align)
    add_run(p, text, size, color, bold=bold, spacing=spacing)


def svg_box(slide, sm: SvgMap, x, y, w, h, lines, kind="box"):
    palette = {
        "box": (BOX, BOX_LINE),
        "hi": (BOX_HI, BOX_HI_LINE),
        "amber": (BOX_AMBER, BOX_AMBER_LINE),
    }
    fill, stroke = palette[kind]
    rect(slide, sm.x(x), sm.y(y), sm.w(w), sm.h(h), fill=fill, line=stroke,
         lw=1.0, radius=sm.w(8))
    tf = text_frame(slide, sm.x(x) + 2, sm.y(y), sm.w(w) - 4, sm.h(h), anchor="middle", wrap=False)
    tf.auto_size = MSO_AUTO_SIZE.NONE
    for idx, (text, size_svg, color, bold) in enumerate(lines):
        size = size_svg * sm.s
        p = para(tf, first=(idx == 0), align=PP_ALIGN.CENTER, line_spacing=0.95, space_after=0)
        add_run(p, text, size, color, bold=bold)


def slide_architecture(prs):
    slide = new_slide(prs)
    header(slide, "02 · Arquitectura",
           ["Cuatro capas: presentación, comunicación, IA y datos"], content_top=112)
    diagram_scale = 1.05
    sm = SvgMap(PADX, 118, scale=diagram_scale)

    # Lanes
    for x, y, w, h in [(8, 36, 232, 438), (252, 36, 252, 438),
                       (516, 36, 300, 438), (828, 36, 276, 438)]:
        rect(slide, sm.x(x), sm.y(y), sm.w(w), sm.h(h), fill=LANE, line=PANEL_BORDER,
             lw=1, radius=sm.w(12))
    for text, x in [("PRESENTACIÓN", 20), ("COMUNICACIÓN", 264),
                    ("INTELIGENCIA ARTIFICIAL", 528), ("DATOS", 840)]:
        svg_label(slide, text, x, 58, sm, size_svg=11, color=LANE_HEAD, bold=True, spacing=1.6)

    # Actores externos
    svg_box(slide, sm, 48, 0, 152, 26, [
        ("Usuarios del CRM", 10.5, TEXT, True),
        ("Navegador web", 7.6, TOOL, False),
    ])
    svg_box(slide, sm, 350, 0, 116, 26, [
        ("Clientes", 10.5, TEXT, True),
        ("WhatsApp · Gmail", 7.3, TOOL, False),
    ])

    # Capa de presentación
    svg_box(slide, sm, 48, 76, 152, 40, [
        ("Aplicación CRM", 12.5, TEXT, True),
        ("HTML · CSS · JS vanilla", 8.2, TOOL, False),
    ], "hi")
    svg_box(slide, sm, 16, 146, 66, 46,
            [("Dashboards", 10.5, TEXT, True), ("y gráficos", 10.5, TEXT, True),
             ("SVG · Fetch API", 7.0, TOOL, False)])
    svg_box(slide, sm, 90, 146, 66, 46,
            [("Gestión de", 10.5, TEXT, True), ("contactos", 10.5, TEXT, True),
             ("JS · Fetch API", 7.0, TOOL, False)])
    svg_box(slide, sm, 164, 146, 66, 46,
            [("Ventana", 10.5, TEXT, True), ("de chat", 10.5, TEXT, True),
             ("JS WebSocket", 7.0, TOOL, False)])

    # Capa de comunicación
    svg_box(slide, sm, 264, 76, 216, 42,
            [("API Gateway / Backend", 12.5, TEXT, True),
             ("FastAPI :8000 · auth y roles", 9.5, SUB, False),
             ("Uvicorn · Pydantic · SQLAlchemy", 7.8, TOOL, False)], "hi")
    svg_box(slide, sm, 264, 146, 100, 44,
            [("WebSockets", 11, TEXT, True), ("/ws · /ws/staff", 9.5, SUB, False),
             ("FastAPI WS · JS client", 7.0, TOOL, False)])
    svg_box(slide, sm, 376, 146, 104, 44,
            [("Integración", 10.5, TEXT, True), ("WhatsApp · Gmail", 9.5, SUB, False),
             ("Baileys · Meta Graph", 7.0, TOOL, False),
             ("Gmail API · Pub/Sub", 7.0, TOOL, False)])
    svg_box(slide, sm, 264, 236, 216, 44,
            [("crm-worker", 12.5, TEXT, True),
             ("consume crm:jobs · pipeline", 9.5, SUB, False),
             ("Python asyncio · redis-py", 7.8, TOOL, False)])

    # Capa de inteligencia artificial
    svg_box(slide, sm, 532, 76, 264, 46,
            [("Clasificador JEV", 12.5, TEXT, True),
             ("opencode · Clef local opcional", 10.5, SUB, False),
             ("opencode CLI · llama.cpp (Clef)", 7.8, TOOL, False)], "hi")
    svg_box(slide, sm, 528, 146, 276, 38,
            [("Agente orquestador", 12, TEXT, True),
             ("Python · SQLAlchemy · reglas", 7.8, TOOL, False)])
    svg_box(slide, sm, 528, 202, 84, 40,
            [("Ejecutor", 10.5, TEXT, True), ("pedidos · datos", 9, SUB, False),
             ("Ollama · SQLAlchemy", 6.8, TOOL, False)])
    svg_box(slide, sm, 622, 202, 80, 40,
            [("Soporte", 10.5, TEXT, True), ("RAG · FAQs", 9, SUB, False),
             ("Ollama · pgvector", 6.8, TOOL, False)])
    svg_box(slide, sm, 712, 202, 92, 40,
            [("Ventas", 10.5, TEXT, True), ("oportunidades", 9, SUB, False),
             ("Ollama · SQLAlchemy", 6.8, TOOL, False)])
    svg_box(slide, sm, 528, 264, 140, 46,
            [("Base de conocimiento", 11, TEXT, True), ("RAG · pgvector", 10, SUB, False),
             ("nomic-embed-text · pgvector", 7.3, TOOL, False)])
    svg_box(slide, sm, 684, 264, 122, 46,
            [("Intervención", 11, TEXT, True), ("humana", 11, TEXT, True),
             ("UI web · /ws/staff · CSAT", 7.0, TOOL, False)], "amber")

    # Capa de datos
    svg_box(slide, sm, 846, 104, 236, 48,
            [("Redis 7", 12.5, TEXT, True), ("cola crm:jobs · pub/sub", 10.5, SUB, False),
             ("redis-py · lista + pub/sub", 7.8, TOOL, False)], "hi")
    svg_box(slide, sm, 846, 290, 236, 84,
            [("PostgreSQL 17", 12.5, TEXT, True), ("CRM + pgvector", 10.5, SUB, False),
             ("knowledge_docs.embedding", 9.5, SUB, False),
             ("SQLAlchemy · psycopg · pgvector", 7.8, TOOL, False)], "hi")

    # Flechas de flujo (azul)
    blue_edges = [
        # Actores y presentación
        ([(124, 26), (124, 76)], False, False),
        ([(200, 96), (264, 96)], False, False),
        ([(76, 116), (76, 132), (32, 132), (32, 146)], False, False),
        ([(124, 116), (124, 146)], False, False),
        ([(176, 116), (176, 132), (197, 132), (197, 146)], False, False),
        ([(60, 146), (60, 135), (340, 135), (340, 118)], False, False),
        ([(197, 192), (240, 192), (240, 162), (264, 162)], False, False),
        ([(350, 13), (246, 13), (246, 168), (230, 168)], False, False),
        # Comunicación
        ([(310, 118), (310, 146)], True, False),
        ([(434, 118), (434, 146)], True, False),
        ([(466, 13), (496, 13), (496, 158), (480, 158)], False, False),
        # Cola: API -> Redis -> crm-worker -> JEV
        ([(440, 118), (440, 130), (846, 130)], False, False),
        # Dashboards: el frontend llama a la API y la API consulta PostgreSQL
        ([(480, 110), (488, 110), (488, 342), (846, 342)], False, False),
        ([(846, 144), (834, 144), (834, 324), (320, 324), (320, 280)], False, False),
        ([(480, 256), (510, 256), (510, 98), (532, 98)], False, False),
        # Persistencia
        ([(430, 280), (430, 392), (964, 392), (964, 374)], False, False),
        ([(598, 310), (598, 358), (846, 358)], False, False),
        # Pub/sub de Redis a la API/WebSockets
        ([(900, 104), (900, 68), (400, 68), (400, 76)], False, False),
        # IA: JEV -> orquestador <-> agentes (tarea y resultado) / RAG / humano
        ([(664, 122), (664, 146)], False, False),
        ([(570, 184), (570, 202)], True, False),
        ([(662, 184), (662, 202)], True, False),
        ([(758, 184), (758, 202)], True, False),
        ([(528, 174), (520, 174), (520, 287), (528, 287)], False, False),
        ([(804, 174), (818, 174), (818, 287), (806, 287)], False, False),
        # Salidas de los agentes: herramientas sobre conocimiento / PostgreSQL
        # Soporte -> Base de conocimiento (RAG)
        ([(640, 242), (640, 264)], False, False),
        # Ejecutor -> PostgreSQL (pedidos, contactos, solicitudes, acción auditada)
        ([(560, 242), (560, 252), (870, 252), (870, 290)], False, False),
        # Ventas -> PostgreSQL (oportunidades y pipeline externo simulado)
        ([(804, 222), (900, 222), (900, 290)], False, False),
    ]
    for points, both, _ in blue_edges:
        pts = [(sm.x(x), sm.y(y)) for x, y in points]
        arrow_path(slide, pts, BLUE, lw=1.6, both=both)

    # Corrección: la intervención humana vuelve al cliente (ámbar discontinua)
    for points in (
        [(720, 310), (720, 430), (258, 430), (258, 178), (264, 178)],
        [(760, 310), (760, 452), (496, 452), (496, 178), (480, 178)],
    ):
        pts = [(sm.x(x), sm.y(y)) for x, y in points]
        arrow_path(slide, pts, AMBER, dashed=True, lw=1.6)

    # Etiquetas de aristas
    for text, x, y, color in [
        ("métricas vía API", 150, 131, EDGE_LABEL),
        ("encola crm:jobs", 700, 142, EDGE_LABEL),
        ("consume", 432, 320, EDGE_LABEL),
        ("consulta SQL", 515, 337, EDGE_LABEL),
        ("pub/sub", 906, 86, EDGE_LABEL),
        ("RAG · pgvector", 612, 371, EDGE_LABEL),
        ("persiste", 650, 386, EDGE_LABEL),
        ("respuesta por WebSocket", 312, 424, AMBER),
        ("y por su canal (WhatsApp / Gmail)", 520, 446, AMBER),
    ]:
        svg_label(slide, text, x, y, sm, size_svg=9.5, color=color)

    # Leyenda
    tf = text_frame(slide, PADX, 636, CONTENT_W, 15, wrap=False)
    p = para(tf, first=True)
    legend = [
        (BLUE, "Flujo", " mensaje → JEV → agente → persistencia"),
        (AMBER, "Corrección", " la intervención humana vuelve al cliente"),
        (MUTED, "Corrección", " dashboards por API, no por lectura directa a la BD"),
    ]
    for idx, (dot_color, bold_part, rest) in enumerate(legend):
        add_run(p, "●", 9, dot_color, bold=True)
        add_run(p, "  ", 11, MUTED)
        add_run(p, bold_part, 11, TEXT, bold=True)
        add_run(p, rest, 11, MUTED)
        if idx < len(legend) - 1:
            add_run(p, "\u2003\u2003", 11, MUTED)
    footer(slide, "docs/ARQUITECTURA.mmd · diagrama Mermaid completo", "3 / 6")
    slide.notes_slide.notes_text_frame.text = (
        "Arquitectura en cuatro capas. Flujo real: webhook/API encola en Redis, crm-worker consume y "
        "llama a JEV, el orquestador enruta a los agentes; pgvector vive dentro de PostgreSQL. "
        "La intervención humana responde por WebSockets y por el canal del cliente."
    )
    return slide


# --------------------------------------------------------------------------- #
# Lámina 4 · JEV y agentes
# --------------------------------------------------------------------------- #
def slide_jev(prs):
    slide = new_slide(prs)
    header(slide, "03 · JEV y agentes",
           ["Clasificar con decisiones, ejecutar con herramientas, escalar",
            "con criterio"], content_top=136)

    # Chip de pruebas automatizadas (resultado real de `python3 -m pytest -q`)
    tests_passed, tests_skipped = 120, 7
    tests_total = tests_passed + tests_skipped
    chip_label = "PRUEBAS AUTOMATIZADAS"
    chip_value = f"{tests_passed} passed · {tests_skipped} skipped ({tests_total} total)"
    chip_w = (20 + text_width(chip_label, 10.5, True) + len(chip_label) * 1.0
              + 14 + text_width(chip_value, 12.5, True) + 20)
    chip_h = 34
    chip_x = PADX + CONTENT_W - chip_w
    chip_y = 86
    rect(slide, chip_x, chip_y, chip_w, chip_h, fill=STRIP_BG, line=STRIP_BORDER, lw=1,
         radius=17)
    tf_chip = text_frame(slide, chip_x + 18, chip_y, chip_w - 36, chip_h, anchor="middle",
                         wrap=False)
    p_chip = para(tf_chip, first=True)
    add_run(p_chip, chip_label, 10.5, MUTED, bold=True, spacing=1.0)
    add_run(p_chip, "   " + chip_value, 12.5, GREEN_LIGHT, bold=True)

    content_top = 136
    gap = 22
    col_w = (CONTENT_W - gap) / 2
    left_x = PADX
    right_x = PADX + col_w + gap

    steps = [
        ("Entra un mensaje",
         "Web, WhatsApp o Gmail → adaptador del canal, deduplicación por `external_id` y cola Redis."),
        ("JEV clasifica (modelo de decisiones)",
         "Preguntas tipadas `choice` / `score` / `noul` a Clef-Flash 9B local: intención, categoría, "
         "prioridad, tipo de solicitud, confianza, agente sugerido y probabilidad de escalado."),
        ("El orquestador decide",
         "Agente sugerido (ejecutor · soporte · ventas) o derivación a humano por confianza, intención "
         "sensible o probabilidad `noul ≥ 0.7`; lo que no es consulta ni reclamo (`no_consulta`) no se responde."),
        ("El agente actúa y responde",
         "Consolida la identidad del cliente entre web, WhatsApp y correo; elige y ejecuta la "
         "herramienta, audita el paso y entrega la respuesta por WebSocket o por el canal."),
    ]
    inner_text_w = col_w - 24 - 34  # padding 12+12, número 22 + gap 12

    cur_y = content_top
    for idx, (h3, body) in enumerate(steps):
        nlines = wrap_count(body, 11.5, inner_text_w - 6)
        card_h = 20 + 16.2 + 2 + nlines * (11.5 * 1.4) + 4
        rect(slide, left_x, cur_y, col_w, card_h, fill=CARD, line=PANEL_BORDER, lw=1, radius=10)
        rect(slide, left_x + 12, cur_y + 10, 22, 22, fill="DBEAFE", radius=11,
             shape=MSO_SHAPE.OVAL)
        tf_num = text_frame(slide, left_x + 12, cur_y + 10, 22, 22, anchor="middle")
        add_rich(para(tf_num, first=True, align=PP_ALIGN.CENTER), str(idx + 1), 12, BLUE, bold=True)
        tf = text_frame(slide, left_x + 46, cur_y + 9, inner_text_w, card_h - 16)
        add_rich(para(tf, first=True, space_after=2), h3, 13.5, TEXT, bold=True)
        add_rich(para(tf, line_spacing=LS(1.4)), body, 11.5, SUB)
        cur_y += card_h + 10
    steps_bottom = cur_y - 10
    tools_y = steps_bottom + 10

    tools = [
        ("consultar_pedido", ""), ("actualizar_contacto", ""),
        ("crear_solicitud", ""), ("consultar_solicitud", ""),
        ("consultar_base_conocimiento", ""), ("registrar_oportunidad", ""),
        ("consultar_erp", " · simulada"), ("consultar_envio", " · simulada"),
        ("generar_pago", " · simulada"), ("sincronizar_crm_externo", " · simulada"),
    ]
    tool_w = (col_w - 7) / 2
    tool_h = 27
    for i, (tool, suffix) in enumerate(tools):
        row, col = divmod(i, 2)
        tx = left_x + col * (tool_w + 7)
        ty = tools_y + row * (tool_h + 7)
        rect(slide, tx, ty, tool_w, tool_h, fill=CARD, line=PANEL_BORDER, lw=1, radius=7)
        tf = text_frame(slide, tx + 8, ty, tool_w - 16, tool_h, anchor="middle", wrap=False)
        p = para(tf, first=True)
        add_run(p, tool, 10.5, BLUE_LIGHT, bold=False, font=MONO)
        if suffix:
            add_run(p, suffix, 11, LIGHT)
    tools_bottom = tools_y + 5 * tool_h + 4 * 7
    left_bottom = tools_bottom

    # Panel derecho
    panel_y = content_top
    panel_h = max(left_bottom - content_top, 500)
    rect(slide, right_x, panel_y, col_w, panel_h, fill=PANEL, line=PANEL_BORDER, lw=1, radius=14)

    tf_title = text_frame(slide, right_x + 22, panel_y + 20, col_w - 44, 24)
    add_rich(para(tf_title, first=True),
             "EVALUACIÓN DE JEV · 40 CASOS ETIQUETADOS", 17, BLUE_LIGHT, bold=True, spacing=1.0)
    kpi_top = panel_y + 20 + 20.4 + 14
    kpis = [
        ("0.85", "Accuracy", GREEN),
        ("0.902", "Macro F1", GREEN),
        ("1.00", "Recall de escalado", GREEN),
        ("0.78 s", "Por decisión en GPU", BLUE),
    ]
    kpi_w = (col_w - 44 - 12) / 2
    kpi_h = 62
    for idx, (value, label, color) in enumerate(kpis):
        row, col = divmod(idx, 2)
        kx = right_x + 22 + col * (kpi_w + 12)
        ky = kpi_top + row * (kpi_h + 12)
        rect(slide, kx, ky, kpi_w, kpi_h, fill=PANEL, line=PANEL_BORDER, lw=1, radius=10)
        tfoot = text_frame(slide, kx + 12, ky + 9, kpi_w - 24, 18)
        add_rich(para(tfoot, first=True), value, 24, color, bold=True)
        tlab = text_frame(slide, kx + 12, ky + 37, kpi_w - 24, 16)
        add_rich(para(tlab, first=True), label.upper(), 10.5, MUTED, spacing=0.6)

    items_top = kpi_top + 2 * kpi_h + 12 + 18
    tf_items = text_frame(slide, right_x + 22, items_top, col_w - 44, panel_y + panel_h - items_top - 18)
    right_items = [
        ("Calibración medida",
         "El barrido del umbral `noul` muestra una meseta entre 0.65 y 0.95 (precisión 0.80, recall 1.0): "
         "con 0.7 no se pierde ningún caso que requiera humano. En CPU la misma decisión tarda 34–43 s; "
         "con la GPU (14 capas) baja a menos de 1 s."),
        ("Invariantes de seguridad",
         "Un pedido solo se consulta si pertenece al contacto de la conversación; la actualización de "
         "contacto acepta solo campos permitidos y valida el correo; toda decisión y herramienta queda en `action_logs`."),
        ("RAG con pgvector",
         "Embeddings reales con `nomic-embed-text` (768 dimensiones) y búsqueda coseno en PostgreSQL; "
         "el arranque alinea la columna con el modelo y recalcula si cambia."),
    ]
    for idx, (h3, body) in enumerate(right_items):
        add_rich(para(tf_items, first=(idx == 0), space_after=3), h3, 15, TEXT, bold=True)
        add_rich(para(tf_items, space_after=(16 if idx < len(right_items) - 1 else 0),
                       line_spacing=LS(1.45)), body, 13, ITEM)

    footer(slide, "docs/EVALUACION_JEV.md · reports/jev_evaluation_clef.json", "4 / 6")
    slide.notes_slide.notes_text_frame.text = (
        "Flujo: entra el mensaje, JEV clasifica con preguntas tipadas, el orquestador decide y el agente "
        "actúa. Evaluación sobre 40 casos: accuracy 0.85, macro F1 0.902 y recall de escalado 1.00. "
        f"Suite automatizada: {tests_passed} pruebas pasando y {tests_skipped} opt-in omitidas "
        f"({tests_total} en total)."
    )
    return slide


# --------------------------------------------------------------------------- #
# Lámina 5 · AI Development Log
# --------------------------------------------------------------------------- #
def slide_ai_log(prs):
    slide = new_slide(prs)
    header(slide, "04 · IA Development Log",
           ["Humano + agentes: 8 días, 18 hitos y trazabilidad"], content_top=112)

    content_top = 118
    gap = 22
    left_w = 336
    left_x = PADX
    right_x = PADX + left_w + gap
    right_w = CONTENT_W - left_w - gap
    total_h = 432

    tf = text_frame(slide, left_x, content_top, left_w, 18)
    add_rich(para(tf, first=True), "CONVENCIÓN DE AUTORÍA", 12, BLUE, bold=True, spacing=1.6)
    card_top = content_top + 26
    card_h = (total_h - 26 - 12) / 2
    cards = [
        ("HUMANO", GREEN, "quién pide y decide", [
            "Peticiones, decisiones y configuración.",
            "OAuth en Google Cloud, Gmail y QR de WhatsApp.",
            "Merge commits de PR (`alosslessdev`).",
        ]),
        ("AGENTE", BLUE, "quién construye y verifica", [
            "Código, docs y PPTX con asistentes y subagentes.",
            "Rama + commit convencional por cambio.",
            "Registro en AI log, CHANGELOG y SPECS.",
        ]),
    ]
    for idx, (title, color, subtitle, items) in enumerate(cards):
        y = card_top + idx * (card_h + 12)
        rect(slide, left_x, y, left_w, card_h, fill=PANEL, line=PANEL_BORDER, lw=1, radius=12)
        rect(slide, left_x + 0.5, y + 12, 3, card_h - 24, fill=color)
        tf_card = text_frame(slide, left_x + 18, y + 14, left_w - 36, card_h - 28)
        add_rich(para(tf_card, first=True, space_after=2), title, 16, color, bold=True, spacing=1.0)
        add_rich(para(tf_card, space_after=8), subtitle, 11, MUTED)
        for item_idx, item in enumerate(items):
            p = para(tf_card, space_after=(5 if item_idx < len(items) - 1 else 0),
                     line_spacing=LS(1.35))
            add_run(p, "• ", 11.5, color, bold=True)
            add_rich(p, item, 11.5, LIGHT)

    tf = text_frame(slide, right_x, content_top, right_w, 18)
    add_rich(para(tf, first=True), "18 ENTRADAS · 08–16 DIC 2026", 12, BLUE, bold=True, spacing=1.6)
    tl_top = content_top + 26
    tl_gap = 8
    row_h = (total_h - 26 - 4 * tl_gap) / 5
    rows = [
        ("08–09 dic", "Base ejecutable",
         "API, agentes, RAG, UI y tests · JEV con opencode · adaptadores de canal.", GREEN),
        ("10–12 dic", "Datos, evaluación e inferencia",
         "pgvector y colas Redis · embeddings reales, evaluación y Docker · Clef local en GPU y calibración.", BLUE),
        ("13–14 dic", "Diseño y documentación",
         "Diagrama de arquitectura y documentación inicial del proyecto.", AMBER),
        ("15 dic", "Canales reales",
         "Gmail OAuth+refresh, watch INBOX/SPAM, Pub/Sub y túnel · anti-bucles, rebotes y RFC 2047 · "
         "WhatsApp Baileys con dos sesiones y resolución LID.", BLUE),
        ("16 dic", "Cierre y endurecimiento",
         "Identidad multi-canal · herramientas externas simuladas · SLA, cola y avisos · specs y PPTX · "
         "opencode · supervisores Pinggy/ngrok.", GREEN),
    ]
    for idx, (date, title, body, color) in enumerate(rows):
        y = tl_top + idx * (row_h + tl_gap)
        rect(slide, right_x, y, right_w, row_h, fill=CARD, line=PANEL_BORDER, lw=1, radius=10)
        rect(slide, right_x + 12, y + 12, 96, 28, fill="EEF3F9", radius=14)
        tf_date = text_frame(slide, right_x + 12, y + 12, 96, 28, anchor="middle", wrap=False)
        add_rich(para(tf_date, first=True, align=PP_ALIGN.CENTER), date, 11, color, bold=True)
        tf_row = text_frame(slide, right_x + 124, y + 9, right_w - 138, row_h - 14)
        add_rich(para(tf_row, first=True, space_after=2), title, 13, TEXT, bold=True)
        add_rich(para(tf_row, line_spacing=LS(1.35)), body, 11, SUB)

    strip_y = content_top + total_h + 10
    strip_h = 66
    rect(slide, PADX, strip_y, CONTENT_W, strip_h, fill=STRIP_BG, line=STRIP_BORDER,
         lw=1, radius=10)
    tf_strip = text_frame(slide, PADX + 18, strip_y + 9, CONTENT_W - 36, strip_h - 18)
    p = para(tf_strip, first=True, space_after=3)
    add_run(p, "TRAZABILIDAD Y VERIFICACIÓN   ", 11.5, BLUE_LIGHT, bold=True, spacing=1.0)
    add_rich(p, "18 hitos registrados · rama + PR + commit identificable · revisión del estudiante en cada etapa.", 11.5, LIGHT)
    p = para(tf_strip, line_spacing=LS(1.3))
    add_rich(p, "Verificación por hito: `pytest`, Gmail real y E2E de WhatsApp, evaluación JEV con 40 casos, "
                "UI en navegador y CI GitHub Actions en Python 3.11/3.12.", 11.5, SUB)

    footer(slide, "AI_DEVELOPMENT_LOG.md · docs/SPECS/ai-log.md", "5 / 6")
    slide.notes_slide.notes_text_frame.text = (
        "Resumen del AI Development Log: 18 entradas del 8 al 16 de diciembre. "
        "Humano define alcance, OAuth, QR y merge commits; agentes implementan código, docs y PPTX, "
        "verificados por el estudiante. Fases: base, datos/IA, documentación, canales reales y cierre."
    )
    return slide


# --------------------------------------------------------------------------- #
# Lámina 6 · Números de entrega: issues, PRs y autoría de commits
# --------------------------------------------------------------------------- #
def slide_delivery_metrics(prs):
    slide = new_slide(prs)
    header(slide, "05 · Entrega y trazabilidad",
           ["Números de entrega: issues, PRs y autoría de commits"], content_top=112)

    content_top = 118
    gap = 16
    card_w = (CONTENT_W - 2 * gap) / 3
    card_h = 136
    kpis = [
        ("ISSUES", "7 / 7", "CERRADOS · 100%", "2 humano · 5 agente · GitHub Issues", GREEN),
        ("COMMITS", "71", "IDENTIFICABLES", "17 humano · 54 agente · rama main", BLUE),
        ("PULL REQUESTS", "17 / 17", "MERGEADOS · 100%", "cada PR con merge commit y rama propia", GREEN),
    ]
    for idx, (label, value, status, detail, color) in enumerate(kpis):
        x = PADX + idx * (card_w + gap)
        rect(slide, x, content_top, card_w, card_h, fill=PANEL, line=PANEL_BORDER,
             lw=1, radius=12)
        tf = text_frame(slide, x + 18, content_top + 14, card_w - 36, 16)
        add_rich(para(tf, first=True), label, 11.5, BLUE, bold=True, spacing=1.6)
        tf = text_frame(slide, x + 18, content_top + 34, card_w - 36, 50)
        add_rich(para(tf, first=True), value, 36, TEXT, bold=True)
        tf = text_frame(slide, x + 18, content_top + 86, card_w - 36, 17)
        add_rich(para(tf, first=True), status, 11.5, color, bold=True, spacing=0.8)
        tf = text_frame(slide, x + 18, content_top + 106, card_w - 36, 18)
        add_rich(para(tf, first=True), detail, 10.5, MUTED)

    panels_y = content_top + card_h + 18
    panels_h = 246
    left_w = 460
    right_x = PADX + left_w + 18
    right_w = CONTENT_W - left_w - 18

    # Panel izquierdo: estado y autoría de issues
    rect(slide, PADX, panels_y, left_w, panels_h, fill=PANEL, line=PANEL_BORDER,
         lw=1, radius=12)
    tf = text_frame(slide, PADX + 20, panels_y + 18, left_w - 40, 20)
    add_rich(para(tf, first=True), "ISSUES · ESTADO Y AUTORÍA", 13, BLUE_LIGHT,
             bold=True, spacing=1.2)
    tf = text_frame(slide, PADX + 20, panels_y + 40, left_w - 40, 16)
    add_rich(para(tf, first=True), "7 issues registrados · 0 abiertos al cierre", 11, MUTED)
    tf = text_frame(slide, PADX + 20, panels_y + 74, left_w - 40, 16)
    add_rich(para(tf, first=True), "ESTADO   7 / 7 CERRADOS (100%)", 11.5, GREEN, bold=True)
    bar_x = PADX + 20
    bar_w = left_w - 40
    rect(slide, bar_x, panels_y + 98, bar_w, 12, fill="E2E8F0", radius=6)
    rect(slide, bar_x, panels_y + 98, bar_w, 12, fill=GREEN, radius=6)
    tf = text_frame(slide, PADX + 20, panels_y + 132, left_w - 40, 16)
    add_rich(para(tf, first=True), "AUTORÍA   HUMANO 2 (29%) · AGENTE 5 (71%)", 11.5, BLUE_LIGHT, bold=True)
    human_w = bar_w * 2 / 7
    rect(slide, bar_x, panels_y + 156, human_w - 2, 12, fill=GREEN, radius=6)
    rect(slide, bar_x + human_w, panels_y + 156, bar_w - human_w, 12, fill=BLUE, radius=6)
    legend_y = panels_y + 178
    rect(slide, bar_x, legend_y + 4, 9, 9, fill=GREEN)
    tf = text_frame(slide, bar_x + 15, legend_y, 150, 16)
    add_rich(para(tf, first=True), "Humano · 2 issues", 11, LIGHT)
    rect(slide, bar_x + 190, legend_y + 4, 9, 9, fill=BLUE)
    tf = text_frame(slide, bar_x + 205, legend_y, 180, 16)
    add_rich(para(tf, first=True), "Agente · 5 issues", 11, LIGHT)
    tf = text_frame(slide, PADX + 20, panels_y + 208, left_w - 40, 18)
    add_rich(para(tf, first=True), "GitHub Issues #1–#8 (7 cerrados; #7 es pull request).", 10.5, FAINT)

    # Panel derecho: desglose de commits humano / agente
    rect(slide, right_x, panels_y, right_w, panels_h, fill=PANEL, line=PANEL_BORDER,
         lw=1, radius=12)
    tf = text_frame(slide, right_x + 20, panels_y + 18, right_w - 40, 20)
    add_rich(para(tf, first=True), "COMMITS · AUTORÍA IDENTIFICABLE", 13, BLUE_LIGHT,
             bold=True, spacing=1.2)
    tf = text_frame(slide, right_x + 20, panels_y + 40, right_w - 40, 16)
    add_rich(para(tf, first=True), "git rev-list --count HEAD · rama main", 11, MUTED)
    bar_x2 = right_x + 20
    bar_w2 = right_w - 40
    human_w2 = bar_w2 * 17 / 71
    rect(slide, bar_x2, panels_y + 72, bar_w2, 26, fill="E2E8F0", radius=8)
    rect(slide, bar_x2, panels_y + 72, human_w2 - 2, 26, fill=GREEN, radius=8)
    rect(slide, bar_x2 + human_w2, panels_y + 72, bar_w2 - human_w2, 26, fill=BLUE, radius=8)
    tf = text_frame(slide, bar_x2, panels_y + 74, human_w2 - 8, 22, anchor="middle", wrap=False)
    add_rich(para(tf, first=True, align=PP_ALIGN.CENTER), "17", 12, "FFFFFF", bold=True)
    tf = text_frame(slide, bar_x2 + human_w2, panels_y + 74, bar_w2 - human_w2 - 8, 22,
                    anchor="middle", wrap=False)
    add_rich(para(tf, first=True, align=PP_ALIGN.CENTER), "54", 12, "FFFFFF", bold=True)

    mini_gap = 14
    mini_w = (bar_w2 - mini_gap) / 2
    mini_y = panels_y + 112
    mini_h = 116
    mini = [
        (bar_x2, "HUMANO · 17 (23.9%)", GREEN, [
            "Merge commits de PR firmados por `alosslessdev`.",
            "Integran cada rama en `main` con historial visible.",
        ]),
        (bar_x2 + mini_w + mini_gap, "AGENTE · 54 (76.1%)", BLUE, [
            "Commits `feat`, `fix`, `test`, `docs`, `chore` y merges de rama.",
            "Registrados en AI log, CHANGELOG y SPECS.",
        ]),
    ]
    for mx, title, color, items in mini:
        rect(slide, mx, mini_y, mini_w, mini_h, fill=CARD, line=PANEL_BORDER, lw=1, radius=10)
        tf = text_frame(slide, mx + 14, mini_y + 12, mini_w - 28, mini_h - 22)
        add_rich(para(tf, first=True, space_after=5), title, 12.5, color, bold=True)
        for idx, item in enumerate(items):
            p = para(tf, space_after=(4 if idx < len(items) - 1 else 0), line_spacing=LS(1.35))
            add_run(p, "• ", 11, color, bold=True)
            add_rich(p, item, 11, LIGHT)

    strip_y = panels_y + panels_h + 14
    strip_h = 92
    rect(slide, PADX, strip_y, CONTENT_W, strip_h, fill=STRIP_BG, line=STRIP_BORDER,
         lw=1, radius=10)
    tf_strip = text_frame(slide, PADX + 18, strip_y + 10, CONTENT_W - 36, strip_h - 18)
    p = para(tf_strip, first=True, space_after=4)
    add_run(p, "MÉTODO DE CONTEO   ", 11.5, BLUE_LIGHT, bold=True, spacing=1.0)
    add_rich(p, "Git history de `main`: 71 commits = 17 merge commits de PR (humano) + 54 commits de desarrollo/rama (agente). "
                "Issues y PRs consultados vía GitHub API.", 11.5, LIGHT)
    p = para(tf_strip, space_after=4, line_spacing=LS(1.3))
    add_run(p, "AL CIERRE   ", 11.5, BLUE_LIGHT, bold=True, spacing=1.0)
    add_rich(p, "7/7 issues cerrados · 17/17 PRs mergeados · CI verde en Python 3.11/3.12 · "
                "fuente reproducible con `git rev-list`, `gh issue list` y `gh pr list`.", 11.5, SUB)
    p = para(tf_strip, line_spacing=LS(1.25))
    add_rich(p, "Nota: las cifras incluyen el PR de esta presentación (16 dic 2026).", 10.5, FAINT)

    footer(slide, "GitHub Issues · Pull requests · git rev-list --count HEAD", "6 / 6")
    slide.notes_slide.notes_text_frame.text = (
        "Números de la entrega: 7 issues cerrados (2 humano, 5 agente), 71 commits identificables "
        "(17 merge commits de PR por humano, 54 commits de desarrollo/rama por agente), 17 PRs mergeados "
        "y CI verde en Python 3.11/3.12. Las cifras incluyen este PR."
    )
    return slide


# --------------------------------------------------------------------------- #
def main(out_path: Path):
    prs = Presentation()
    prs.slide_width = E(W)
    prs.slide_height = E(H)
    slide_cover(prs)
    slide_problem(prs)
    slide_architecture(prs)
    slide_jev(prs)
    slide_ai_log(prs)
    slide_delivery_metrics(prs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out_path)
    print(f"Escrito {out_path} ({out_path.stat().st_size} bytes, {len(prs.slides)} láminas)")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "docs" / "PRESENTACION.pptx"
    main(target)
