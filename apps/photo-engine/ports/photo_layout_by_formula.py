"""Python counterpart of photoshop/caf/photo_layout_by_formula.jsx."""
from photo_engine.workflows.formula_batch import FormulaSheetRequest, PresetRequest, build_formula_sheet_from_file, render_formula_sheet
from photo_engine.workflows.formula_layout import (
    build_layout_from_file,
    parse_formula,
    render_layout,
    simulate_layout,
)

__all__ = [
    "build_layout_from_file", "parse_formula", "render_layout", "simulate_layout",
    "FormulaSheetRequest", "PresetRequest", "build_formula_sheet_from_file", "render_formula_sheet",
]

if __name__ == "__main__":
    from photo_engine.cli import main
    raise SystemExit(main())
