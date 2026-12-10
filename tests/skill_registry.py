"""Skill registry and dependency scheduler tests."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).absolute().parents[1]
sys.path[:0] = [str(PROJECT_DIR / "vendor"), str(PROJECT_DIR), str(PROJECT_DIR / ".venv" / "Lib" / "site-packages")]

from app.skill_registry import REGISTRY, SkillRegistry, SkillSpec, scheduler_backend  # noqa: E402


def main() -> None:
    plan = [item.name for item in REGISTRY.plan(["QualityCheckSkill"])]
    assert plan == [
        "DocumentParsingSkill", "ContentFusionSkill", "NoteGenerationSkill",
        "KnowledgeExtractionSkill", "DifficultyAnalysisSkill", "ReviewOutlineSkill",
        "ExerciseGenerationSkill", "QualityCheckSkill",
    ]
    custom = SkillRegistry([SkillSpec("A", "A", ""), SkillSpec("B", "B", "", depends_on=("A",))])
    assert [item.name for item in custom.plan(["B"])] == ["A", "B"]
    calls = []
    custom.register_handler("A", lambda state: calls.append("A") or {"value": 1})
    custom.register_handler("B", lambda state: calls.append("B") or {"value": state["value"] + 1})
    execution = custom.run(requested=["B"])
    assert calls == ["A", "B"]
    assert execution["value"] == 2
    assert execution["completed_skills"] == ["A", "B"]
    try:
        SkillRegistry([SkillSpec("A", "A", "", depends_on=("B",))])
    except ValueError:
        pass
    else:
        raise AssertionError("missing dependency must fail registration")
    print("SKILL_REGISTRY_OK", {"backend": scheduler_backend(), "plan_length": len(plan)})


if __name__ == "__main__":
    main()
