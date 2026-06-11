"""Application configuration loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="ASKB Backend")
    app_env: str = Field(default="development")
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8010)
    app_secret_key: str = Field(...)

    access_token_ttl_minutes: int = Field(default=30)
    refresh_token_ttl_days: int = Field(default=14)
    refresh_token_ttl_minutes: int = Field(default=60)
    session_absolute_ttl_minutes: int = Field(default=60)
    email_otp_ttl_minutes: int = Field(default=10)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "askb"
    postgres_user: str = "postgres"
    postgres_password: str = ""

    database_url: str = Field(...)

    cors_origins: str = "http://localhost:5195,http://127.0.0.1:5195,https://verwaltung.askb.eu"
    documents_storage_root: str = "/root/askb/datastore/contractors"
    ingestion_source_mode: str = "sharepoint"

    ms_graph_tenant_id: str | None = None
    ms_graph_client_id: str | None = None
    ms_graph_client_secret_value: str | None = None
    ms_graph_scope: str = "https://graph.microsoft.com/.default"
    ms_graph_base: str = "https://graph.microsoft.com/v1.0"
    ms_graph_site_id: str | None = None
    ms_graph_drive_id: str | None = None
    ms_graph_root_path: str = "/"
    ms_graph_mailbox_user: str = "kai@askb.eu"
    ms_graph_mail_folder_scope_mode: str = "allowlist"
    ms_graph_mail_folder_allowlist: str = "Posteingang,polnische mitarbeiter,Rene Eisner"
    ms_graph_mail_folder_blocklist: str = "Postausgang,Gesendete Elemente,Sent Items,Sent"

    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    local_ocr_enabled: bool = True
    local_ocr_langs: str = "deu+pol+eng"
    vision_ocr_enabled: bool = False
    openai_translation_enabled: bool = True
    tesseract_cmd: str | None = None
    sharepoint_import_default_url: str = (
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
        "AnlagenserviceKaiBischoff2/IgA0PMUhk6f9SK7gVBuqMILAAZa_QqC4uAuPGx43M3-urD0?e=3fhqUl"
    )
    sharepoint_invoice_archive_url: str = (
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
        "AnlagenserviceKaiBischoff2/IgCtnXEI7oEIS7v5d-IGCzlSAXI6Z9JYEwvHGw4InWM0am8?e=Uq2pPR"
    )
    sharepoint_order_customer_url: str = (
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
        "AnlagenserviceKaiBischoff2/IgB-TzRYehKlSLWo8Rx40TIHAXKx3_62Rd3tVswIoOheg8E?e=pW8y8N"
    )
    sharepoint_order_subcontractor_url: str = (
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
        "AnlagenserviceKaiBischoff2/IgA0PMUhk6f9SK7gVBuqMILAAZa_QqC4uAuPGx43M3-urD0?e=qsBV0A"
    )
    sharepoint_bank_statement_url: str = (
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
        "AnlagenserviceKaiBischoff2/IgCdsDnLtKI5T7SMb2GuWz39AVer8r59MRDZ79RltO-DLSQ?e=yMnMhR"
    )
    # Contracts: real Kunden-/Subunternehmer-URLs to be supplied by the user;
    # until then fall back to the generic import default (env-overridable).
    sharepoint_contract_customer_url: str = ""
    sharepoint_contract_subcontractor_url: str = ""
    buchhaltungsbutler_api_base: str = "https://app.buchhaltungsbutler.de/api/v1"
    buchhaltungsbutler_api_client: str | None = None
    buchhaltungsbutler_api_secret: str | None = None
    buchhaltungsbutler_api_key: str | None = None
    buchhaltungsbutler_timeout_seconds: int = 30
    buchhaltungsbutler_payment_account: str | None = None
    buchhaltungsbutler_payment_own_iban: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def ms_graph_mail_folder_allowlist_names(self) -> list[str]:
        return [o.strip() for o in self.ms_graph_mail_folder_allowlist.split(",") if o.strip()]

    @property
    def ms_graph_mail_folder_blocklist_names(self) -> list[str]:
        return [o.strip() for o in self.ms_graph_mail_folder_blocklist.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
