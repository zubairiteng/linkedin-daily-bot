"""
News Fetcher module for LinkedIn Daily Bot.
Fetches fresh news (past 24 hours) across configured topics,
deduplicates against SQLite database, and handles daily topic rotation.
"""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import html
import logging
import re
import time
from typing import List, Optional, Dict
import urllib.parse
import feedparser
import requests

from .config import Config, TopicConfig
from .database import Database, clean_url

logger = logging.getLogger(__name__)

# User-Agent header for HTTP requests
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


@dataclass
class NewsStory:
    """Represents a fresh news article or verified active opportunity."""
    topic_id: str
    topic_name: str
    title: str
    url: str
    summary: str
    source: str
    published_at: datetime
    importance_score: float = 0.0
    expires_at: Optional[datetime] = None
    is_evergreen_guide: bool = False

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        """Return True if this opportunity has passed its application deadline."""
        if self.expires_at is None:
            return False
        ref = now or datetime.now(timezone.utc)
        return ref > self.expires_at

    def to_dict(self) -> dict:
        return {
            "topic_id": self.topic_id,
            "topic_name": self.topic_name,
            "title": self.title,
            "url": self.url,
            "summary": self.summary,
            "source": self.source,
            "published_at": self.published_at.isoformat(),
            "importance_score": self.importance_score,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "is_evergreen_guide": self.is_evergreen_guide,
        }


def strip_html(raw_html: str) -> str:
    """Strip HTML tags and unescape entities."""
    if not raw_html:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw_html)
    text = html.unescape(text)
    return " ".join(text.split())


# Banned corporate PR, accounting, and stock-pumping sources
BANNED_SOURCES = [
    "cpa practice advisor", "pr newswire", "globenewswire", "business wire",
    "marketwatch", "the motley fool", "investing.com", "zacks", "stocknews",
    "benzinga", "seeking alpha", "investorplace", "tipranks"
]

# Banned corporate finance keywords in headlines
BANNED_TITLE_KEYWORDS = [
    r"\brevenue\b", r"\bearnings\b", r"\bstocks?\b", r"\bquarterly\b",
    r"\bshareholders?\b", r"\bipo\b", r"\bacquisition\b", r"\bsecurities\b",
    r"\bcpa\b", r"\baccounting\b", r"\bdividend\b", r"\bq[1-4]\b",
    r"\bnasdaq\b", r"\bnyse\b", r"\bshares\b", r"\bprice target\b",
    r"\bfiscal\b", r"\bfinancial results\b"
]

# High-relevance keywords for youth programs, scholarships, scams & developer opportunities
DEVELOPER_BOOST_KEYWORDS = [
    "internship", "stipend", "cm punjab", "scholarship", "hec", "navttc",
    "psdf", "tevta", "pitb", "e-rozgaar", "ppsc", "fpsc", "university",
    "govt job", "government job", "free training",
    "visa", "chancenkarte", "opportunity card", "job seeker", "work permit",
    "erasmus", "commonwealth", "csc", "germany", "uae", "schengen",
    "digiskills", "free course", "certification", "google", "cybersecurity",
    "scam", "fraud", "phishing", "whatsapp", "teacher", "lecturer", "faculty",
    "research grant", "cursor", "copilot", "python", "github", "deepseek",
    "open source", "developer", "coding", "remote job", "laptop"
]

# Higher weight = selected more frequently in daily rotation based on high engagement
TOPIC_ENGAGEMENT_WEIGHTS: Dict[str, float] = {
    "cm_internships_jobs": 3.0,
    "free_scholarships_courses": 1.8,
    "visa_global_opportunities": 1.8,
    "teachers_academics_wins": 1.5,
    "cyber_security_alerts": 0.8,
}


# Curated verified registry of active deadline opportunities & honest evergreen guides
CURATED_OPPORTUNITIES_REGISTRY: Dict[str, List[NewsStory]] = {
    "cm_internships_jobs": [
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="Gujranwala & Pakistan Jobs, Internships, PPSC & Tech Hiring",
            title="University of Narowal (Near Gujranwala) Associate Lecturer Jobs (BS-17 Equivalent) — Apply by Jan 18, 2027",
            url="https://career.uon.edu.pk/",
            summary="Active Official University Recruitment (Online Deadline: January 18, 2027; Hard copy deadline: January 22, 2027): University of Narowal invites applications for Associate Lecturer positions (BS-17 equivalent, 2-year contract) across multiple academic disciplines. Strong opportunity for fresh MS/MPhil and qualified graduates from Gujranwala, Narowal, Sialkot, and across Punjab.",
            source="University of Narowal Career Portal",
            published_at=datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc),
            importance_score=10.0,
            expires_at=datetime(2027, 1, 18, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="Gujranwala & Pakistan Jobs, Internships, PPSC & Tech Hiring",
            title="Air University Faculty & Lecturer in Computer Science Jobs — Closing Jan 1, 2027",
            url="https://www.au.edu.pk/",
            summary="Active Official Recruitment (Deadline: January 1, 2027): Air University Islamabad / Main Campus is hiring for Lecturer in Computer Science, Assistant Professors, and technical faculty roles. Submit online applications directly through the official Air University Job Portal before the closing date.",
            source="Air University Official Careers",
            published_at=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc),
            importance_score=9.8,
            expires_at=datetime(2027, 1, 1, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="Gujranwala & Pakistan Jobs, Internships, PPSC & Tech Hiring",
            title="Ignite (National Technology Fund, MoITT) Jobs via National Jobs Portal — Deadline Jan 7, 2027",
            url="https://njp.gov.pk/",
            summary="Active Federal Public-Sector Recruitment (Deadline: January 7, 2027): Ignite National Technology Fund under the Ministry of IT & Telecom is accepting applications for public-sector project roles including Assistant Manager Internal Audit via the official National Jobs Portal (njp.gov.pk).",
            source="National Jobs Portal (NJP)",
            published_at=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc),
            importance_score=9.7,
            expires_at=datetime(2027, 1, 7, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="Gujranwala & Pakistan Jobs, Internships, PPSC & Tech Hiring",
            title="PPSC Advertisement No. 14/2026: 266 Punjab Govt Vacancies (BS-11 to BS-18) — Closing Jan 1, 2027",
            url="https://www.ppsc.gop.pk/Jobs.aspx",
            summary="Active Official Recruitment (Published Dec 17, 2026; Deadline Jan 1, 2027): Punjab Public Service Commission (PPSC) Advertisement 14/2026 offers 266 permanent government vacancies (BS-11 to BS-18) across Punjab departments including Accounts/Audit Officers, Junior Clerks, Probation Officers, Agriculture, Healthcare, and Board of Revenue. Eligible for Punjab domicile holders including Gujranwala.",
            source="Punjab Public Service Commission (PPSC)",
            published_at=datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc),
            importance_score=9.9,
            expires_at=datetime(2027, 1, 1, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, PSDF, NAVTTC, TEVTA & PITB Programs",
            title="PSEB Tech Industry Apprenticeship & Graduate Placement Guide for CS & AI Students",
            url="https://pseb.org.pk/apprenticeship-program",
            summary="Evergreen Career Guide: Pakistan Software Export Board (PSEB) connects fresh CS, SE, and AI graduates with export-oriented software houses through industry apprenticeships, subsidized cloud certifications, and direct hiring portals. Always check the official PSEB portal for current open cohorts.",
            source="Pakistan Software Export Board (PSEB)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.5,
            is_evergreen_guide=True
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, PSDF, NAVTTC, TEVTA & PITB Programs",
            title="How to Get Free Govt-Funded IT Training in Pakistan (NAVTTC, PSDF, TEVTA & e-Rozgaar)",
            url="https://navttc.gov.pk/",
            summary="Evergreen Resource Guide: Students and graduates looking for free hands-on training in AI, Cloud Computing, Web Development, and Freelancing can track active cohorts on official portals of NAVTTC, PSDF, TEVTA, and PITB e-Rozgaar instead of paying expensive private bootcamps.",
            source="NAVTTC / PSDF / PITB Guide",
            published_at=datetime.now(timezone.utc),
            importance_score=9.3,
            is_evergreen_guide=True
        ),
    ],
    "free_scholarships_courses": [
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="HEC Undergraduate Semester Exchange Program 2027: Fully-Funded Study Abroad (Deadline Dec 31)",
            url="https://scholarship.hec.gov.pk/",
            summary="Active Opportunity (Deadline December 31, 2026): HEC Allama Muhammad Iqbal Undergraduate Semester Exchange Program 2027 is open for 3rd to 6th semester Pakistani BS students. Covers 100% tuition waiver, return airfare, and monthly living stipend abroad.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.9,
            expires_at=datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Chinese Government Scholarship (CSC) 2027-28 via HEC: BS, MS & PhD with Monthly Stipend",
            url="https://hec.gov.pk/english/scholarshipsgrants/lao/Pages/default.aspx",
            summary="Active Opportunity (2027-28 Intake): Chinese Government Scholarship (CSC) is open for Pakistani students in BS, Master's, and PhD programs via HEC LOA & Chinese universities. Covers 100% tuition, free on-campus hostel, medical insurance, and monthly stipend.",
            source="HEC & China Scholarship Council",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8,
            expires_at=datetime(2027, 1, 15, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Erasmus Mundus Joint Masters Scholarships (Europe): 100% Funded Multi-Country Degree",
            url="https://www.eacea.ec.europa.eu/scholarships/erasmus-mundus-catalogue_en",
            summary="Active Intake (Dec 2026 - Jan 2027): Erasmus Mundus Joint Master's applications are open across European universities for the 2027 intake. Covers full tuition fees, international travel allowance, health insurance, and generous monthly living stipend.",
            source="European Union / Erasmus+",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8,
            expires_at=datetime(2027, 1, 31, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Stipendium Hungaricum Fully-Funded Scholarships via HEC: BS, MS & PhD in Europe",
            url="https://stipendiumhungaricum.hu/",
            summary="Active Intake (Closes Mid-January 2027): HEC invites applications from Pakistani students for Stipendium Hungaricum fully-funded scholarships in Hungary for Bachelor's, Master's, and PhD degrees, covering 100% tuition, accommodation, medical insurance, and monthly stipend.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7,
            expires_at=datetime(2027, 1, 15, 23, 59, tzinfo=timezone.utc)
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="HEC DLSEI Free Coursera Access Guide: How University Students Get Google & IBM Certificates Free",
            url="https://dlsei.hec.gov.pk/",
            summary="Evergreen Resource Guide: Under HEC's Digital Learning and Skills Enrichment Initiative (DLSEI), Pakistani university students and faculty can register through their university focal person to access Coursera enterprise licenses for Google, IBM, and Meta certificates.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.4,
            is_evergreen_guide=True
        ),
    ],
    "visa_global_opportunities": [
        NewsStory(
            topic_id="visa_global_opportunities",
            topic_name="Free Visa Updates, Work Permits & Global Tech Migration",
            title="UAE 60, 90 & 120-Day Job Seeker Visa Guide: No Local Sponsor Required for Skilled Graduates",
            url="https://icp.gov.ae/",
            summary="Evergreen Migration Guide: Skilled tech professionals and bachelor's graduates from top universities can enter the UAE on a 60, 90, or 120-day Job Seeker Exploration Visa without any local host or sponsor to attend on-site interviews in Dubai and Abu Dhabi.",
            source="UAE ICP Official Portal",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7,
            is_evergreen_guide=True
        ),
        NewsStory(
            topic_id="visa_global_opportunities",
            topic_name="Free Visa Updates, Work Permits & Global Tech Migration",
            title="UK Global Talent Tech Visa Guide: Fast-Track Route Without a Job Offer",
            url="https://www.gov.uk/global-talent-digital-technology",
            summary="Evergreen Migration Guide: Software engineers, AI researchers, and digital tech leaders can apply for the UK Global Talent Visa via endorsement, allowing complete freedom to work, freelance, or launch a tech startup in the UK without employer sponsorship.",
            source="UK Visas and Immigration (UKVI)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.5,
            is_evergreen_guide=True
        ),
    ],
    "cyber_security_alerts": [
        NewsStory(
            topic_id="cyber_security_alerts",
            topic_name="Cybersecurity Warnings, Online Scams & Surprising Alerts",
            title="WhatsApp Account Takeover & Banking OTP Scam Prevention: 3 Steps Every Family Needs",
            url="https://cert.gov.pk/",
            summary="Evergreen Security Advisory: Scammers continue to target Pakistani users via fake courier delivery calls asking for 6-digit SMS verification codes and banking OTP phishing. Enabling Two-Step Verification PIN and never sharing OTPs stops account hijacking.",
            source="National Cyber Emergency Response Team (PakCERT)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.5,
            is_evergreen_guide=True
        ),
        NewsStory(
            topic_id="cyber_security_alerts",
            topic_name="Cybersecurity Warnings, Online Scams & Surprising Alerts",
            title="AI Voice Cloning & Fake Telegram Remote Job Scams: How to Protect Students & Parents",
            url="https://www.fia.gov.pk/",
            summary="Evergreen Security Advisory: Cybersecurity teams warn against fake 'Like videos for daily pay' Telegram scams and AI voice cloning calls mimicking family members for urgent Easypaisa/JazzCash transfers.",
            source="FIA Cyber Crime Prevention Guide",
            published_at=datetime.now(timezone.utc),
            importance_score=9.4,
            is_evergreen_guide=True
        ),
    ],
    "teachers_academics_wins": [
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Govt Lecturer Jobs, Universities & Academic Opportunities",
            title="PPSC, FPSC & Public University CS Lecturer Jobs: Complete Preparation & Eligibility Guide",
            url="https://www.ppsc.gop.pk/",
            summary="Evergreen Career Guide: Provincial and Federal Public Service Commissions (PPSC/FPSC) and public universities regularly hire BPS-17 Lecturers and BPS-19 Assistant Professors in Computer Science and IT. Key preparation pillars: OS, DBMS, Networking, Data Structures, and Algorithms.",
            source="Higher Education & Public Service Guide",
            published_at=datetime.now(timezone.utc),
            importance_score=9.4,
            is_evergreen_guide=True
        ),
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Govt Lecturer Jobs, Universities & Academic Opportunities",
            title="ISTA Austria Fully-Funded PhD Scholarship in CS, AI & Sciences (Deadline Jan 8, 2027)",
            url="https://phd.pages.ista.ac.at/",
            summary="Active Opportunity (Deadline January 8, 2027): Institute of Science and Technology Austria (ISTA) invites BS and MS graduates in Computer Science, AI, Mathematics, and Physics to apply for fully-funded PhD positions with competitive international salary.",
            source="ISTA Austria",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8,
            expires_at=datetime(2027, 1, 8, 23, 59, tzinfo=timezone.utc)
        ),
    ]
}


def is_corporate_or_financial_pr(title: str, source: str) -> bool:
    """Check if an article is dry corporate financial PR or accounting noise."""
    source_lower = source.lower()
    if any(banned in source_lower for banned in BANNED_SOURCES):
        return True

    title_lower = title.lower()
    for pattern in BANNED_TITLE_KEYWORDS:
        if re.search(pattern, title_lower):
            return True

    return False


def calculate_developer_relevance(title: str, summary: str, source: str, published_at: datetime) -> float:
    """Score article based on freshness, publication quality, and practical relevance."""
    combined_text = (title + " " + summary).lower()

    # Reject region-locked non-Pakistan programs & unrelated foreign clickbait
    excluded_regions = [
        "nigeria", "kenya", "south africa", "ghana", "uganda", "tanzania", "zimbabwe",
        "ireland", "extra.ie", "costa rica", "tico times", "christmas", "australia only"
    ]
    source_lower = (source or "").lower()
    if any(reg in combined_text or reg in source_lower for reg in excluded_regions) and "pakistan" not in combined_text:
        return 0.0

    kw_matches = sum(1 for kw in DEVELOPER_BOOST_KEYWORDS if kw in combined_text)
    if kw_matches == 0:
        # Zero target domain keywords -> completely irrelevant
        return 0.0

    now_utc = datetime.now(timezone.utc)
    hours_old = max(0.1, (now_utc - published_at).total_seconds() / 3600)
    freshness_factor = 1.0 / (1.0 + (hours_old / 24.0))

    reputable_domains = [
        "techcrunch", "the verge", "wired", "ars technica", "mit technology review",
        "venturebeat", "github", "hugging face", "reuters", "bloomberg", "tribune",
        "dawn", "geo", "propakistani"
    ]
    source_bonus = 1.2 if any(d in source.lower() for d in reputable_domains) else 1.0

    base_score = 4.0 * freshness_factor
    dev_boost = min(6.0, kw_matches * 1.5)
    return round((base_score + dev_boost) * source_bonus, 2)


class NewsFetcher:
    """Fetches, deduplicates, and ranks news articles."""

    def __init__(self, config: Config, database: Database):
        self.config = config
        self.db = database

    def fetch_google_news_rss(self, topic: TopicConfig, max_results: int = 15) -> List[NewsStory]:
        """Fetch news from Google News RSS using the topic's search query."""
        encoded_query = urllib.parse.quote(topic.rss_query)
        rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-PK&gl=PK&ceid=PK:en"

        stories: List[NewsStory] = []
        try:
            response = requests.get(rss_url, headers=HEADERS, timeout=12)
            if response.status_code != 200:
                logger.warning(f"Google News RSS returned status {response.status_code} for query: {topic.rss_query}")
                return []

            feed = feedparser.parse(response.content)
            now_utc = datetime.now(timezone.utc)
            # Accept news up to 72 hours old to support 3 daily posts across high-priority topics
            cutoff_time = now_utc - timedelta(hours=72)

            for entry in feed.entries[:max_results]:
                title = entry.get("title", "").strip()
                url = entry.get("link", "").strip()
                summary_raw = entry.get("summary", "")
                summary = strip_html(summary_raw)

                # Source name
                source = "News Outlet"
                if "source" in entry and isinstance(entry["source"], dict):
                    source = entry["source"].get("title", source)
                elif " - " in title:
                    parts = title.rsplit(" - ", 1)
                    title = parts[0].strip()
                    source = parts[1].strip()

                # Parse publication time
                published_at = now_utc
                if "published_parsed" in entry and entry["published_parsed"]:
                    try:
                        published_at = datetime.fromtimestamp(
                            time.mktime(entry["published_parsed"]),
                            tz=timezone.utc
                        )
                    except Exception:
                        published_at = now_utc

                # Freshness check: must be within the cutoff window
                if published_at < cutoff_time:
                    continue

                if not title or not url:
                    continue

                # Discard corporate financial PR and accounting noise
                if is_corporate_or_financial_pr(title, source):
                    logger.debug(f"Discarding corporate/financial PR story: {title} ({source})")
                    continue

                importance_score = calculate_developer_relevance(title, summary, source, published_at)
                if importance_score < 4.0:
                    logger.debug(f"Discarding low-relevance story (Score: {importance_score}): {title}")
                    continue

                stories.append(NewsStory(
                    topic_id=topic.id,
                    topic_name=topic.name,
                    title=title,
                    url=clean_url(url),
                    summary=summary,
                    source=source,
                    published_at=published_at,
                    importance_score=importance_score,
                ))

        except Exception as e:
            logger.error(f"Error fetching Google News RSS for {topic.name}: {e}")

        return stories

    def fetch_newsapi(self, topic: TopicConfig, max_results: int = 15) -> List[NewsStory]:
        """Fetch news from NewsAPI if configured."""
        if not self.config.news_api_key:
            return []

        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
        url = "https://newsapi.org/v2/everything"
        params = {
            "q": topic.search_keywords,
            "from": yesterday,
            "sortBy": "relevancy",
            "pageSize": max_results,
            "language": "en",
            "apiKey": self.config.news_api_key,
        }

        stories: List[NewsStory] = []
        try:
            res = requests.get(url, params=params, headers=HEADERS, timeout=10)
            if res.status_code == 200:
                data = res.json()
                for art in data.get("articles", []):
                    title = art.get("title", "")
                    art_url = art.get("url", "")
                    if not title or not art_url or title == "[Removed]":
                        continue
                    pub_str = art.get("publishedAt", "")
                    try:
                        pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                    except Exception:
                        pub_dt = datetime.now(timezone.utc)

                    stories.append(NewsStory(
                        topic_id=topic.id,
                        topic_name=topic.name,
                        title=title,
                        url=clean_url(art_url),
                        summary=art.get("description", "") or "",
                        source=art.get("source", {}).get("name", "NewsAPI"),
                        published_at=pub_dt,
                        importance_score=8.0,
                    ))
        except Exception as e:
            logger.error(f"Error fetching NewsAPI for {topic.name}: {e}")
        return stories

    def fetch_for_topic(self, topic_id: str) -> List[NewsStory]:
        """Fetch stories for a topic using configured provider and deduplicate."""
        topic = self.config.topics.get(topic_id)
        if not topic:
            logger.error(f"Unknown topic_id: {topic_id}")
            return []

        # 1. Fetch from source
        if self.config.news_source == "newsapi" and self.config.news_api_key:
            stories = self.fetch_newsapi(topic)
        else:
            stories = self.fetch_google_news_rss(topic)

        # 2. Filter expired items & duplicates against local SQLite database
        fresh_stories: List[NewsStory] = []
        for story in stories:
            if story.is_expired():
                logger.info(f"Skipping expired story: {story.title}")
                continue
            if self.db.is_url_posted(story.url):
                logger.debug(f"Skipping already posted URL: {story.url}")
                continue
            if self.db.is_similar_title_posted(story.title):
                logger.debug(f"Skipping similar headline: {story.title}")
                continue
            fresh_stories.append(story)

        # 3. Include verified active curated opportunities registry when no high-scoring RSS story (>= 6.5) is found
        has_strong_rss = any(s.importance_score >= 6.5 for s in fresh_stories)
        if (not fresh_stories or not has_strong_rss) and topic_id in CURATED_OPPORTUNITIES_REGISTRY:
            logger.info(f"Including verified curated opportunities registry for topic '{topic_id}'")
            for opp in CURATED_OPPORTUNITIES_REGISTRY[topic_id]:
                if opp.is_expired():
                    logger.info(f"Skipping expired curated opportunity: {opp.title} (expired {opp.expires_at})")
                    continue
                if not self.db.is_url_posted(opp.url) and not self.db.is_similar_title_posted(opp.title):
                    fresh_stories.append(opp)

        # Sort by importance / freshness
        fresh_stories.sort(key=lambda s: s.importance_score, reverse=True)
        return fresh_stories

    def select_story_of_the_day(
        self,
        force_topic_id: Optional[str] = None
    ) -> Optional[NewsStory]:
        """
        Select the single best story of the day:
        - Rotates topics: never picks the same topic on consecutive days.
        - Prioritizes topics posted least recently.
        - Skips if no good fresh news is found.
        """
        all_topic_ids = list(self.config.topics.keys())

        if force_topic_id:
            if force_topic_id not in self.config.topics:
                raise ValueError(f"Invalid force_topic_id '{force_topic_id}'. Valid: {all_topic_ids}")
            eligible_topic_ids = [force_topic_id]
            logger.info(f"Topic forced via flag: {force_topic_id}")
        else:
            last_posted_topic = self.db.get_last_posted_topic()
            logger.info(f"Last posted topic: {last_posted_topic}")

            # Exclude last posted topic to guarantee rotation across consecutive days
            if last_posted_topic and last_posted_topic in all_topic_ids:
                eligible_topic_ids = [tid for tid in all_topic_ids if tid != last_posted_topic]
            else:
                eligible_topic_ids = all_topic_ids

            # Sort eligible topics by weighted frequency (high-engagement topics get priority)
            topic_counts = self.db.get_topic_counts(days_lookback=14)
            eligible_topic_ids.sort(
                key=lambda tid: topic_counts.get(tid, 0) / TOPIC_ENGAGEMENT_WEIGHTS.get(tid, 1.0)
            )
            logger.info(f"Eligible topics for today (sorted by engagement-weighted priority): {eligible_topic_ids}")

        # Try to find the top story among eligible topics
        best_candidate: Optional[NewsStory] = None

        for topic_id in eligible_topic_ids:
            stories = self.fetch_for_topic(topic_id)
            if stories:
                logger.info(
                    f"Found {len(stories)} fresh stories for topic '{topic_id}'. "
                    f"Top pick: '{stories[0].title}' (Score: {stories[0].importance_score})"
                )
                # First topic in rotation priority with fresh news wins
                best_candidate = stories[0]
                break
            else:
                logger.warning(f"No fresh news found for topic '{topic_id}'. Checking next eligible topic.")

        if not best_candidate:
            logger.warning(
                "No fresh, non-duplicate news found across eligible topics for the past 24 hours. "
                "Skipping today's post to prevent filler content."
            )
            return None

        return best_candidate
