"""Source configuration. Each entry is a company's own careers page or the board that page uses."""
from . import greenhouse, lever, workday

NVIDIA_FACETS = {
    "workerSubType": ["0c40f6bd1d8f10adf6dae42e46d44a17"],        # Job Type: Intern (Fixed Term)
    "locationHierarchy1": ["2fcb99c455831013ea52fb338f2932d8"],   # Country: United States
}

SOURCES = [
    {"company": "Stripe", "kind": "greenhouse", "token": "stripe",
     "careers": "https://stripe.com/jobs/search"},
    {"company": "Cloudflare", "kind": "greenhouse", "token": "cloudflare",
     "careers": "https://www.cloudflare.com/careers/jobs/"},
    {"company": "Palantir", "kind": "lever", "slug": "palantir",
     "careers": "https://www.palantir.com/careers/open-positions/"},
    {"company": "NVIDIA", "kind": "workday", "host": "nvidia.wd5.myworkdayjobs.com",
     "tenant": "nvidia", "site": "NVIDIAExternalCareerSite", "facets": NVIDIA_FACETS,
     "careers": "https://www.nvidia.com/en-us/about-nvidia/careers/"},
]


def run_source(client, cfg: dict, max_details: int = 200):
    if cfg["kind"] == "greenhouse":
        return greenhouse.fetch(client, cfg["company"], cfg["token"])
    if cfg["kind"] == "lever":
        return lever.fetch(client, cfg["company"], cfg["slug"])
    if cfg["kind"] == "workday":
        return workday.fetch(client, cfg["company"], cfg["host"], cfg["tenant"], cfg["site"],
                             cfg["facets"], max_details=max_details)
    raise ValueError(cfg["kind"])
