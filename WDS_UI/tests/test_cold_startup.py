"""Cold-subprocess Streamlit startup & UI import-acyclic regression tests."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UI_DIR = REPO_ROOT / "WDS_UI"
STATE_DIR = UI_DIR / "state"


def test_cold_subprocess_app_startup_has_no_circular_import() -> None:
    """Boot WDS_UI/app.py in a completely clean Python process via AppTest (no pre-imported modules)."""
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from streamlit.testing.v1 import AppTest\n"
        f"app_path = Path({str(UI_DIR / 'app.py')!r})\n"
        "at = AppTest.from_file(str(app_path), default_timeout=45)\n"
        "at.run()\n"
        "if at.exception:\n"
        "    raise AssertionError(f'AppTest raised exception on cold boot: {[str(e.value) for e in at.exception]}')\n"
        "print('COLD_APPTEST_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "COLD_APPTEST_OK" in proc.stdout


def test_state_package_has_no_top_level_services_imports() -> None:
    """Verify WDS_UI/state/*.py contains zero module-level imports from services (prevents import cycles)."""
    for py_path in sorted(STATE_DIR.glob("*.py")):
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                mods = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                continue
            for mod in mods:
                assert mod.split(".")[0] != "services", (
                    f"{py_path.name} has top-level import from {mod}"
                )


def test_cold_startup_and_reporting_qa_qc_succeed_when_matplotlib_blocked() -> None:
    """Confirm WDS_UI/app.py, hydraulics_sizing, and reporting.qa_qc boot cleanly if matplotlib is blocked."""
    engine_dir = REPO_ROOT / "WDS_Package_v2"
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "\n"
        "class _BlockMatplotlibFinder:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname == 'matplotlib' or fullname.startswith('matplotlib.'):\n"
        "            raise ImportError('DLL load failed while importing _path: An Application Control policy has blocked this file')\n"
        "        return None\n"
        "\n"
        "sys.meta_path.insert(0, _BlockMatplotlibFinder())\n"
        f"sys.path.insert(0, {str(engine_dir)!r})\n"
        "\n"
        "import reporting.qa_qc\n"
        "import reporting\n"
        "import hydraulics_sizing\n"
        "import report_builder\n"
        "assert 'matplotlib' not in sys.modules, 'matplotlib was eagerly imported by core/reporting'\n"
        "assert 'reporting.figures' not in sys.modules, 'reporting.figures was eagerly imported'\n"
        "\n"
        "from streamlit.testing.v1 import AppTest\n"
        f"app_path = Path({str(UI_DIR / 'app.py')!r})\n"
        "at = AppTest.from_file(str(app_path), default_timeout=45)\n"
        "at.run()\n"
        "if at.exception:\n"
        "    raise AssertionError(f'AppTest raised exception with matplotlib blocked: {[str(e.value) for e in at.exception]}')\n"
        "assert 'matplotlib' not in sys.modules, 'matplotlib was imported during WDS_UI/app.py startup'\n"
        "print('BLOCKED_MPL_STARTUP_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "BLOCKED_MPL_STARTUP_OK" in proc.stdout
