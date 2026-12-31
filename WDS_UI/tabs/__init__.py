"""WDS_UI/tabs — Modular sidebar and six-tab Streamlit workspace renderers."""
from __future__ import annotations

from .sidebar import render_sidebar
from .tab1_gis_intake import render_tab1_gis_intake
from .tab2_demographics import render_tab2_demographics
from .tab3_tank_catalog import render_tab3_tank_catalog
from .tab4_drainage import render_tab4_drainage
from .tab5_criteria_run import render_tab5_criteria_run
from .tab6_results_exports import render_tab6_results_exports
from .tab_exe1_transmission import render_tab_exe1_transmission
