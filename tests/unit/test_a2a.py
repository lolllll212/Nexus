"""A2A tier: JCS canonicalization, HS256 JWS, AgentCard, service, endpoint.

Two peers can only agree on a signed card if they canonicalize the card
identically and verify the same signature. These tests pin the three protocol
primitives in isolation (canonical bytes, JWS sign/verify, card validation)
and then the container wiring: card service builds a card from its source,
signs it when NEXUS_AGENT_CARD_KEY is set, and the /v1/a2a routes expose the
unsigned card, the signed card and the skill list.
"""

import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.a2a.agent_card_service import AgentCardService, SourceError
from nexus.domain.value_objects.a2a import AgentCard, AgentCardError, AgentSkill, SignedAgentCard
from nexus.domain.value_objects.canonical_json import CanonicalizationError, canonical_bytes, canonical_json
from nexus.domain.value_objects.jws import HS256Signer, JWSError

KEY = b"0123456789abcdef0123456789abcdef"  # 32 bytes


# --------------------------------------------------------------------------- #
# Canonical JSON (JCS profile)
# --------------------------------------------------------------------------- #


def test_canonical_json_sorts_keys_and_compacts():
    assert canonical_json({"b": 1, "a": [True, None, "x"]}) == '{"a":[true,null,"x"],"b":1}'


def test_canonical_json_keeps_non_ascii_unescaped():
    text = canonical_json({"name": "café"})
    assert text == '{"name":"café"}'
    assert "café" in text
    assert "\\u" not in text


def test_canonical_json_rejects_floats():
    with pytest.raises(CanonicalizationError):
        canonical_json({"value": 1.5})


def test_canonical_json_rejects_non_string_keys():
    with pytest.raises(CanonicalizationError):
        canonical_json({1: "x"})


# --------------------------------------------------------------------------- #
# JWS
# --------------------------------------------------------------------------- #


def test_hs256_sign_and_verify_roundtrip():
    signer = HS256Signer(KEY)
    payload = canonical_bytes({"name": "nexus", "n": 2})
    token = signer.sign(payload)

    assert len(token.split(".")) == 3
    assert signer.verify(token) == payload


def test_hs256_rejects_tampered_payload():
    signer = HS256Signer(KEY)
    token = signer.sign(canonical_bytes({"a": 1}))
    header, payload, signature = token.split(".")
    tampered_payload = base64.urlsafe_b64encode(b'{"a":2}').decode().rstrip("=")
    bad_token = f"{header}.{tampered_payload}.{signature}"
    with pytest.raises(JWSError):
        signer.verify(bad_token)


def test_hs256_rejects_wrong_key():
    signer = HS256Signer(KEY)
    other = HS256Signer(b"x" * 32)
    token = signer.sign(b"{}")
    with pytest.raises(JWSError):
        other.verify(token)


def test_hs256_rejects_alg_none():
    signer = HS256Signer(KEY)
    token = signer.sign(b"{}")
    header, payload, signature = token.split(".")
    header_obj = json.loads(base64.urlsafe_b64decode(header + "==="))
    header_obj["alg"] = "none"
    forged_header = base64.urlsafe_b64encode(json.dumps(header_obj).encode()).decode().rstrip("=")
    with pytest.raises(JWSError):
        signer.verify(f"{forged_header}.{payload}.{signature}")


def test_hs256_key_must_be_at_least_32_bytes():
    with pytest.raises(ValueError):
        HS256Signer(b"short")


# --------------------------------------------------------------------------- #
# AgentCard / SignedAgentCard
# --------------------------------------------------------------------------- #


def test_card_requires_name_and_url():
    with pytest.raises(AgentCardError):
        AgentCard(name="", description="", url="http://x")
    with pytest.raises(AgentCardError):
        AgentCard(name="n", description="", url="")


def test_card_skill_requires_id_and_name():
    with pytest.raises(AgentCardError):
        AgentCard(
            name="n",
            description="d",
            url="u",
            skills=[AgentSkill(id="", name="x", description="")],
        )


def test_signed_card_roundtrip():
    card = AgentCard(
        name="nexus",
        description="A brain",
        url="http://127.0.0.1:8000/v1/a2a/card",
        capabilities=["chat"],
        skills=[AgentSkill(id="chat", name="chat", description="Chat with NEXUS")],
    )
    signer = HS256Signer(KEY)
    signed = SignedAgentCard.sign(card, signer)

    recovered = signed.verify(signer)
    assert recovered.to_dict() == card.to_dict()


def test_signed_card_rejects_tampered_card():
    card = AgentCard(name="nexus", description="d", url="u")
    signer = HS256Signer(KEY)
    signed = SignedAgentCard.sign(card, signer)

    tampered = AgentCard(name="evil", description="d", url="u")
    tampered_signed = SignedAgentCard(card=tampered, token=signed.token, signature=signed.signature)
    with pytest.raises((JWSError, AgentCardError)):
        tampered_signed.verify(signer)


# --------------------------------------------------------------------------- #
# AgentCardService
# --------------------------------------------------------------------------- #


def _source() -> dict:
    return {
        "name": "nexus-core",
        "description": "Nexus brain",
        "url": "/v1/a2a/card",
        "capabilities": ["chat"],
    }


def test_service_builds_and_signs_card():
    service = AgentCardService(signer=HS256Signer(KEY))
    service.add_source(_source())
    card = service.card()
    assert card.name == "nexus-core"
    assert card.capabilities == ["chat"]

    signed = service.signed_card()
    assert signed.token
    assert signed.verify(HS256Signer(KEY)).to_dict() == card.to_dict()


def test_service_rejects_bad_source():
    service = AgentCardService()
    with pytest.raises(SourceError):
        service.add_source({"name": "x"})


# --------------------------------------------------------------------------- #
# Container wiring + endpoint
# --------------------------------------------------------------------------- #


def test_container_builds_agent_card_service_without_key():
    import os
    from unittest import mock

    from nexus.infrastructure.di.container import Container

    with mock.patch.dict(
        os.environ,
        {"NEXUS_INFRA_BACKEND": "memory"},
    ):
        container = Container()
    card = container.agent_card_service.card()
    assert card.name == "nexus-core"
    # No key configured -> service cannot sign.
    with pytest.raises(SourceError):
        container.agent_card_service.signed_card()


def test_container_builds_agent_card_service_with_key():
    import os
    from unittest import mock

    from nexus.infrastructure.di.container import Container

    with mock.patch.dict(
        os.environ,
        {"NEXUS_INFRA_BACKEND": "memory", "NEXUS_AGENT_CARD_KEY": "k" * 32},
    ):
        container = Container()
    signed = container.agent_card_service.signed_card()
    assert signed.token


def test_a2a_routes_expose_card_and_skills():
    from fastapi.testclient import TestClient

    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    app = create_app()
    service = AgentCardService(signer=HS256Signer(KEY))
    service.add_source(
        {
            "name": "nexus-core",
            "description": "Nexus brain",
            "url": "/v1/a2a/card",
            "capabilities": ["chat"],
            "skills": [{"id": "chat", "name": "chat", "description": "Chat with NEXUS"}],
        }
    )
    app.state.container = FakeContainer()
    app.state.container.agent_card_service = service
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}

    card = client.get("/v1/a2a/card", headers=headers)
    assert card.status_code == 200
    assert card.json()["name"] == "nexus-core"
    assert card.json()["skills"][0]["id"] == "chat"

    signed = client.get("/v1/a2a/signed-card", headers=headers)
    assert signed.status_code == 200
    assert signed.json()["token"]

    skills = client.get("/v1/a2a/skills", headers=headers)
    assert skills.status_code == 200
    assert skills.json()[0]["id"] == "chat"


def test_a2a_routes_require_authentication():
    """The agent card describes this deployment's surface - it is not public."""
    from fastapi.testclient import TestClient

    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import FakeContainer

    app = create_app()
    app.state.container = FakeContainer()
    client = TestClient(app)

    for path in ("/v1/a2a/card", "/v1/a2a/signed-card", "/v1/a2a/skills"):
        response = client.get(path)
        assert response.status_code == 401, f"{path} must require an API key"
