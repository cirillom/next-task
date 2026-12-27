from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import exists, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.security import require_permissions
from app.database import get_db
from app.i18n import LocalizedText, localized, parameters, translate
from app.models import Tag, Task, TaskBlock, User
from app.pomodoro_models import PomodoroSession
from app.schemas import (
    BlockCreate,
    BlockRead,
    BlockReblock,
    TaskCreate,
    TaskRead,
    TaskSummary,
    TaskUndo,
    TaskUpdate,
)
from app.services.notifications import record_dependency_unblock_notification
from app.services.scoring import ScoringPlan, plan_scoring
from app.services.tags import (
    ancestor_ids,
    descendant_ids,
    tag_display_names,
    tag_graph,
    tag_summary,
    tags_by_ids,
)
from app.services.tasks import (
    active_block_condition,
    block_is_active,
    descendant_tasks,
    get_task_for_user,
    unfinished_descendant_count,
    validate_parent,
    validate_tags,
)
from app.services.undo import UndoConflictError, capture, save_undo, undo

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def task_summary(task: Task) -> TaskSummary:
    return TaskSummary(
        id=task.id,
        title=task.title,
        finished_at=task.finished_at,
        abandoned_at=task.abandoned_at,
        abandoned_by_task_id=task.abandoned_by_task_id,
        unfinished_descendant_count=unfinished_descendant_count(task),
    )


def is_active(task: Task) -> bool:
    return task.finished_at is None and task.abandoned_by_task_id is None


def waiting_tasks(task: Task, blocked_tasks: dict[int, list[Task]]) -> list[Task]:
    """Return active tasks that need this one first: ancestors, blocked tasks, and theirs."""
    if not is_active(task):
        return []
    found: dict[int, Task] = {}
    pending = [task]
    while pending:
        current = pending.pop(0)
        candidates = [item for item in blocked_tasks.get(current.id, []) if is_active(item)]
        if current.parent is not None:
            candidates.append(current.parent)
        for candidate in candidates:
            if candidate.id != task.id and candidate.id not in found:
                found[candidate.id] = candidate
                pending.append(candidate)
    return [item for item in found.values() if is_active(item)]


def rank_metadata_for(
    task: Task, waiting: list[Task], scoring: ScoringPlan
) -> tuple[float, int | None, float | None]:
    ranking_score = scoring.scores[task.id]
    source_task_id: int | None = None
    source_score: float | None = None
    for source in waiting:
        score = scoring.scores[source.id]
        if score > ranking_score:
            ranking_score = source_score = score
            source_task_id = source.id
    return ranking_score, source_task_id, source_score


def task_read(
    db: Session,
    task: Task,
    ranking_score: float | None = None,
    ranking_source_task_id: int | None = None,
    ranking_source_score: float | None = None,
    display_names: dict[int, str] | None = None,
    scoring: ScoringPlan | None = None,
    inherited_tags: list[Tag] | None = None,
    blocked_tasks: list[Task] | None = None,
) -> TaskRead:
    scoring = scoring or plan_scoring([task])
    names = display_names if display_names is not None else tag_display_names(db, task.user_id)
    direct_ids = {tag.id for tag in task.tags}
    if inherited_tags is None:
        inherited_tags = tags_by_ids(db, ancestor_ids(db, direct_ids) - direct_ids)
    now = datetime.now(UTC)
    active_blocks = [block for block in task.blocks if block_is_active(block, now)]
    if blocked_tasks is None:
        blocked_tasks = db.scalars(
            select(Task)
            .join(TaskBlock, TaskBlock.task_id == Task.id)
            .where(
                TaskBlock.blocking_task_id == task.id,
                TaskBlock.unblocked_at.is_(None),
            )
            .order_by(TaskBlock.id)
        ).all()
    own_score = scoring.scores[task.id]
    return TaskRead(
        id=task.id,
        user_id=task.user_id,
        title=task.title,
        description=task.description,
        priority=task.priority,
        due_date=task.due_date,
        last_worked_at=task.last_worked_at,
        finished_at=task.finished_at,
        abandoned_at=task.abandoned_at,
        abandoned_by_task_id=task.abandoned_by_task_id,
        parent_task_id=task.parent_task_id,
        parent_task=task_summary(task.parent) if task.parent else None,
        unfinished_descendant_count=unfinished_descendant_count(task),
        created_at=task.created_at,
        updated_at=task.updated_at,
        score=own_score,
        scoring_warning=scoring.warning,
        scoring_warning_code=scoring.warning.key
        if isinstance(scoring.warning, LocalizedText)
        else None,
        scoring_warning_params=parameters(scoring.warning.values)
        if isinstance(scoring.warning, LocalizedText)
        else {},
        ranking_score=own_score if ranking_score is None else round(ranking_score, 2),
        ranking_source_task_id=ranking_source_task_id,
        ranking_source_score=(
            None if ranking_source_score is None else round(ranking_source_score, 2)
        ),
        direct_tags=[tag_summary(tag, names) for tag in task.tags],
        inherited_tags=[tag_summary(tag, names) for tag in inherited_tags],
        current_block=BlockRead.model_validate(active_blocks[0]) if active_blocks else None,
        active_blocks=[BlockRead.model_validate(block) for block in active_blocks],
        blocking_history=[BlockRead.model_validate(block) for block in task.blocks],
        blocks_tasks=[task_summary(blocked) for blocked in blocked_tasks],
        subtasks=[task_summary(subtask) for subtask in task.subtasks],
    )


def hierarchy_ranked_task_reads(db: Session, tasks: list[Task]) -> list[TaskRead]:
    if not tasks:
        return []

    user_id = tasks[0].user_id
    # Holding every task keeps parent, subtask and blocker lookups in memory, not one query each.
    user_tasks = db.scalars(
        select(Task)
        .where(Task.user_id == user_id)
        .options(
            selectinload(Task.tags),
            selectinload(Task.subtasks),
            selectinload(Task.blocks).selectinload(TaskBlock.blocking_task),
        )
    ).all()
    blocked_tasks: dict[int, list[Task]] = {}
    all_blocks = [(block.id, block, blocked) for blocked in user_tasks for block in blocked.blocks]
    for _, block, blocked in sorted(all_blocks, key=lambda item: item[0]):
        if block.blocking_task_id is not None and block.unblocked_at is None:
            blocked_tasks.setdefault(block.blocking_task_id, []).append(blocked)
    waiting = {task.id: waiting_tasks(task, blocked_tasks) for task in tasks}
    scoring_tasks = {task.id: task for task in tasks}
    for sources in waiting.values():
        scoring_tasks.update((source.id, source) for source in sources)
    scoring = plan_scoring(scoring_tasks.values())
    rank_metadata = {task.id: rank_metadata_for(task, waiting[task.id], scoring) for task in tasks}
    waiting_ids = {task_id: {source.id for source in waiting[task_id]} for task_id in waiting}
    dependencies: dict[int, set[int]] = {task.id: set() for task in tasks}
    for task_id, source_ids in waiting_ids.items():
        for source_id in source_ids & dependencies.keys():
            # A task blocked by its own parent waits both ways; neither can go first.
            if task_id not in waiting_ids[source_id]:
                dependencies[source_id].add(task_id)

    remaining = {task.id: task for task in tasks}
    ordered: list[Task] = []
    while remaining:
        remaining_ids = set(remaining)
        available = [
            task
            for task in remaining.values()
            if not dependencies[task.id].intersection(remaining_ids)
        ]
        if not available:
            available = list(remaining.values())

        chosen = max(
            available,
            key=lambda task: (
                rank_metadata[task.id][0],
                scoring.scores[task.id],
                -task.id,
            ),
        )
        ordered.append(chosen)
        del remaining[chosen.id]

    names = tag_display_names(db, user_id)
    tags, tag_ancestors = tag_graph(db, user_id)

    def inherited_tags(task: Task) -> list[Tag]:
        direct_ids = {tag.id for tag in task.tags}
        ids = set().union(*(tag_ancestors[tag_id] for tag_id in direct_ids)) - direct_ids
        return sorted((tags[tag_id] for tag_id in ids), key=lambda tag: (tag.name, tag.id))

    return [
        task_read(
            db,
            task,
            ranking_score=rank_metadata[task.id][0],
            ranking_source_task_id=rank_metadata[task.id][1],
            ranking_source_score=rank_metadata[task.id][2],
            display_names=names,
            scoring=scoring,
            inherited_tags=inherited_tags(task),
            blocked_tasks=blocked_tasks.get(task.id, []),
        )
        for task in ordered
    ]


def apply_task_relations(
    db: Session,
    task: Task,
    tag_ids: list[int] | None,
) -> None:
    if tag_ids is not None:
        task.tags = validate_tags(db, task.user_id, tag_ids)


@router.get("", response_model=list[TaskRead])
def list_tasks(
    finished: bool | None = False,
    abandoned: Literal["exclude", "only", "include"] = "exclude",
    tag_id: int | None = None,
    include_tag_id: list[int] | None = Query(default=None),
    exclude_tag_id: list[int] | None = Query(default=None),
    tag_match: Literal["all", "any"] = "all",
    blocked: bool | None = None,
    actionable: bool = False,
    mine: bool = False,
    search: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:read")),
) -> list[TaskRead]:
    query = select(Task).where(Task.user_id == user.id, Task.priority > 0)
    if finished is True:
        query = query.where(Task.finished_at.is_not(None))
    elif finished is False:
        query = query.where(Task.finished_at.is_(None))
    include_tag_ids = list(dict.fromkeys(include_tag_id or []))
    if tag_id is not None and tag_id not in include_tag_ids:
        include_tag_ids.append(tag_id)

    if include_tag_ids:
        if tag_match == "all":
            for included_tag_id in include_tag_ids:
                allowed_tag_ids = descendant_ids(db, included_tag_id)
                query = query.where(Task.tags.any(Tag.id.in_(allowed_tag_ids)))
        else:
            allowed_tag_ids: set[int] = set()
            for included_tag_id in include_tag_ids:
                allowed_tag_ids.update(descendant_ids(db, included_tag_id))
            query = query.where(Task.tags.any(Tag.id.in_(allowed_tag_ids)))

    if exclude_tag_id:
        excluded_tag_ids: set[int] = set()
        for tag_to_exclude in dict.fromkeys(exclude_tag_id):
            excluded_tag_ids.update(descendant_ids(db, tag_to_exclude))
        query = query.where(~Task.tags.any(Tag.id.in_(excluded_tag_ids)))
    if blocked is not None:
        now = datetime.now(UTC)
        active_block = exists().where(
            TaskBlock.task_id == Task.id,
            active_block_condition(now),
        )
        query = query.where(active_block if blocked else ~active_block)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(or_(Task.title.ilike(pattern), Task.description.ilike(pattern)))
    tasks = list(db.scalars(query.order_by(Task.created_at.desc())).unique().all())
    if abandoned != "include":
        tasks = [
            task
            for task in tasks
            if (task.abandoned_by_task_id is not None) == (abandoned == "only")
        ]
    if actionable:
        tasks = [
            task
            for task in tasks
            if task.abandoned_by_task_id is None and unfinished_descendant_count(task) == 0
        ]
    return hierarchy_ranked_task_reads(db, tasks)


@router.post("", response_model=TaskRead, status_code=201)
def create_task(
    payload: TaskCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    validate_parent(db, user.id, payload.parent_task_id)
    values = payload.model_dump(exclude={"tag_ids"})
    task = Task(user_id=user.id, **values)
    db.add(task)
    db.flush()
    apply_task_relations(db, task, payload.tag_ids)
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.get("/{task_id}", response_model=TaskRead)
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:read")),
) -> TaskRead:
    return task_read(db, get_task_for_user(db, task_id, user))


@router.patch("/{task_id}", response_model=TaskRead)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    values = payload.model_dump(exclude_unset=True)
    expected = values.pop("expected_description", None)
    if "parent_task_id" in values:
        validate_parent(db, user.id, values["parent_task_id"], task.id)
    if "description" in values and "expected_description" in payload.model_fields_set:
        result = db.execute(
            update(Task)
            .where(Task.id == task_id, Task.user_id == user.id, Task.description == expected)
            .values(description=values.pop("description"))
        )
        if result.rowcount != 1:
            raise HTTPException(status_code=409, detail=localized("api.descriptionChanged"))
    apply_task_relations(db, task, values.pop("tag_ids", None))
    for key, value in values.items():
        setattr(task, key, value)
    if task.abandoned_branch_id is not None:
        deactivate_abandoned_branch(db, task, datetime.now(UTC))
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.delete("/{task_id}", status_code=204)
def delete_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> Response:
    task = get_task_for_user(db, task_id, user)
    now = datetime.now(UTC)
    before = capture(db, [task.id, *(child.id for child in task.subtasks)])
    dependent_ids = list(
        db.scalars(
            select(TaskBlock.task_id).where(
                TaskBlock.blocking_task_id == task.id, TaskBlock.unblocked_at.is_(None)
            )
        ).all()
    )
    for block in db.scalars(select(TaskBlock).where(TaskBlock.blocking_task_id == task.id)):
        block.reason = translate("system.deletedTask", user.language, title=task.title)
        block.blocking_task_id = None
        if block.unblocked_at is None:
            block.unblocked_at = now
    deleted_task_id = task.id
    db.flush()
    db.delete(task)
    record_dependency_unblock_notification(
        db, user.id, "delete", deleted_task_id, dependent_ids, now
    )
    save_undo(db, user.id, "delete", deleted_task_id, before)
    db.commit()
    return Response(status_code=204)


@router.post("/{task_id}/finish", response_model=TaskRead)
def finish_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    if task.priority == 0:
        raise HTTPException(
            status_code=409, detail=localized("api.finalizeThisDraftBeforeFinishingIt")
        )
    if task.abandoned_by_task_id is not None:
        raise HTTPException(
            status_code=409,
            detail=localized("api.restoreThisTaskSAbandonedBranchBeforeFinishingIt"),
        )
    now = datetime.now(UTC)
    changed = False
    dependent_ids: list[int] = []
    candidates = [task, *descendant_tasks(task)]
    before = capture(db, [candidate.id for candidate in candidates])
    for candidate in candidates:
        if candidate.finished_at is None and candidate.abandoned_by_task_id is None:
            candidate.finished_at = now
            active_blocks = db.scalars(
                select(TaskBlock).where(
                    or_(
                        (TaskBlock.task_id == candidate.id) & active_block_condition(now),
                        (TaskBlock.blocking_task_id == candidate.id)
                        & TaskBlock.unblocked_at.is_(None),
                    )
                )
            ).all()
            for block in active_blocks:
                if block.blocking_task_id == candidate.id:
                    dependent_ids.append(block.task_id)
                block.unblocked_at = now
                block.auto_unblock = False
            changed = True
    if changed:
        record_dependency_unblock_notification(db, user.id, "finish", task.id, dependent_ids, now)
        save_undo(db, user.id, "finish", task.id, before)
        db.commit()
        db.refresh(task)
    return task_read(db, task)


def deactivate_abandoned_branch(db: Session, task: Task, now: datetime) -> None:
    affected = [task.id, *(child.id for child in descendant_tasks(task))]
    dependent_ids = list(
        db.scalars(
            select(TaskBlock.task_id).where(
                TaskBlock.blocking_task_id.in_(affected), TaskBlock.unblocked_at.is_(None)
            )
        ).all()
    )
    db.execute(
        update(PomodoroSession)
        .where(PomodoroSession.user_id == task.user_id, PomodoroSession.task_id.in_(affected))
        .values(task_id=None)
    )
    db.execute(
        update(TaskBlock)
        .where(TaskBlock.blocking_task_id.in_(affected), TaskBlock.unblocked_at.is_(None))
        .values(unblocked_at=now)
    )
    record_dependency_unblock_notification(db, task.user_id, "abandon", task.id, dependent_ids, now)


@router.post("/{task_id}/abandon", response_model=TaskRead)
def abandon_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    if task.priority == 0 or task.finished_at is not None:
        raise HTTPException(
            status_code=409, detail=localized("api.onlyUnfinishedTasksCanBeAbandoned")
        )
    now = datetime.now(UTC)
    before = capture(db, [task.id, *(child.id for child in descendant_tasks(task))])
    if task.abandoned_at is None:
        task.abandoned_at = now
    deactivate_abandoned_branch(db, task, now)
    save_undo(db, user.id, "abandon", task.id, before)
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/restore", response_model=TaskRead)
def restore_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    task.abandoned_at = None
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/undo", status_code=204)
def undo_task_action(
    task_id: int,
    payload: TaskUndo,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> Response:
    try:
        undo(db, user.id, payload.action, task_id)
    except UndoConflictError as error:
        db.rollback()
        raise HTTPException(
            status_code=409, detail=localized("api.thisCanNoLongerBeUndone")
        ) from error
    db.commit()
    return Response(status_code=204)


@router.post("/{task_id}/reopen", response_model=TaskRead)
def reopen_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    changed = False
    current: Task | None = task
    while current is not None:
        if current.finished_at is not None:
            current.finished_at = None
            changed = True
        current = current.parent
    if changed:
        db.commit()
        db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/block", response_model=TaskRead, status_code=201)
def block_task(
    task_id: int,
    payload: BlockCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    if task.priority == 0:
        raise HTTPException(
            status_code=409, detail=localized("api.finalizeThisDraftBeforeBlockingIt")
        )
    now = datetime.now(UTC)
    if payload.unblocked_at is not None and payload.unblocked_at <= now:
        raise HTTPException(
            status_code=422, detail=localized("api.autoUnblockTimeMustBeInTheFuture")
        )
    if payload.blocking_task_id is not None:
        blocker = db.get(Task, payload.blocking_task_id)
        if blocker is None or blocker.user_id != task.user_id:
            raise HTTPException(
                status_code=422, detail=localized("api.blockingTaskMustBelongToTheUser")
            )
        if blocker.id == task.id:
            raise HTTPException(status_code=422, detail=localized("api.aTaskCannotBlockItself"))
        if blocker.finished_at is not None:
            raise HTTPException(
                status_code=422, detail=localized("api.blockingTaskMustBeUnfinished")
            )
        if blocker.abandoned_by_task_id is not None:
            raise HTTPException(
                status_code=422, detail=localized("api.abandonedTasksCannotBlockOtherTasks")
            )
        reachable = (
            select(TaskBlock.task_id.label("task_id"))
            .where(
                TaskBlock.blocking_task_id == task.id,
                TaskBlock.unblocked_at.is_(None),
            )
            .cte("reachable", recursive=True)
        )
        reachable = reachable.union(
            select(TaskBlock.task_id)
            .join(reachable, TaskBlock.blocking_task_id == reachable.c.task_id)
            .where(TaskBlock.unblocked_at.is_(None))
        )
        if db.scalar(select(reachable.c.task_id).where(reachable.c.task_id == blocker.id)):
            raise HTTPException(status_code=422, detail=localized("api.taskBlockWouldCreateACycle"))
        if db.scalar(
            select(TaskBlock.id).where(
                TaskBlock.task_id == task.id,
                TaskBlock.blocking_task_id == blocker.id,
                TaskBlock.unblocked_at.is_(None),
            )
        ):
            raise HTTPException(
                status_code=409, detail=localized("api.taskIsAlreadyBlockedByThisTask")
            )

    task.last_worked_at = now
    db.add(
        TaskBlock(
            task_id=task.id,
            reason=payload.reason,
            blocking_task_id=payload.blocking_task_id,
            unblocked_at=payload.unblocked_at,
            auto_unblock=payload.unblocked_at is not None,
        )
    )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=localized("api.blockAlreadyExists")) from error
    db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/unblock", response_model=TaskRead)
def unblock_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    now = datetime.now(UTC)
    active = db.scalars(
        select(TaskBlock).where(
            TaskBlock.task_id == task.id,
            active_block_condition(now),
        )
    ).all()
    if not active:
        raise HTTPException(status_code=409, detail=localized("api.taskIsNotBlocked"))
    if len(active) > 1:
        raise HTTPException(status_code=409, detail=localized("api.chooseWhichBlockerToRemove"))
    active[0].unblocked_at = now
    active[0].auto_unblock = False
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/blocks/{block_id}/unblock", response_model=TaskRead)
def unblock_one(
    task_id: int,
    block_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    block = db.scalar(
        select(TaskBlock).where(TaskBlock.id == block_id, TaskBlock.task_id == task.id)
    )
    if block is None:
        raise HTTPException(status_code=404, detail=localized("api.blockNotFound"))
    if not block_is_active(block):
        raise HTTPException(status_code=409, detail=localized("api.blockIsAlreadyResolved"))
    block.unblocked_at = datetime.now(UTC)
    block.auto_unblock = False
    db.commit()
    db.refresh(task)
    return task_read(db, task)


@router.post("/{task_id}/reblock", response_model=TaskRead)
def reblock_task(
    task_id: int,
    payload: BlockReblock | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    if task.priority == 0:
        raise HTTPException(
            status_code=409, detail=localized("api.finalizeThisDraftBeforeBlockingIt")
        )
    now = datetime.now(UTC)
    unblocked_at = payload.unblocked_at if payload is not None else None
    if unblocked_at is not None and unblocked_at <= now:
        raise HTTPException(
            status_code=422, detail=localized("api.autoUnblockTimeMustBeInTheFuture")
        )

    active = db.scalar(
        select(TaskBlock).where(
            TaskBlock.task_id == task.id,
            TaskBlock.blocking_task_id.is_(None),
            active_block_condition(now),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail=localized("api.taskIsAlreadyBlocked"))

    previous = db.scalar(
        select(TaskBlock)
        .where(TaskBlock.task_id == task.id, TaskBlock.blocking_task_id.is_(None))
        .order_by(TaskBlock.blocked_at.desc(), TaskBlock.id.desc())
        .limit(1)
    )
    if previous is None:
        raise HTTPException(
            status_code=409, detail=localized("api.taskHasNoPreviousBlockToRestore")
        )

    previous.unblocked_at = unblocked_at
    previous.auto_unblock = unblocked_at is not None
    task.last_worked_at = now
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409, detail=localized("api.taskIsAlreadyBlocked")
        ) from error
    db.refresh(task)
    return task_read(db, task)


@router.delete("/{task_id}/blocks/{block_id}", response_model=TaskRead)
def delete_block_history_entry(
    task_id: int,
    block_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("tasks:write")),
) -> TaskRead:
    task = get_task_for_user(db, task_id, user)
    block = db.scalar(
        select(TaskBlock).where(TaskBlock.id == block_id, TaskBlock.task_id == task.id)
    )
    if block is None:
        raise HTTPException(status_code=404, detail=localized("api.blockingHistoryEntryNotFound"))
    if block_is_active(block):
        raise HTTPException(status_code=409, detail=localized("api.activeBlocksCannotBeDeleted"))

    db.delete(block)
    db.commit()
    db.refresh(task)
    return task_read(db, task)
