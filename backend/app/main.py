"""ASKB Backend FastAPI application entry point."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth as auth_routes
from app.api.routes import banking_accounts as banking_accounts_routes
from app.api.routes import buchhaltungsbutler_sync as buchhaltungsbutler_sync_routes
from app.api.routes import buzzwords as buzzwords_routes
from app.api.routes import contacts as contacts_routes
from app.api.routes import customer_contacts as customer_contacts_routes
from app.api.routes import customers as customers_routes
from app.api.routes import contractor_contacts as contractor_contacts_routes
from app.api.routes import contractors as contractors_routes
from app.api.routes import document_integrity as document_integrity_routes
from app.api.routes import document_taxonomy as document_taxonomy_routes
from app.api.routes import documents as documents_routes
from app.api.routes import documents_invoices as documents_invoices_routes
from app.api.routes import documents_invoices_attachments as documents_invoices_attachments_routes
from app.api.routes import documents_typed_storage as documents_typed_storage_routes
from app.api.routes import email_stage as email_stage_routes
from app.api.routes import entity_emails as entity_emails_routes
from app.api.routes import finanzen as finanzen_routes
from app.api.routes import forms as forms_routes
from app.api.routes import mail_stage as mail_stage_routes
from app.api.routes import matching_rules as matching_rules_routes
from app.api.routes import health as health_routes
from app.api.routes import mandant_banks as mandant_banks_routes
from app.api.routes import mandant_contacts as mandant_contacts_routes
from app.api.routes import mandants as mandants_routes
from app.api.routes import document_storage_paths as document_storage_paths_routes
from app.api.routes import storage_paths as storage_paths_routes
from app.api.routes import supplier_contacts as supplier_contacts_routes
from app.tools.imageeditor import routes as imageeditor_routes
from app.tools.email import routes as email_tool_routes
from app.tools.reclassify import routes as reclassify_routes
from app.api.routes import suppliers as suppliers_routes
from app.core.config import get_settings


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "ASKB Operations-, Dokumenten- und Abrechnungssystem - Phase 1: "
        "Authentication, app shell, DB foundation."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(health_routes.router)
app.include_router(auth_routes.router, prefix="/api/v1")
app.include_router(contractors_routes.router, prefix="/api/v1")
app.include_router(contractor_contacts_routes.router, prefix="/api/v1")
app.include_router(documents_routes.router, prefix="/api/v1")
app.include_router(documents_invoices_routes.router, prefix="/api/v1")
app.include_router(documents_invoices_attachments_routes.router, prefix="/api/v1")
app.include_router(documents_typed_storage_routes.timesheets_router, prefix="/api/v1")
app.include_router(documents_typed_storage_routes.contracts_router, prefix="/api/v1")
app.include_router(documents_typed_storage_routes.orders_router, prefix="/api/v1")
app.include_router(documents_typed_storage_routes.customers_router, prefix="/api/v1")
app.include_router(customers_routes.router, prefix="/api/v1")
app.include_router(customer_contacts_routes.router, prefix="/api/v1")
app.include_router(mandants_routes.router, prefix="/api/v1")
app.include_router(mandant_contacts_routes.router, prefix="/api/v1")
app.include_router(mandant_banks_routes.router, prefix="/api/v1")
app.include_router(suppliers_routes.router, prefix="/api/v1")
app.include_router(supplier_contacts_routes.router, prefix="/api/v1")
app.include_router(email_tool_routes.router, prefix="/api/v1")
app.include_router(imageeditor_routes.router, prefix="/api/v1")
app.include_router(contacts_routes.router, prefix="/api/v1")
app.include_router(storage_paths_routes.router, prefix="/api/v1")
app.include_router(document_storage_paths_routes.router, prefix="/api/v1")
app.include_router(email_stage_routes.router, prefix="/api/v1")
app.include_router(forms_routes.router, prefix="/api/v1")
app.include_router(banking_accounts_routes.router, prefix="/api/v1")
app.include_router(buzzwords_routes.router, prefix="/api/v1")
app.include_router(matching_rules_routes.router, prefix="/api/v1")
app.include_router(entity_emails_routes.router, prefix="/api/v1")
app.include_router(mail_stage_routes.router, prefix="/api/v1")
app.include_router(reclassify_routes.router, prefix="/api/v1")
app.include_router(buchhaltungsbutler_sync_routes.router, prefix="/api/v1")
app.include_router(finanzen_routes.router, prefix="/api/v1")
app.include_router(document_integrity_routes.router, prefix="/api/v1")
app.include_router(document_taxonomy_routes.router, prefix="/api/v1")


@app.get("/", tags=["root"], include_in_schema=False)
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "running"}
