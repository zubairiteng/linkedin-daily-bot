from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.config import Config
from src.whatsapp_client import WhatsAppClient


def test_whatsapp_not_configured_without_group(tmp_path):
    cfg = Config(root_dir=tmp_path, whatsapp_group="", whatsapp_auth_dir=tmp_path / "whatsapp_auth")
    client = WhatsAppClient(cfg)
    assert client.is_configured() is False


def test_whatsapp_configured_with_group_script_and_creds(tmp_path):
    wa_dir = tmp_path / "whatsapp"
    wa_dir.mkdir()
    (wa_dir / "wa_send.mjs").write_text("// stub", encoding="utf-8")
    auth_dir = tmp_path / "whatsapp_auth"
    auth_dir.mkdir()
    (auth_dir / "creds.json").write_text("{}", encoding="utf-8")

    cfg = Config(root_dir=tmp_path, whatsapp_group="120363428209960105@g.us", whatsapp_auth_dir=auth_dir)
    client = WhatsAppClient(cfg)
    assert client.is_configured() is True


def test_whatsapp_build_caption_appends_portal_url(tmp_path):
    cfg = Config(root_dir=tmp_path, whatsapp_group="120363428209960105@g.us")
    client = WhatsAppClient(cfg)
    caption = client.build_caption("Hello LinkedIn!", portal_url="https://example.com/apply")
    assert "Hello LinkedIn!" in caption
    assert "https://example.com/apply" in caption


def test_whatsapp_send_post_invokes_node_sender(tmp_path):
    wa_dir = tmp_path / "whatsapp"
    wa_dir.mkdir()
    (wa_dir / "wa_send.mjs").write_text("// stub", encoding="utf-8")
    auth_dir = tmp_path / "whatsapp_auth"
    auth_dir.mkdir()
    (auth_dir / "creds.json").write_text("{}", encoding="utf-8")
    img_path = tmp_path / "card.png"
    img_path.write_bytes(b"PNG")

    cfg = Config(root_dir=tmp_path, whatsapp_group="120363428209960105@g.us", whatsapp_auth_dir=auth_dir)
    client = WhatsAppClient(cfg)

    with patch("src.whatsapp_client.subprocess.run") as mock_run:
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="WA_SEND_SUCCESS\n", stderr="")
        ok = client.send_post("Post body", image_path=img_path, portal_url="https://example.com")

    assert ok is True
    called_cmd = mock_run.call_args[0][0]
    assert called_cmd[0] == "node"
    assert "--group" in called_cmd
    assert "120363428209960105@g.us" in called_cmd
    assert "--image" in called_cmd


def test_whatsapp_job_relevance_filter(tmp_path):
    cfg = Config(root_dir=tmp_path, whatsapp_group="120363428209960105@g.us")
    client = WhatsAppClient(cfg)

    job_story = SimpleNamespace(
        topic_id="cm_internships_jobs",
        title="PPSC Advertisement 14/2026",
        summary="266 govt vacancies open until Jan 1, 2027",
    )
    scam_story = SimpleNamespace(
        topic_id="cyber_security_alerts",
        title="WhatsApp OTP Scam Alert",
        summary="Protect your family from phishing links",
    )
    lecturer_job = SimpleNamespace(
        topic_id="teachers_academics_wins",
        title="PPSC CS Lecturer Jobs 2026",
        summary="Public university faculty recruitment open",
    )

    assert client.is_job_relevant(job_story) is True
    assert client.is_job_relevant(scam_story) is False
    assert client.is_job_relevant(lecturer_job) is True

