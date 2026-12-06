"""News Signal Adapter — monitors Google News RSS for LOB-specific trigger events.

Uses Google News RSS feeds (free, no API key, no rate limits) to detect
business events that signal buying intent: practice expansions, funding
announcements, rebranding, digital transformation initiatives, etc.

Zero cost, zero dependencies beyond stdlib.
"""
import re
import structlog
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple
from urllib.request import urlopen, Request
from urllib.parse import quote_plus
from urllib.error import URLError

from app.services.adapters.base import LeadSourceAdapter

logger = structlog.get_logger()

# LOB-specific news queries and their signal names
NEWS_QUERIES: Dict[str, List[Dict[str, str]]] = {
    "rcm": [
        {"query": "healthcare practice expansion", "signal": "practice_expansion"},
        {"query": "new medical office opening", "signal": "new_practice"},
        {"query": "HIPAA audit healthcare", "signal": "compliance_issue"},
        {"query": "medical practice acquisition", "signal": "practice_acquisition"},
    ],
    "software_dev": [
        {"query": "digital transformation initiative", "signal": "digital_transformation"},
        {"query": "legacy system modernization", "signal": "legacy_modernization"},
        {"query": "startup series funding round", "signal": "startup_funding"},
        {"query": "company technology migration", "signal": "tech_migration"},
    ],
    "ai_services": [
        {"query": "company AI initiative launch", "signal": "ai_initiative"},
        {"query": "enterprise AI adoption strategy", "signal": "ai_adoption"},
        {"query": "company automation strategy", "signal": "automation_strategy"},
        {"query": "AI transformation enterprise", "signal": "ai_transformation"},
    ],
    "digital_marketing": [
        {"query": "company rebranding announcement", "signal": "rebranding"},
        {"query": "new website launch company", "signal": "website_launch"},
        {"query": "brand refresh announcement", "signal": "brand_refresh"},
        {"query": "company digital presence expansion", "signal": "digital_expansion"},
    ],
}

# Google News RSS base URL
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"


# Words that may sit inside a company name between capitalised words.
_NAME_CONNECTORS = {"&", "of", "and", "de", "du", "der", "la", "le", "von", "van", "y", "+", "bin", "ibn", "al", "el"}

# Lowercase nouns that describe the company instead of naming it:
# "Egyptian logistics startup Trella", "Cybersecurity unicorn Aikido Security".
_DESCRIPTORS = {
    "startup", "start-up", "startups", "giant", "unicorn", "firm", "company", "platform", "maker",
    "provider", "group", "retailer", "brand", "chain", "operator", "developer", "lender", "bank",
    "insurer", "fintech", "scaleup", "scale-up", "manufacturer", "supplier", "distributor",
    "agency", "studio", "network", "marketplace", "carrier", "producer", "specialist", "leader",
    "player", "outfit", "subsidiary", "owner", "co", "corp",
}

# Verbs that end the subject; a descriptor after one belongs to the object.
_VERB = re.compile(
    r"^(?:acquir|buy|bought|back|invest|partner|join|sign|hire|launch|announc|unveil|merg|team|"
    r"tap|select|pick|land|win|won|sell|sold|take|took|lead|led|fund|rais|secur|expand|open|"
    r"complet|introduc|appoint|name|is|are|was|were|to|has|have|had|will|plans|says|said|gets|"
    r"got|wins|debuts|rolls|reveals|adds|enters|files|forms|closes|nabs|bags|inks|seals)"
)

# Capitalised verbs that end a name in Title Case headlines ("Acme Raises $5M").
_TITLE_VERB = re.compile(
    r"^(?:Joins?|Launch(?:es)?|Announces?|Acquires?|Raises?|Opens?|Expands?|Unveils?|Secures?|"
    r"Partners?|Completes?|Signs?|Hires?|Names?|Appoints?|Wins?|Closes?|Lands?|Debuts?|Rolls|"
    r"Reveals?|Introduces?|Celebrates?|To|Is|Are|Will|Plans?|Selects?|Taps?|Adds?|Enters?)$"
)

# A lowercase public-body word right after the subject: "Senegal ministry and …".
_PUBLIC_AFTER = {"ministry", "government", "province", "county", "council", "police", "state", "city", "municipality", "minister", "lawmakers", "officials", "regulator"}

# Headline openers that are never a company.
_SKIP_FIRST = {
    "The", "A", "An", "New", "How", "Why", "What", "When", "Where", "Who", "This", "These", "That",
    "Report", "Reports", "Here", "Inside", "Exclusive", "Watch", "Breaking", "Opinion", "Analysis",
    "Update", "Live", "Video", "Podcast", "Interview", "Q&A", "Top", "Best", "Is", "Are", "Can",
    "Will", "Should", "Does", "Do", "After", "Before", "As", "In", "On", "At", "For", "With", "From",
    "Why", "Our", "Your", "Its", "Their", "His", "Her", "We", "They", "You", "I",
}

# Subjects that are public bodies or places, not prospects.
_PUBLIC_BODY = re.compile(
    r"\b(?:White House|Government|Ministry|Minister|Province|Provincial|Township|County|Council|"
    r"Parliament|Senate|Congress|Department|Police|Court|Municipality|Borough|Commission|"
    r"Authority|Agency of|State of|City of|Federal|Legislature)\b"
)
# A public-body action right after the subject: "Saskatchewan introduces legislation".
_PUBLIC_ACTION = re.compile(r"^\s*(?:introduces?|passes|tables|proposes|enacts)\s+(?:new\s+)?(?:legislation|bill|law|regulations?)\b", re.I)


def _is_name_token(tok: str) -> bool:
    """Capitalised word, number, or brand-shaped token ("altM", "Ripik.ai", "eBay")."""
    core = tok.strip("“”\"'‘’()[],:;!?")
    if not core:
        return False
    if core[0].isupper() or core[0].isdigit():
        return True
    # lowercase-first brands: need an inner capital ("altM", "eBay") or a dotted domain ("ripik.ai")
    return any(c.isupper() for c in core[1:]) or bool(re.match(r"^[a-z0-9]+\.[a-z]{2,}$", core))


def _name_run(tokens: List[str], start: int) -> Tuple[List[str], int]:
    """Longest run of name tokens from `start` (connectors only between name tokens)."""
    run: List[str] = []
    i = start
    while i < len(tokens):
        tok = tokens[i]
        # Title Case headlines capitalise the verb too: "Hecto Group Joins …".
        if run and _TITLE_VERB.match(tok.strip(",:")):
            break
        if _is_name_token(tok):
            run.append(tok)
            i += 1
        elif tok.lower() in _NAME_CONNECTORS and run and i + 1 < len(tokens) and _is_name_token(tokens[i + 1]):
            run.append(tok)
            i += 1
        else:
            break
    return run, i


def _clean_name(words: List[str]) -> Optional[str]:
    name = " ".join(words).strip(" “”\"'‘’,:;-")
    name = re.sub(r"(?:'s|’s)$", "", name).strip()
    if not (2 <= len(name) <= 60) or len(words) > 6:
        return None
    if words[0].strip("“”\"'‘’") in _SKIP_FIRST:
        return None
    if _PUBLIC_BODY.search(name):
        return None
    return name


def _extract_company_name(title: str) -> Optional[str]:
    """Company name from a news headline, or None when the headline names none.

    Rewritten 2026-12-06 (CR-003 follow-up): the regex version captured greedily and
    matched verbs inside words ("BBC launches partner|ship" -> "BBC launches"), and
    44% of 228 real prod headlines came out as fragments like "Shipping giant to".

    Rules, in order:
    1. Drop the " - Publisher" suffix Google News appends.
    2. The leading run of name tokens (capitalised / brand-shaped, joined by & of …)
       is the subject; it must be followed by an ordinary lowercase word or the end.
    3. Descriptor phrases are peeled off: "Israeli venture capital firm Team8" ->
       "Team8". A descriptor with no name after it ("Shipping giant to …",
       "Birmingham startup raises …") names no company -> None.
    4. Public bodies and places are not prospects ("White House", "Province …",
       "Saskatchewan introduces legislation …") -> None.
    """
    if not title:
        return None
    # 1. publisher suffix (the last " - "), and odd spacing
    text = re.sub(r"\s+", " ", title).strip()
    if " - " in text:
        text = text.rsplit(" - ", 1)[0].strip(" -")
    tokens = text.split(" ")
    if not tokens:
        return None

    run, i = _name_run(tokens, 0)
    rest = " ".join(tokens[i:])

    if not run:
        # 3. starts lowercase: "logistics startup Trella raises …" style is rare; give up
        return None

    # 3. descriptor phrase right after the leading run: "Chicago data startup Ocient".
    #    Only before any verb — "Apple buys AI startup X" is about Apple, not X.
    for k, tok in enumerate(tokens[i:i + 5]):
        word = tok.strip(",").lower()
        if _is_name_token(tok) or not re.match(r"^[a-z][a-z\-]*$", word):
            break  # reached a name or punctuation: no descriptor phrase
        if _VERB.match(word):
            break
        if word in _DESCRIPTORS:
            run2, _ = _name_run(tokens, i + k + 1)
            return _clean_name(run2) if run2 else None

    # 4. public body doing public-body things
    if _PUBLIC_ACTION.match(rest):
        return None
    if i < len(tokens) and tokens[i].lower().strip(",") in _PUBLIC_AFTER:
        return None

    return _clean_name(run)


class NewsSignalAdapter(LeadSourceAdapter):
    """Adapter that monitors Google News RSS for LOB-specific business triggers.

    Uses free Google News RSS feeds — no API key needed, no rate limits.
    Parses RSS XML with stdlib xml.etree.ElementTree.
    """

    def __init__(self):
        self._api_calls = 0

    def fetch_leads(
        self,
        query: str = "",
        location: str = "United States",
        limit: int = 100,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        """Fetch leads from news signals.

        Args:
            query: Optional custom query (overrides LOB defaults)
            location: Not used for RSS
            limit: Max results
            lob_type: Required — determines which queries to run
            queries: Optional list of {"query", "signal"} dicts. Required for
                lob_type "custom" (built from the account's "Who do you sell
                to?" answer); overrides the built-in queries for other types.

        Returns:
            List of normalized lead dicts with news signal metadata.
        """
        lob_type = kwargs.get("lob_type", "")
        custom_queries = [
            q for q in (kwargs.get("queries") or [])
            if isinstance(q, dict) and str(q.get("query", "")).strip() and q.get("signal")
        ]

        if custom_queries:
            queries = custom_queries
        elif lob_type and lob_type in NEWS_QUERIES:
            queries = NEWS_QUERIES[lob_type]
        else:
            logger.warning("news_signal_no_queries", lob_type=lob_type)
            return []

        all_leads: Dict[str, Dict[str, Any]] = {}  # company_key -> lead

        for query_def in queries:
            search_query = query_def["query"]
            signal_name = query_def["signal"]

            try:
                items = self._fetch_rss(search_query)
                self._api_calls += 1

                for item in items:
                    title = item.get("title", "")
                    company = _extract_company_name(title)
                    if not company:
                        continue

                    company_key = company.lower().strip()
                    if company_key in all_leads:
                        # Add signal to existing company
                        existing = all_leads[company_key]
                        if signal_name not in existing["metadata"]["signals"]:
                            existing["metadata"]["signals"].append(signal_name)
                        if title not in existing["metadata"]["headlines"]:
                            existing["metadata"]["headlines"].append(title)
                        existing["metadata"]["signal_count"] += 1
                        continue

                    all_leads[company_key] = {
                        "client_name": company,
                        "job_title": "Prospect",
                        "source": "news_signal",
                        "job_link": item.get("link", ""),
                        "metadata": {
                            "signal_type": "news_signal",
                            "lob_type": lob_type,
                            "signals": [signal_name],
                            "headlines": [title],
                            "signal_count": 1,
                            "published_date": item.get("pub_date", ""),
                        },
                    }

            except Exception as e:
                logger.warning(
                    "news_signal_query_error",
                    query=search_query,
                    error=str(e),
                )

        # Sort by signal count, limit
        results = sorted(
            all_leads.values(),
            key=lambda x: x["metadata"]["signal_count"],
            reverse=True,
        )[:limit]

        logger.info(
            "news_signal_results",
            lob_type=lob_type,
            queries_run=len(queries),
            companies=len(results),
        )
        return results

    def _fetch_rss(self, query: str, max_items: int = 20) -> List[Dict[str, str]]:
        """Fetch and parse Google News RSS feed.

        Args:
            query: Search query
            max_items: Max RSS items to parse

        Returns:
            List of dicts with title, link, pub_date keys.
        """
        url = GOOGLE_NEWS_RSS_URL.format(query=quote_plus(query))
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})

        try:
            with urlopen(req, timeout=15) as response:
                xml_data = response.read()
        except URLError as e:
            logger.warning("news_rss_fetch_error", query=query, error=str(e))
            return []

        items = []
        try:
            root = ET.fromstring(xml_data)
            for item in root.findall(".//item")[:max_items]:
                title_el = item.find("title")
                link_el = item.find("link")
                pub_date_el = item.find("pubDate")

                items.append({
                    "title": title_el.text if title_el is not None else "",
                    "link": link_el.text if link_el is not None else "",
                    "pub_date": pub_date_el.text if pub_date_el is not None else "",
                })
        except ET.ParseError as e:
            logger.warning("news_rss_parse_error", query=query, error=str(e))

        return items

    def normalize(self, raw_data: Dict[str, Any]) -> Dict[str, Any]:
        """Already normalized in fetch_leads."""
        return raw_data

    def test_connection(self) -> bool:
        """Test RSS feed accessibility."""
        try:
            self._fetch_rss("test", max_items=1)
            return True  # If no exception, feed is accessible
        except Exception:
            return False
