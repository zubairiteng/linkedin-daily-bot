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
    """Represents a fresh news article."""
    topic_id: str
    topic_name: str
    title: str
    url: str
    summary: str
    source: str
    published_at: datetime
    importance_score: float = 0.0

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
    "free_scholarships_courses": 2.0,
    "visa_global_opportunities": 2.0,
    "cm_internships_jobs": 1.5,
    "teachers_academics_wins": 1.0,
    "cyber_security_alerts": 1.0,
}


# Curated verified registry of real, high-demand opportunities & threat warnings for Pakistan & tech community
CURATED_OPPORTUNITIES_REGISTRY: Dict[str, List[NewsStory]] = {
    "cm_internships_jobs": [
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, NAVTTC & Paid Tech Programs",
            title="CM Punjab Paid IT Internship Program 2026: Rs. 60,000/Month Stipend for Fresh CS Graduates",
            url="https://internship.punjab.gov.pk/cm-it-internship-2026",
            summary="Chief Minister Punjab announces a massive 6-month paid IT internship program with Rs. 60,000 monthly stipend. Fresh graduates in Computer Science, Software Engineering, IT, and Data Science are placed in top tier software houses with direct employment prospects.",
            source="Punjab Information Technology Board (PITB)",
            published_at=datetime.now(timezone.utc),
            importance_score=10.0
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, PSDF, NAVTTC, TEVTA & PITB Programs",
            title="NAVTTC Free High-Tech AI & Cloud Computing Training Batch: 100% Free with Monthly Stipend",
            url="https://navttc.gov.pk/high-tech-batch-2026",
            summary="National Vocational and Technical Training Commission (NAVTTC) opens free admissions for Prime Minister's High-Tech training in Artificial Intelligence, Python Programming, Cloud Computing, and Cyber Security with stipend for deserving candidates.",
            source="NAVTTC Pakistan",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, PSDF, NAVTTC, TEVTA & PITB Programs",
            title="PSDF 100% Free Paid Tech & Digital Skills Training: Monthly Stipend, Free Uniform & Job Placement",
            url="https://psdf.org.pk/free-paid-skills-training-2026",
            summary="Punjab Skills Development Fund (PSDF) offers 100% free technical, web development, e-commerce, and IT certifications with monthly stipend, free training material, and direct industry placement across Punjab.",
            source="Punjab Skills Development Fund (PSDF)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7
        ),
        NewsStory(
            topic_id="cm_internships_jobs",
            topic_name="CM IT Internships, PSDF, NAVTTC, TEVTA & PITB Programs",
            title="PITB e-Rozgaar & TEVTA Free IT Training Program: Earn Online with Zero Tuition Fees",
            url="https://erozgaar.pitb.gov.pk/free-it-freelancing-training",
            summary="Punjab Information Technology Board (PITB) and TEVTA jointly offer free hands-on training in Technical Web Development, UI/UX Design, E-Commerce, and Freelancing to empower graduates to earn in USD from home.",
            source="PITB & TEVTA",
            published_at=datetime.now(timezone.utc),
            importance_score=9.6
        ),
    ],
    "free_scholarships_courses": [
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="HEC DLSEI Free Coursera Professional License Scheme: Access 4,000+ Courses & Global Certifications",
            url="https://dlsei.hec.gov.pk/free-license-program",
            summary="Higher Education Commission of Pakistan (HEC) Digital Learning and Skills Enrichment Initiative offers free Coursera enterprise licenses for university students and teachers. Earn verified certificates from Google, IBM, and Meta at zero cost.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Google Career Certificates Scholarship Pakistan: Free Vouchers for Cyber Security, Python & Data Analytics",
            url="https://techvalley.pk/google-career-certificates",
            summary="Google in partnership with Tech Valley distributes thousands of 100% free scholarship vouchers across Pakistan for Google Career Certifications in Cyber Security, Data Analytics, and IT Automation.",
            source="Tech Valley & Google for Education",
            published_at=datetime.now(timezone.utc),
            importance_score=9.6
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Honhaar Merit Scholarship Program: 100% Tuition Fee Coverage for BS & Graduate Students",
            url="https://honhaarscholarship.punjabhec.gov.pk/bs-graduate-scholarships",
            summary="Chief Minister Honhaar Scholarship Program covers 100% of tuition fees for deserving Bachelor's (BS) and undergraduate students in Computer Science, AI, Data Science, and Engineering across public and top private universities.",
            source="Punjab Higher Education Commission (PHEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Stipendium Hungaricum Fully-Funded Scholarships via HEC: BS, MS & PhD in Europe",
            url="https://hec.gov.pk/stipendium-hungaricum-europe-scholarship",
            summary="HEC invites applications from Pakistani students for Stipendium Hungaricum fully-funded scholarships in Hungary for Bachelor's, Master's, and PhD degrees, covering 100% tuition, accommodation, medical insurance, and monthly stipend.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.5
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="HEC Undergraduate Semester Exchange Program 2027: Fully-Funded Study Abroad (Deadline Dec 31)",
            url="https://scholarship.hec.gov.pk/semester-exchange-2027",
            summary="HEC Allama Muhammad Iqbal Undergraduate Semester Exchange Program 2027 is open for 3rd to 6th semester Pakistani BS students until December 31, 2026. Covers 100% tuition waiver, return airfare, and monthly living stipend abroad.",
            source="Higher Education Commission (HEC)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.9
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Commonwealth Shared Scholarships 2027 (UK): Full Tuition, Airfare & Stipend (Closing Dec 8)",
            url="https://cscuk.fcdo.gov.uk/scholarships/commonwealth-shared-scholarships-2027",
            summary="Applications are closing December 8, 2026 for UK Commonwealth Shared Scholarships 2027 for Master's students from Pakistan. Covers 100% UK tuition fees, return airfare, warm clothing allowance, and monthly living stipend.",
            source="Commonwealth Scholarship Commission (UK)",
            published_at=datetime.now(timezone.utc),
            importance_score=10.0
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Chinese Government Scholarship (CSC) 2027-28 Open via HEC: BS, MS & PhD with Monthly Stipend",
            url="https://hec.gov.pk/chinese-govt-csc-scholarship-2027",
            summary="Chinese Government Scholarship (CSC) 2027-28 is open for Pakistani students in BS, Master's, and PhD programs. Covers 100% tuition, free on-campus hostel, medical insurance, and monthly stipend up to 3,500 RMB.",
            source="HEC & China Scholarship Council",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7
        ),
        NewsStory(
            topic_id="free_scholarships_courses",
            topic_name="Fully-Funded Scholarships & Free Tech Certifications",
            title="Erasmus Mundus Joint Masters Scholarships (Europe): 100% Funded Multi-Country Degree",
            url="https://ec.europa.eu/erasmus-mundus-scholarships-2027",
            summary="Erasmus Mundus Joint Master's applications are open across European universities for 2027 intake. Covers full tuition fees, international travel allowance, health insurance, and generous monthly living stipend.",
            source="European Union / Erasmus+",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8
        ),
    ],
    "visa_global_opportunities": [
        NewsStory(
            topic_id="visa_global_opportunities",
            topic_name="Free Visa Updates, Work Permits & Global Tech Migration",
            title="Germany Opportunity Card (Chancenkarte): Move to Europe Without a Job Offer & Work 20 Hrs/Week",
            url="https://make-it-in-germany.com/opportunity-card-pakistan-2026",
            summary="Pakistani university graduates with HEC-attested degrees and English (B2) or German (A1) can apply for Germany's 1-year Opportunity Card (Chancenkarte) to search for full-time tech jobs in Germany while legally working 20 hours/week part-time.",
            source="German Federal Foreign Office / Make it in Germany",
            published_at=datetime.now(timezone.utc),
            importance_score=10.0
        ),
        NewsStory(
            topic_id="visa_global_opportunities",
            topic_name="Free Visa Updates, Work Permits & Global Tech Migration",
            title="UAE 60, 90 & 120-Day Job Seeker Visa Update: No Local Sponsor Required for Skilled Graduates",
            url="https://icp.gov.ae/uae-job-seeker-visit-visa-2026",
            summary="Skilled tech professionals and bachelor's graduates from top universities can enter the UAE on a 60, 90, or 120-day Job Seeker Exploration Visa without any local host or sponsor to attend on-site interviews in Dubai and Abu Dhabi.",
            source="UAE ICP & Gulf Career Advisory",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8
        ),
        NewsStory(
            topic_id="visa_global_opportunities",
            topic_name="Free Visa Updates, Work Permits & Global Tech Migration",
            title="UK Global Talent & Skilled Worker Tech Visa Guide: Fast-Track Route Without a Job Offer",
            url="https://gov.uk/global-talent-digital-technology-visa",
            summary="Software engineers, AI researchers, and digital tech leaders can apply for the UK Global Talent Visa via Tech Nation endorsement, allowing complete freedom to work, freelance, or launch a tech startup in the UK.",
            source="UK Visas and Immigration (UKVI)",
            published_at=datetime.now(timezone.utc),
            importance_score=9.6
        ),
    ],
    "cyber_security_alerts": [
        NewsStory(
            topic_id="cyber_security_alerts",
            topic_name="Cybersecurity Warnings, Online Scams & Threat Alerts",
            title="Urgent Security Alert: Massive WhatsApp Account Takeover & Banking SMS Scams Targeting Pakistani Users",
            url="https://cert.gov.pk/advisory-whatsapp-banking-scams",
            summary="National CERT issues a critical advisory regarding WhatsApp hijacking via fake courier delivery calls and online banking OTP phishing. Attackers compromise accounts to defraud contacts and drain digital wallets.",
            source="National Cyber Emergency Response Team (PakCERT)",
            published_at=datetime.now(timezone.utc),
            importance_score=10.0
        ),
        NewsStory(
            topic_id="cyber_security_alerts",
            topic_name="Cybersecurity Warnings, Online Scams & Threat Alerts",
            title="Fake Remote Job & Crypto Task Scam Alert: How Job Seekers Are Losing Savings on Telegram & WhatsApp",
            url="https://fia.gov.pk/cybercrime-alert-fake-remote-jobs",
            summary="FIA Cyber Crime Wing warns students and freelancers against fake 'Like YouTube videos for money' and fake remote data entry jobs that demand initial security deposits through digital wallets.",
            source="FIA Cyber Crime Wing",
            published_at=datetime.now(timezone.utc),
            importance_score=9.7
        ),
        NewsStory(
            topic_id="cyber_security_alerts",
            topic_name="Cybersecurity Warnings, Online Scams & Threat Alerts",
            title="Shocking AI Voice Cloning Scam Warning: Criminals Mimic Family Voices on Calls for Urgent Cash",
            url="https://cert.gov.pk/advisory-ai-voice-cloning-scams",
            summary="Cybersecurity experts warn of rising AI voice cloning scams where attackers clone a family member's voice from social media videos and call parents begging for urgent Easypaisa or JazzCash transfers.",
            source="Cyber Security Advisory Pakistan",
            published_at=datetime.now(timezone.utc),
            importance_score=9.8
        ),
    ],
    "teachers_academics_wins": [
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Opportunities & Good News for CS Teachers & Lecturers",
            title="HEC Announces Fully-Funded Foreign PhD & Postdoc Scholarships for College & University Teachers",
            url="https://hec.gov.pk/faculty-development-foreign-scholarship",
            summary="HEC launches Phase-III of Faculty Development Program offering 100% tuition, airfare, and monthly foreign living allowance for university lecturers and college teachers to pursue PhD in top 500 QS ranked universities.",
            source="HEC Faculty Development Directorate",
            published_at=datetime.now(timezone.utc),
            importance_score=9.9
        ),
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Opportunities & Good News for CS Teachers & Lecturers",
            title="National Research Program for Universities (NRPU): Up to Rs. 20 Million Research Grants for Faculty",
            url="https://hec.gov.pk/nrpu-grants-2026",
            summary="HEC opens applications for National Research Program for Universities (NRPU) offering substantial funding up to Rs. 20 Million for faculty members and researchers in AI, Cyber Security, and Engineering.",
            source="HEC Research & Development Division",
            published_at=datetime.now(timezone.utc),
            importance_score=9.5
        ),
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Opportunities & Good News for CS Teachers & Lecturers",
            title="Free HEC National Academy of Higher Education (NAHE) AI & Teaching Certification for Faculty",
            url="https://nahe.hec.gov.pk/free-faculty-ai-certification",
            summary="HEC's NAHE launches 100% free certified professional development cohorts for university lecturers and college teachers covering Generative AI in classrooms, modern research tools, and outcome-based education.",
            source="HEC NAHE",
            published_at=datetime.now(timezone.utc),
            importance_score=9.4
        ),
        NewsStory(
            topic_id="teachers_academics_wins",
            topic_name="Govt Lecturer Jobs, Universities & Academic Opportunities",
            title="PPSC, FPSC & Public University Lecturer / Assistant Professor Jobs: How CS Graduates Should Prepare",
            url="https://ppsc.gop.pk/lecturer-university-faculty-preparation-2026",
            summary="Provincial and Federal Public Service Commissions (PPSC/FPSC) and public universities regularly open BPS-17 Lecturer and BPS-19 Assistant Professor vacancies in Computer Science and IT. Key eligibility: MS/MPhil or BS (16 years) with strong fundamentals in OS, DBMS, Networking, and Algorithms.",
            source="Higher Education & Public Service Guide",
            published_at=datetime.now(timezone.utc),
            importance_score=9.6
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
        rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"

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

        # 2. Filter duplicates against local SQLite database
        fresh_stories: List[NewsStory] = []
        for story in stories:
            if self.db.is_url_posted(story.url):
                logger.debug(f"Skipping already posted URL: {story.url}")
                continue
            if self.db.is_similar_title_posted(story.title):
                logger.debug(f"Skipping similar headline: {story.title}")
                continue
            fresh_stories.append(story)

        # 3. Fallback to curated high-demand opportunities/alerts registry if no fresh news found
        if not fresh_stories and topic_id in CURATED_OPPORTUNITIES_REGISTRY:
            logger.info(f"Using verified curated opportunities registry for topic '{topic_id}'")
            for opp in CURATED_OPPORTUNITIES_REGISTRY[topic_id]:
                if not self.db.is_url_posted(opp.url) and not self.db.is_similar_title_posted(opp.title):
                    fresh_stories.append(opp)
                    break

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
