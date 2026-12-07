"""The trust certificate is the one place a "done" claim becomes auditable.

Two properties are load-bearing and both are tested here rather than assumed:

* **Monotone commit.**  ``can_commit`` only ever says yes to a complete PROVED
  set.  UNKNOWN is not a proof, a REFUTED obligation can never be promoted by a
  later stage, and an untrusted validator name does not become trusted just
  because the obligation it labels says PROVED.
* **Content identity.**  A certificate is canonical bytes plus a digest, so a
  signed certificate can be re-verified later without re-running anything, and a
  payload that was edited after signing fails instead of passing quietly.

The signature tests use :class:`HmacSigner` because it is stdlib-only; the
:class:`CertificateSigner` protocol is what production adapters implement.
"""

from __future__ import annotations

import json

import pytest

from nexus.domain.value_objects.trust_certificate import (
    CERTIFICATE_VERSION,
    OBLIGATION_CLASSES,
    TRUSTED_VALIDATORS,
    Certificate,
    HmacSigner,
    Obligation,
    ObligationKind,
    SignedCertificate,
    TrustBoundaryError,
    Verdict,
    Witness,
    assert_committable,
    can_commit,
    certificate_bytes,
    certificate_digest,
    certificate_from_bytes,
    is_v6_validated,
    sign_certificate,
    verify_certificate_digest,
    verify_signed_certificate,
)


def _pytest_witness(cert: Certificate | None = None, *, passed: bool = True) -> Witness:
    payload: dict[str, object] = {"verification_mode": "pytest_full", "returncode": 0 if passed else 1}
    if cert is not None:
        payload["certificate_digest"] = cert.digest
    return Witness(kind="pytest_full", payload=payload, passed=passed, validator="V6")


def _proved(**overrides: object) -> Certificate:
    fields: dict[str, object] = {
        "status": Verdict.PROVED,
        "obligations": (Obligation(kind="v0_static_clean", status=Verdict.PROVED, validator="V0"),),
    }
    fields.update(overrides)
    return Certificate(**fields)  # type: ignore[arg-type]


# -- verdict and obligation primitives ------------------------------------


def test_verdict_is_tri_state_and_rejects_invented_values():
    assert Verdict("PROVED") is Verdict.PROVED
    # string statuses are normalised on the way in, so lowercase is accepted
    assert Obligation(kind="div_by_zero", status="unknown").status is Verdict.UNKNOWN
    with pytest.raises(ValueError):
        Verdict("PROBABLY")


def test_every_documented_obligation_class_is_a_real_kind():
    assert len(OBLIGATION_CLASSES) == 8
    for name in OBLIGATION_CLASSES:
        assert ObligationKind(name).value == name


def test_obligation_status_aliases_read_both_ways():
    obligation = Obligation(kind="div_by_zero", status="REFUTED", subject="src/a.py:f")
    assert obligation.verdict is Verdict.REFUTED
    assert obligation.refuted and not obligation.proved and not obligation.unknown
    assert obligation.is_known_class
    promoted = obligation.with_status(Verdict.PROVED, validator="V2")
    assert promoted.proved and promoted.validator == "V2"
    # the original is frozen, so "promotion" is a new value not a mutation
    assert obligation.refuted


def test_obligation_and_witness_round_trip_through_dicts():
    obligation = Obligation(
        kind=ObligationKind.PROTECTED_FILE_EDIT,
        status=Verdict.REFUTED,
        subject="tests/test_x.py",
        detail="candidate edits a test",
        evidence=("assert True",),
    )
    assert Obligation.from_dict(obligation.as_dict()) == obligation

    witness = Witness(kind="pytest_full", payload={"nested": {"a": [1, 2]}}, validator="V6")
    assert Witness.from_dict(witness.as_dict()) == witness


def test_witness_payload_is_frozen_and_digest_is_content_derived():
    witness = Witness(kind="pytest_full", payload={"passed": True})
    with pytest.raises(TypeError):
        witness.payload["passed"] = False  # type: ignore[index]
    # same content, same digest; different content, different digest
    assert Witness(kind="pytest_full", payload={"passed": True}).digest == witness.digest
    assert Witness(kind="pytest_full", payload={"passed": False}).digest != witness.digest


# -- the monotone commit gate ---------------------------------------------


def test_unknown_and_refuted_never_commit():
    assert not can_commit(Certificate(status=Verdict.UNKNOWN))
    assert not can_commit(
        Certificate(
            status=Verdict.REFUTED,
            obligations=(Obligation(kind="v0_constant_return", status=Verdict.REFUTED),),
        )
    )


def test_a_proved_status_without_obligations_is_not_a_proof():
    assert not can_commit(Certificate(status=Verdict.PROVED))


def test_a_refuted_obligation_poisons_a_proved_certificate():
    cert = _proved(
        obligations=(
            Obligation(kind="v0_static_clean", status=Verdict.PROVED, validator="V0"),
            Obligation(kind="v0_deleted_guard", status=Verdict.REFUTED, validator="V0"),
        )
    )
    assert not can_commit(cert)


def test_an_unknown_obligation_needs_a_v6_witness_to_commit():
    unknown = Obligation(kind="none_deref", status=Verdict.UNKNOWN, validator="V1")
    assert not can_commit(_proved(obligations=(unknown,)))
    assert can_commit(_proved(obligations=(unknown,), witnesses=(_pytest_witness(),)))


def test_an_untrusted_validator_name_is_rejected():
    assert "V9" not in TRUSTED_VALIDATORS
    cert = _proved(obligations=(Obligation(kind="v0_static_clean", status=Verdict.PROVED, validator="V9"),))
    assert not can_commit(cert)


def test_every_documented_validator_is_accepted_in_its_own_case():
    """The trusted set mixes V0-V6 with lowercase names, and can_commit upper-cases.

    Before the normalisation fix every lowercase validator was dead: an
    obligation validated by "smt", "static" or "abstract_wp" could never be part
    of a committable certificate, so half the advertised validators were
    decoration. This pins all of them.
    """

    for validator in sorted(TRUSTED_VALIDATORS):
        obligation = Obligation(kind="div_by_zero", status=Verdict.PROVED, validator=validator)
        # V6 is special-cased: it also needs a passing pytest_full witness.
        witnesses = (_pytest_witness(),) if validator.upper() == "V6" else ()
        cert = _proved(obligations=(obligation,), witnesses=witnesses)
        assert can_commit(cert) is True, validator


def test_an_invented_validator_is_still_rejected_after_normalisation():
    cert = _proved(
        obligations=(Obligation(kind="div_by_zero", status=Verdict.PROVED, validator="SMT-2"),)
    )
    assert not can_commit(cert)


def test_a_v6_validator_obligation_requires_a_pytest_full_witness():
    cert = _proved(obligations=(Obligation(kind="pytest_full", status=Verdict.PROVED, validator="V6"),))
    assert not can_commit(cert)
    assert can_commit(_proved(obligations=cert.obligations, witnesses=(_pytest_witness(),)))


def test_a_failing_v6_witness_does_not_count_as_validation():
    cert = _proved(witnesses=(_pytest_witness(passed=False),))
    assert not is_v6_validated(cert)


def test_a_witness_bound_to_another_certificate_does_not_validate_this_one():
    other = _proved()
    bound_to_other = _pytest_witness(other)
    cert = _proved(
        obligations=(Obligation(kind="none_deref", status=Verdict.UNKNOWN, validator="V1"),),
        witnesses=(bound_to_other,),
    )
    assert not is_v6_validated(cert)
    assert not can_commit(cert)


def test_assert_committable_raises_the_trust_boundary_error():
    assert assert_committable(_proved()) is not None
    with pytest.raises(TrustBoundaryError):
        assert_committable(Certificate(status=Verdict.UNKNOWN))


# -- canonical bytes and digests ------------------------------------------


def test_digest_ignores_the_digest_field_and_detects_tampering():
    cert = _proved(metadata={"files": ["src/a.py"]})
    assert cert.digest == certificate_digest(cert)
    assert verify_certificate_digest(cert)
    assert can_commit(cert, require_valid_digest=True)

    tampered = Certificate(
        status=cert.status,
        obligations=cert.obligations,
        witnesses=cert.witnesses,
        digest="0" * 64,
        metadata=cert.metadata,
    )
    assert not verify_certificate_digest(tampered)
    assert not can_commit(tampered, require_valid_digest=True)


def test_certificate_bytes_round_trip_and_reject_foreign_versions():
    cert = _proved(metadata={"stage": "V0"})
    restored = certificate_from_bytes(certificate_bytes(cert))
    assert restored.digest == cert.digest
    assert restored.as_dict() == cert.as_dict()

    payload = json.loads(certificate_bytes(cert).decode("utf-8"))
    payload["version"] = CERTIFICATE_VERSION + 1
    with pytest.raises(ValueError):
        Certificate.from_dict(payload)

    with pytest.raises(ValueError):
        certificate_from_bytes(b"not json")
    with pytest.raises(ValueError):
        certificate_from_bytes(b"[1, 2, 3]")


# -- signing --------------------------------------------------------------


def test_signing_round_trips_and_signing_does_not_imply_committing():
    signer = HmacSigner("workspace-secret")
    unproved = Certificate(status=Verdict.UNKNOWN)
    signed = sign_certificate(unproved, signer)
    verified = verify_signed_certificate(signed, signer)
    assert verified is not None and verified.digest == unproved.digest
    # the signature is valid, but the trust gate still says no
    assert verify_signed_certificate(signed, signer, require_committable=True) is None


def test_a_tampered_signature_or_wrong_key_is_rejected():
    signer = HmacSigner("workspace-secret")
    cert = _proved()
    signed = sign_certificate(cert, signer)

    forged = SignedCertificate(
        certificate_bytes=signed.certificate_bytes,
        certificate_digest=signed.certificate_digest,
        signature=b"\x00" * 32,
        key_id=signed.key_id,
        algorithm=signed.algorithm,
    )
    assert verify_signed_certificate(forged, signer) is None
    assert verify_signed_certificate(signed, HmacSigner("other-secret")) is None


def test_a_signed_envelope_round_trips_through_bytes():
    signer = HmacSigner("workspace-secret")
    signed = sign_certificate(_proved(), signer)
    restored = verify_signed_certificate(signed.to_bytes(), signer)
    assert restored is not None and restored.digest == signed.certificate_digest
    assert verify_signed_certificate(b"{not an envelope", signer) is None


def test_an_empty_hmac_key_is_refused_at_construction():
    with pytest.raises(ValueError):
        HmacSigner(b"")
