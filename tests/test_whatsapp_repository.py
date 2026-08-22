import pytest

from app.repositories.whatsapp import InMemoryWhatsAppRepository


@pytest.mark.asyncio
async def test_customer_creation_update_and_session_persistence() -> None:
    repository = InMemoryWhatsAppRepository()
    customer = await repository.upsert_customer(
        whatsapp_id="51955169886", customer_name="Ana", metadata={"last_message_type": "text"}
    )
    assert customer.phone_number == "51955169886"
    assert customer.display_name == "Ana"
    updated = await repository.upsert_customer(
        whatsapp_id="51955169886", customer_name="Ana María", metadata={"last_message_type": "image"}
    )
    assert updated.id == customer.id
    assert updated.display_name == "Ana María"
    assert updated.updated_at is not None
    assert customer.id is not None
    session = await repository.get_or_create_session(customer_id=customer.id)
    assert session["conversation_state"] == "idle"
    assert session["explicit_selected_rubro"] is None
    changed = await repository.update_session(
        customer_id=customer.id, changes={"active_rubro": "cevicheria", "conversation_state": "collecting"}
    )
    assert changed["active_rubro"] == "cevicheria"
    assert (await repository.get_or_create_session(customer_id=customer.id))["conversation_state"] == "collecting"
