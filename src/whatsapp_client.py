"""
WhatsApp Client wrapper for LinkedIn Daily Bot.
Invokes the headless Node.js Baileys sender (whatsapp/wa_send.mjs) so the exact
LinkedIn post caption and visual poster card are mirrored to a target WhatsApp
group or community automatically, even in headless CI environments.
"""

import logging
from pathlib import Path
import subprocess
import tempfile
from typing import Optional

from .config import Config

logger = logging.getLogger(__name__)


class WhatsAppClient:
    """Headless WhatsApp group/community poster backed by Baileys."""

    JOB_RELEVANT_TOPICS = {"cm_internships_jobs"}
    JOB_RELEVANT_KEYWORDS = (
        "job", "jobs", "internship", "internships", "hiring", "vacancy",
        "vacancies", "recruitment", "apprenticeship", "lecturer", "assistant professor",
        "ppsc", "fpsc", "indeed", "rozee", "pitb", "pseb", "tevta", "psdf", "navttc",
    )

    def __init__(self, config: Config):
        self.config = config
        self.script_path = config.root_dir / "whatsapp" / "wa_send.mjs"

    def is_job_relevant(self, story) -> bool:
        """Return True only if the story is a job, internship, or hiring opportunity."""
        topic_id = getattr(story, "topic_id", "")
        if topic_id in self.JOB_RELEVANT_TOPICS:
            return True
        text = f"{getattr(story, 'title', '')} {getattr(story, 'summary', '')}".lower()
        return any(kw in text for kw in self.JOB_RELEVANT_KEYWORDS)

    def is_configured(self) -> bool:
        """Return True when target group, sender script, and saved session all exist."""
        if not self.config.whatsapp_group:
            return False
        if not self.script_path.exists():
            return False
        creds_file = self.config.whatsapp_auth_dir / "creds.json"
        return creds_file.exists()

    def build_caption(self, post_text: str, portal_url: Optional[str] = None) -> str:
        """Format the LinkedIn post text for WhatsApp, appending the official link if given."""
        text = post_text.strip()
        if portal_url:
            text = f"{text}\n\nOfficial Details & Apply Link:\n{portal_url.strip()}"
        return text

    def send_post(
        self,
        post_text: str,
        image_path: Optional[Path] = None,
        portal_url: Optional[str] = None,
    ) -> bool:
        """Mirror the LinkedIn post and visual poster card to the configured WhatsApp group."""
        if not self.is_configured():
            logger.info("WhatsApp cross-posting not configured; skipping.")
            return False

        caption = self.build_caption(post_text, portal_url=portal_url)
        tmp_caption_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".txt", delete=False
            ) as tmp:
                tmp.write(caption)
                tmp_caption_path = Path(tmp.name)

            cmd = [
                "node",
                str(self.script_path),
                "--group",
                self.config.whatsapp_group,
                "--caption-file",
                str(tmp_caption_path),
            ]
            if image_path and Path(image_path).exists():
                cmd.extend(["--image", str(image_path)])

            res = subprocess.run(
                cmd,
                cwd=str(self.script_path.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=75,
            )
            if res.returncode == 0 and "WA_SEND_SUCCESS" in res.stdout:
                logger.info(f"Successfully mirrored post to WhatsApp group '{self.config.whatsapp_group}'!")
                return True

            logger.warning(
                f"WhatsApp send failed (exit={res.returncode}): "
                f"{(res.stderr or res.stdout).strip()[:400]}"
            )
            return False
        except Exception as e:
            logger.warning(f"WhatsApp cross-posting error: {e}")
            return False
        finally:
            if tmp_caption_path and tmp_caption_path.exists():
                try:
                    tmp_caption_path.unlink()
                except OSError:
                    pass
