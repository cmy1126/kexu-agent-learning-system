"""Executable Skill registry and dependency-aware scheduler."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

SkillHandler = Callable[[dict], Mapping[str, Any] | None]


@dataclass(frozen=True)
class SkillSpec:
    name: str
    label: str
    description: str
    status: str = "ready"
    depends_on: tuple[str, ...] = field(default_factory=tuple)
    handler: Optional[SkillHandler] = field(default=None, compare=False, repr=False)

    def public(self) -> dict:
        return {"name": self.name, "label": self.label, "description": self.description,
                "status": self.status, "depends_on": list(self.depends_on),
                "has_handler": self.handler is not None}


class SkillRegistry:
    """Registry for executable Skills with deterministic dependency planning."""

    def __init__(self, specs: Optional[Iterable[SkillSpec]] = None) -> None:
        self._skills: Dict[str, SkillSpec] = {}
        for spec in specs or ():
            self.register(spec)

    def register(self, spec: SkillSpec, *, replace: bool = False) -> None:
        if not spec.name.strip():
            raise ValueError("Skill name cannot be empty")
        if spec.name in self._skills and not replace:
            raise ValueError(f"Skill already registered: {spec.name}")
        previous = self._skills.get(spec.name)
        self._skills[spec.name] = spec
        try:
            self._validate_dependencies()
        except Exception:
            if previous is None:
                self._skills.pop(spec.name, None)
            else:
                self._skills[spec.name] = previous
            raise

    def register_handler(self, name: str, handler: SkillHandler) -> None:
        current = self.get(name)
        self.register(SkillSpec(current.name, current.label, current.description,
                                current.status, current.depends_on, handler), replace=True)

    def get(self, name: str) -> SkillSpec:
        if name not in self._skills:
            raise KeyError(f"Skill not registered: {name}")
        return self._skills[name]

    def all(self) -> List[SkillSpec]:
        return list(self._skills.values())

    def public(self) -> List[dict]:
        return [spec.public() for spec in self.all()]

    def plan(self, requested: Optional[Iterable[str]] = None) -> List[SkillSpec]:
        names = set(requested or self._skills.keys())
        unknown = names.difference(self._skills)
        if unknown:
            raise KeyError(f"Skill not registered: {', '.join(sorted(unknown))}")
        expanded = set(names)

        def include(name: str) -> None:
            for dependency in self.get(name).depends_on:
                if dependency not in expanded:
                    expanded.add(dependency)
                    include(dependency)

        for name in list(names):
            include(name)
        ordered: List[SkillSpec] = []
        visited: set[str] = set()

        def visit(name: str) -> None:
            if name in visited:
                return
            for dependency in self.get(name).depends_on:
                visit(dependency)
            visited.add(name)
            ordered.append(self.get(name))

        for spec in self.all():
            if spec.name in expanded:
                visit(spec.name)
        return ordered

    def _validate_dependencies(self) -> None:
        for spec in self._skills.values():
            missing = set(spec.depends_on).difference(self._skills)
            if missing:
                raise ValueError(f"Skill {spec.name} depends on unregistered Skill: {', '.join(sorted(missing))}")
        for name in self._skills:
            self._assert_acyclic(name, [])

    def _assert_acyclic(self, name: str, path: List[str]) -> None:
        if name in path:
            cycle = " -> ".join(path[path.index(name):] + [name])
            raise ValueError(f"Skill dependency cycle: {cycle}")
        for dependency in self._skills[name].depends_on:
            self._assert_acyclic(dependency, path + [name])

    def build(self, requested: Optional[Iterable[str]] = None, *, handlers: Optional[Mapping[str, SkillHandler]] = None):
        return build_langgraph(self, requested, handlers=handlers)

    def run(self, state: Optional[dict] = None, requested: Optional[Iterable[str]] = None,
            *, handlers: Optional[Mapping[str, SkillHandler]] = None) -> dict:
        current = dict(state or {})
        current.setdefault("completed_skills", [])
        current.setdefault("skill_events", [])
        return dict(self.build(requested, handlers=handlers).invoke(current))


DEFAULT_SKILL_SPECS = (
    SkillSpec("DocumentParsingSkill", "课堂文档解析", "提取 PDF、PPT 和教材中的结构化内容"),
    SkillSpec("ContentFusionSkill", "资料内容融合", "去重并构建可引用的统一上下文", depends_on=("DocumentParsingSkill",)),
    SkillSpec("NoteGenerationSkill", "课堂笔记生成", "将课堂内容整理为可复习的层级结构", depends_on=("ContentFusionSkill",)),
    SkillSpec("KnowledgeExtractionSkill", "知识点提取", "识别概念、定义、关系与关键词", depends_on=("ContentFusionSkill",)),
    SkillSpec("DifficultyAnalysisSkill", "重点难点分析", "结合课堂强调和认知复杂度进行分级", depends_on=("KnowledgeExtractionSkill",)),
    SkillSpec("ReviewOutlineSkill", "复习提纲", "根据知识依赖关系安排复习顺序", depends_on=("KnowledgeExtractionSkill",)),
    SkillSpec("ExerciseGenerationSkill", "课后习题生成", "按照知识点和难度生成带解析习题", status="beta", depends_on=("KnowledgeExtractionSkill",)),
    SkillSpec("AudioTranscriptionSkill", "课堂录音转写", "保留时间戳，将音频转换为可检索文本", status="planned"),
    SkillSpec("QualityCheckSkill", "生成质量检查", "检查覆盖度、引用和结构完整性", depends_on=("NoteGenerationSkill", "KnowledgeExtractionSkill", "DifficultyAnalysisSkill", "ReviewOutlineSkill", "ExerciseGenerationSkill")),
)

REGISTRY = SkillRegistry(DEFAULT_SKILL_SPECS)


def skill_registry() -> SkillRegistry:
    return REGISTRY


def scheduler_backend() -> str:
    try:
        import langgraph  # noqa: F401
    except ImportError:
        return "builtin_state_graph"
    return "langgraph"


class _BuiltinGraph:
    def __init__(self, selected: List[SkillSpec], handlers: Mapping[str, SkillHandler]):
        self.selected, self.handlers = selected, handlers

    def invoke(self, state: dict) -> dict:
        current = dict(state)
        for spec in self.selected:
            update = self.handlers[spec.name](current) or {}
            current.update(dict(update))
            current.setdefault("completed_skills", []).append(spec.name)
            current.setdefault("skill_events", []).append({"skill": spec.name, "status": "completed"})
        return current


def build_langgraph(registry: SkillRegistry = REGISTRY, plan: Optional[Iterable[str]] = None,
                    *, handlers: Optional[Mapping[str, SkillHandler]] = None):
    """Build an executable graph; use a compatible local graph if LangGraph is absent."""
    selected = registry.plan(plan or ["QualityCheckSkill"])
    supplied = dict(handlers or {})
    resolved = {spec.name: supplied.get(spec.name) or spec.handler or (lambda state: {}) for spec in selected}
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError:
        return _BuiltinGraph(selected, resolved)

    graph = StateGraph(dict)
    for spec in selected:
        def run_node(state: dict, skill: SkillSpec = spec) -> dict:
            update = dict(resolved[skill.name](state) or {})
            completed = list(state.get("completed_skills", []))
            events = list(state.get("skill_events", []))
            completed.append(skill.name)
            events.append({"skill": skill.name, "status": "completed"})
            update.update({"completed_skills": completed, "skill_events": events})
            return update
        graph.add_node(spec.name, run_node)
    # Serialize the topological plan.  This keeps the state contract usable
    # with a plain dict while still allowing the registry to express branches;
    # a later reducer-based graph can safely parallelize independent Skills.
    graph.add_edge(START, selected[0].name)
    for previous, current in zip(selected, selected[1:]):
        graph.add_edge(previous.name, current.name)
    graph.add_edge(selected[-1].name, END)
    return graph.compile()
