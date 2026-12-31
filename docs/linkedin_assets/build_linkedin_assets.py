"""Build custom LinkedIn cover banner (1584x396) and 7-slide WDS Showcase PDF.

Runs with WDS_UI\\.venv\\Scripts\\python.exe -B. Zero changes to WDS_Package_v2 or WDS_UI.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WORKSPACE = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent
UI_CAPTURES_DIR = OUT_DIR / "ui_captures"

BANNER_BG_PATH = Path(
    r"C:\Users\javad\.gemini\antigravity-cli\brain\664afcf3-f0a3-4daf-8348-ccd1dcaa01a2\linkedin_water_engineering_banner_bg_1798734491052.jpg"
)
BANNER_OUT = OUT_DIR / "linkedin_banner_1584x396.png"
PDF_OUT = OUT_DIR / "WDS_Studio_and_Core_Engine_Showcase.pdf"

# Authoritative verified figures from validated workspace runs
FIG_TRANSMISSION = (
    WORKSPACE
    / r"WDS_UI\workspace_runs\altofonte_20261222_215608\Module_0_Transmission_Exe1\01_transmission_profile.png"
)
FIG_PRESSURE = (
    WORKSPACE
    / r"WDS_UI\workspace_runs\altofonte_mode1_validated_20261211_162227\Module_A_WDS\03_Figures\02_pressure_profile_comparison.png"
)
FIG_WDS_HGL = (
    WORKSPACE
    / r"WDS_UI\workspace_runs\altofonte_mode1_validated_20261211_162227\Module_A_WDS\03_Figures\05_wds_longitudinal_hgl_profile.png"
)
FIG_EPS = (
    WORKSPACE
    / r"WDS_UI\workspace_runs\altofonte_mode1_validated_20261211_162227\Module_A_WDS\03_Figures\04_eps_tank_balance.png"
)
FIG_TRUNK_SEWER = (
    WORKSPACE
    / r"WDS_UI\workspace_runs\altofonte_mode1_validated_20261211_162227\Module_B_Drainage\02_Report\01_trunk_sewer_longitudinal_profile.png"
)

UI_TAB1 = UI_CAPTURES_DIR / "ui_tab1_gis.png"
UI_TAB4 = UI_CAPTURES_DIR / "ui_tab4_drainage.png"
UI_TAB6 = UI_CAPTURES_DIR / "ui_tab6_results.png"

# Palette
NAVY_DEEP = "#08182E"
NAVY = "#0B1F3A"
NAVY_CARD = "#0F2942"
NAVY_BORDER = "#1E3A5F"
TEAL_DARK = "#0D9488"
TEAL = "#14B8A6"
TEAL_BRIGHT = "#2DD4BF"
CYAN_SOFT = "#38BDF8"
CANVAS = "#F8FAFC"
WHITE = "#FFFFFF"
SLATE_900 = "#0F172A"
SLATE_800 = "#1E293B"
SLATE_600 = "#475569"
SLATE_500 = "#64748B"
SLATE_300 = "#CBD5E1"
SLATE_200 = "#E2E8F0"
SLATE_100 = "#F1F5F9"
AMBER = "#D97706"

FONT_REGULAR = r"C:\Windows\Fonts\segoeui.ttf"
FONT_SEMIBOLD = r"C:\Windows\Fonts\seguisb.ttf"
FONT_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"
FONT_LIGHT = r"C:\Windows\Fonts\segoeuil.ttf"


def _register_matplotlib_fonts() -> str:
    for fpath in (FONT_REGULAR, FONT_SEMIBOLD, FONT_BOLD, FONT_LIGHT):
        if Path(fpath).exists():
            font_manager.fontManager.addfont(fpath)
    plt.rcParams["font.family"] = "Segoe UI"
    plt.rcParams["axes.unicode_minus"] = False
    return "Segoe UI"


def build_banner() -> Path:
    """Create crisp 1584x396 LinkedIn banner using generated bg + safe-zone typography."""
    target_w, target_h = 1584, 396
    bg = Image.open(BANNER_BG_PATH).convert("RGBA")
    bw, bh = bg.size

    # Crop vertical band centered around the glowing hydraulic network (slightly lower center)
    crop_h = int(round(bw * (target_h / target_w)))
    crop_h = min(crop_h, bh)
    cy = int(bh * 0.50)
    y0 = max(0, min(bh - crop_h, cy - crop_h // 2))
    cropped = bg.crop((0, y0, bw, y0 + crop_h)).resize((target_w, target_h), Image.Resampling.LANCZOS)

    # Subtle contrast overlay on center-right where typography lives (keeps left third clean)
    overlay = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    arr = np.zeros((target_h, target_w, 4), dtype=np.uint8)
    x_grid = np.linspace(0.0, 1.0, target_w)
    # Smooth feathered dark veil (zero hard vertical seam) over center-right so typography pops
    x_grid = np.linspace(0.0, 1.0, target_w)
    alpha_x = np.interp(
        x_grid,
        [0.0, 0.20, 0.34, 0.68, 0.90, 1.0],
        [0.0, 18.0, 118.0, 96.0, 32.0, 18.0],
    )
    arr[:, :, 0] = 6
    arr[:, :, 1] = 20
    arr[:, :, 2] = 39
    arr[:, :, 3] = np.clip(alpha_x, 0, 255).astype(np.uint8)[None, :]
    overlay = Image.fromarray(arr, mode="RGBA")
    canvas = Image.alpha_composite(cropped, overlay)

    draw = ImageDraw.Draw(canvas)

    # Top thin teal accent bar for executive framing
    draw.rectangle([0, 0, target_w, 4], fill=(20, 184, 166, 230))
    # Subtle vertical accent line separating avatar safe zone from typography
    draw.rectangle([476, 86, 480, 304], fill=(45, 212, 191, 215))

    f_eyebrow = ImageFont.truetype(FONT_SEMIBOLD, 19)
    f_name = ImageFont.truetype(FONT_BOLD, 54)
    f_sub = ImageFont.truetype(FONT_REGULAR, 23)
    f_pill = ImageFont.truetype(FONT_SEMIBOLD, 18)

    tx = 508
    # Eyebrow
    draw.text(
        (tx, 90),
        "COMPUTATIONAL HYDRAULICS  ·  DIGITAL WATER SYSTEMS",
        font=f_eyebrow,
        fill=(45, 212, 191, 255),
    )
    # Main Name
    draw.text(
        (tx, 126),
        "Javad Golestani Nasab, MSc",
        font=f_name,
        fill=(255, 255, 255, 255),
    )
    # Subtitle
    draw.text(
        (tx, 198),
        "Pressurized WDS  ·  PRV Zoning  ·  Urban Drainage  ·  Extreme Rainfall Hydrology  ·  GIS",
        font=f_sub,
        fill=(203, 213, 225, 255),
    )

    # Clean tech pill strip
    pills = ["EPANET 2.2", "EPA SWMM 5.2", "HEC-RAS", "Python", "GIS / DEM", "Streamlit"]
    px = tx
    py = 256
    pill_h = 38
    for label in pills:
        bbox = draw.textbbox((0, 0), label, font=f_pill)
        tw = bbox[2] - bbox[0]
        pw = tw + 30
        draw.rounded_rectangle(
            [px, py, px + pw, py + pill_h],
            radius=19,
            fill=(11, 31, 58, 210),
            outline=(45, 212, 191, 165),
            width=1,
        )
        draw.text((px + 15, py + 7), label, font=f_pill, fill=(241, 245, 249, 255))
        px += pw + 12

    # Subtle bottom-right credential tag
    f_tag = ImageFont.truetype(FONT_REGULAR, 16)
    tag = "University of Messina  ·  Italy"
    tb = draw.textbbox((0, 0), tag, font=f_tag)
    draw.text((target_w - (tb[2] - tb[0]) - 40, target_h - 36), tag, font=f_tag, fill=(148, 163, 184, 230))

    canvas.convert("RGB").save(BANNER_OUT, format="PNG", optimize=True)
    return BANNER_OUT


# ---------------------------------------------------------------------------
# Slide Helper Primitives (16:9 canvas: 13.333 x 7.5 in, normalized coords 0..1)
# ---------------------------------------------------------------------------
FIG_W, FIG_H = 13.333, 7.5
ASPECT = FIG_W / FIG_H


def _new_slide(bg_color: str = CANVAS):
    fig = plt.figure(figsize=(FIG_W, FIG_H), facecolor=bg_color)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_facecolor(bg_color)
    return fig, ax


def _round_card(ax, x, y, w, h, facecolor=WHITE, edgecolor=SLATE_200, lw=1.0, radius=0.014, zorder=2):
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=lw,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def _add_slide_chrome(ax, slide_num: int, total: int, kicker: str, title: str, subtitle: str = ""):
    # Top navy bar
    ax.add_patch(Rectangle((0, 0.89), 1.0, 0.11, facecolor=NAVY, edgecolor="none", zorder=1))
    ax.add_patch(Rectangle((0, 0.884), 1.0, 0.006, facecolor=TEAL, edgecolor="none", zorder=2))

    ax.text(0.036, 0.962, kicker.upper(), fontsize=8.8, fontweight="bold", color=TEAL_BRIGHT, va="center")
    ax.text(0.036, 0.923, title, fontsize=19.5, fontweight="bold", color=WHITE, va="center")
    if subtitle:
        ax.text(0.964, 0.923, subtitle, fontsize=9.8, color=SLATE_300, ha="right", va="center")

    # Footer
    ax.add_patch(Rectangle((0, 0), 1.0, 0.044, facecolor=SLATE_100, edgecolor="none", zorder=1))
    ax.add_patch(Rectangle((0, 0.044), 1.0, 0.002, facecolor=SLATE_200, edgecolor="none", zorder=2))
    ax.text(
        0.036,
        0.022,
        "Sustainable Water System  ·  WDS_Package_v2 & WDS Studio  ·  Javad Golestani Nasab, MSc  (linkedin.com/in/javad-golestani-nasab)",
        fontsize=8.0,
        color=SLATE_500,
        va="center",
    )
    ax.text(0.964, 0.022, f"{slide_num} / {total}", fontsize=8.5, fontweight="bold", color=NAVY, ha="right", va="center")


def _embed_image_fit(fig, ax, img_path: Path, x: float, y: float, w: float, h: float, pad: float = 0.008,
                     caption: str = "", border_color: str = SLATE_200, bg_color: str = WHITE,
                     crop_top_px: int = 0):
    """Place an image inside a rounded card preserving exact pixel aspect ratio."""
    _round_card(ax, x, y, w, h, facecolor=bg_color, edgecolor=border_color, lw=1.0, radius=0.010, zorder=2)

    cap_h = 0.036 if caption else 0.0
    box_x = x + pad
    box_y = y + pad + cap_h
    box_w = w - 2 * pad
    box_h = h - 2 * pad - cap_h

    im = Image.open(img_path).convert("RGB")
    if crop_top_px > 0:
        im = im.crop((0, crop_top_px, im.size[0], im.size[1]))
    iw, ih = im.size
    img_aspect = iw / ih
    box_aspect = (box_w * FIG_W) / (box_h * FIG_H)

    if img_aspect >= box_aspect:
        draw_w = box_w
        draw_h = (box_w * FIG_W / img_aspect) / FIG_H
    else:
        draw_h = box_h
        draw_w = (box_h * FIG_H * img_aspect) / FIG_W

    left = box_x + (box_w - draw_w) / 2.0
    bottom = box_y + (box_h - draw_h) / 2.0
    iax = fig.add_axes([left, bottom, draw_w, draw_h], zorder=4)
    iax.imshow(im, interpolation="lanczos")
    iax.axis("off")

    if caption:
        ax.text(
            x + w / 2.0,
            y + cap_h * 0.56,
            caption,
            fontsize=8.2,
            color=SLATE_600,
            ha="center",
            va="center",
            fontweight="semibold",
            zorder=5,
        )


def _make_slide_1():
    fig, ax = _new_slide(NAVY_DEEP)
    # Place subtle banner background image across full slide
    bg = Image.open(BANNER_BG_PATH).convert("RGBA").resize((1920, 1080), Image.Resampling.LANCZOS)
    arr = np.zeros((1080, 1920, 4), dtype=np.uint8)
    arr[:, :, 0] = 6
    arr[:, :, 1] = 19
    arr[:, :, 2] = 38
    arr[:, :, 3] = 135
    bg = Image.alpha_composite(bg, Image.fromarray(arr, mode="RGBA"))
    bax = fig.add_axes([0, 0, 1, 1], zorder=0)
    bax.imshow(bg)
    bax.axis("off")

    ax.set_zorder(2)
    ax.patch.set_alpha(0.0)

    # Top accent bar
    ax.add_patch(Rectangle((0, 0.99), 1.0, 0.01, facecolor=TEAL, edgecolor="none"))

    # Eyebrow badge
    _round_card(ax, 0.055, 0.805, 0.365, 0.046, facecolor=NAVY_CARD, edgecolor=TEAL, lw=1.2, radius=0.022)
    ax.text(
        0.2375,
        0.828,
        "PORTFOLIO SHOWCASE  ·  MUNICIPAL WATER CYCLE",
        fontsize=8.6,
        fontweight="bold",
        color=TEAL_BRIGHT,
        ha="center",
        va="center",
    )

    # Main Title
    ax.text(0.055, 0.715, "Sustainable Water System", fontsize=38, fontweight="bold", color=WHITE, va="center")
    ax.text(
        0.055,
        0.625,
        "Dual-Solver Municipal Water Cycle Engine (WDS_Package_v2)\n& Interactive Engineering Studio (WDS_UI)",
        fontsize=17.5,
        color=SLATE_300,
        va="center",
        linespacing=1.45,
    )

    # Teal divider line
    ax.add_patch(Rectangle((0.055, 0.542), 0.12, 0.006, facecolor=TEAL_BRIGHT, edgecolor="none"))

    ax.text(
        0.055,
        0.486,
        "From raw terrain (DEM/DSM), OpenStreetMap & extreme rainfall records\n"
        "to regulator-ready EPANET 2.2 & EPA SWMM 5.2.4 hydraulic models — automated in Python.",
        fontsize=12.6,
        color="#E2E8F0",
        va="center",
        linespacing=1.5,
    )

    # 4 KPI Cards across bottom
    kpis = [
        ("98 Modules", "~46,300 LOC Python\nHeadless Core + Studio UI"),
        ("139 Tests", "Automated pytest +\nStreamlit AppTest Suite"),
        ("2 C-DLL Solvers", "Native EPANET 2.2 &\nEPA SWMM 5.2.4 Bindings"),
        ("Full Water Cycle", "Modules 0, A & B\nAltofonte Case Validated"),
    ]
    cw = 0.21
    gap = 0.018
    x0 = 0.055
    for idx, (val, desc) in enumerate(kpis):
        cx = x0 + idx * (cw + gap)
        _round_card(ax, cx, 0.185, cw, 0.195, facecolor="#0D233D", edgecolor=NAVY_BORDER, lw=1.3, radius=0.014)
        ax.add_patch(Rectangle((cx, 0.371), cw, 0.009, facecolor=TEAL_BRIGHT, edgecolor="none", zorder=3))
        ax.text(cx + cw / 2, 0.305, val, fontsize=19.5, fontweight="bold", color=WHITE, ha="center", va="center")
        ax.text(cx + cw / 2, 0.235, desc, fontsize=9.5, color=SLATE_300, ha="center", va="center", linespacing=1.35)

    # Author bar
    ax.add_patch(Rectangle((0, 0), 1.0, 0.095, facecolor="#061224", edgecolor="none"))
    ax.add_patch(Rectangle((0, 0.095), 1.0, 0.002, facecolor=NAVY_BORDER, edgecolor="none"))
    ax.text(
        0.055,
        0.050,
        "Javad Golestani Nasab, MSc   |   Sustainable Engineering for Water-related Risks   |   University of Messina, Italy",
        fontsize=10.8,
        fontweight="semibold",
        color=WHITE,
        va="center",
    )
    ax.text(
        0.945,
        0.050,
        "linkedin.com/in/javad-golestani-nasab   ·   1 / 7",
        fontsize=9.5,
        color=TEAL_BRIGHT,
        ha="right",
        va="center",
    )
    return fig


def _make_slide_2():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        2,
        7,
        "Software & Systems Architecture",
        "Headless Core Engine — WDS_Package_v2",
        "Clean Layered Python Architecture · Zero UI Coupling",
    )

    # Intro line
    ax.text(
        0.036,
        0.843,
        "Designed as a reusable, location-agnostic engineering package (not a one-off spreadsheet or script) — powering both CLI automation and the Streamlit Studio.",
        fontsize=10.4,
        color=SLATE_600,
        va="center",
    )

    cols = [
        (
            "1 · SPATIAL & TERRAIN",
            "#0369A1",
            "spatial/",
            [
                ("OpenStreetMap Intake", "osmium PBF + Overpass street\ngraph routing & node snapping"),
                ("TINITALY 10 m DEM", "GeoTIFF bilinear sampling &\nvertical uncertainty σ_DEM"),
                ("Google GEM-15 v1.1", "15 m bare-earth DTM + surface\nDSM acquired via STAC API"),
                ("Sicily PTA / SIPTAS", "EPSG:23033 ED50 reference &\nCRS/UTM metric projection"),
                ("Topology Discretizer", "Road-aligned polylines, reaches\n& junction DEM elevations"),
            ],
        ),
        (
            "2 · HYDRAULICS & DRAINAGE",
            TEAL_DARK,
            "hydraulics/ · remediation/ · drainage/",
            [
                ("Module 0 (Spring Box)", "Sedimentation, V-notch weir,\nArt. 94 & water-hammer checks"),
                ("Reservoir Siting & Balance", "6-step σ_DEM window, V_bal +\nfire + outage reserve storage"),
                ("PRV Zoning & Calibration", "Automated elevation zones &\nclosed-loop PRV optimization"),
                ("N-1 Resilience Audit", "Tarjan SPOF bridges, isolation\nvalves & PDA contingency sweep"),
                ("Module B Urban Drainage", "Bonaccorso 2020 GEV, Morbidelli\nSAF & egg-shaped ovoidale DAG"),
            ],
        ),
        (
            "3 · DUAL NATIVE C-API",
            "#1D4ED8",
            "solvers/ · bin/",
            [
                ("EPANET 2.2 (ctypes)", "epanet22.dll · solve_model()\nunified I/O & cleanup seam"),
                ("EPA SWMM 5.2.4 (ctypes)", "Thread-safe swmm5.dll wrapper\nwith global mutex call lock"),
                ("Header Provenance", "Parses epanet2*.h & consts.h\n(strict VERSION 52004 match)"),
                ("HydraulicGraph", "Status-aware active graph\n(excludes all CLOSED links)"),
                ("Fail-Closed QA/QC", "Canonical .rpt parser; rejects\nmissing continuity blocks"),
            ],
        ),
        (
            "4 · ORCHESTRATION & EXPORTS",
            "#0F766E",
            "water_cycle/ · reporting/",
            [
                ("WaterCycleRunner", "Modes 1 (A→B), 2 (WDS-Only)\n& 3 (Drainage-Only) pipelines"),
                ("Typed RunArchive", "Frozen dataclass discovery across\nflat and nested run layouts"),
                ("Native Model Files", "EPANET .inp/.rpt & EPA SWMM\n.inp/.rpt per scenario"),
                ("Executive Reports", "Excel QA/QC audits, Word/MD\nreports & 300-DPI PNG figures"),
                ("Geospatial Packaging", "Google Earth .kmz & complete\ndeliverables .zip archive"),
            ],
        ),
    ]

    cw = 0.214
    gap = 0.024
    x0 = 0.036
    top_y = 0.805
    card_h = 0.595
    y0 = top_y - card_h

    for idx, (stage, color, pkg, items) in enumerate(cols):
        cx = x0 + idx * (cw + gap)
        _round_card(ax, cx, y0, cw, card_h, facecolor=WHITE, edgecolor=SLATE_200, lw=1.2, radius=0.012)
        # Colored header strip
        _round_card(ax, cx, top_y - 0.072, cw, 0.072, facecolor=color, edgecolor=color, lw=0, radius=0.010, zorder=3)
        ax.add_patch(Rectangle((cx, top_y - 0.072), cw, 0.020, facecolor=color, edgecolor="none", zorder=3))
        ax.text(cx + cw / 2, top_y - 0.027, stage, fontsize=8.4, fontweight="bold", color=WHITE, ha="center", va="center", zorder=4)
        ax.text(cx + cw / 2, top_y - 0.055, pkg, fontsize=7.6, color="#E0F2FE", ha="center", va="center", zorder=4)

        # Bullet rows inside column
        ry = top_y - 0.118
        step = 0.098
        for title_txt, desc_txt in items:
            _round_card(ax, cx + 0.011, ry - 0.068, cw - 0.022, 0.080, facecolor=SLATE_100, edgecolor=SLATE_200, lw=0.6, radius=0.007, zorder=3)
            ax.add_patch(Rectangle((cx + 0.011, ry - 0.068), 0.004, 0.080, facecolor=color, edgecolor="none", zorder=4))
            ax.text(cx + 0.022, ry - 0.011, title_txt, fontsize=8.5, fontweight="bold", color=SLATE_800, va="center", zorder=4)
            ax.text(cx + 0.022, ry - 0.043, desc_txt, fontsize=7.1, color=SLATE_600, va="center", linespacing=1.28, zorder=4)
            ry -= step

        # Connecting arrow to next stage
        if idx < 3:
            ax.add_patch(
                FancyArrowPatch(
                    (cx + cw + 0.002, y0 + card_h * 0.5),
                    (cx + cw + gap - 0.002, y0 + card_h * 0.5),
                    arrowstyle="-|>,head_length=6,head_width=4",
                    color=TEAL_DARK,
                    linewidth=2.0,
                    zorder=5,
                )
            )

    # Bottom governance banner
    _round_card(ax, 0.036, 0.072, 0.928, 0.105, facecolor=NAVY, edgecolor=TEAL, lw=1.2, radius=0.010)
    pillars = [
        ("HEADLESS ISOLATION", "Zero Streamlit / Plotly imports inside\nWDS_Package_v2/ — enforced by pytest."),
        ("PROJECT CONFIGURATION", "Explicit, typed WDS & Drainage schemas\nvalidated by 5-stage Readiness Gate."),
        ("DUAL-ENGINE VERIFICATION", "Shared HydraulicGraph + fail-closed\nEPANET 2.2 ↔ EPA SWMM 5.2 continuity."),
        ("REPRODUCIBLE HYGIENE", "Pinned locked virtualenv, zero global\nmutations, 139 passing automated tests."),
    ]
    pw = 0.215
    for idx, (pt, pd) in enumerate(pillars):
        px = 0.056 + idx * 0.228
        if idx > 0:
            ax.add_patch(Rectangle((px - 0.010, 0.092), 0.0015, 0.064, facecolor=NAVY_BORDER, edgecolor="none"))
        ax.text(px, 0.144, pt, fontsize=8.0, fontweight="bold", color=TEAL_BRIGHT, va="center")
        ax.text(px, 0.106, pd, fontsize=7.8, color=SLATE_300, va="center", linespacing=1.35)

    return fig


def _make_slide_3():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        3,
        7,
        "Interactive Engineering Interface",
        "WDS Studio — Live Streamlit 1.68 Workspace",
        "Mode-Aware Engineering UI · Real Running Captures",
    )

    # Left primary hero screenshot (Tab 6 Results) + Right stacked (Tab 1 GIS & Tab 4 Drainage)
    if UI_TAB6.exists() and UI_TAB1.exists() and UI_TAB4.exists():
        _embed_image_fit(
            fig,
            ax,
            UI_TAB6,
            0.036,
            0.225,
            0.555,
            0.625,
            pad=0.008,
            caption="Results & Exports — Executive Compliance Banner, KPI Strip & Top-Pinned .kmz / .zip Downloads",
            border_color=SLATE_200,
        )
        _embed_image_fit(
            fig,
            ax,
            UI_TAB1,
            0.608,
            0.548,
            0.356,
            0.302,
            pad=0.007,
            caption="Tab 1 — Project & GIS Intake · Mode Selector & Readiness Bar",
            border_color=SLATE_200,
        )
        _embed_image_fit(
            fig,
            ax,
            UI_TAB4,
            0.608,
            0.225,
            0.356,
            0.302,
            pad=0.007,
            caption="Tab 4 — Module B Drainage · Bonaccorso (2020) GEV & Collector Setup",
            border_color=SLATE_200,
        )
    else:
        raise FileNotFoundError("Missing live UI screenshots in docs/linkedin_assets/ui_captures/")

    # Bottom feature cards
    feats = [
        ("Mode-Aware Workflow Tabs", "Dynamically adapts between Mode 1 (Full Cycle A→B),\nMode 2 (WDS-Only), and Mode 3 (Drainage-Only)."),
        ("5-Stage Pre-Flight Readiness", "Validates CRS projection, pipe catalogs, zero-assumption\ninputs, topology, and collector DAG graphs before run."),
        ("One-Click Deliverables", "Reopen any completed run archive; export EPANET/SWMM\nmodels, Excel audits, .kmz, reports & complete .zip."),
    ]
    fw = 0.298
    fgap = 0.017
    for i, (ft, fd) in enumerate(feats):
        fx = 0.036 + i * (fw + fgap)
        _round_card(ax, fx, 0.072, fw, 0.130, facecolor=WHITE, edgecolor=SLATE_200, lw=1.0, radius=0.010)
        ax.add_patch(Rectangle((fx, 0.194), fw, 0.008, facecolor=TEAL_DARK if i != 1 else "#0369A1", edgecolor="none", zorder=3))
        ax.text(fx + 0.016, 0.158, ft, fontsize=9.6, fontweight="bold", color=NAVY, va="center")
        ax.text(fx + 0.016, 0.108, fd, fontsize=8.0, color=SLATE_600, va="center", linespacing=1.35)

    return fig


def _make_slide_4():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        4,
        7,
        "Module A · Pressurized Water Distribution & Resilience",
        "Automated PRV Zoning & Longitudinal HGL Remediation",
        "Case Study: Comune di Altofonte (Palermo, Sicily)",
    )

    _embed_image_fit(
        fig,
        ax,
        FIG_PRESSURE,
        0.036,
        0.228,
        0.456,
        0.625,
        pad=0.007,
        caption="Before vs. After Remediation: Unzoned Baseline vs. PRV-Zoned Network (EPANET 2.2)",
        border_color=SLATE_200,
    )
    _embed_image_fit(
        fig,
        ax,
        FIG_WDS_HGL,
        0.508,
        0.228,
        0.456,
        0.625,
        pad=0.007,
        caption="Longitudinal WDS Piezometric HGL Profile Across Cascading Pressure-Reducing Valves",
        border_color=SLATE_200,
    )

    # Bottom metrics strip
    stats = [
        ("95-Node Looped Run", "21.58–67.48 m · 0 violations\n18 PRVs · 8 pressure zones"),
        ("Exe #2 (23-Node)", "123.72 m → 15.95–48.94 m\n4 zones · 6 PRVs · 23/23 PASS"),
        ("Tarjan SPOF + PDA", "Automated N-1 breakage,\nisolation valves & upsizing"),
        ("SWMM Cross-Check", "Closed-loop PRV calibration\n-0.72% continuity · 0 warnings"),
    ]
    sw = 0.222
    sgap = 0.013
    for i, (val, desc) in enumerate(stats):
        sx = 0.036 + i * (sw + sgap)
        _round_card(ax, sx, 0.072, sw, 0.130, facecolor=NAVY, edgecolor=NAVY_BORDER, lw=1.0, radius=0.010)
        ax.text(sx + 0.014, 0.156, val, fontsize=12.2, fontweight="bold", color=TEAL_BRIGHT, va="center")
        ax.text(sx + 0.014, 0.106, desc, fontsize=7.8, color=SLATE_300, va="center", linespacing=1.3)

    return fig


def _make_slide_5():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        5,
        7,
        "Module 0 & 24-Hour Extended Period Simulation",
        "Gravity Transmission Main & Dynamic Tank Storage Balance",
        "Darcy-Weisbach · Water Hammer · Diurnal EPS",
    )

    _embed_image_fit(
        fig,
        ax,
        FIG_TRANSMISSION,
        0.036,
        0.228,
        0.456,
        0.625,
        pad=0.007,
        caption="5.27 km DN200 Steel Gravity Main — Clean (ε=0.1 mm) & Aged (ε=1.0 mm) HGL with 3 PRVs",
        border_color=SLATE_200,
    )
    _embed_image_fit(
        fig,
        ax,
        FIG_EPS,
        0.508,
        0.228,
        0.456,
        0.625,
        pad=0.007,
        caption="24-Hour EPS Reservoir Balancing — Constant Inflow vs. Diurnal Network Demand",
        border_color=SLATE_200,
    )

    stats = [
        ("5.27 km · 313 m Drop", "DN200 steel gravity main\nQ_g = 42.62 L/s · Colebrook-White"),
        ("-9.36 m → +2.60 m", "Crest siphon cavitation risk\neliminated via invert lowering"),
        ("3 Break-Pressure PRVs", "PRV_MID1, PRV_MID2 & PRV_END\nkeep P_max inside PN16 class"),
        ("24-Hr EPS Balance", "Auto run: |Δh|=0.0 m (0.68 m swing)\nExe #2 tank: 2,023.5 m³ (0.72 m)"),
    ]
    sw = 0.222
    sgap = 0.013
    for i, (val, desc) in enumerate(stats):
        sx = 0.036 + i * (sw + sgap)
        _round_card(ax, sx, 0.072, sw, 0.130, facecolor=NAVY, edgecolor=NAVY_BORDER, lw=1.0, radius=0.010)
        ax.text(sx + 0.014, 0.156, val, fontsize=11.8, fontweight="bold", color=TEAL_BRIGHT, va="center")
        ax.text(sx + 0.014, 0.106, desc, fontsize=7.8, color=SLATE_300, va="center", linespacing=1.3)

    return fig


def _make_slide_6():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        6,
        7,
        "Module B · Free-Surface Urban Drainage & Statistical Hydrology",
        "Sub-Hourly GEV Scaling & EPA SWMM 5.2 Verification",
        "Peer-Reviewed Methodology → Production Code",
    )

    _embed_image_fit(
        fig,
        ax,
        FIG_TRUNK_SEWER,
        0.036,
        0.092,
        0.585,
        0.758,
        pad=0.008,
        caption="Main Trunk Collector Longitudinal Profile — Drop Manholes & EPA SWMM 5.2 Dynamic-Wave Peak HGL",
        border_color=SLATE_200,
    )

    # Right structured methodology panel
    rx, rw = 0.640, 0.324
    _round_card(ax, rx, 0.092, rw, 0.758, facecolor=WHITE, edgecolor=SLATE_200, lw=1.2, radius=0.012)
    _round_card(ax, rx, 0.786, rw, 0.064, facecolor=NAVY, edgecolor=NAVY, lw=0, radius=0.010, zorder=3)
    ax.add_patch(Rectangle((rx, 0.786), rw, 0.022, facecolor=NAVY, edgecolor="none", zorder=3))
    ax.text(rx + 0.018, 0.818, "IMPLEMENTED RESEARCH METHODS", fontsize=9.2, fontweight="bold", color=TEAL_BRIGHT, va="center", zorder=4)

    cards = [
        (
            "Bonaccorso, Brigandì & Aronica (2020)",
            "Water Resources Management · DOI 10.1007/s11269-020-02667-5",
            "• 4-parameter GEV simple-scaling DDF/IDF\n"
            "  with smooth ξ→0 Gumbel limiting branch\n"
            "• Canonical median P60_med proxy\n"
            "  (preventing mean-vs-median bias)\n"
            "• Explicit opt-in Sicily sub-regions\n"
            "  (zero silent regional defaults)",
            TEAL_DARK,
        ),
        (
            "Morbidelli et al. (2017) — SAF",
            "Sampling Adjustment Factor (Opt-In)",
            "• Bias-corrects fixed-interval gauges:\n"
            "  WOS 60-min = 1.114 · SIAS 10-min = 1.010\n"
            "• Full raw vs. adjusted audit provenance",
            "#0369A1",
        ),
        (
            "Becciu et al. (1997) & Ovoidale Sizing",
            "Italian Kinematic Method + EPA SWMM 5.2",
            "• Configurable flood-wave celerity (1.5×v)\n"
            "  in branched DAG longest-tc routing\n"
            "• Egg-shaped (ovoidale) collectors:\n"
            "  y/D ≤ 0.68 storm · 0.55–0.80 m/s DWF\n"
            "• Dynamic-wave verification (DYNWAVE)\n"
            "  & drop manhole energy schedules",
            "#1D4ED8",
        ),
    ]

    cy = 0.758
    heights = [0.242, 0.145, 0.228]
    for (ct, csub, cbody, col), ch in zip(cards, heights):
        _round_card(ax, rx + 0.015, cy - ch, rw - 0.030, ch, facecolor=SLATE_100, edgecolor=SLATE_200, lw=0.7, radius=0.008, zorder=3)
        ax.add_patch(Rectangle((rx + 0.015, cy - ch), 0.005, ch, facecolor=col, edgecolor="none", zorder=4))
        ax.text(rx + 0.029, cy - 0.024, ct, fontsize=8.8, fontweight="bold", color=SLATE_900, va="center", zorder=4)
        ax.text(rx + 0.029, cy - 0.048, csub, fontsize=7.0, fontweight="semibold", color=col, va="center", zorder=4)
        ax.text(rx + 0.029, cy - ch / 2 - 0.024, cbody, fontsize=7.7, color=SLATE_600, va="center", linespacing=1.42, zorder=4)
        cy -= ch + 0.016

    return fig


def _make_slide_7():
    fig, ax = _new_slide(CANVAS)
    _add_slide_chrome(
        ax,
        7,
        7,
        "Verification, Standards & Contact",
        "Engineering Rigor, Regulatory Compliance & Deliverables",
        "Industry-Ready & Research-Grade",
    )

    cols = [
        (
            "SOFTWARE & QA RIGOR",
            TEAL_DARK,
            [
                ("139 Automated Tests", "Unit, integration, dual-solver & live\nStreamlit AppTest verification."),
                ("C-Header Provenance", "Runtime DLL version matched strictly\nagainst local C headers (VERSION 52004)."),
                ("Fail-Closed Continuity", "Missing or truncated SWMM/EPANET reports\nfail QA gates — never masked as 0%."),
                ("Domain Advisories", "Flags tc < 20 min, P60_med outside\n[20, 45] mm & β bounds in audit reports."),
                ("Reproducible Environment", "Pinned locked virtualenv; zero global\nPython mutations; headless core engine."),
            ],
        ),
        (
            "REGULATORY & ACADEMIC",
            "#0369A1",
            [
                ("EU WFD (2000/60/CE)", "European Water Framework Directive\nalignment & water-balance rigor."),
                ("D.Lgs. 152/2006", "Art. 94 spring protection zones &\nArt. 121 monitoring/GIS structure."),
                ("R.D. 1775/1933", "Italian public water concession &\nhydraulic design principles."),
                ("PRGA Sicilia 2010", "Demographics, unit demands & Altofonte\nmunicipal calibration (All.02)."),
                ("PTA / SIPTAS (EPSG:23033)", "Compatible GIS data model, basin codes\n& ED50→UTM reprojection."),
            ],
        ),
        (
            "DELIVERABLES GENERATED",
            "#1D4ED8",
            [
                ("Native Solver Models", "Clean EPANET 2.2 (.inp/.rpt) & EPA\nSWMM 5.2 (.inp/.rpt) per scenario."),
                ("Google Earth (.kmz)", "3D terrain-draped zones, PRVs, tanks,\ncollectors & callout metadata."),
                ("Excel QA/QC Audits", "Multi-sheet compliance ledgers, nodal\nbalances & hydraulic schedules."),
                ("Word & Markdown Reports", "Defense-ready technical reports with\nembedded methodology citations."),
                ("300-DPI Figure Galleries", "HGL profiles, pressure comparisons,\nEPS tank curves & trunk profiles."),
            ],
        ),
    ]

    cw = 0.296
    gap = 0.020
    top_y = 0.842
    ch = 0.505
    y0 = top_y - ch
    for i, (ct, col, items) in enumerate(cols):
        cx = 0.036 + i * (cw + gap)
        _round_card(ax, cx, y0, cw, ch, facecolor=WHITE, edgecolor=SLATE_200, lw=1.2, radius=0.012)
        _round_card(ax, cx, top_y - 0.056, cw, 0.056, facecolor=col, edgecolor=col, lw=0, radius=0.010, zorder=3)
        ax.add_patch(Rectangle((cx, top_y - 0.056), cw, 0.018, facecolor=col, edgecolor="none", zorder=3))
        ax.text(cx + cw / 2, top_y - 0.028, ct, fontsize=9.2, fontweight="bold", color=WHITE, ha="center", va="center", zorder=4)

        ry = top_y - 0.105
        for title_txt, desc_txt in items:
            ax.add_patch(Rectangle((cx + 0.016, ry - 0.012), 0.008, 0.008, facecolor=col, edgecolor="none", zorder=4))
            ax.text(cx + 0.032, ry - 0.008, title_txt, fontsize=9.0, fontweight="bold", color=SLATE_800, va="center")
            ax.text(cx + 0.032, ry - 0.040, desc_txt, fontsize=7.6, color=SLATE_600, va="center", linespacing=1.30)
            ry -= 0.082

    # Bottom Executive CTA / Contact Card
    _round_card(ax, 0.036, 0.082, 0.928, 0.215, facecolor=NAVY, edgecolor=TEAL, lw=1.5, radius=0.014)
    ax.add_patch(Rectangle((0.036, 0.082), 0.009, 0.215, facecolor=TEAL_BRIGHT, edgecolor="none", zorder=3))

    ax.text(0.068, 0.242, "LET'S BUILD RESILIENT WATER INFRASTRUCTURE", fontsize=9.2, fontweight="bold", color=TEAL_BRIGHT, va="center")
    ax.text(0.068, 0.186, "Javad Golestani Nasab, MSc", fontsize=22, fontweight="bold", color=WHITE, va="center")
    ax.text(
        0.068,
        0.130,
        "Hydraulic & Water Resources Engineer  ·  EPANET 2.2 · EPA SWMM 5.2 · HEC-RAS · Python · GIS\n"
        "Open to Hydraulic, Urban Drainage, Flood Modeling & Digital Water roles (Naples & Italy — On-site / Hybrid / Remote) + Research / PhD.",
        fontsize=9.4,
        color=SLATE_300,
        va="center",
        linespacing=1.45,
    )

    # Right contact badge inside CTA
    _round_card(ax, 0.715, 0.118, 0.222, 0.140, facecolor=NAVY_CARD, edgecolor=TEAL, lw=1.0, radius=0.010, zorder=3)
    ax.text(0.826, 0.224, "CONNECT ON LINKEDIN", fontsize=7.8, fontweight="bold", color=TEAL_BRIGHT, ha="center", va="center", zorder=4)
    ax.text(0.826, 0.186, "linkedin.com/in/\njavad-golestani-nasab", fontsize=9.2, fontweight="bold", color=WHITE, ha="center", va="center", linespacing=1.35, zorder=4)
    ax.text(0.826, 0.138, "Messina / Naples, Italy", fontsize=8.0, color=SLATE_300, ha="center", va="center", zorder=4)

    return fig


def build_showcase_pdf() -> tuple[Path, list[Path]]:
    _register_matplotlib_fonts()
    builders = [
        _make_slide_1,
        _make_slide_2,
        _make_slide_3,
        _make_slide_4,
        _make_slide_5,
        _make_slide_6,
        _make_slide_7,
    ]
    png_paths: list[Path] = []
    with PdfPages(PDF_OUT) as pdf:
        for idx, fn in enumerate(builders, start=1):
            fig = fn()
            png_path = OUT_DIR / f"slide_{idx:02d}.png"
            fig.savefig(png_path, dpi=180, facecolor=fig.get_facecolor())
            pdf.savefig(fig, dpi=200, facecolor=fig.get_facecolor())
            plt.close(fig)
            png_paths.append(png_path)
    return PDF_OUT, png_paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--banner-only", action="store_true")
    parser.add_argument("--pdf-only", action="store_true")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.pdf_only:
        b = build_banner()
        print(f"BANNER_OK: {b} ({b.stat().st_size // 1024} KB)")
    if not args.banner_only:
        pdf_path, pngs = build_showcase_pdf()
        print(f"PDF_OK: {pdf_path} ({pdf_path.stat().st_size / (1024*1024):.2f} MB), {len(pngs)} slides")


if __name__ == "__main__":
    main()
