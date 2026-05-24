"""Modular form API — schema, prefill, validate, submit."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.forms.registry import get_form_module, list_form_codes, schema_for_form
from app.forms.types import FormContext
from app.models.user import User

router = APIRouter(prefix="/forms", tags=["forms"])


class FormContextPayload(BaseModel):
    scope: str
    target_id: str | None = None
    doc_type_code: str | None = None
    entity_kind: str | None = None
    prematch_entity_id: str | None = None
    attachment_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class FormPrefillRequest(BaseModel):
    context: FormContextPayload


class FormValidateRequest(BaseModel):
    context: FormContextPayload
    payload: dict[str, Any] = Field(default_factory=dict)


class FormSubmitRequest(BaseModel):
    context: FormContextPayload
    payload: dict[str, Any] = Field(default_factory=dict)


@router.get("/codes")
def list_codes(_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return {"form_codes": list_form_codes()}


@router.get("/{form_code}/schema")
def get_schema(form_code: str, _user: User = Depends(get_current_user)) -> dict[str, Any]:
    schema = schema_for_form(form_code)
    if schema is None:
        raise HTTPException(status_code=404, detail=f"unknown_form_code:{form_code}")
    return schema


@router.post("/{form_code}/prefill")
def prefill_form(
    form_code: str,
    body: FormPrefillRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    mod = get_form_module(form_code)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"unknown_form_code:{form_code}")
    ctx = FormContext(**body.context.model_dump())
    data = mod.build_prefill(db, ctx)
    return {"form_code": form_code, "prefill": data}


@router.post("/{form_code}/validate")
def validate_form(
    form_code: str,
    body: FormValidateRequest,
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    mod = get_form_module(form_code)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"unknown_form_code:{form_code}")
    ctx = FormContext(**body.context.model_dump())
    result = mod.validate(body.payload, ctx)
    return {
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
    }


@router.post("/{form_code}/submit")
def submit_form(
    form_code: str,
    body: FormSubmitRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.forms.orchestrator import execute_submit_plan

    mod = get_form_module(form_code)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"unknown_form_code:{form_code}")
    ctx = FormContext(**body.context.model_dump())
    validation = mod.validate(body.payload, ctx)
    if not validation.valid:
        raise HTTPException(status_code=422, detail={"errors": validation.errors})
    plan = mod.build_submit_plan(body.payload, ctx)
    return execute_submit_plan(db, plan=plan, context=ctx)
