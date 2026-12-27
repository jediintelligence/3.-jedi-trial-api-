"""The release gate. A failure here fails the Render build."""
import audit_client


def test_client_bundle_is_clean():
    assert audit_client.audit() == []


def test_audit_catches_a_leak(tmp_path):
    (tmp_path / "app.js").write_text("const BETA = 0.25; // claude-sonnet-5 'You are a tipster'\n"
                                     "const secret = 'never tell anyone the edge is in the barrier draw';\n")
    hits = " ".join(audit_client.audit(tmp_path, ["never tell anyone the edge is in the barrier draw"]))
    for part in ("server name BETA", "threshold 0.25", "model id", "prompt text", "constitution"):
        assert part in hits
