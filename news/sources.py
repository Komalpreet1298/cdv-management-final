"""Official source feeds and reference pages used by the public news board."""

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class NewsFeed:
    source_key: str
    name: str
    feed_url: str


# The NDMA English RSS endpoint was checked and returns dated official items.
# Add a source here only after verifying that it publishes a supported feed.
NEWS_FEEDS = (
    NewsFeed(
        "ndma",
        "National Disaster Management Authority (NDMA)",
        "https://ndma.gov.in/en/rss.xml",
    ),
)

OFFICIAL_SOURCE_LINKS = (
    {
        "name": "Chandigarh Administration — Public Notices",
        "url": "https://chandigarh.gov.in/public-notice",
    },
    {
        "name": "Chandigarh Administration — State Disaster Management Authority",
        "url": "https://chandigarh.gov.in/sdma",
    },
    {
        "name": "Ministry of Home Affairs — Press Releases",
        "url": "https://www.mha.gov.in/press-release",
    },
    {
        "name": "Ministry of Home Affairs — Public Notices",
        "url": "https://www.mha.gov.in/public-notice",
    },
    {
        "name": "National Disaster Management Authority",
        "url": "https://ndma.gov.in/en",
    },
    {
        "name": "Directorate General of Fire Services, Civil Defence & Home Guards",
        "url": "https://dgfscdhg.gov.in/civil-defence-policy-guidelines",
    },
    {
        "name": "Civil Defence Volunteers portal",
        "url": "https://civildefencevolunteers.gov.in/About_Civil_Defence.aspx",
    },
)

APPROVED_SOURCE_HOSTS = frozenset({
    "chandigarh.gov.in",
    "mha.gov.in",
    "ndma.gov.in",
    "dgfscdhg.gov.in",
    "civildefencevolunteers.gov.in",
})


def is_approved_source_url(url):
    """Accept HTTPS links on explicitly approved government source hosts only."""
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
    except (TypeError, ValueError):
        return False
    return (
        parsed.scheme == "https"
        and hostname in APPROVED_SOURCE_HOSTS
        and not parsed.username
        and not parsed.password
    )
