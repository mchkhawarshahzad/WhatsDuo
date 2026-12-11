import pytest

from whatsduo.core.security import (
    MAX_PIN_LENGTH, PBKDF2_ITERATIONS, SecretServiceUnavailable, SecretStore,
    hash_pin, verify_pin,
)


def test_pin_hash_verify_roundtrip():
    verifier = hash_pin("correct horse", iterations=10_000)
    assert "correct horse" not in str(verifier)
    assert verify_pin("correct horse", verifier) is True
    assert verify_pin("wrong", verifier) is False
    assert verify_pin("correct horse", None) is False


def test_pin_verifier_rejects_tampering():
    verifier = hash_pin("1234", iterations=10_000)
    verifier["iterations"] = 1
    assert verify_pin("1234", verifier) is False
    verifier = hash_pin("1234", iterations=10_000)
    verifier["hash"] = "00" * 32
    assert verify_pin("1234", verifier) is False
    assert verify_pin("1234", {"salt": "not-hex"}) is False


def test_pin_length_validation():
    with pytest.raises(ValueError):
        hash_pin("abc", iterations=10_000)
    with pytest.raises(ValueError):
        hash_pin("x" * (MAX_PIN_LENGTH + 1), iterations=10_000)
    assert hash_pin("1234", iterations=PBKDF2_ITERATIONS)["iterations"] == PBKDF2_ITERATIONS


def test_secret_store_has_no_plaintext_fallback(monkeypatch):
    import whatsduo.core.security as module

    monkeypatch.setattr(module.shutil, "which", lambda _name: None)
    store = SecretStore()
    assert store.available() is False
    with pytest.raises(SecretServiceUnavailable):
        store.get("api-key")
    with pytest.raises(SecretServiceUnavailable):
        store.set("api-key", "secret")
    assert store.delete("api-key") is False


def test_secret_store_never_puts_secret_in_argv(monkeypatch):
    import whatsduo.core.security as module

    captured = {}

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return Result()

    monkeypatch.setattr(module.shutil, "which", lambda _name: "/usr/bin/secret-tool")
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    store = SecretStore()
    store.set("openai", "super-secret-value")
    assert "super-secret-value" not in captured["argv"]
    assert captured["kwargs"]["input"] == "super-secret-value"
