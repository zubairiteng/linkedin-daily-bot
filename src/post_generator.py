"""
Post generator module for LinkedIn Daily Bot.
Uses LLM with strict few-shot human tone prompts, coupled with the PostValidator
to automatically regenerate drafts if any rule is violated (up to 3 retries).
"""

import logging
from typing import Optional, Tuple
from .news_fetcher import NewsStory
from .config import config
from .llm_provider import LLMProvider, GeminiProvider, get_llm_provider
from .validator import validate_post, ValidationResult, BANNED_PHRASES, split_post_components

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = f"""You are a master LinkedIn creator writing viral, humanized, high-engagement posts for Zubair Ahmad's profile.
Target Audience: Pakistani and regional software developers, CS students, fresh graduates, university lecturers, and tech professionals.

Voice & Tone:
- Human, urgent, direct, and emotionally resonant (Greed/Opportunity, Fear/Urgency, Hope/Career Wins).
- Not a robotic corporate PR machine. Speak like a mentor or senior colleague sharing an insider scoop or urgent warning.

Core High-Engagement Formula:
1. HOOK (Line 1): Start with an irresistible scroll-stopping hook:
   - For Opportunities/Internships: Highlight the stipend/free benefit immediately (e.g. "Rs. 60,000/month paid IT internship announced for fresh CS graduates!").
   - For Warnings/Scams: Urgent pattern interrupt (e.g. "⚠️ URGENT WARNING: A dangerous new WhatsApp scam is draining Pakistani accounts this week.").
   - For Free Courses/Scholarships: High-value contrast (e.g. "Stop paying $400 for Coursera or Google certificates. HEC has 100% free access open.").
   - For Teachers/Lecturers: High respect opportunity (e.g. "Huge opportunity for CS Lecturers and College Teachers: HEC has opened fully funded foreign PhD scholarships.").
2. CONTEXT (Line 2): 1 sentence explaining why this is critical right now.
3. VALUE / HIGHLIGHTS (Lines 3-6): 2 to 4 structured, scannable bullet points (Stipend, Eligibility, Protection steps, or How to qualify).
4. TAKEAWAY: One memorable closing sentence.
5. LOW-FRICTION COMMENT TRIGGER (Final Line): Ask a simple, 2-second question or call to action that compels people to drop a comment or tag someone (e.g. "Tag someone who needs this!", "Did you apply yet? 👇").
6. HASHTAGS: Exactly 3 to 5 relevant hashtags on a separate line.

Strict Rules (Violation will cause the post to be rejected):
1. Line count: 4 to 11 short readable lines (use blank line breaks so it is easily skimmable on mobile screens).
2. Word count: 70 to 160 words total across all body lines.
3. NO dry corporate PR jargon, accounting fluff, or boring press releases.
4. NO self-introductions (never say 'As an AI Trainer' or 'As a CS Lecturer'). Dive straight into the value.
5. ABSOLUTELY NO EXTERNAL LINKS OR URLS. Never include any web link in the post body (to maximize LinkedIn algorithmic reach).
6. Use 2 to 4 functional, clean emojis (like 1️⃣, 2️⃣, 3️⃣, 💡, ⚠️, 🎓, 👇) for visual hierarchy. NO emoji spam.
7. NEVER invent or copy stipend amounts, deadlines, or numbers from the examples below if they are not in today's verified story. Stick strictly to the facts in today's story.
8. BANNED words and clichés (NEVER use any of these):
{', '.join(BANNED_PHRASES)}
9. NO em-dashes (—). Use standard punctuation.
10. NO bolding (**word**), NO markdown headers (#).

---
HIGH-ENGAGEMENT POST EXAMPLES:

Example 1 (Paid IT Internships & Youth Programs):
Rs. 60,000/month paid IT internship program has officially launched for fresh CS graduates!

If you graduated in Computer Science or Software Engineering recently, this is your direct entry into top software houses.

Key highlights of this official initiative:
1️⃣ Rs. 60,000 monthly stipend for 6 months duration.
2️⃣ Hands-on training on live enterprise production codebases.
3️⃣ Direct full-time job offers for top-performing interns.

Seats are strictly limited, so complete your application through the official portal today. 💡

Tag a fresh graduate or batchmate who needs this right now! Have you applied yet? 👇

#CMITInternship #TechJobsPakistan #SoftwareEngineering #FreshGraduates #ComputerScience

Example 2 (Cybersecurity Threat & Scam Alert):
⚠️ URGENT ALERT: A dangerous new WhatsApp scam is targeting users across Pakistan this week.

Scammers are calling claiming to be courier delivery riders asking for a 6-digit SMS verification code to release your parcel.

Once you share that code, your WhatsApp account is hijacked within seconds to blackmail contacts.

Take these 3 protective actions immediately:
1️⃣ Enable Two-Step Verification PIN inside WhatsApp Settings right now.
2️⃣ Never share any 6-digit SMS code or OTP with any caller over the phone.
3️⃣ Inform your parents and family group today before they fall victim.

Digital vigilance is your first line of defense. 💡

Have you or anyone you know received this suspicious call recently? Drop below 👇

#CyberSecurity #WhatsAppScam #OnlineSafety #TechAwareness #CyberCrime

Example 3 (Free Certifications & Scholarships):
Stop paying $400 for Coursera and Google certificates. HEC has 100% free licenses open!

Under the DLSEI initiative, Pakistani university students and faculty can access thousands of premium courses at zero cost.

What you get with this verified license:
1️⃣ Free access to 4,000+ courses from Google, IBM, and Meta.
2️⃣ Professional certificates in Data Science, AI, and Cloud Architecture.
3️⃣ Verified digital credentials to showcase directly on your LinkedIn profile.

Upgrade your technical skills without spending a single rupee. 💡

Which certification are you planning to complete this year? Let me know below 👇

#HECScholarship #GoogleCertificates #Coursera #FreeCourses #DataScience

Example 4 (Opportunities for Teachers & Lecturers):
Big news for CS Lecturers and College Teachers across Pakistan!

HEC has announced fully-funded foreign PhD and Postdoc scholarships under the Faculty Development Program.

Key benefits of this prestigious program:
1️⃣ 100% tuition waiver at top 500 QS world-ranked universities.
2️⃣ Return international airfare and monthly foreign living allowance.
3️⃣ Opportunity for permanent faculty to upgrade their research profile.

Invest in your academic career and bring global research standards back to our universities. 💡

Share this with a teacher or lecturer who deserves this opportunity! 👇

#HECFaculty #TeacherDevelopment #HigherEducation #PhDLife #AcademicCareer
---
Output ONLY the post text. Do not wrap in quotes or code blocks.
"""


class PostGenerator:
    """
    Generates and validates LinkedIn posts using an LLM provider.
    Supports Google Gemini (via google-genai), Anthropic Claude, and OpenAI.
    """

    def __init__(
        self,
        llm_provider: Optional[LLMProvider] = None,
        provider: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: int = 3
    ):
        if llm_provider is not None:
            self.llm = llm_provider
        else:
            # Resolve provider from parameters or .env
            p_name = (provider or config.llm_provider).lower()
            if p_name == "gemini":
                gemini_key = api_key or config.gemini_api_key
                gemini_model = model or config.gemini_model or "gemini-2.5-flash"
                self.llm = GeminiProvider(api_key=gemini_key, model_name=gemini_model)
            else:
                self.llm = get_llm_provider(config)

        self.max_retries = max_retries

    def _build_user_prompt(self, story: NewsStory, feedback: Optional[str] = None) -> str:
        """Construct user prompt for LLM."""
        is_guide = getattr(story, "is_evergreen_guide", False)
        expires_at = getattr(story, "expires_at", None)
        deadline_line = f"- Application Deadline: {expires_at.strftime('%B %d, %Y')}\n" if expires_at else ""
        honesty_rule = (
            "IMPORTANT: This is an ongoing guide/resource, NOT breaking news announced today. "
            "Do NOT claim it 'just launched today' or 'was just announced'. Frame it honestly as a practical guide or active pathway. "
            if is_guide else
            "Only state facts, dates, and figures present in the summary above. "
        )
        comment_cta_rule = (
            "Mention briefly that the official portal link is in the first comment below (e.g. 'Official link is in the first comment!'). "
            if getattr(story, "url", "") else ""
        )

        prompt = (
            f"Here is today's verified item:\n"
            f"- Topic: {story.topic_name}\n"
            f"- Headline: {story.title}\n"
            f"- Outlet/Source: {story.source}\n"
            f"- Date: {story.published_at.strftime('%A, %B %d, %Y')}\n"
            f"{deadline_line}"
            f"- Summary: {story.summary}\n\n"
            f"Write a viral, high-engagement LinkedIn post in English following the Hook -> Context -> Value/Steps -> Low-friction Question formula. "
            f"{honesty_rule}{comment_cta_rule}"
            f"Do NOT include any external links or URLs in the post body. "
            f"Do NOT start with or use self-labels like 'As an AI Trainer' or 'As a CS Lecturer'; dive directly into the insight."
        )

        if feedback:
            prompt += (
                f"\n\nCRITICAL FIX REQUIRED:\n"
                f"Your previous attempt was REJECTED by our automated validator with these errors:\n"
                f"{feedback}\n"
                f"Rewrite the post and ensure every single error is completely fixed."
            )
        return prompt

    def generate_post(self, story: NewsStory) -> Tuple[str, ValidationResult]:
        """
        Generate a validated post for the given story.
        Retries up to self.max_retries times if validation fails.
        """
        logger.info(f"Generating post for story: '{story.title}' ({story.topic_name})")
        feedback: Optional[str] = None
        last_result: Optional[ValidationResult] = None
        last_draft = ""

        for attempt in range(1, self.max_retries + 1):
            logger.info(f"Post generation attempt {attempt}/{self.max_retries}")
            user_prompt = self._build_user_prompt(story, feedback)

            try:
                raw_draft = self.llm.generate(
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    temperature=0.6 if attempt == 1 else 0.4  # Lower temperature on retry
                )
            except Exception as e:
                logger.error(f"LLM generation failed on attempt {attempt}: {e}")
                raise

            # Strip any accidental URL outputted by LLM to ensure maximum organic reach
            draft = raw_draft.strip()
            body_lines, hashtags, existing_link = split_post_components(draft)
            if existing_link:
                draft = draft.replace(existing_link, "").strip()

            validation = validate_post(draft)
            last_result = validation
            last_draft = draft

            if validation.is_valid:
                logger.info(f"Post successfully validated on attempt {attempt}: {validation.summary()}")
                return draft, validation

            # Format feedback for LLM retry
            error_list = "\n".join(f"- {err}" for err in validation.errors)
            feedback = (
                f"Validation failed:\n{error_list}\n"
                f"Previous rejected text was:\n\"\"\"\n{draft}\n\"\"\""
            )
            logger.warning(
                f"Attempt {attempt} failed validation: {'; '.join(validation.errors)}. Retrying..."
            )

        logger.error(f"Failed to generate valid post after {self.max_retries} attempts.")
        return last_draft, last_result

    def generate_card_content(self, story: NewsStory, post_text: str):
        """
        Generate structured English content for the 1200x1200 visual infographic card.
        Adapts dynamically to 1-box (urgent alert/big announcement), 2-box, or 3-box layouts
        with mood-based accent colors (Red for scams/alerts, Emerald for paid internships,
        Cyan for academic/faculty wins, Gold for free courses/scholarships).
        """
        import json
        import re
        from .card_generator import (
            CardContent,
            COLOR_GOLD,
            COLOR_RED_ALERT,
            COLOR_EMERALD,
        )

        topic_id = getattr(story, "topic_id", "")

        # 1. Topic-matched styling presets
        if topic_id == "cyber_security_alerts":
            accent = COLOR_RED_ALERT
            save_text = "Share to save someone"
        elif topic_id in ("cm_internships_jobs", "visa_global_opportunities"):
            accent = COLOR_EMERALD
            save_text = "Save & apply today"
        elif topic_id == "teachers_academics_wins":
            accent = "#38BDF8"  # Cyan/Sky blue
            save_text = "Share with faculty"
        else:
            accent = COLOR_GOLD
            save_text = "Save for later"

        card_prompt = (
            f"Based on this opportunity or alert for LinkedIn:\n"
            f"- Topic: {story.topic_name}\n"
            f"- Title: {story.title}\n"
            f"- Context: {story.summary}\n\n"
            f"Create structured data for a 1200x1200px square royal blue infographic card in English for Zubair Ahmad.\n"
            f"Style rules:\n"
            f"- badge: Category or alert badge in 2 to 4 uppercase words matching THIS story (e.g. 'GLOBAL TECH MIGRATION', 'FREE CERTIFICATIONS', 'PSEB TECH FELLOWSHIP')\n"
            f"- headline_line1: 2 to 4 punchy uppercase words in white\n"
            f"- headline_line2: 2 to 4 punchy uppercase words (accent/yellow emphasis)\n"
            f"- subtitle: A clear, high-impact 1-sentence introduction (10 to 16 words max)\n"
            f"- NEVER copy 'RS. 60,000 / MO' or 'CM IT INTERNSHIP' unless the story is specifically about CM Punjab IT Internship.\n"
            f"- Current year is {story.published_at.year}. NEVER write outdated years like 2024 or 2025 unless explicitly in the story.\n"
            f"- points: An array of 1, 2, or 3 points [badge_or_num, title, description]:\n"
            f"  * For a single big announcement (e.g. Paid Internship or Urgent Warning), return exactly 1 point with a prominent badge like 'RS. 60,000 / MONTH' and 3-4 bullet lines in description separated by '\\n'.\n"
            f"  * For actionable guides or defense steps, return 2 or 3 points with numbers '01', '02', '03' and 2 short lines in description.\n\n"
            f"Output strictly valid JSON with this exact schema:\n"
            f"{{\n"
            f'  "badge": "📢 PAID IT INTERNSHIP",\n'
            f'  "headline_line1": "RS. 60,000/MONTH",\n'
            f'  "headline_line2": "PAID IT INTERNSHIPS",\n'
            f'  "subtitle": "Direct placement in top tier software houses for fresh CS & SE graduates.",\n'
            f'  "points": [\n'
            f'    ["RS. 60,000 / MO", "Chief Minister Punjab Tech Initiative", "• Monthly stipend for 6 months duration\\n• Hands-on enterprise software development\\n• Direct full-time job offers for top performers\\n• Apply online via the official Punjab IT portal"]\n'
            f'  ]\n'
            f"}}"
        )

        try:
            raw = self.llm.generate(
                system_prompt="You are an expert graphic designer and technical writer. Output ONLY a valid JSON object matching the requested schema.",
                user_prompt=card_prompt,
                temperature=0.3
            )
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                badge = data.get("badge", "📢 TECH OPPORTUNITY")
                h1 = data.get("headline_line1", "HIGH VALUE")
                h2 = data.get("headline_line2", "ANNOUNCEMENT")
                sub = data.get("subtitle", "Verified official program details and application steps.")
                raw_pts = data.get("points", [])
                pts = [
                    (str(p[0]), str(p[1]), str(p[2]))
                    for p in raw_pts
                    if len(p) >= 3
                ]
                if 1 <= len(pts) <= 3:
                    return CardContent(
                        badge=badge,
                        headline_line1=h1,
                        headline_line2=h2,
                        subtitle=sub,
                        points=pts,
                        brand_name="Zubair Ahmad",
                        accent_color=accent,
                        save_text=save_text
                    )
        except Exception as e:
            logger.warning(f"Card JSON generation failed ({e}), using robust topic fallback.")

        # Robust topic-matched fallbacks
        if topic_id == "cm_internships_jobs":
            return CardContent(
                badge="📢 CM IT INTERNSHIP",
                headline_line1="RS. 60,000/MONTH",
                headline_line2="PAID IT INTERNSHIPS",
                subtitle="Direct entry into top software houses for fresh CS & SE graduates.",
                points=[
                    (
                        "RS. 60,000 / MO",
                        "Chief Minister Punjab Initiative",
                        "• 6 Months paid placement at leading software houses\n• Hands-on enterprise code & live project experience\n• Direct full-time job offers for top performers\n• Apply online via the official Punjab IT portal"
                    )
                ],
                brand_name="Zubair Ahmad",
                accent_color=COLOR_EMERALD,
                save_text="Save & apply today"
            )
        elif topic_id == "cyber_security_alerts":
            return CardContent(
                badge="⚠️ URGENT CYBER ALERT",
                headline_line1="STOP WHATSAPP &",
                headline_line2="BANKING SCAMS NOW",
                subtitle="Take immediate action before scammers hijack your phone or empty your account.",
                points=[
                    ("01", "Turn on 2FA PIN", "Open WhatsApp Settings > Account > Two-Step.\nNever allow phone takeover without a PIN."),
                    ("02", "Never Share OTP", "Delivery riders and banks never ask for OTP.\nAnyone asking for SMS code is an active scammer."),
                    ("03", "Alert Your Family", "Scammers target parents and elderly relatives first.\nShare this safety rule in family groups today.")
                ],
                brand_name="Zubair Ahmad",
                accent_color=COLOR_RED_ALERT,
                save_text="Share to save someone"
            )
        elif topic_id == "teachers_academics_wins":
            return CardContent(
                badge="🎉 ACADEMIC OPPORTUNITY",
                headline_line1="FOREIGN PHD &",
                headline_line2="HEC RESEARCH GRANTS",
                subtitle="Prestigious funding and foreign scholarship programs for college & university faculty.",
                points=[
                    (
                        "FULLY FUNDED",
                        "Faculty Development Program",
                        "• 100% tuition waiver at top 500 QS world universities\n• Full return international airfare and living stipend\n• Research grants up to Rs. 20 Million under NRPU\n• Share with eligible teachers and lecturers"
                    )
                ],
                brand_name="Zubair Ahmad",
                accent_color="#38BDF8",
                save_text="Share with faculty"
            )
        else:
            return CardContent(
                badge="🎓 FREE CERTIFICATIONS",
                headline_line1="FREE COURSERA &",
                headline_line2="GOOGLE CERTIFICATES",
                subtitle="HEC DLSEI scheme offers 100% free access to 4,000+ top technical courses.",
                points=[
                    (
                        "100% FREE ACCESS",
                        "HEC DLSEI & Google Scholarships",
                        "• Access 4,000+ professional courses on Coursera\n• Free verified certifications in AI, Cloud & Cyber\n• Open for Pakistani university students & faculty\n• Upgrade your profile without spending any money"
                    )
                ],
                brand_name="Zubair Ahmad",
                accent_color=COLOR_GOLD,
                save_text="Save for later"
            )


def create_gemini_generator(
    api_key: Optional[str] = None,
    model: str = "gemini-2.5-flash",
    max_retries: int = 3
) -> PostGenerator:
    """Create a PostGenerator configured with Google Gemini (gemini-2.5-flash)."""
    gemini_key = api_key or config.gemini_api_key
    provider = GeminiProvider(api_key=gemini_key, model_name=model)
    return PostGenerator(llm_provider=provider, max_retries=max_retries)

