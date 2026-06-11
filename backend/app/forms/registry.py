"""Form module registry."""
from __future__ import annotations

from app.forms.contract_data import MODULE as CONTRACT
from app.forms.invoice_data import MODULE as INVOICE_INCOMING
from app.forms.order_data import MODULE as ORDER_INCOMING
from app.forms.plan_data import MODULE as CONSTRUCTION_PLAN
from app.forms.schein_data import MODULE as SUBSCHEIN
from app.forms.add_account_data import MODULE as ADD_ACCOUNT
from app.forms.add_address_data import MODULE as ADD_ADDRESS
from app.forms.add_contact_data import MODULE as ADD_CONTACT
from app.forms.add_entity_from_mail import MODULE as ADD_ENTITY_FROM_MAIL
from app.forms.other_contact_data import MODULE as OTHER_CONTACT_DATA
from app.forms.types import FormModule

_REGISTRY: dict[str, FormModule] = {
    INVOICE_INCOMING.form_code: INVOICE_INCOMING,
    ORDER_INCOMING.form_code: ORDER_INCOMING,
    CONTRACT.form_code: CONTRACT,
    CONSTRUCTION_PLAN.form_code: CONSTRUCTION_PLAN,
    SUBSCHEIN.form_code: SUBSCHEIN,
    ADD_ACCOUNT.form_code: ADD_ACCOUNT,
    ADD_ADDRESS.form_code: ADD_ADDRESS,
    ADD_CONTACT.form_code: ADD_CONTACT,
    ADD_ENTITY_FROM_MAIL.form_code: ADD_ENTITY_FROM_MAIL,
    OTHER_CONTACT_DATA.form_code: OTHER_CONTACT_DATA,
}


def get_form_module(form_code: str) -> FormModule | None:
    return _REGISTRY.get(str(form_code or "").strip())


def list_form_codes() -> list[str]:
    return sorted(_REGISTRY.keys())


def schema_for_form(form_code: str) -> dict | None:
    mod = get_form_module(form_code)
    if mod is None:
        return None
    return {
        "form_code": mod.form_code,
        "fields": [
            {
                "key": f.key,
                "label_de": f.label_de,
                "type": f.type,
                "required": f.required,
                "db_table": f.db_table,
                "db_column": f.db_column,
            }
            for f in mod.fields
        ],
    }
