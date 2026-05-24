"""Matching rules CRUD + learn-from-correction."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.matching_rule import MatchingRule
from app.models.user import User
from app.services.matchers.rule_engine import learn_from_correction

router = APIRouter(prefix="/matching-rules", tags=["matching-rules"])


class MatchingRuleBase(BaseModel):
    rule_type: str = Field(..., max_length=64)
    conditions: dict = Field(default_factory=dict)
    actions: dict = Field(default_factory=dict)
    priority: int = 100
    is_active: bool = True
    source: str = "manual"


class MatchingRuleCreate(MatchingRuleBase):
    pass


class MatchingRuleUpdate(BaseModel):
    rule_type: str | None = None
    conditions: dict | None = None
    actions: dict | None = None
    priority: int | None = None
    is_active: bool | None = None


class MatchingRuleRead(MatchingRuleBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class LearnFromCorrectionRequest(BaseModel):
    rule_type: str = "classification"
    conditions: dict = Field(default_factory=dict)
    actions: dict = Field(default_factory=dict)
    priority: int = Field(default=300, ge=300)


@router.get("", response_model=list[MatchingRuleRead], summary="List matching rules")
def list_matching_rules(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MatchingRuleRead]:
    rows = db.execute(
        select(MatchingRule)
        .where(MatchingRule.deleted_at.is_(None))
        .order_by(MatchingRule.priority.asc(), MatchingRule.created_at.asc())
    ).scalars().all()
    return [MatchingRuleRead.model_validate(r) for r in rows]


@router.post("", response_model=MatchingRuleRead, status_code=201, summary="Create matching rule")
def create_matching_rule(
    payload: MatchingRuleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MatchingRuleRead:
    row = MatchingRule(**payload.model_dump(), created_by=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return MatchingRuleRead.model_validate(row)


@router.put("/{rule_id}", response_model=MatchingRuleRead, summary="Update matching rule")
def update_matching_rule(
    rule_id: UUID,
    payload: MatchingRuleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MatchingRuleRead:
    row = db.get(MatchingRule, rule_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Matching rule not found")
    for key, val in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, val)
    db.commit()
    db.refresh(row)
    return MatchingRuleRead.model_validate(row)


@router.post("/learn-from-correction", response_model=MatchingRuleRead, summary="Learn rule from user correction")
def learn_matching_rule(
    payload: LearnFromCorrectionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MatchingRuleRead:
    row = learn_from_correction(
        db,
        rule_type=payload.rule_type,
        conditions=payload.conditions,
        actions=payload.actions,
        source="learned",
    )
    row.priority = payload.priority
    row.created_by = user.id
    db.commit()
    db.refresh(row)
    return MatchingRuleRead.model_validate(row)
