"""Generate ATS-parseable 1-page A4 CV PDFs (English + Italian) for Javad Golestani Nasab.

Uses Matplotlib with pdf.fonttype=42 (embedded TrueType selectable text) and single-column
ATS-friendly reading order. Zero edits to WDS_Package_v2 or WDS_UI.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle

OUT_DIR = Path(__file__).resolve().parent
CV_EN_PDF = OUT_DIR / "Javad_Golestani_Nasab_CV_EN.pdf"
CV_IT_PDF = OUT_DIR / "Javad_Golestani_Nasab_CV_IT.pdf"
CV_EN_PNG = OUT_DIR / "cv_en_preview.png"
CV_IT_PNG = OUT_DIR / "cv_it_preview.png"

FONT_REGULAR = r"C:\Windows\Fonts\segoeui.ttf"
FONT_SEMIBOLD = r"C:\Windows\Fonts\seguisb.ttf"
FONT_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"

# Executive palette (clean print-safe contrast)
NAVY = "#0B1F3A"
TEAL = "#0D9488"
TEXT_DARK = "#1E293B"
TEXT_MUTED = "#475569"
TEXT_LIGHT = "#64748B"
RULE = "#CBD5E1"
BG_WHITE = "#FFFFFF"

PAGE_W, PAGE_H = 8.27, 11.69  # Exact A4 portrait (inches)
MARGIN_X = 0.048  # ~10 mm left/right margins
CONTENT_W = 1.0 - 2 * MARGIN_X


def _init_fonts() -> None:
    for fpath in (FONT_REGULAR, FONT_SEMIBOLD, FONT_BOLD):
        if Path(fpath).exists():
            font_manager.fontManager.addfont(fpath)
    plt.rcParams["font.family"] = "Segoe UI"
    plt.rcParams["pdf.fonttype"] = 42  # TrueType embedded selectable text for ATS
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["axes.unicode_minus"] = False


def _new_page():
    fig = plt.figure(figsize=(PAGE_W, PAGE_H), facecolor=BG_WHITE)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_facecolor(BG_WHITE)
    return fig, ax


def _section_heading(ax, y: float, title: str) -> float:
    ax.text(
        MARGIN_X,
        y,
        title.upper(),
        fontsize=8.4,
        fontweight="bold",
        color=NAVY,
        va="top",
    )
    line_y = y - 0.0135
    ax.add_patch(Rectangle((MARGIN_X, line_y), 0.075, 0.0017, facecolor=TEAL, edgecolor="none"))
    ax.add_patch(Rectangle((MARGIN_X + 0.075, line_y + 0.0004), CONTENT_W - 0.075, 0.0008, facecolor=RULE, edgecolor="none"))
    return line_y - 0.0062


def _draw_wrapped(ax, x: float, y: float, text: str, fontsize: float = 7.35, color: str = TEXT_DARK,
                  fontweight: str = "normal", linespacing: float = 1.15, bullet: bool = False) -> float:
    """Draw pre-wrapped text and return new y below the block."""
    n_lines = text.count("\n") + 1
    if bullet:
        ax.text(x + 0.003, y, "•", fontsize=fontsize, color=TEAL, fontweight="bold", va="top")
        ax.text(x + 0.015, y, text, fontsize=fontsize, color=color, fontweight=fontweight,
                va="top", linespacing=linespacing)
    else:
        ax.text(x, y, text, fontsize=fontsize, color=color, fontweight=fontweight,
                va="top", linespacing=linespacing)
    # Tight Matplotlib vertical height estimate for Segoe UI on 11.69 in A4
    pt_per_page = PAGE_H * 72.0
    line_h = (fontsize * linespacing * 1.07) / pt_per_page
    return y - n_lines * line_h


def _draw_header(ax, subtitle: str) -> float:
    # Crisp thin top navy accent strip
    ax.add_patch(Rectangle((0, 0.992), 1.0, 0.008, facecolor=NAVY, edgecolor="none"))
    ax.add_patch(Rectangle((0, 0.989), 0.30, 0.003, facecolor=TEAL, edgecolor="none"))

    y = 0.976
    ax.text(MARGIN_X, y, "JAVAD GOLESTANI NASAB", fontsize=18.2, fontweight="bold", color=NAVY, va="top")
    y -= 0.0265
    ax.text(MARGIN_X, y, subtitle, fontsize=8.35, fontweight="semibold", color=TEAL, va="top")
    y -= 0.0170
    contact = (
        "Naples, Campania, Italy   |   +39 352 066 6332   |   "
        "javad.golestani5@gmail.com   |   linkedin.com/in/javad-golestani-nasab"
    )
    ax.text(MARGIN_X, y, contact, fontsize=7.55, color=TEXT_MUTED, va="top")
    y -= 0.0155
    ax.add_patch(Rectangle((MARGIN_X, y), CONTENT_W, 0.0011, facecolor=RULE, edgecolor="none"))
    return y - 0.0095


def _draw_role_header(ax, y: float, title: str, right_meta: str, org_line: str) -> float:
    ax.text(MARGIN_X, y, title, fontsize=8.2, fontweight="bold", color=NAVY, va="top")
    ax.text(1.0 - MARGIN_X, y, right_meta, fontsize=7.45, fontweight="semibold", color=TEXT_MUTED, ha="right", va="top")
    y -= 0.0135
    ax.text(MARGIN_X, y, org_line, fontsize=7.45, color=TEAL, fontweight="semibold", va="top")
    return y - 0.0130


def _build_cv(
    pdf_path: Path,
    png_path: Path,
    subtitle: str,
    summary_title: str,
    summary_text: str,
    exp_title: str,
    experiences: List[Tuple[str, str, str, List[str]]],
    proj_title: str,
    projects: List[Tuple[str, str, str, List[str]]],
    edu_title: str,
    educations: List[Tuple[str, str, str, str]],
    skills_title: str,
    skill_groups: List[Tuple[str, str]],
    lang_title: str,
    languages_line: str,
    footer_note: str,
) -> None:
    fig, ax = _new_page()
    y = _draw_header(ax, subtitle)

    # Professional Summary
    y = _section_heading(ax, y, summary_title)
    y = _draw_wrapped(ax, MARGIN_X, y, summary_text, fontsize=7.30, color=TEXT_DARK, linespacing=1.18)
    y -= 0.0075

    # Engineering Experience
    y = _section_heading(ax, y, exp_title)
    for title, right_meta, org_line, bullets in experiences:
        y = _draw_role_header(ax, y, title, right_meta, org_line)
        for b in bullets:
            y = _draw_wrapped(ax, MARGIN_X, y, b, fontsize=7.18, color=TEXT_DARK, linespacing=1.15, bullet=True)
            y -= 0.0018
        y -= 0.0038
    y -= 0.003

    # Key Engineering & Research Projects
    y = _section_heading(ax, y, proj_title)
    for title, right_meta, org_line, bullets in projects:
        y = _draw_role_header(ax, y, title, right_meta, org_line)
        for b in bullets:
            y = _draw_wrapped(ax, MARGIN_X, y, b, fontsize=7.15, color=TEXT_DARK, linespacing=1.15, bullet=True)
            y -= 0.0018
        y -= 0.0038
    y -= 0.003

    # Education
    y = _section_heading(ax, y, edu_title)
    for deg, dates, school, detail in educations:
        y = _draw_role_header(ax, y, deg, dates, school)
        if detail:
            y = _draw_wrapped(ax, MARGIN_X, y, detail, fontsize=7.10, color=TEXT_MUTED, linespacing=1.14)
            y -= 0.0022
        y -= 0.0032
    y -= 0.003

    # Technical Skills (ATS keyword grid — single column label: values for clean ATS extraction)
    y = _section_heading(ax, y, skills_title)
    for label, vals in skill_groups:
        ax.text(MARGIN_X, y, f"{label}:", fontsize=7.25, fontweight="bold", color=NAVY, va="top")
        offset = 0.205
        n_lines = vals.count("\n") + 1
        ax.text(MARGIN_X + offset, y, vals, fontsize=7.15, color=TEXT_DARK, va="top", linespacing=1.16)
        pt_per_page = PAGE_H * 72.0
        y -= n_lines * ((7.15 * 1.16 * 1.07) / pt_per_page) + 0.0040
    y -= 0.0035

    # Languages
    y = _section_heading(ax, y, lang_title)
    y = _draw_wrapped(ax, MARGIN_X, y, languages_line, fontsize=7.30, color=TEXT_DARK, linespacing=1.16)

    # Subtle bottom footer showing exact bottom margin check
    ax.text(MARGIN_X, 0.019, footer_note, fontsize=6.9, color=TEXT_LIGHT, va="center")
    ax.text(1.0 - MARGIN_X, 0.019, f"Bottom y={y:.3f}", fontsize=0.1, color=BG_WHITE, ha="right")  # invisible layout probe

    print(f"{pdf_path.name}: final content y = {y:.3f} (safe if >= 0.040)")
    fig.savefig(pdf_path, format="pdf", facecolor=BG_WHITE)
    fig.savefig(png_path, format="png", dpi=175, facecolor=BG_WHITE)
    plt.close(fig)


def build_en_cv() -> None:
    _build_cv(
        pdf_path=CV_EN_PDF,
        png_path=CV_EN_PNG,
        subtitle="Hydraulic & Water Resources Engineer (MSc Candidate)  ·  EPANET 2.2 · EPA SWMM 5.2 · HEC-RAS · Python · GIS · BIM",
        summary_title="Professional Summary",
        summary_text=(
            "Hydraulic, Water Resources & Civil Engineer (MSc in Sustainable Engineering for Water-related Risks, University of Messina; currently on a\n"
            "6-month Erasmus+ exchange at Università degli Studi di Napoli Federico II) combining a BSc in Civil Engineering (Structural Major), 2+ years\n"
            "of civil/structural design and AutoCAD/Revit BIM drafting, and hands-on computational hydrology, 1D/2D hydraulic modelling, and Python/GIS\n"
            "automation. Experienced delivering catchment runoff, urban drainage systems, pressurized water distribution, flood and water-related risk\n"
            "assessments, quality-control checks, and technical reports aligned with EU WFD (2000/60/CE) and Italian water regulations (D.Lgs. 152/2006)."
        ),
        exp_title="Professional Experience",
        experiences=[
            (
                "Geographic Information Systems Engineer (Freelance)",
                "Dec 2025 – Present  |  Worldwide (Remote)",
                "Upwork",
                [
                    "Deliver geospatial analysis, CRS/UTM transformations, Digital Elevation Model (DEM/DSM) processing, and OpenStreetMap/catchment\n"
                    "network preparation using ArcGIS Pro, QGIS, and Python (GeoPandas, Rasterio, NetworkX) for water and civil engineering projects.",
                    "Automate geospatial data validation, hydrological/hydraulic preprocessing, statistical analysis workflows, and interactive Plotly\n"
                    "visualizations to accelerate quality-control checks and regulator-ready technical reports.",
                    "Support hydraulic/hydrological modelling and finite element analysis (FEA) technical deliverables for international clients.",
                ],
            ),
            (
                "Civil Engineer (Self-Employed)",
                "Apr 2020 – Jul 2022  |  Iran",
                "Independent Civil & Sustainable Infrastructure Practice",
                [
                    "Produced civil/structural design documentation, layout plans, and BIM/CAD models using AutoCAD and Revit across residential\n"
                    "and site-infrastructure assignments, coordinating engineering calculations across design phases.",
                    "Integrated green infrastructure, stormwater drainage, and sustainable water-management principles into civil design workflows,\n"
                    "performing drawing quality checks and compiling structured technical deliverables.",
                ],
            ),
        ],
        proj_title="Flagship Engineering & Research Projects",
        projects=[
            (
                "Sustainable Water System — Dual-Solver Municipal Water Cycle Engine & WDS Studio",
                "2025 – Present  |  University of Messina",
                "Python · EPANET 2.2 · EPA SWMM 5.2.4 · Streamlit · GIS / DEM  |  Validated on Comune di Altofonte (Palermo, Sicily)",
                [
                    "Architected a location-agnostic headless Python engine (98 modules, ~46k LOC, 139 automated pytest + Streamlit AppTest tests) with\n"
                    "thread-safe ctypes C-DLL bindings to EPANET 2.2 & EPA SWMM 5.2.4, C-header provenance (VERSION 52004), and fail-closed continuity QA/QC.",
                    "Pressurized WDS, PRV Zoning & N-1 Resilience: Built σ_DEM-buffered reservoir siting, diurnal/fire/outage storage balance, closed-loop\n"
                    "PRV calibration, Tarjan SPOF bridges, and PDA contingencies. Altofonte validation: 95-node looped run 21.58–67.48 m (18 PRVs, 8 zones,\n"
                    "0 violations, SWMM -0.72% continuity); Exe #2 reduced baseline 123.72 m to 15.95–48.94 m (23/23 PASS, ΔH ≤ 3.82 m, 24-hr EPS).",
                    "Gravity Transmission & Spring Box: Sized sedimentation basin, Thomson V-notch weir, Art. 94 protection zones, and 5.27 km DN200 steel\n"
                    "gravity main (313 m drop, Darcy-Weisbach), eliminating -9.36 m siphon cavitation via invert lowering, 3 PRVs, and water-hammer checks.",
                    "Urban Drainage & Statistical Hydrology: Implemented Bonaccorso, Brigandì & Aronica (2020) 4-parameter GEV simple-scaling DDF/IDF\n"
                    "(median P60_med, smooth Gumbel limit), Morbidelli et al. (2017) SAF, and Becciu et al. (1997) wave celerity (1.5×v) into egg-shaped\n"
                    "(ovoidale) self-cleansing collectors (0.55–0.80 m/s DWF) verified in EPA SWMM 5.2 DYNWAVE (94 reaches, 66 drop manholes).",
                    "Geospatial & Multi-Format Reporting: Integrated OSM (osmium/Overpass), TINITALY 10 m DEM, Google GEM-15 v1.1 (DTM+DSM STAC), and\n"
                    "SIPTAS (EPSG:23033) exporting .inp/.rpt models, Google Earth .kmz, Excel QA/QC audits, Word/MD technical reports & 300-DPI figures.",
                ],
            ),
            (
                "River Flood, Watershed, Hydraulic Structures & Groundwater Modelling Portfolio",
                "2022 – 2025  |  Academic & Applied Projects",
                "HEC-RAS (1D/2D) · HEC-HMS · SWAT · MODFLOW / MT3D · ArcGIS",
                [
                    "1D/2D Hydraulic & Flood Modelling (HEC-RAS): Built flood inundation models for the Thames River and Karoon River (1D/2D) plus bridge\n"
                    "hydraulic simulation on the Nazloue River, evaluating water-surface profiles, flood-risk zones, and mitigation scenarios.",
                    "Catchments, Rainfall-Runoff & Groundwater: Conducted watershed modelling (HEC-HMS, SWAT), energy-dissipation stilling basin design,\n"
                    "and saturated groundwater flow/contaminant transport modelling (MODFLOW/MT3D) coupled with GIS terrain preprocessing.",
                    "Energy Recovery Concept (In-Pipe Turbines): Designed modular permanent-magnet in-pipe turbine units for pressurized conduits in\n"
                    "water-scarce contexts, targeting low-impact distributed power generation without large dam storage.",
                ],
            ),
        ],
        edu_title="Education",
        educations=[
            (
                "Erasmus+ Exchange Student (MSc — 6 Months) · Hydraulic & Water Resources Engineering",
                "2026 – Present  |  Naples, Italy",
                "Università degli Studi di Napoli Federico II",
                "Focus: Pressurized water distribution systems (EPANET 2.2), pressure management & energy recovery, urban drainage (EPA SWMM 5.2), and GIS water risk.",
            ),
            (
                "Master of Science (MSc) — Sustainable Engineering for Water-related Risks",
                "2025 – Present  |  Messina, Italy",
                "Università degli Studi di Messina",
                "Coursework: Water distribution & PRV zoning, gravity transmission & water hammer, urban drainage/DYNWAVE, extreme rainfall hydrology (GEV), EU WFD / D.Lgs. 152/2006.",
            ),
            (
                "Bachelor of Science (BSc) — Civil Engineering (Structural Engineering Major)",
                "2017 – 2022  |  Iran",
                "Islamic Azad University",
                "Foundation in structural engineering, soil mechanics, fluid mechanics, civil design, AutoCAD/Revit BIM drafting, and engineering mathematics.",
            ),
        ],
        skills_title="Technical Skills & Regulatory Knowledge",
        skill_groups=[
            ("Hydraulic & Hydrologic", "EPANET 2.2 · EPA SWMM 5.2 · HEC-RAS (1D/2D) · HEC-HMS · SWAT · MODFLOW / MT3D · Water Distribution\n"
                                       "Systems & PRV Zoning · Urban Drainage Systems · Flood & Climate Risk · Pipe Network & Transient Analysis"),
            ("GIS, Data & Programming", "Python (GeoPandas, Rasterio, NetworkX, Plotly, Streamlit, pytest, ctypes C-API) · ArcGIS Pro · QGIS ·\n"
                                        "OpenStreetMap · DEM / DSM (TINITALY 10 m, GEM-15) · Statistical Hydrology (GEV / IDF) · Google Earth KMZ"),
            ("Civil, BIM & Standards", "AutoCAD · Revit (BIM Environment) · Civil & Structural Design · Quality-Control Checks · Technical Reports ·\n"
                                       "EU Water Framework Directive (2000/60/CE) · D.Lgs. 152/2006 (Art. 94 & 121) · R.D. 1775/1933 · SIPTAS"),
        ],
        lang_title="Languages",
        languages_line="English: Full Professional Proficiency   |   Persian: Native or Bilingual   |   Italian: Limited Working Proficiency (actively improving in Naples)",
        footer_note="Javad Golestani Nasab  ·  Tailored CV (EN) — Hydrology, Hydraulics, Civil Infrastructure & Digital Water  ·  linkedin.com/in/javad-golestani-nasab",
    )


def build_it_cv() -> None:
    _build_cv(
        pdf_path=CV_IT_PDF,
        png_path=CV_IT_PNG,
        subtitle="Ingegnere Idraulico e delle Risorse Idriche (Laureando MSc)  ·  EPANET 2.2 · EPA SWMM 5.2 · HEC-RAS · Python · GIS · BIM",
        summary_title="Profilo Professionale",
        summary_text=(
            "Ingegnere Idraulico, delle Risorse Idriche e Civile (Laurea Magistrale in Sustainable Engineering for Water-related Risks, Università degli\n"
            "Studi di Messina; attualmente in scambio Erasmus+ di 6 mesi presso l'Università degli Studi di Napoli Federico II), con Laurea Triennale in\n"
            "Ingegneria Civile (indirizzo Strutturale) e oltre 2 anni di esperienza in progettazione civile/strutturale, ambiente BIM (Revit, AutoCAD) e\n"
            "modellazione idraulica e idrologica automatizzata in Python/GIS. Competente in reti idriche in pressione, distrettualizzazione PRV, drenaggio\n"
            "urbano e fognature, difesa del suolo, mitigazione del rischio idrogeologico e analisi tecnico-territoriali secondo D.Lgs. 152/2006 e Direttiva UE."
        ),
        exp_title="Esperienza Professionale",
        experiences=[
            (
                "Geographic Information Systems Engineer (Freelance)",
                "Dic 2025 – Presente  |  Remoto",
                "Upwork",
                [
                    "Analisi ed elaborazione di dati tecnici e territoriali tramite strumenti GIS (ArcGIS Pro, QGIS), trasformazioni CRS/UTM, elaborazione DEM/DSM\n"
                    "e preparazione di reti stradali/idrografiche (OpenStreetMap) per progetti idraulici, ambientali e civili.",
                    "Automazione in Python (GeoPandas, Rasterio, NetworkX, Plotly) di validazione dati, pre-processing idrologico/idraulico, controlli di qualità\n"
                    "e visualizzazioni interattive a supporto della redazione di relazioni tecniche e pareri idraulici.",
                    "Supporto alla modellazione idraulica/idrologica e ad analisi agli elementi finiti (FEA) per committenti internazionali.",
                ],
            ),
            (
                "Ingegnere Civile (Libero Professionista)",
                "Apr 2020 – Lug 2022  |  Iran",
                "Attività Indipendente di Progettazione Civile e Infrastrutture Sostenibili",
                [
                    "Progettazione civile e strutturale, layout grafici e documentazione esecutiva in ambiente AutoCAD e Revit (BIM), curando calcoli\n"
                    "tecnici, verifiche di qualità degli elaborati e coordinamento delle fasi progettuali.",
                    "Integrazione di soluzioni di infrastrutture verdi, gestione delle acque meteoriche e sostenibilità idrica nei progetti civili e di sistemazione.",
                ],
            ),
        ],
        proj_title="Progetti di Rilievo in Ingegneria Idraulica e Modellazione",
        projects=[
            (
                "Sustainable Water System — Motore Dual-Solver & WDS Studio (Acquedotti e Fognature)",
                "2025 – Presente  |  Università di Messina",
                "Python · EPANET 2.2 · EPA SWMM 5.2.4 · Streamlit · GIS / DEM  |  Validato sul Comune di Altofonte (Palermo, Sicilia)",
                [
                    "Sviluppato un motore Python headless e location-agnostic (98 moduli, ~46k righe, 139 test automatici pytest/AppTest) con binding C-DLL\n"
                    "diretti (ctypes) a EPANET 2.2 e EPA SWMM 5.2.4, verifica provenienza header C (VERSION 52004) e controlli di continuità fail-closed.",
                    "Reti Idriche, Distrettualizzazione PRV & Resilienza N-1: Localizzazione serbatoi con incertezza σ_DEM, bilancio idrico/antincendio/riserva,\n"
                    "calibrazione automatica PRV, ponti critici Tarjan SPOF e analisi PDA. Validazione Altofonte: rete magliata 95 nodi 21,58–67,48 m (18 PRV,\n"
                    "8 zone, 0 violazioni, continuità SWMM -0,72%); Exe #2 da 123,72 m a 15,95–48,94 m (23/23 conformi, ΔH ≤ 3,82 m, EPS 24h).",
                    "Opere di Captazione & Adduzione a Gravità: Dimensionamento vasca di calma, stramazzo Thomson, fasce di rispetto Art. 94 e condotta\n"
                    "in acciaio DN200 da 5,27 km (salto 313 m, Darcy-Weisbach), eliminando cavitazione (-9,36 m) con scavo, 3 PRV e verifiche colpo d'ariete.",
                    "Drenaggio Urbano & Idrologia Sub-Oraria: Implementata la metodologia Bonaccorso, Brigandì & Aronica (2020) (GEV simple-scaling,\n"
                    "P60_med, limite Gumbel), SAF Morbidelli et al. (2017) e celerità d'onda Becciu et al. (1997, 1,5×v) per collettori ovoidali autopulenti\n"
                    "(0,55–0,80 m/s DWF) verificati in EPA SWMM 5.2 DYNWAVE (94 tratti, 66 pozzetti di salto).",
                    "GIS & Reportistica Tecnica: Integrazione OSM, DEM TINITALY 10 m, Google GEM-15 (DTM+DSM) e standard PTA/SIPTAS (EPSG:23033);\n"
                    "export automatico di modelli .inp/.rpt, Google Earth .kmz, audit Excel, relazioni Word/Markdown e tavole 300 DPI.",
                ],
            ),
            (
                "Portfolio Modellazione Idraulica, Piene, Opere Idrauliche e Acque Sotterranee",
                "2022 – 2025  |  Progetti Accademici e Applicati",
                "HEC-RAS (1D/2D) · HEC-HMS · SWAT · MODFLOW / MT3D · ArcGIS",
                [
                    "Modellazione Idraulica 1D/2D e Difesa dalle Piene (HEC-RAS): Simulazioni di esondazione sui fiumi Tamigi e Karoon (1D/2D) e verifica\n"
                    "idraulica di ponte sul fiume Nazloue per la valutazione del rischio idrogeologico e degli interventi di mitigazione.",
                    "Bacini Idrografici, Opere & Falda: Modellazione afflussi-deflussi (HEC-HMS, SWAT), dimensionamento vasca di dissipazione (stilling basin)\n"
                    "e simulazione di flusso/trasporto in falda (MODFLOW/MT3D) integrata con pre-processing GIS.",
                    "Recupero Energetico (Micro-Turbine in Condotta): Sviluppo concettuale di unità turbina-generatore a magneti permanenti integrate\n"
                    "in condotta per la produzione distribuita di energia in contesti a scarsa disponibilità idrica.",
                ],
            ),
        ],
        edu_title="Istruzione e Formazione",
        educations=[
            (
                "Studente in Scambio Erasmus+ (MSc — 6 Mesi) · Ingegneria Idraulica e delle Risorse Idriche",
                "2026 – Presente  |  Napoli, Italia",
                "Università degli Studi di Napoli Federico II",
                "Focus: Reti idriche in pressione (EPANET 2.2), gestione delle pressioni e recupero energetico, drenaggio urbano (EPA SWMM 5.2), rischio idrico in GIS.",
            ),
            (
                "Laurea Magistrale (MSc) — Sustainable Engineering for Water-related Risks",
                "2025 – Presente  |  Messina, Italia",
                "Università degli Studi di Messina",
                "Costruzioni idrauliche, reti idriche e distrettualizzazione PRV, adduzione e colpo d'ariete, fognature/DYNWAVE, idrologia estrema (GEV), D.Lgs. 152/2006 e Direttiva Acque UE.",
            ),
            (
                "Laurea Triennale (BSc) — Ingegneria Civile (Indirizzo Strutturale)",
                "2017 – 2022  |  Iran",
                "Islamic Azad University",
                "Basi di ingegneria strutturale, meccanica dei terreni, meccanica dei fluidi, progettazione civile, ambiente BIM (AutoCAD/Revit) e matematica applicata.",
            ),
        ],
        skills_title="Competenze Tecniche e Quadro Normativo",
        skill_groups=[
            ("Idraulica e Idrologia", "EPANET 2.2 · EPA SWMM 5.2 · HEC-RAS (1D/2D) · HEC-HMS · SWAT · MODFLOW / MT3D · Gestione Risorse\n"
                                      "Idriche · Bonifica Idraulica e Difesa del Suolo · Reti Idriche / Fognature · Rischio Idrogeologico"),
            ("GIS, Dati e Python", "Python (GeoPandas, Rasterio, NetworkX, Plotly, Streamlit, pytest, ctypes) · ArcGIS Pro · QGIS ·\n"
                                   "OpenStreetMap · DEM / DSM (TINITALY 10 m, GEM-15) · Idrologia Statistica (GEV / IDF) · Google Earth KMZ"),
            ("Civile, BIM e Normativa", "AutoCAD · Revit (Ambiente BIM) · Progettazione Civile e Strutturale · Excel · Relazioni e Pareri Tecnici ·\n"
                                        "D.Lgs. 152/2006 (Art. 94 e 121) · Direttiva Acque UE 2000/60/CE · R.D. 1775/1933 · PTA/SIPTAS"),
        ],
        lang_title="Lingue",
        languages_line="Inglese: Ottima conoscenza (Full Professional)   |   Persiano: Madrelingua   |   Italiano: Conoscenza lavorativa limitata (in miglioramento attivo a Napoli)",
        footer_note="Javad Golestani Nasab  ·  CV Mirato (IT) — Ingegneria Idraulica, Risorse Idriche, Civile & GIS  ·  linkedin.com/in/javad-golestani-nasab",
    )


def main() -> None:
    _init_fonts()
    build_en_cv()
    build_it_cv()
    print(f"BUILT_EN: {CV_EN_PDF} ({CV_EN_PDF.stat().st_size // 1024} KB)")
    print(f"BUILT_IT: {CV_IT_PDF} ({CV_IT_PDF.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
