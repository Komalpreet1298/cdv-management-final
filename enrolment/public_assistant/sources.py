"""Approved official sources used to build the public knowledge index."""

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class GovernmentSource:
    source_id: str
    title: str
    url: str
    kind: str
    language: str
    required: bool = True


APPROVED_HOSTS = frozenset({
    "chandigarh.gov.in",
    "chandigarhdistrict.nic.in",
    "chdpr.gov.in",
    "dgfscdhg.gov.in",
    "civildefencevolunteers.gov.in",
    "ndrf.mha.gov.in",
    "ndma.gov.in",
})

SOURCES = (
    GovernmentSource(
        "chandigarh-sdma",
        "Chandigarh State Disaster Management Authority",
        "https://chandigarh.gov.in/sdma",
        "html",
        "en",
    ),
    GovernmentSource(
        "chandigarh-disaster-plan-en",
        "Chandigarh Disaster Management Plan (English)",
        "https://chandigarh.gov.in/files/documents/civild18-cdmp.pdf",
        "pdf",
        "en",
    ),
    GovernmentSource(
        "chandigarh-disaster-plan-hi",
        "Chandigarh Disaster Management Plan (Hindi)",
        "https://chandigarh.gov.in/files/documents/civild18-cdmp-hindi.pdf",
        "pdf",
        "hi",
    ),
    GovernmentSource(
        "chandigarh-relief-guidelines",
        "Minimum Standards of Relief to Disaster Victims",
        "https://chandigarh.gov.in/files/jan2022/sdma22-4465-1703.pdf",
        "pdf",
        "en",
    ),
    GovernmentSource(
        "dgfsc-civil-defence-guidelines",
        "Directorate General Civil Defence Policies and Guidelines",
        "https://dgfscdhg.gov.in/civil-defence-policy-guidelines",
        "html",
        "en",
        required=False,
    ),
    GovernmentSource(
        "civil-defence-volunteers-about",
        "Civil Defence Volunteers - About Civil Defence",
        "https://civildefencevolunteers.gov.in/About_Civil_Defence.aspx",
        "html",
        "en",
        required=False,
    ),
    GovernmentSource(
        "ndma-home",
        "National Disaster Management Authority",
        "https://ndma.gov.in/en/",
        "html",
        "en",
        required=False,
    ),
)


def is_approved_url(url):
    """Allow only HTTPS URLs on the explicitly approved government hosts."""
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname in APPROVED_HOSTS
        and not parsed.username
        and not parsed.password
    )
