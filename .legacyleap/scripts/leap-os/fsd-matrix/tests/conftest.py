"""Fixtures for matrix tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from matrix_fixtures import SECTIONS_JSON, write_fsd  # noqa: E402


@pytest.fixture
def sections_dir(tmp_path: Path) -> Path:
    path = tmp_path / "sections"
    write_fsd(path)
    return path


@pytest.fixture
def index(sections_dir: Path):
    from assemble_editor_contract import load_pairs
    from index_fsd import build_index

    sections = json.loads(SECTIONS_JSON.read_text(encoding="utf-8"))
    return build_index(sections, load_pairs(sections_dir, list(sections["order"])), "proj-1", 3)
