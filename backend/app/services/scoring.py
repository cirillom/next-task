import ast
import math
import operator
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import object_session

from app.i18n import error_detail, localized
from app.models import Tag, Task
from app.services.tags import ancestor_ids, tag_graph

DAY_SECONDS = 24 * 60 * 60
VARIABLES = {
    "priority",
    "ageDays",
    "idleDays",
    "dueOffsetDays",
    "hasDueDate",
    "tagValue",
}
DEFAULT_SCORING_FORMULA = (
    "(priority * 25 + ageDays * (0.15 + priority * 0.07) + "
    "idleDays * (0.1 + priority * 0.03) + "
    "(((80 + priority * 20) * exp(dueOffsetDays / 7) if dueOffsetDays < 0 else "
    "80 + priority * 20 + 15 * (1 - exp(-dueOffsetDays / 7)) + "
    "dueOffsetDays * (0.15 + priority * 0.05)) if hasDueDate > 0 else 0)) * "
    "(1 + tagValue / (10 + (tagValue if tagValue >= 0 else -tagValue)))"
)

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
COMPARE_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
FUNCTIONS = {"exp": math.exp}


class FormulaError(ValueError):
    pass


@dataclass(frozen=True)
class ScoringPlan:
    scores: dict[int, float]
    warning: str | None = None


def _evaluate(node: ast.AST, values: dict[str, float]) -> float | bool:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, values)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in VARIABLES:
        return values[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
        left = float(_evaluate(node.left, values))
        right = float(_evaluate(node.right, values))
        try:
            return BIN_OPS[type(node.op)](left, right)
        except (ArithmeticError, OverflowError) as error:
            raise FormulaError(localized("api.formulaArithmeticFailed")) from error
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](float(_evaluate(node.operand, values)))
    if isinstance(node, ast.Compare) and len(node.ops) == len(node.comparators) == 1:
        left = float(_evaluate(node.left, values))
        right = float(_evaluate(node.comparators[0], values))
        operation = COMPARE_OPS.get(type(node.ops[0]))
        if operation is not None:
            return operation(left, right)
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
        results = [bool(_evaluate(value, values)) for value in node.values]
        return all(results) if isinstance(node.op, ast.And) else any(results)
    if isinstance(node, ast.IfExp):
        branch = node.body if bool(_evaluate(node.test, values)) else node.orelse
        return _evaluate(branch, values)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and len(node.args) == 1
        and not node.keywords
    ):
        argument = float(_evaluate(node.args[0], values))
        try:
            return FUNCTIONS[node.func.id](argument)
        except (ArithmeticError, OverflowError, ValueError) as error:
            raise FormulaError(localized("api.formulaFunctionFailed")) from error
    raise FormulaError(localized("api.formulaContainsAnUnsupportedExpression"))


@lru_cache(maxsize=64)
def _parse_formula(formula: str) -> ast.Expression:
    if not formula.strip() or len(formula) > 4000:
        raise FormulaError(localized("api.formulaMustContainBetween1And4000Characters"))
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as error:
        raise FormulaError(localized("api.formulaSyntaxIsInvalid")) from error
    if sum(1 for _node in ast.walk(tree)) > 200:
        raise FormulaError(localized("api.formulaIsTooComplex"))
    return tree


def evaluate_formula(formula: str, values: dict[str, float]) -> float:
    result = float(_evaluate(_parse_formula(formula), values))
    if not math.isfinite(result):
        raise FormulaError(localized("api.formulaMustReturnAFiniteNumber"))
    return result


def validate_formula(formula: str) -> None:
    examples = (
        {
            "priority": 1.0,
            "ageDays": 0.0,
            "idleDays": 0.0,
            "dueOffsetDays": 0.0,
            "hasDueDate": 0.0,
            "tagValue": 0.0,
        },
        {
            "priority": 3.0,
            "ageDays": 30.0,
            "idleDays": 7.0,
            "dueOffsetDays": 7.0,
            "hasDueDate": 1.0,
            "tagValue": -2.0,
        },
        {
            "priority": 2.0,
            "ageDays": 1.0,
            "idleDays": 0.0,
            "dueOffsetDays": -7.0,
            "hasDueDate": 1.0,
            "tagValue": 4.0,
        },
    )
    for values in examples:
        evaluate_formula(formula, values)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def score_variables(
    task: Task,
    now: datetime | None = None,
    graph: tuple[dict[int, Tag], dict[int, set[int]]] | None = None,
) -> dict[str, float]:
    now = now or datetime.now(UTC)
    created_at = _utc(task.created_at)
    last_worked_at = _utc(task.last_worked_at) if task.last_worked_at else created_at
    due_offset = float((now.astimezone().date() - task.due_date).days) if task.due_date else 0.0
    direct_ids = {tag.id for tag in task.tags}
    db = object_session(task)
    if graph is not None:
        tags, ancestors = graph
        effective_ids = direct_ids.union(*(ancestors[tag_id] for tag_id in direct_ids))
        tag_value = sum(tags[tag_id].score_value for tag_id in effective_ids)
    elif db is not None and direct_ids:
        effective_ids = direct_ids | ancestor_ids(db, direct_ids)
        tag_value = sum(db.scalars(select(Tag.score_value).where(Tag.id.in_(effective_ids))))
    else:
        tag_value = sum(tag.score_value for tag in task.tags)
    return {
        "priority": float(task.priority),
        "ageDays": max(0.0, (now - created_at).total_seconds() / DAY_SECONDS),
        "idleDays": max(0.0, (now - last_worked_at).total_seconds() / DAY_SECONDS),
        "dueOffsetDays": due_offset,
        "hasDueDate": 1.0 if task.due_date else 0.0,
        "tagValue": float(tag_value),
    }


def score_task(
    task: Task,
    now: datetime | None = None,
    formula: str | None = None,
    graph: tuple[dict[int, Tag], dict[int, set[int]]] | None = None,
) -> float:
    if task.finished_at is not None or task.abandoned_by_task_id is not None:
        return 0.0
    if formula is None:
        formula = task.user.scoring_formula or DEFAULT_SCORING_FORMULA
    values = score_variables(task, now, graph)
    return evaluate_formula(formula, values)


def plan_scoring(tasks: Iterable[Task], now: datetime | None = None) -> ScoringPlan:
    """Score tasks of one user, using the default formula when theirs fails for any of them."""
    tasks = list(tasks)
    current_time = now or datetime.now(UTC)
    if not tasks:
        return ScoringPlan({})
    db = object_session(tasks[0])
    graph = tag_graph(db, tasks[0].user_id) if db is not None else None

    def scores(formula: str) -> dict[int, float]:
        return {task.id: round(score_task(task, current_time, formula, graph), 2) for task in tasks}

    custom_formula = tasks[0].user.scoring_formula
    if custom_formula:
        try:
            return ScoringPlan(scores(custom_formula))
        except FormulaError as error:
            return ScoringPlan(
                scores(DEFAULT_SCORING_FORMULA),
                localized("api.scoringFallback", reason=error_detail(error)),
            )
    return ScoringPlan(scores(DEFAULT_SCORING_FORMULA))
