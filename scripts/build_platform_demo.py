"""Build scenarios/platform-month.yaml: four weeks in the memory of a product engineering organisation.

    uv run --project backend python scripts/build_platform_demo.py

"Northwind" is fictional: an online retailer with 13 teams, 120 services, about 180 APIs, 36 datastores, 48 Kafka
topics, 50 libraries, 12 clusters in 4 regions, 150 feature flags, alert rules, incidents and security advisories.
Its people are invented names. The catalog follows Backstage's model (groups, users, components, APIs, resources;
ownedBy, memberOf, providesApi, consumesApi), extended with what teams run day to day.

The script first writes the organisation's ground truth over time (deploys, a reorg, library upgrades, incidents,
flag rollouts, on-call rotations, cluster upgrades), then has each system observe it the way real systems do:
the deploy pipeline and Kubernetes report what happened, the scanners report builds, the CMDB is a week behind,
the wiki is months old, people in chat are often right and sometimes wrong or vague, tickets announce plans.
A few episodes are scripted on top: a reorg, a critical library advisory with two scanners that disagree, a
payments SEV1 whose real cause only the postmortem names (late evidence about the past), an amended deploy
receipt, a swapped on-call shift, a withdrawn ticket.

Everything is seeded: the output is the same on every run. The questions at the end are computed from the same
ground truth, so the scenario checks itself.
"""

from __future__ import annotations

import argparse
import hashlib
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
R = random.Random(20261206)
START = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)  # a Monday
NOW = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)  # a Sunday
PROD_REGIONS = ["us-east-1", "eu-west-1", "ap-south-1"]
DAY = timedelta(days=1)
H = timedelta(hours=1)
M = timedelta(minutes=1)


def iso(t: datetime) -> str:
    return t.strftime("%a %d %b %H:%M")


def stable(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16)


# =============================================================================================== the organisation
TEAMS: dict[str, tuple[str, list[str]]] = {
    "checkout": ("Commerce", ["checkout-api", "cart-service", "checkout-web", "order-orchestrator", "promo-engine",
                              "tax-calculator", "address-validator", "checkout-events", "gift-cards", "order-history"]),
    "payments": ("Commerce", ["payment-gateway", "fraud-scorer", "ledger-writer", "refund-service", "payout-scheduler",
                              "card-vault", "wallet-service", "invoice-renderer", "currency-rates", "chargebacks"]),
    "catalog": ("Commerce", ["catalog-api", "product-ingest", "pricing-engine", "inventory-sync", "media-resizer",
                             "category-tree", "reviews-service", "recommendations", "merchandising-api", "sku-normalizer"]),
    "search": ("Commerce", ["search-api", "search-indexer", "query-planner", "autocomplete", "ranking-service",
                            "synonyms", "spellcheck", "search-analytics", "facet-service", "search-gateway"]),
    "identity": ("Customer", ["auth-api", "session-service", "user-profile", "permissions", "mfa-service",
                              "token-issuer", "account-recovery", "sso-bridge", "consent-service", "audit-log"]),
    "fulfillment": ("Commerce", ["shipping-api", "warehouse-router", "label-printer", "carrier-gateway", "delivery-tracker",
                                 "returns-service", "slotting-engine", "pick-lists", "dock-scheduler", "eta-predictor"]),
    "notifications": ("Customer", ["notify-api", "email-sender", "sms-sender", "push-gateway", "template-service",
                                   "preference-center", "digest-builder", "webhook-dispatcher", "bounce-handler", "in-app-inbox"]),
    "growth": ("Customer", ["experiments-api", "referrals", "loyalty-points", "coupons", "landing-pages",
                            "seo-renderer", "affiliate-tracker", "surveys", "ab-assigner", "attribution"]),
    "mobile": ("Customer", ["mobile-bff", "app-config", "deep-links", "push-registration", "mobile-gates",
                            "crash-ingest", "release-tracker", "offline-sync", "mobile-search-bff", "ota-updater"]),
    "data-platform": ("Data", ["event-collector", "stream-router", "batch-scheduler", "feature-store", "metrics-api",
                               "lakehouse-ingest", "schema-service", "query-gateway", "data-quality", "export-service"]),
    "infra": ("Platform", ["api-gateway", "mesh-control", "secrets-broker", "config-service", "dns-manager",
                           "cert-manager", "edge-cache", "rate-limiter", "artifact-proxy", "build-runner"]),
    "sre": ("Platform", ["status-page-svc", "alert-router", "slo-reporter", "chaos-runner", "incident-bot",
                         "synthetic-prober", "log-shipper", "trace-collector", "capacity-planner", "runbook-api"]),
}
REORG_AT = START + 7 * DAY + 2 * H  # Mon 16 Nov 10:00: notifications splits; messaging takes five services
MOVED = ["email-sender", "sms-sender", "push-gateway", "webhook-dispatcher", "bounce-handler"]
LANG_OVERRIDE = {"ledger-writer": "java", "payout-scheduler": "java"}  # the log4j episode needs both on the JVM
LANG_BY_TEAM = {
    "checkout": ["python", "node", "python"], "payments": ["java", "java", "go"], "catalog": ["python", "python", "go"],
    "search": ["java", "go", "java"], "identity": ["go", "java", "go"], "fulfillment": ["python", "go", "python"],
    "notifications": ["node", "python", "node"], "growth": ["node", "python", "node"], "mobile": ["node", "go", "node"],
    "data-platform": ["python", "java", "python"], "infra": ["go", "go", "go"], "sre": ["go", "python", "go"],
}
RUNTIMES = {"python": ["python 3.12", "python 3.11", "python 3.10", "python 3.9"], "node": ["node 22", "node 20", "node 18"],
            "java": ["java 21", "java 17"], "go": ["go 1.24", "go 1.23"]}
IMAGES = {"python 3.12": "python-3.12-slim", "python 3.11": "python-3.11-slim", "python 3.10": "python-3.10-slim",
          "python 3.9": "python-3.9-slim", "node 22": "node-22-alpine", "node 20": "node-20-alpine", "node 18": "node-18-alpine",
          "java 21": "temurin-21-jre", "java 17": "temurin-17-jre", "go 1.24": "distroless-static", "go 1.23": "distroless-static"}
IMAGE_FACTS = {  # image -> (runtime, os)
    "python-3.12-slim": ("python 3.12", "debian 12"), "python-3.11-slim": ("python 3.11", "debian 12"),
    "python-3.10-slim": ("python 3.10", "debian 12"), "python-3.9-slim": ("python 3.9", "debian 11"),
    "node-22-alpine": ("node 22", "alpine 3.22"), "node-20-alpine": ("node 20", "alpine 3.21"), "node-18-alpine": ("node 18", "alpine 3.19"),
    "temurin-21-jre": ("java 21", "ubuntu 24.04"), "temurin-17-jre": ("java 17", "ubuntu 22.04"), "distroless-static": ("go 1.23", "distroless"),
}
LIBRARIES: dict[str, tuple[str, str, str]] = {  # id -> (ecosystem, latest at the start, license)
    "requests": ("PyPI", "2.33.1", "Apache-2.0"), "urllib3": ("PyPI", "2.5.0", "MIT"), "fastapi": ("PyPI", "0.124.2", "MIT"),
    "django": ("PyPI", "6.0.1", "BSD-3-Clause"), "flask": ("PyPI", "3.2.0", "BSD-3-Clause"), "pydantic": ("PyPI", "2.13.0", "MIT"),
    "sqlalchemy": ("PyPI", "2.0.44", "MIT"), "psycopg": ("PyPI", "3.3.1", "LGPL-3.0"), "celery": ("PyPI", "5.6.0", "BSD-3-Clause"),
    "boto3": ("PyPI", "1.42.3", "Apache-2.0"), "cryptography": ("PyPI", "46.0.2", "Apache-2.0"), "pyyaml": ("PyPI", "6.0.3", "MIT"),
    "jinja2": ("PyPI", "3.1.6", "BSD-3-Clause"), "grpcio": ("PyPI", "1.76.0", "Apache-2.0"), "protobuf": ("PyPI", "6.33.0", "BSD-3-Clause"),
    "spring-boot": ("Maven", "4.0.1", "Apache-2.0"), "jackson-databind": ("Maven", "2.20.1", "Apache-2.0"), "netty": ("Maven", "4.2.7", "Apache-2.0"),
    "log4j-core": ("Maven", "2.25.2", "Apache-2.0"), "guava": ("Maven", "33.5.0", "Apache-2.0"), "hibernate-core": ("Maven", "7.1.4", "Apache-2.0"),
    "kafka-clients": ("Maven", "4.1.0", "Apache-2.0"), "okhttp": ("Maven", "5.3.0", "Apache-2.0"), "snakeyaml": ("Maven", "2.5", "Apache-2.0"),
    "bouncycastle": ("Maven", "1.82", "MIT"),
    "express": ("npm", "5.1.0", "MIT"), "axios": ("npm", "1.13.2", "MIT"), "lodash": ("npm", "4.17.21", "MIT"), "next": ("npm", "16.0.7", "MIT"),
    "jsonwebtoken": ("npm", "9.0.2", "MIT"), "ws": ("npm", "8.18.3", "MIT"), "undici": ("npm", "7.16.0", "MIT"), "sharp": ("npm", "0.34.5", "Apache-2.0"),
    "graphql": ("npm", "16.12.0", "MIT"), "pino": ("npm", "10.1.0", "MIT"),
    "golang.org/x/net": ("Go", "0.47.0", "BSD-3-Clause"), "google.golang.org/grpc": ("Go", "1.77.0", "Apache-2.0"),
    "github.com/gin-gonic/gin": ("Go", "1.11.0", "MIT"), "github.com/redis/go-redis": ("Go", "9.17.0", "BSD-2-Clause"),
    "github.com/jackc/pgx": ("Go", "5.7.6", "MIT"), "golang.org/x/crypto": ("Go", "0.45.0", "BSD-3-Clause"),
    "github.com/prometheus/client_golang": ("Go", "1.23.2", "Apache-2.0"), "go.opentelemetry.io/otel": ("Go", "1.38.0", "Apache-2.0"),
    "github.com/aws/aws-sdk-go-v2": ("Go", "1.40.0", "Apache-2.0"), "gopkg.in/yaml.v3": ("Go", "3.0.1", "MIT"),
    "openssl": ("OS", "3.6.0", "Apache-2.0"), "glibc": ("OS", "2.42", "LGPL-2.1"), "zlib": ("OS", "1.3.1", "Zlib"),
    "curl": ("OS", "8.17.0", "curl"), "ca-certificates": ("OS", "2026.11", "MPL-2.0"),
}
LIBS_BY_LANG = {
    "python": ["requests", "urllib3", "fastapi", "django", "flask", "pydantic", "sqlalchemy", "psycopg", "celery", "boto3",
               "cryptography", "pyyaml", "jinja2", "grpcio", "protobuf"],
    "java": ["spring-boot", "jackson-databind", "netty", "log4j-core", "guava", "hibernate-core", "kafka-clients", "okhttp", "snakeyaml", "bouncycastle"],
    "node": ["express", "axios", "lodash", "next", "jsonwebtoken", "ws", "undici", "sharp", "graphql", "pino"],
    "go": ["golang.org/x/net", "google.golang.org/grpc", "github.com/gin-gonic/gin", "github.com/redis/go-redis", "github.com/jackc/pgx",
           "golang.org/x/crypto", "github.com/prometheus/client_golang", "go.opentelemetry.io/otel", "github.com/aws/aws-sdk-go-v2", "gopkg.in/yaml.v3"],
}
CLUSTERS = {  # id -> (region, env, k8s at the start, nodes)
    "prod-use1-a": ("us-east-1", "prod", "1.31.3", 64), "prod-use1-b": ("us-east-1", "prod", "1.29.9", 48),
    "prod-euw1-a": ("eu-west-1", "prod", "1.29.9", 40), "prod-euw1-b": ("eu-west-1", "prod", "1.30.6", 36),
    "prod-aps1-a": ("ap-south-1", "prod", "1.30.6", 24), "prod-aps1-b": ("ap-south-1", "prod", "1.29.9", 20),
    "staging-use1": ("us-east-1", "staging", "1.31.3", 18), "data-use1": ("us-east-1", "prod", "1.30.6", 30),
    "tools-use1": ("us-east-1", "prod", "1.31.3", 12), "ci-use1": ("us-east-1", "prod", "1.29.9", 22),
    "dr-usw2": ("us-west-2", "prod", "1.30.6", 8), "sandbox-use1": ("us-east-1", "staging", "1.31.3", 6),
}
FIRST = ["Aiko", "Bruno", "Chidi", "Dana", "Elif", "Farah", "Goran", "Hana", "Ilya", "Jonas", "Kemi", "Luca", "Mina", "Nils",
         "Oona", "Priya", "Quinn", "Rafa", "Sana", "Tomas", "Uma", "Viktor", "Wen", "Ximena", "Yusuf", "Zara", "Amara", "Bilal",
         "Carmen", "Dario", "Esme", "Felix", "Greta", "Hiro", "Ines", "Jae", "Kiran", "Lena", "Mateo", "Noor", "Omar", "Pia",
         "Rhea", "Soren", "Tara", "Ugo", "Vera", "Wiktor", "Yara", "Zeno"]
LAST = ["Tanaka", "Silva", "Okafor", "Levi", "Kaya", "Haddad", "Petrov", "Novak", "Ivanov", "Berg", "Adeyemi", "Romano",
        "Park", "Lund", "Virtanen", "Raman", "Murphy", "Castro", "Malik", "Horvat", "Iyer", "Sokolov", "Chen", "Reyes",
        "Demir", "Ahmed", "Mensah", "Qureshi", "Ortega", "Bianchi", "Moreau", "Fischer", "Larsen", "Sato", "Duarte", "Kim",
        "Rao", "Weber", "Navarro", "Farouk", "Lindqvist", "Patel", "Nilsen", "Bose", "Conti", "Varga", "Kowalski", "Osei"]
TZ = {"Commerce": "UTC-05:00", "Customer": "UTC+01:00", "Data": "UTC+05:30", "Platform": "UTC+01:00"}

SOURCES = {
    "catalog": ("service_catalog", "Service catalog"), "deploy": ("deploy_pipeline", "Deploy pipeline"),
    "k8s-use1": ("kubernetes", "Kubernetes us-east-1"), "k8s-euw1": ("kubernetes", "Kubernetes eu-west-1"),
    "k8s-aps1": ("kubernetes", "Kubernetes ap-south-1"), "traces": ("tracing", "Trace graph"),
    "sbom": ("sbom_scanner", "SBOM scanner"), "dependabot": ("dependency_alerts", "Dependency alerts"),
    "prometheus": ("monitoring", "Prometheus SLOs"), "prober": ("monitoring", "Synthetic prober"),
    "incidents": ("incident_tracker", "Incident tracker"), "pager": ("oncall_schedule", "On-call schedule"),
    "flags": ("flag_service", "Feature flags"), "terraform": ("terraform", "Terraform state"),
    "registry": ("schema_registry", "Schema registry"), "costs": ("cost_explorer", "Cost explorer"),
    "people": ("directory", "People directory"), "packages": ("package_index", "Package registries"),
    "security": ("security_team", "Security advisories"), "postmortems": ("postmortem", "Postmortems"),
    "status": ("status_page", "Status page"), "cmdb": ("cmdb", "CMDB"), "jira": ("ticket", "Jira"),
    "eng-chat": ("chat", "#eng chat"), "incident-chat": ("chat", "#incidents chat"), "wiki": ("wiki", "Engineering wiki"),
}
K8S = {"us-east-1": "k8s-use1", "eu-west-1": "k8s-euw1", "ap-south-1": "k8s-aps1"}

ENTITIES: dict[str, dict[str, Any]] = {}
EVENTS: list[dict[str, Any]] = []


def entity(eid: str, kind: str, name: str | None = None) -> str:
    ENTITIES.setdefault(eid, {"type": kind, "name": name or eid})
    return eid


def claim(e: str, attribute: str, value: Any, scope: dict | None = None, *, kind: str = "observed", since: datetime | None = None,
          until: datetime | None = None, exact: bool | None = None, present: bool | None = None, quote: str | None = None) -> dict:
    c: dict[str, Any] = {"entity": e, "attribute": attribute, "value": value, "modality": kind}
    if scope:
        c["scope"] = scope
    if since is not None:
        c["valid_from"] = since
    if until is not None:
        c["valid_to"] = until
    if exact is not None:
        c["start_exact"] = exact
    if present is not None:
        c["present"] = present
    if quote:
        c["evidence"] = quote
    return c


def event(at: datetime, source: str, text: str, claims: list[dict], *, eid: str | None = None, **links: str) -> str:
    if not claims and not links.get("retracts"):
        return ""
    eid = eid or f"N{len(EVENTS) + 1:05d}"
    EVENTS.append({"id": eid, "at": at, "source": source, "text": text, "claims": claims,
                   **{k: v for k, v in links.items() if v}})
    return eid


# =============================================================================================== ground truth
@dataclass
class Timeline:
    """Values of one fact over time: (from, value) steps, the last one open."""
    steps: list[tuple[datetime, Any]] = field(default_factory=list)

    def at(self, t: datetime) -> Any:
        value = None
        for when, v in self.steps:
            if when <= t:
                value = v
        return value

    def set(self, t: datetime, v: Any) -> None:
        self.steps.append((t, v))
        self.steps.sort(key=lambda s: s[0])


TRUTH: dict[tuple, Timeline] = defaultdict(Timeline)


def truth(*key: Any) -> Timeline:
    return TRUTH[key]


@dataclass
class Service:
    id: str
    team: str
    lang: str
    tier: str
    runtime: str
    replicas: int
    apis: list[str] = field(default_factory=list)
    calls: set[str] = field(default_factory=set)
    datastores: list[str] = field(default_factory=list)
    publishes: list[str] = field(default_factory=list)
    subscribes: list[str] = field(default_factory=list)
    libs: dict[str, str] = field(default_factory=dict)


SERVICES: dict[str, Service] = {}
PEOPLE: dict[str, dict[str, str]] = {}
TEAM_PEOPLE: dict[str, list[str]] = defaultdict(list)
APIS: dict[str, dict[str, str]] = {}
DATASTORES: dict[str, dict[str, Any]] = {}
TOPICS: dict[str, dict[str, Any]] = {}
FLAGS: dict[str, dict[str, Any]] = {}
ALERTS: dict[str, str] = {}
INCIDENTS: list[dict[str, Any]] = []
QUERIES: list[dict[str, Any]] = []


def semver(service: str) -> list[int]:
    h = stable("ver", service)
    return [1 + h % 9, (h >> 4) % 20, (h >> 9) % 8]


def build_org() -> None:
    names = [(f, l) for i, (f, l) in enumerate((f, l) for f in FIRST for l in LAST) if stable(f, l, "pick") % 17 == 0]
    R.shuffle(names)
    people_iter = iter(names)
    for team, (domain, services) in TEAMS.items():
        entity(team, "team", {"sre": "SRE", "data-platform": "Data platform"}.get(team, team.title()))
        for i in range(8):
            first, last = next(people_iter)
            pid = f"{first}.{last}".lower()
            role = "engineering manager" if i == 0 else "staff engineer" if i == 1 else "SRE" if team in ("sre", "infra") and i == 7 \
                else "senior engineer" if i < 5 else "engineer"
            PEOPLE[pid] = {"name": f"{first} {last}", "team": team, "role": role, "tz": TZ[domain]}
            TEAM_PEOPLE[team].append(pid)
            entity(pid, "person", f"{first} {last}")
            truth(pid, "person.team").set(START - 400 * DAY, team)
        for i, sid in enumerate(services):
            lang = LANG_OVERRIDE.get(sid, LANG_BY_TEAM[team][i % 3])
            tier = "tier 0" if i < 2 else "tier 1" if i < 4 else "tier 2" if i < 8 else "tier 3"
            pick = stable("rt", sid) % 100
            options = RUNTIMES[lang]
            runtime = options[0] if pick < 45 else options[1] if pick < 80 or len(options) == 2 else options[2] if pick < 93 or len(options) == 3 else options[3]
            svc = Service(sid, team, lang, tier, runtime, replicas=[12, 9, 6, 4, 3, 2][min(5, i // 2)] if tier != "tier 3" else 2)
            SERVICES[sid] = svc
            entity(sid, "service", sid)
            truth(sid, "service.owner").set(START - 300 * DAY, team)
            for env in ("prod", "staging"):
                truth(sid, "service.runtime", env).set(START - 200 * DAY, runtime)
                truth(sid, "service.base_image", env).set(START - 200 * DAY, IMAGES[runtime])
            major, minor, patch = semver(sid)
            for env, regions in (("prod", PROD_REGIONS), ("staging", ["us-east-1"])):
                for region in regions:
                    truth(sid, "service.version", env, region).set(START - 10 * DAY, f"{major}.{minor}.{patch}")
                    truth(sid, "service.replicas", env, region).set(START - 10 * DAY, svc.replicas if env == "prod" else 2)
            lib_pool = LIBS_BY_LANG[lang]
            for lib in sorted(R.sample(lib_pool, 5 + stable("libs", sid) % 3)):
                latest = LIBRARIES[lib][1]
                svc.libs[lib] = latest if stable("lag", sid, lib) % 3 else older(latest)
                truth(sid, "service.library", lib).set(START - 30 * DAY, svc.libs[lib])
            if lang == "java" and "log4j-core" not in svc.libs and (stable("log4j", sid) % 2 == 0 or sid in LANG_OVERRIDE):
                svc.libs["log4j-core"] = "2.25.2"
                truth(sid, "service.library", "log4j-core").set(START - 30 * DAY, "2.25.2")
            for lib in ("openssl", "ca-certificates"):
                if lang != "go":
                    svc.libs[lib] = LIBRARIES[lib][1] if stable("os", sid) % 4 else older(LIBRARIES[lib][1])
                    truth(sid, "service.library", lib).set(START - 30 * DAY, svc.libs[lib])
            truth(sid, "service.db_pool", "prod").set(START - 60 * DAY, 20)
    # messaging (the reorg) and its new people
    entity("messaging", "team", "Messaging")
    for pid in TEAM_PEOPLE["notifications"][4:8]:
        truth(pid, "person.team").set(REORG_AT, "messaging")
    for sid in MOVED:
        truth(sid, "service.owner").set(REORG_AT + H, "messaging")
    # APIs: one per service, a second (older) version for some; the oldest payments API is deprecated mid-month
    for sid, svc in SERVICES.items():
        protocol = "gRPC" if svc.lang in ("go", "java") and stable("proto", sid) % 2 else "REST"
        if sid in ("checkout-web", "landing-pages", "seo-renderer", "mobile-bff"):
            protocol = "GraphQL" if sid == "mobile-bff" else "REST"
        base = sid.removesuffix("-service").removesuffix("-api")
        current = f"{base}.v{2 + stable('apiv', sid) % 2}"
        APIS[current] = {"provider": sid, "protocol": protocol, "lifecycle": "production"}
        svc.apis.append(current)
        if stable("api2", sid) % 5 < 2:
            old = f"{base}.v{1 + stable('apiv', sid) % 2}"
            if old != current:
                APIS[old] = {"provider": sid, "protocol": protocol, "lifecycle": "deprecated" if stable("dep", sid) % 11 == 0 else "production"}
                svc.apis.append(old)
    APIS["payment-gateway.v1"] = {"provider": "payment-gateway", "protocol": "REST", "lifecycle": "production"}
    if "payment-gateway.v1" not in SERVICES["payment-gateway"].apis:
        SERVICES["payment-gateway"].apis.append("payment-gateway.v1")
    for aid, a in APIS.items():
        entity(aid, "api", aid)
        truth(aid, "api.lifecycle").set(START - 100 * DAY, a["lifecycle"])
    truth("payment-gateway.v1", "api.lifecycle").set(START + 10 * DAY + 3 * H, "deprecated")
    # who calls what: front doors call many teams, everything else a few neighbours
    front = {"checkout-web", "mobile-bff", "api-gateway", "search-gateway", "mobile-search-bff", "landing-pages"}
    api_ids = sorted(APIS)
    for sid, svc in SERVICES.items():
        n = 7 + stable("calls", sid) % 5 if sid in front else 2 + stable("calls", sid) % 3
        same_team = [a for a in api_ids if SERVICES[APIS[a]["provider"]].team == svc.team and APIS[a]["provider"] != sid]
        others = [a for a in api_ids if APIS[a]["provider"] != sid]
        picks = set(R.sample(same_team, min(len(same_team), max(1, n // 2)))) | set(R.sample(others, n - n // 2))
        svc.calls = picks
    for consumer in ("checkout-api", "order-orchestrator", "refund-service", "wallet-service", "mobile-bff"):
        SERVICES[consumer].calls.add("payment-gateway.v1")
    # datastores and topics
    engines = ["postgres 16.4", "postgres 15.8", "redis 7.4", "elasticsearch 8.17", "postgres 16.4", "redis 7.4"]
    for i, (team, (_, services)) in enumerate(TEAMS.items()):
        for j in range(3):
            engine = engines[(i + j) % len(engines)]
            kind = engine.split()[0]
            ds = f"{team.split('-')[0]}-{['main', 'cache', 'search', 'events'][j]}-{'pg' if kind == 'postgres' else 'redis' if kind == 'redis' else 'es'}"
            DATASTORES[ds] = {"engine": engine, "owner": team, "region": "us-east-1" if (i + j) % 4 else "eu-west-1",
                              "size": 40 + stable("size", ds) % 900}
            entity(ds, "datastore", ds)
            users = R.sample(services, 2 + stable("dsu", ds) % 3)
            for u in users:
                SERVICES[u].datastores.append(ds)
    topic_names = ["orders.created", "orders.paid", "orders.cancelled", "cart.updated", "promo.applied", "payments.authorized",
                   "payments.captured", "payments.refunded", "payouts.scheduled", "fraud.scored", "ledger.posted", "product.updated",
                   "price.changed", "inventory.changed", "media.processed", "reviews.posted", "search.reindex", "search.queries",
                   "user.signedup", "user.updated", "session.revoked", "consent.changed", "shipment.created", "shipment.delivered",
                   "return.requested", "carrier.status", "email.queued", "email.bounced", "sms.queued", "push.queued", "webhook.queued",
                   "experiment.assigned", "referral.converted", "coupon.redeemed", "loyalty.earned", "app.crashed", "app.released",
                   "events.raw", "events.enriched", "metrics.rollup", "exports.ready", "config.changed", "cert.renewed",
                   "alerts.fired", "incidents.opened", "slo.burn", "audit.logged", "deploy.finished"]
    teams_by_prefix = {"orders": "checkout", "cart": "checkout", "promo": "checkout", "payments": "payments", "payouts": "payments",
                       "fraud": "payments", "ledger": "payments", "product": "catalog", "price": "catalog", "inventory": "catalog",
                       "media": "catalog", "reviews": "catalog", "search": "search", "user": "identity", "session": "identity",
                       "consent": "identity", "shipment": "fulfillment", "return": "fulfillment", "carrier": "fulfillment",
                       "email": "notifications", "sms": "notifications", "push": "notifications", "webhook": "notifications",
                       "experiment": "growth", "referral": "growth", "coupon": "growth", "loyalty": "growth", "app": "mobile",
                       "events": "data-platform", "metrics": "data-platform", "exports": "data-platform", "config": "infra",
                       "cert": "infra", "alerts": "sre", "incidents": "sre", "slo": "sre", "audit": "identity", "deploy": "infra"}
    all_services = sorted(SERVICES)
    for name in topic_names:
        team = teams_by_prefix[name.split(".")[0]]
        producer = TEAMS[team][1][stable("prod", name) % 10]
        TOPICS[name] = {"owner": team, "partitions": [6, 12, 24, 48][stable("part", name) % 4], "retention": ["3d", "7d", "14d", "30d"][stable("ret", name) % 4],
                        "schema": f"v{1 + stable('schema', name) % 5}"}
        entity(name, "topic", name)
        SERVICES[producer].publishes.append(name)
        for consumer in R.sample(all_services, 1 + stable("cons", name) % 4):
            if consumer != producer:
                SERVICES[consumer].subscribes.append(name)
    for lib in LIBRARIES:
        entity(lib, "library", lib)
    for image in IMAGE_FACTS:
        entity(image, "image", image)
    for cluster in CLUSTERS:
        entity(cluster, "cluster", cluster)
    for region in PROD_REGIONS + ["us-west-2"]:
        entity(region, "region", region)
        truth(region, "region.status").set(START - 30 * DAY, "operational")
    # feature flags: 150, owned by people of the service's team
    words = ["new-ui", "fast-path", "v2-pricing", "smart-retries", "batch-mode", "edge-cache", "async-writes", "beta-flow",
             "dark-launch", "shadow-reads", "risk-model-v4", "one-click", "split-shipments", "lazy-load", "ml-ranking", "rate-guard"]
    candidates = sorted(SERVICES)
    R.shuffle(candidates)
    n = 0
    for sid in candidates:
        for k in range(1 + stable("flags", sid) % 3):
            if n >= 150:
                break
            fid = f"{sid}.{words[stable('word', sid, str(k)) % len(words)]}"
            if fid in FLAGS:
                continue
            owner = TEAM_PEOPLE[SERVICES[sid].team][1 + stable("fo", fid) % 7]
            prod = ["off", "1%", "10%", "50%", "100%", "100%"][stable("fs", fid) % 6]
            FLAGS[fid] = {"service": sid, "owner": owner}
            entity(fid, "flag", fid)
            truth(fid, "flag.rollout", "prod").set(START - 20 * DAY, prod)
            truth(fid, "flag.rollout", "staging").set(START - 20 * DAY, "100%" if prod != "off" or stable("st", fid) % 2 else "off")
            n += 1
    FLAGS["checkout-api.new-tax-engine"] = {"service": "checkout-api", "owner": TEAM_PEOPLE["checkout"][2]}
    entity("checkout-api.new-tax-engine", "flag", "checkout-api.new-tax-engine")
    t = truth("checkout-api.new-tax-engine", "flag.rollout", "prod")
    t.set(START - 20 * DAY, "off")
    truth("checkout-api.new-tax-engine", "flag.rollout", "staging").set(START - 20 * DAY, "100%")
    # alert rules for tier 0 and tier 1 services
    for sid, svc in SERVICES.items():
        if svc.tier in ("tier 0", "tier 1"):
            for kind in (["error-rate", "latency"] if svc.tier == "tier 0" else ["error-rate"]):
                aid = f"{sid}.{kind}"
                ALERTS[aid] = sid
                entity(aid, "alert", aid)
    # clusters and k8s versions
    for cid, (region, env, version, nodes) in CLUSTERS.items():
        truth(cid, "cluster.k8s_version").set(START - 60 * DAY, version)
        truth(cid, "cluster.nodes").set(START - 60 * DAY, nodes)
    # placement: each prod service runs on one of its region's two clusters
    for sid in SERVICES:
        for region in PROD_REGIONS:
            options = [c for c, (r, e, *_rest) in CLUSTERS.items() if r == region and e == "prod" and c.startswith("prod-")]
            truth(sid, "service.cluster", "prod", region).set(START - 60 * DAY, options[stable("place", sid, region) % len(options)])
        truth(sid, "service.cluster", "staging", "us-east-1").set(START - 60 * DAY, "staging-use1")
    for ds, d in DATASTORES.items():
        truth(ds, "datastore.engine").set(START - 90 * DAY, d["engine"])
        truth(ds, "datastore.backup").set(START - DAY, "ok")


def older(version: str) -> str:
    parts = version.split(".")
    try:
        if len(parts) >= 3 and int(parts[-1]) > 0:
            parts[-1] = str(int(parts[-1]) - 1)
        elif len(parts) >= 2 and int(parts[1]) > 0:
            parts[1] = str(int(parts[1]) - 1)
    except ValueError:
        return version
    return ".".join(parts)


def bump(version: str, how: str = "minor") -> str:
    major, minor, patch = (int(x) for x in version.split("."))
    return f"{major}.{minor + 1}.0" if how == "minor" else f"{major}.{minor}.{patch + 1}"


# =============================================================================================== changes over time
DEPLOYS: list[tuple[datetime, str, str, str, str]] = []  # (time, service, env, region, version)


def plan_deploys() -> None:
    """Each service ships one to four releases: staging first, a day later prod region by region."""
    for sid, svc in SERVICES.items():
        count = {"tier 0": 3, "tier 1": 2, "tier 2": 2, "tier 3": 1}[svc.tier] + stable("extra", sid) % 2
        version = truth(sid, "service.version", "prod", "us-east-1").at(START)
        used: set[int] = set()
        for k in range(count):
            day = 1 + (stable("day", sid, str(k)) % 24)
            if day % 7 in (5, 6):  # no weekend deploys
                day += 2
            while day in used or day - 1 in used or day + 1 in used:  # one release at a time per service
                day += 2
            used.add(day)
            when = START + day * DAY + (1 + stable("hour", sid, str(k)) % 6) * H
            if when > NOW - 2 * DAY:
                continue
            version = bump(version, "minor" if k == 0 else "patch")
            DEPLOYS.append((when, sid, "staging", "us-east-1", version))
            for n, region in enumerate(PROD_REGIONS):
                DEPLOYS.append((when + DAY + n * 2 * H, sid, "prod", region, version))
    DEPLOYS.sort()
    for when, sid, env, region, version in DEPLOYS:
        truth(sid, "service.version", env, region).set(when, version)


RUNTIME_UPGRADES: dict[str, datetime] = {}


def plan_runtime_upgrades() -> None:
    """Python 3.9/3.10 and Node 18 services move to supported runtimes; about two thirds finish within the month."""
    stale = [sid for sid, s in SERVICES.items() if s.runtime in ("python 3.9", "python 3.10", "node 18")]
    for i, sid in enumerate(sorted(stale)):
        if i % 3 == 2:
            continue  # still on the old runtime at the end of the month
        svc = SERVICES[sid]
        target = "python 3.12" if svc.lang == "python" else "node 22"
        when = next((d[0] for d in DEPLOYS if d[1] == sid and d[2] == "prod" and d[0] > START + 5 * DAY), None)
        if when is None:
            continue
        RUNTIME_UPGRADES[sid] = when
        for env in ("staging", "prod"):
            at = when - DAY if env == "staging" else when
            truth(sid, "service.runtime", env).set(at, target)
            truth(sid, "service.base_image", env).set(at, IMAGES[target])


LIB_UPGRADES: list[tuple[datetime, str, str, str]] = []  # (time, service, library, version)
ADVISORIES: dict[str, dict[str, Any]] = {}


def plan_supply_chain() -> None:
    """Advisories, new releases, and the upgrades that follow them (shipped with the next prod deploy)."""
    specs = [  # id, library, severity, fixed_in, published, final status
        ("SEC-2026-014", "urllib3", "medium", "2.5.0", START - 20 * DAY, "resolved"),
        ("SEC-2026-017", "lodash", "low", "4.17.21", START - 40 * DAY, "resolved"),
        ("SEC-2026-019", "jsonwebtoken", "medium", "9.0.2", START - 15 * DAY, "resolved"),
        ("SEC-2026-021", "pyyaml", "low", "6.0.3", START - 10 * DAY, "resolved"),
        ("SEC-2026-023", "github.com/jackc/pgx", "high", "5.7.6", START - 5 * DAY, "resolved"),
        ("SEC-2026-025", "netty", "high", "4.2.8", START + 3 * DAY, "open"),
        ("SEC-2026-027", "jackson-databind", "high", "2.20.2", START + 6 * DAY, "mitigated"),
        ("SEC-2026-029", "golang.org/x/net", "medium", "0.48.0", START + 8 * DAY, "open"),
        ("SEC-2026-031", "log4j-core", "critical", "2.25.3", START + 9 * DAY + H, "mitigated"),
        ("SEC-2026-033", "openssl", "high", "3.6.1", START + 17 * DAY, "open"),
        ("SEC-2026-035", "next", "critical", "16.0.8", START + 23 * DAY, "open"),
        ("SEC-2026-036", "axios", "medium", "1.13.3", START + 24 * DAY, "open"),
        ("SEC-2026-037", "cryptography", "medium", "46.0.3", START + 12 * DAY, "resolved"),
        ("SEC-2026-038", "undici", "low", "7.16.1", START + 15 * DAY, "resolved"),
        ("SEC-2026-039", "golang.org/x/crypto", "high", "0.46.0", START + 19 * DAY, "mitigated"),
        ("SEC-2026-040", "sharp", "low", "0.34.6", START + 20 * DAY, "open"),
        ("SEC-2026-041", "requests", "medium", "2.33.2", START + 21 * DAY, "open"),
        ("SEC-2026-042", "snakeyaml", "medium", "2.6", START + 11 * DAY, "resolved"),
        ("SEC-2026-043", "kafka-clients", "low", "4.1.1", START + 13 * DAY, "resolved"),
        ("SEC-2026-044", "glibc", "high", "2.42.1", START + 22 * DAY, "open"),
        ("SEC-2026-045", "ws", "medium", "8.18.4", START + 16 * DAY, "resolved"),
        ("SEC-2026-046", "guava", "low", "33.5.1", START + 7 * DAY, "resolved"),
        ("SEC-2026-047", "pino", "low", "10.1.1", START + 18 * DAY, "resolved"),
        ("SEC-2026-048", "celery", "medium", "5.6.1", START + 14 * DAY, "open"),
    ]
    for aid, lib, severity, fixed, published, final in specs:
        ADVISORIES[aid] = {"library": lib, "severity": severity, "fixed_in": fixed, "published": published, "final": final}
        entity(aid, "advisory", aid)
        if published > START:
            LIBRARIES_RELEASES.append((published - 2 * H, lib, fixed))
    # upgrades: a vulnerable service moves to the fixed version with its next prod deploy (most do)
    for aid, a in ADVISORIES.items():
        lib = a["library"]
        for sid, svc in SERVICES.items():
            if lib not in svc.libs or not version_lt(svc.libs[lib], a["fixed_in"]):
                continue
            after = max(a["published"], START)
            when = next((d[0] for d in DEPLOYS if d[1] == sid and d[2] == "prod" and d[3] == "us-east-1" and d[0] > after + 6 * H), None)
            skip = stable("skip", sid, aid) % 5 == 0 or (aid == "SEC-2026-031" and sid in ("ledger-writer", "payout-scheduler"))
            if a["published"] < START:
                when = START - 2 * DAY  # fixed before the month starts
            if when is None or skip:
                continue
            LIB_UPGRADES.append((when, sid, lib, a["fixed_in"]))
            truth(sid, "service.library", lib).set(when, a["fixed_in"])
            svc.libs[lib] = svc.libs[lib]  # the build keeps its history in TRUTH


LIBRARIES_RELEASES: list[tuple[datetime, str, str]] = []


def version_lt(a: str, b: str) -> bool:
    def key(v: str) -> tuple:
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))
    return key(a) < key(b)


def vulnerable(sid: str, aid: str, t: datetime) -> bool:
    a = ADVISORIES[aid]
    if t < a["published"]:
        return False
    version = truth(sid, "service.library", a["library"]).at(t)
    return version is not None and version_lt(version, a["fixed_in"])


# ------------------------------------------------------------------------------------------------ on call
ROTATIONS: dict[str, list[tuple[datetime, str]]] = defaultdict(list)


def plan_oncall() -> None:
    first_monday = START + 1 * H  # Mon 09:00
    for team in list(TEAMS) + ["messaging"]:
        people = TEAM_PEOPLE[team] if team != "messaging" else TEAM_PEOPLE["notifications"][4:8]
        if team == "notifications":
            people = TEAM_PEOPLE[team][:4]
        for week in range(-1, 6):
            start = first_monday + week * 7 * DAY
            if team == "messaging" and start < REORG_AT + 7 * DAY:
                continue
            who = people[(week + stable("rot", team)) % len(people)]
            ROTATIONS[team].append((start, who))
            truth(team, "team.oncall").set(start, who)


def oncall(team: str, t: datetime) -> str:
    return truth(team, "team.oncall").at(t)


# ------------------------------------------------------------------------------------------------ incidents
CAUSES = ["a config push lowered a connection pool", "a dependency timed out under retry storms", "a bad index rebuild",
          "certificate rotation missed one listener", "a noisy neighbour on a shared node pool", "a schema change without a backfill",
          "an expired feature-flag segment", "DNS cache poisoning by a misconfigured resolver", "a memory leak in the new release",
          "a Kafka consumer group stuck after a rebalance", "rate limits too low for a campaign", "a cron job that ran twice"]


def plan_incidents() -> None:
    tier_rank = {"tier 0": 0, "tier 1": 1, "tier 2": 2, "tier 3": 3}
    # The scripted SEV1: payments in eu-west-1, caused by a pool change nobody recorded at the time.
    sev1_start = START + 15 * DAY + 5 * H + 10 * M  # Tue 24 Nov 13:10
    INCIDENTS.append({"id": "INC-2051", "severity": "SEV1", "start": sev1_start, "region": "eu-west-1",
                      "primary": "payment-gateway", "affects": ["payment-gateway", "checkout-api", "ledger-writer"],
                      "steps": [(0, "investigating"), (30, "identified"), (70, "monitoring"), (115, "resolved")],
                      "cause": "connection pool of payment-gateway lowered from 20 to 5 by a config push at 12:55",
                      "rumour": "the eu-west-1 database failed over"})
    truth("payment-gateway", "service.db_pool", "prod").set(sev1_start - 15 * M, 5)
    truth("payment-gateway", "service.db_pool", "prod").set(sev1_start + 70 * M, 20)
    # A checkout incident rolls the new tax engine back.
    INCIDENTS.append({"id": "INC-2049", "severity": "SEV2", "start": START + 14 * DAY + 11 * H + 40 * M, "region": "us-east-1",
                      "primary": "tax-calculator", "affects": ["tax-calculator", "checkout-api"],
                      "steps": [(0, "investigating"), (25, "identified"), (40, "monitoring"), (90, "resolved")],
                      "cause": "the new tax engine rounded VAT per line instead of per order", "rumour": None})
    n = 2050
    candidates = sorted(SERVICES, key=lambda s: (tier_rank[SERVICES[s].tier], s))
    for k in range(28):
        n += 1 if n != 2050 else 2
        while f"INC-{n}" in {i["id"] for i in INCIDENTS}:
            n += 1
        primary = candidates[stable("inc", str(k)) % 70]
        svc = SERVICES[primary]
        start = START + (stable("incday", str(k)) % 26) * DAY + (2 + stable("inch", str(k)) % 20) * H + (stable("incm", str(k)) % 50) * M
        if k >= 26:  # two still open when the month ends
            start = NOW - (5 + 3 * (k - 26)) * H
        severity = ["SEV2", "SEV3", "SEV3", "SEV4", "SEV4"][stable("sev", str(k)) % 5] if svc.tier != "tier 3" else "SEV4"
        consumers = [s for s, o in SERVICES.items() if set(o.calls) & set(svc.apis)]
        affects = [primary] + sorted(consumers)[: stable("aff", str(k)) % 3]
        durations = [0, 15 + stable("d1", str(k)) % 40, 60 + stable("d2", str(k)) % 60, 120 + stable("d3", str(k)) % 240]
        steps = list(zip(durations, ["investigating", "identified", "monitoring", "resolved"]))
        if k == 26:
            steps = steps[:3]
        if k == 27:
            steps = steps[:1]
        INCIDENTS.append({"id": f"INC-{n}", "severity": severity, "start": start, "region": PROD_REGIONS[stable("reg", str(k)) % 3],
                          "primary": primary, "affects": affects, "steps": steps,
                          "cause": CAUSES[stable("cause", str(k)) % len(CAUSES)], "rumour": None})
    INCIDENTS.sort(key=lambda i: i["start"])
    for inc in INCIDENTS:
        entity(inc["id"], "incident", inc["id"])


# =============================================================================================== observations
def emit_baseline() -> None:
    t0 = START
    # people directory
    claims = []
    for pid, p in PEOPLE.items():
        claims += [claim(pid, "person.team", truth(pid, "person.team").at(t0)), claim(pid, "person.role", p["role"]),
                   claim(pid, "person.timezone", p["tz"])]
    event(t0, "people", "Directory export: 96 people in 12 teams.", claims)
    # catalog: teams, services, APIs
    claims = []
    for team in TEAMS:
        claims += [claim(team, "team.lead", TEAM_PEOPLE[team][0]), claim(team, "team.channel", f"#team-{team}"),
                   claim(team, "team.size", 8)]
    event(t0 + 5 * M, "catalog", "Service catalog sync: 12 teams.", claims)
    for team, (_, services) in TEAMS.items():
        claims = []
        for sid in services:
            svc = SERVICES[sid]
            claims += [claim(sid, "service.owner", team), claim(sid, "service.tier", svc.tier),
                       claim(sid, "service.lifecycle", "production"), claim(sid, "service.language", svc.lang),
                       claim(sid, "service.slo", {"tier 0": "99.95%", "tier 1": "99.9%", "tier 2": "99.5%", "tier 3": "99%"}[svc.tier]),
                       claim(sid, "service.runbook", f"wiki/runbooks/{sid}")]
            claims += [claim(sid, "service.uses_datastore", ds) for ds in svc.datastores]
            claims += [claim(sid, "service.publishes", tp) for tp in svc.publishes]
            claims += [claim(sid, "service.subscribes", tp) for tp in svc.subscribes]
            # the catalog declares what its authors remember calling: most, not all
            claims += [claim(sid, "service.consumes_api", a) for a in sorted(svc.calls) if stable("decl", sid, a) % 5]
            for aid in svc.apis:
                a = APIS[aid]
                claims += [claim(aid, "api.provider", sid), claim(aid, "api.protocol", a["protocol"]),
                           claim(aid, "api.lifecycle", truth(aid, "api.lifecycle").at(t0))]
        event(t0 + 10 * M, "catalog", f"catalog-info.yaml of the {team} team: {len(services)} services and their APIs.", claims)
    # terraform: datastores and clusters
    claims = []
    for ds, d in DATASTORES.items():
        claims += [claim(ds, "datastore.engine", d["engine"]), claim(ds, "datastore.owner", d["owner"]),
                   claim(ds, "datastore.region", d["region"]), claim(ds, "datastore.size_gb", d["size"]),
                   claim(ds, "datastore.backup", "ok")]
    for cid, (region, _env, version, nodes) in CLUSTERS.items():
        claims += [claim(cid, "cluster.region", region), claim(cid, "cluster.k8s_version", version), claim(cid, "cluster.nodes", nodes)]
    event(t0 + 15 * M, "terraform", "Terraform state: 36 datastores, 12 clusters.", claims)
    # schema registry
    claims = []
    for name, tp in TOPICS.items():
        claims += [claim(name, "topic.owner", tp["owner"]), claim(name, "topic.partitions", tp["partitions"]),
                   claim(name, "topic.retention", tp["retention"]), claim(name, "topic.schema", tp["schema"])]
    event(t0 + 20 * M, "registry", "Schema registry: 48 topics.", claims)
    # package registries and images
    claims = []
    for lib, (eco, latest, lic) in LIBRARIES.items():
        claims += [claim(lib, "library.ecosystem", eco), claim(lib, "library.latest", latest), claim(lib, "library.license", lic)]
    for image, (runtime, os_) in IMAGE_FACTS.items():
        claims += [claim(image, "image.runtime", runtime), claim(image, "image.os", os_)]
    event(t0 + 25 * M, "packages", "Package registries and base images: newest releases.", claims)
    # security advisories already known
    claims = []
    for aid, a in ADVISORIES.items():
        if a["published"] <= t0:
            claims += [claim(aid, "advisory.package", a["library"]), claim(aid, "advisory.severity", a["severity"]),
                       claim(aid, "advisory.fixed_in", a["fixed_in"]), claim(aid, "advisory.status", a["final"])]
    event(t0 + 30 * M, "security", "Security advisories in effect.", claims)
    # feature flags
    claims = []
    for fid, f in FLAGS.items():
        claims += [claim(fid, "flag.service", f["service"]), claim(fid, "flag.owner", f["owner"])]
        for env in ("prod", "staging"):
            claims.append(claim(fid, "flag.rollout", truth(fid, "flag.rollout", env).at(t0), {"env": env}))
    event(t0 + 35 * M, "flags", f"Feature-flag service: {len(FLAGS)} flags.", claims)
    # alerts
    claims = []
    for aid, sid in ALERTS.items():
        claims.append(claim(aid, "alert.service", sid))
        claims += [claim(aid, "alert.state", "ok", {"region": r}) for r in PROD_REGIONS]
    event(t0 + 40 * M, "prometheus", f"Alert rules: {len(ALERTS)} rules, all ok.", claims)
    # SBOM: runtime, base image and libraries of every build
    for team, (_, services) in TEAMS.items():
        claims = []
        for sid in services:
            for env in ("prod", "staging"):
                claims += [claim(sid, "service.runtime", truth(sid, "service.runtime", env).at(t0), {"env": env}),
                           claim(sid, "service.base_image", truth(sid, "service.base_image", env).at(t0), {"env": env})]
            for lib in sorted(SERVICES[sid].libs):
                claims.append(claim(sid, "service.library", truth(sid, "service.library", lib).at(t0), {"library": lib}))
            for aid in ADVISORIES:
                if vulnerable(sid, aid, t0):
                    claims.append(claim(sid, "service.vulnerable_to", aid))
        event(t0 + 45 * M, "sbom", f"SBOM scan of the {team} builds.", claims)
    # Kubernetes: what runs where
    for region, src in K8S.items():
        claims = []
        for sid in SERVICES:
            scope = {"env": "prod", "region": region}
            claims += [claim(sid, "service.version", truth(sid, "service.version", "prod", region).at(t0), scope),
                       claim(sid, "service.replicas", truth(sid, "service.replicas", "prod", region).at(t0), scope),
                       claim(sid, "service.cluster", truth(sid, "service.cluster", "prod", region).at(t0), scope)]
            if region == "us-east-1":
                claims.append(claim(sid, "service.memory_limit", "1Gi" if SERVICES[sid].lang in ("go", "node") else "2Gi", {"env": "prod"}))
                claims.append(claim(sid, "service.db_pool", 20, {"env": "prod"}))
                staging = {"env": "staging", "region": "us-east-1"}
                claims += [claim(sid, "service.version", truth(sid, "service.version", "staging", "us-east-1").at(t0), staging),
                           claim(sid, "service.replicas", 2, staging), claim(sid, "service.cluster", "staging-use1", staging)]
        event(t0 + 50 * M, src, f"Kubernetes {region}: running workloads.", claims)
    # on call: this week and next
    claims = []
    for team, rotation in ROTATIONS.items():
        for start, who in rotation:
            if start <= t0 + 8 * DAY and start + 7 * DAY > t0:
                claims.append(claim(team, "team.oncall", who, since=start, exact=True))
    event(t0 + 55 * M, "pager", "On-call schedule: this week and next.", claims)
    # monitoring and costs
    claims = []
    for sid, svc in SERVICES.items():
        claims += [claim(sid, "service.burn_rate", "ok"), claim(sid, "service.error_budget", 80 + stable("eb", sid) % 20)]
    event(t0 + 60 * M, "prometheus", "SLO report: error budget burn per service.", claims)
    claims = [claim(sid, "service.cost", cost_of(sid, t0)) for sid in SERVICES]
    event(t0 + 65 * M, "costs", "Cost explorer: last 30 days per service.", claims)
    claims = [claim(r, "region.status", "operational") for r in PROD_REGIONS + ["us-west-2"]]
    event(t0 + 70 * M, "status", "Status page: all regions operational.", claims)
    # traces: everything that is actually called, including what the catalog forgot
    claims = []
    for sid, svc in SERVICES.items():
        claims += [claim(sid, "service.consumes_api", a) for a in sorted(svc.calls)]
    event(t0 + 75 * M, "traces", "Trace graph, 7 days: who calls which API.", claims)


def cost_of(sid: str, t: datetime) -> int:
    base = 400 + stable("cost", sid) % 5200
    if sid == "search-indexer" and t >= START + 14 * DAY:
        return base + 5600
    return base + (stable("drift", sid, t.isoformat()[:10]) % 300)


def emit_changes() -> None:
    # deploys: a receipt per rollout (one was entered by hand with the wrong region: see the amendment below)
    hand = next(d for d in DEPLOYS if d[1] == "search-api" and d[2] == "prod" and d[3] == "eu-west-1")
    for d in DEPLOYS:
        when, sid, env, region, version = d
        if d == hand:
            continue
        event(when, "deploy", f"Deploy {sid} {version} to {env} {region}.",
              [claim(sid, "service.version", version, {"env": env, "region": region}, since=when, exact=True)])
    for when, sid, lib, version in LIB_UPGRADES:
        if when < START:
            continue
        cl = [claim(sid, "service.library", version, {"library": lib}, since=when, exact=True)]
        for aid, a in ADVISORIES.items():
            if a["library"] == lib and vulnerable(sid, aid, when - M) and not vulnerable(sid, aid, when + M):
                cl.append(claim(sid, "service.vulnerable_to", aid, present=False, since=when, exact=True))
        event(when + 20 * M, "sbom", f"SBOM scan after the deploy of {sid}: {lib} {version}.", cl)
    for sid, when in RUNTIME_UPGRADES.items():
        target = truth(sid, "service.runtime", "prod").at(when)
        for env, at in (("staging", when - DAY), ("prod", when)):
            event(at + 25 * M, "sbom", f"SBOM scan of {sid} in {env}: runtime {target}.",
                  [claim(sid, "service.runtime", target, {"env": env}, since=at, exact=True),
                   claim(sid, "service.base_image", IMAGES[target], {"env": env}, since=at, exact=True)])
    # new releases on the registries
    for when, lib, version in sorted(LIBRARIES_RELEASES):
        if when > START:
            event(when, "packages", f"{lib} {version} released.", [claim(lib, "library.latest", version, since=when, exact=True)])
    # advisories published during the month, then their status changes
    for aid, a in sorted(ADVISORIES.items(), key=lambda x: x[1]["published"]):
        if a["published"] <= START:
            continue
        p = a["published"]
        event(p, "security", f"{aid}: {a['severity']} advisory for {a['library']}, fixed in {a['fixed_in']}.", [
            claim(aid, "advisory.package", a["library"]), claim(aid, "advisory.severity", a["severity"]),
            claim(aid, "advisory.fixed_in", a["fixed_in"]), claim(aid, "advisory.status", "open", since=p, exact=True)])
        hit = [sid for sid in SERVICES if vulnerable(sid, aid, p + H)]
        sbom = [claim(sid, "service.vulnerable_to", aid, since=p + H) for sid in hit]
        if aid == "SEC-2026-031":
            # dependency alerts miss the shaded copy in payout-scheduler; the scanners disagree on it
            event(p + H, "sbom", f"SBOM scan for {aid}: {len(hit)} builds ship an affected log4j-core.", sbom)
            alerts = [claim(sid, "service.vulnerable_to", aid, since=p + H) for sid in hit if sid != "payout-scheduler"]
            alerts.append(claim("payout-scheduler", "service.vulnerable_to", aid, present=False, since=p + H))
            event(p + H + 20 * M, "dependabot", f"Dependency alerts for {aid}: {len(hit) - 1} repositories; payout-scheduler not affected.", alerts)
            event(p + DAY + 3 * H, "security", "Manual check: payout-scheduler shades log4j-core 2.25.2 inside its fat jar. It is affected.",
                  [claim("payout-scheduler", "service.vulnerable_to", aid, since=p + DAY + 3 * H)])
        elif sbom:
            event(p + H, "sbom", f"SBOM scan for {aid}: {len(hit)} affected builds.", sbom)
        if a["final"] != "open":
            when = p + (2 + stable("fix", aid) % 5) * DAY
            if when < NOW:
                event(when, "security", f"{aid} is {a['final']}: " + ("a WAF rule blocks the exploit path." if a["final"] == "mitigated"
                                                                    else "every affected build is upgraded."),
                      [claim(aid, "advisory.status", a["final"], since=when, exact=True)])
    # the reorg
    event(REORG_AT, "people", "Org change: notifications splits; four people form the new messaging team.",
          [claim(pid, "person.team", "messaging", since=REORG_AT, exact=True) for pid in TEAM_PEOPLE["notifications"][4:8]])
    event(REORG_AT + H, "catalog", "catalog-info.yaml: messaging owns email, SMS, push, webhooks and bounces.",
          [claim(sid, "service.owner", "messaging", since=REORG_AT + H, exact=True) for sid in MOVED]
          + [claim("messaging", "team.lead", TEAM_PEOPLE["notifications"][4]), claim("messaging", "team.channel", "#team-messaging"),
             claim("messaging", "team.size", 4), claim("notifications", "team.size", 4, since=REORG_AT, exact=True)])
    event(REORG_AT + 3 * H, "eng-chat", "Who owns email-sender now? — messaging, since this morning's reorg.",
          [claim("email-sender", "service.owner", "messaging", kind="reported")])
    # on call: each Monday the schedule publishes the week after next; one swap is amended
    for week in range(1, 4):
        at = START + week * 7 * DAY
        cl = []
        for team, rotation in ROTATIONS.items():
            for start, who in rotation:
                if at + 6 * DAY < start <= at + 8 * DAY:
                    cl.append(claim(team, "team.oncall", who, since=start, exact=True))
        eid = event(at, "pager", f"On-call schedule published for the week of {iso(at + 7 * DAY + H)}.", cl,
                    eid=f"PAGER-W{week}")
        if week == 1:
            # payments swaps that week: the schedule entry is amended
            swap_start = START + 14 * DAY + H
            original = oncall("payments", swap_start)
            swapped = next(p for p in TEAM_PEOPLE["payments"] if p != original and p != TEAM_PEOPLE["payments"][0])
            truth("payments", "team.oncall").set(swap_start, swapped)
            cl2 = [c if not (c["entity"] == "payments") else claim("payments", "team.oncall", swapped, since=swap_start, exact=True) for c in cl]
            event(at + 2 * DAY + 5 * H, "pager", f"Schedule amended: {PEOPLE[swapped]['name']} takes the payments shift from "
                                                 f"{PEOPLE[original]['name']} for the week of {iso(swap_start)}.", cl2, amends=eid)
    # clusters: upgrades, one still planned
    for cid, when, version in (("prod-euw1-a", START + 11 * DAY + 2 * H, "1.30.6"), ("ci-use1", START + 17 * DAY + 3 * H, "1.30.6"),
                               ("prod-use1-b", START + 18 * DAY + 2 * H, "1.30.6")):
        truth(cid, "cluster.k8s_version").set(when, version)
        event(when, "terraform", f"Terraform apply: {cid} control plane upgraded to {version}.",
              [claim(cid, "cluster.k8s_version", version, since=when, exact=True)])
    event(START + 19 * DAY, "jira", "INFRA-2231: upgrade prod-aps1-b to 1.30.6 on Tuesday 8 December, 02:00 UTC.",
          [claim("prod-aps1-b", "cluster.k8s_version", "1.30.6", kind="planned", since=datetime(2026, 12, 8, 2, 0, tzinfo=UTC))])
    # datastores: an engine upgrade, growth, a failed backup
    upgraded = next(ds for ds, d in sorted(DATASTORES.items()) if d["engine"] == "postgres 15.8" and ds != "payments-main-pg")
    truth(upgraded, "datastore.engine").set(START + 10 * DAY, "postgres 16.4")
    event(START + 10 * DAY, "terraform", f"Terraform apply: {upgraded} upgraded to postgres 16.4.",
          [claim(upgraded, "datastore.engine", "postgres 16.4", since=START + 10 * DAY, exact=True)])
    for week in range(1, 4):
        at = START + week * 7 * DAY + 4 * H
        event(at, "terraform", f"Terraform state refresh, week {week + 1}: datastore sizes.",
              [claim(ds, "datastore.size_gb", d["size"] + week * (3 + stable("grow", ds) % 25)) for ds, d in DATASTORES.items()])
    failing = sorted(DATASTORES)[stable("fail", "ds") % len(DATASTORES)]
    event(NOW - 30 * H, "terraform", f"Backup job: {failing} snapshot failed (quota exceeded).",
          [claim(failing, "datastore.backup", "failed", since=NOW - 30 * H, exact=True)])
    other = sorted(DATASTORES)[(stable("fail", "ds") + 7) % len(DATASTORES)]
    event(START + 23 * DAY, "terraform", f"Backup job: {other} snapshot failed (lock timeout).",
          [claim(other, "datastore.backup", "failed", since=START + 23 * DAY, exact=True)])
    event(START + 24 * DAY, "terraform", f"Backup job: {other} snapshot ok after a retry.",
          [claim(other, "datastore.backup", "ok", since=START + 24 * DAY, exact=True)])
    # topics: schema bumps
    for name in sorted(TOPICS)[::7]:
        at = START + (3 + stable("schemabump", name) % 20) * DAY + 5 * H
        version = f"v{int(TOPICS[name]['schema'][1:]) + 1}"
        event(at, "registry", f"Schema registry: {name} schema {version} registered.",
              [claim(name, "topic.schema", version, since=at, exact=True)])
    # the payments API v1 is deprecated, though five services still call it
    at = START + 10 * DAY + 3 * H
    event(at, "catalog", "catalog-info.yaml: payment-gateway.v1 is deprecated; move to v2 by the end of January.",
          [claim("payment-gateway.v1", "api.lifecycle", "deprecated", since=at, exact=True)])
    # flags: the new tax engine rolls out, is rolled back during INC-2049, then resumes in staging only
    tax = "checkout-api.new-tax-engine"
    for when, state in ((START + 8 * DAY + 2 * H, "10%"), (START + 10 * DAY + 2 * H, "50%"), (START + 12 * DAY + 2 * H, "100%"),
                        (START + 14 * DAY + 4 * H + 5 * M, "off")):
        truth(tax, "flag.rollout", "prod").set(when, state)
        event(when, "flags", f"{tax} in prod: {state}." + (" Rolled back during INC-2049." if state == "off" else ""),
              [claim(tax, "flag.rollout", state, {"env": "prod"}, since=when, exact=True)])
    event(START + 13 * DAY + 6 * H, "eng-chat", "FYI the new tax engine is at 100% now.",
          [claim(tax, "flag.rollout", "100%", kind="reported")])
    rollouts = sorted(f for f in FLAGS if truth(f, "flag.rollout", "prod").at(START) in ("1%", "10%", "50%"))
    for fid in rollouts[:40]:
        state = truth(fid, "flag.rollout", "prod").at(START)
        steps = {"1%": ["10%", "50%"], "10%": ["50%", "100%"], "50%": ["100%"]}[state]
        at = START + (2 + stable("fl", fid) % 10) * DAY + 3 * H
        for nxt in steps:
            if at > NOW:
                break
            truth(fid, "flag.rollout", "prod").set(at, nxt)
            event(at, "flags", f"{fid} in prod: {nxt}.", [claim(fid, "flag.rollout", nxt, {"env": "prod"}, since=at, exact=True)])
            at += (3 + stable("fl2", fid, nxt) % 5) * DAY
    # capacity: search-indexer scaled up, cost follows; a ticket plans the scale-down
    at = START + 13 * DAY + 2 * H
    for region in PROD_REGIONS:
        truth("search-indexer", "service.replicas", "prod", region).set(at, 18)
    event(at + 10 * M, "jira", "SEARCH-904: scale search-indexer to 18 replicas for the catalog re-index.",
          [claim("search-indexer", "service.replicas", 18, {"env": "prod", "region": "us-east-1"}, kind="planned", since=at)])
    event(START + 21 * DAY, "jira", "CAP-311: scale search-indexer back to 6 replicas on 9 December.",
          [claim("search-indexer", "service.replicas", 6, {"env": "prod", "region": r}, kind="planned", since=datetime(2026, 12, 9, 10, tzinfo=UTC))
           for r in PROD_REGIONS])
    # a withdrawn plan
    eid = event(START + 9 * DAY, "jira", "PAY-812: move payments-main-pg to postgres 16.4 on 10 December.",
                [claim("payments-main-pg", "datastore.engine", "postgres 16.4", kind="planned", since=datetime(2026, 12, 10, 3, tzinfo=UTC))])
    event(START + 22 * DAY, "jira", "PAY-812 withdrawn: the migration waits for the ledger freeze to end in January.", [], retracts=eid)
    # an amended deploy receipt: the region was wrong
    sid = "search-api"
    when = next(d for d in DEPLOYS if d[1] == sid and d[2] == "prod" and d[3] == "eu-west-1")
    wrong = event(when[0] + 2 * M, "deploy", f"Deploy {sid} {when[4]} to prod ap-south-1 (region entered by hand).",
                  [claim(sid, "service.version", when[4], {"env": "prod", "region": "ap-south-1"}, since=when[0], exact=True)])
    event(when[0] + 50 * M, "deploy", f"Correction: that rollout of {sid} {when[4]} went to eu-west-1, not ap-south-1.",
          [claim(sid, "service.version", when[4], {"env": "prod", "region": "eu-west-1"}, since=when[0], exact=True)], amends=wrong)
    # a hypothetical and a copy
    event(START + 16 * DAY, "eng-chat", "If we moved fraud-scorer to java 21 we'd save about 20% CPU.",
          [claim("fraud-scorer", "service.runtime", "java 21", {"env": "prod"}, kind="hypothetical")])


def emit_incidents() -> None:
    for inc in INCIDENTS:
        start, iid = inc["start"], inc["id"]
        owner_team = truth(inc["primary"], "service.owner").at(start)
        commander = oncall(owner_team, start) or (TEAM_PEOPLE[owner_team][0] if TEAM_PEOPLE.get(owner_team)
                                                 else TEAM_PEOPLE["notifications"][4])
        first = [claim(iid, "incident.severity", inc["severity"]), claim(iid, "incident.status", "investigating", since=start, exact=True),
                 claim(iid, "incident.commander", commander)]
        first += [claim(iid, "incident.affects", s) for s in inc["affects"][:2]]
        event(start + 3 * M, "incidents", f"{iid} opened ({inc['severity']}): {inc['primary']} errors in {inc['region']}. "
                                          f"Commander: {PEOPLE[commander]['name']}.", first)
        for minutes, status in inc["steps"][1:]:
            at = start + minutes * M
            if at > NOW:
                break
            cl = [claim(iid, "incident.status", status, since=at, exact=True)]
            if status == "identified":
                cl += [claim(iid, "incident.affects", s) for s in inc["affects"][2:]]
            if status == "resolved" and inc["severity"] in ("SEV3", "SEV4"):
                cl.append(claim(iid, "incident.root_cause", inc["cause"], since=start, exact=False))
            event(at, "incidents", f"{iid}: {status}.", cl)
        # alerts fire in the incident's region
        for s in inc["affects"]:
            for aid in (a for a, svc in ALERTS.items() if svc == s):
                event(start + 2 * M, "prometheus", f"{aid} firing in {inc['region']}.",
                      [claim(aid, "alert.state", "firing", {"region": inc["region"]}, since=start, exact=True)])
                end = start + inc["steps"][-1][0] * M
                if inc["steps"][-1][1] == "resolved" and end < NOW:
                    event(end + 4 * M, "prometheus", f"{aid} resolved in {inc['region']}.",
                          [claim(aid, "alert.state", "ok", {"region": inc["region"]}, since=end, exact=True)])
        # burn rate follows the incident, and recovers
        sev = inc["severity"]
        if sev in ("SEV1", "SEV2", "SEV3"):
            level = "exhausted" if sev == "SEV1" else "elevated"
            end = start + inc["steps"][-1][0] * M
            event(end + 30 * M, "prometheus", f"SLO report: {inc['primary']} burn {level} after {iid}.",
                  [claim(inc["primary"], "service.burn_rate", level, since=end, exact=False),
                   claim(inc["primary"], "service.error_budget", 5 if sev == "SEV1" else 35 + stable("eb2", iid) % 20, since=end, exact=False)])
            recover = end + (3 + stable("rec", iid) % 5) * DAY
            if recover < NOW and inc["steps"][-1][1] == "resolved":
                event(recover, "prometheus", f"SLO report: {inc['primary']} burn back to ok.",
                      [claim(inc["primary"], "service.burn_rate", "ok", since=recover, exact=False)])
        if inc["rumour"]:
            event(start + 12 * M, "incident-chat", f"{iid}: pretty sure {inc['rumour']}.",
                  [claim(iid, "incident.root_cause", inc["rumour"], kind="reported")])
        elif inc["steps"][-1][1] != "resolved":
            # still open: a guess in chat is all there is, and it is not enough to name a cause
            event(start + 20 * M, "incident-chat", f"{iid}: could be {CAUSES[(stable('guess', iid)) % len(CAUSES)]}?",
                  [claim(iid, "incident.root_cause", CAUSES[(stable('guess', iid)) % len(CAUSES)], kind="reported")])
        if sev in ("SEV1", "SEV2") and inc["steps"][-1][1] == "resolved":
            at = start + (2 + stable("pm", iid) % 3) * DAY
            if at < NOW:
                event(at, "postmortems", f"Postmortem for {iid} published: {inc['cause']}.",
                      [claim(iid, "incident.root_cause", inc["cause"], since=start, exact=False),
                       claim(iid, "incident.postmortem", "published", since=at, exact=True)])
    # INC-2051's postmortem names a config change nobody recorded: late evidence about the pool, true from 12:55 to 14:20
    inc = next(i for i in INCIDENTS if i["id"] == "INC-2051")
    change = inc["start"] - 15 * M
    fixed = inc["start"] + 70 * M
    event(inc["start"] + 3 * DAY + 2 * H, "postmortems", "INC-2051 timeline: at 12:55 a config push set payment-gateway's prod "
          "connection pool to 5 per replica; the hotfix at 14:20 restored 20.",
          [claim("payment-gateway", "service.db_pool", 5, {"env": "prod"}, since=change, until=fixed, exact=True)])
    event(fixed + 2 * M, "deploy", "Hotfix for INC-2051: payment-gateway prod config restored, connection pool 20 per replica.",
          [claim("payment-gateway", "service.db_pool", 20, {"env": "prod"}, since=fixed, exact=True)])
    event(inc["start"] + 5 * M, "status", "Degraded payments in eu-west-1.",
          [claim("eu-west-1", "region.status", "degraded", since=inc["start"], exact=True)])
    event(inc["start"] + 120 * M, "status", "eu-west-1 operational again.",
          [claim("eu-west-1", "region.status", "operational", since=inc["start"] + 115 * M, exact=True)])


def emit_snapshots() -> None:
    """Systems that observe periodically: Kubernetes, monitoring, costs, traces, the CMDB (a week behind), the wiki."""
    important = [s for s, v in SERVICES.items() if v.tier in ("tier 0", "tier 1")]
    for week in range(1, 4):
        at = START + week * 7 * DAY - 2 * H
        for region, src in K8S.items():
            cl = []
            for sid in important:
                scope = {"env": "prod", "region": region}
                cl += [claim(sid, "service.version", truth(sid, "service.version", "prod", region).at(at), scope, since=at, exact=False),
                       claim(sid, "service.replicas", truth(sid, "service.replicas", "prod", region).at(at), scope, since=at, exact=False)]
            if "search-indexer" not in important:
                cl.append(claim("search-indexer", "service.replicas", truth("search-indexer", "service.replicas", "prod", region).at(at),
                                {"env": "prod", "region": region}, since=at, exact=False))
            event(at, src, f"Kubernetes {region}: weekly snapshot of tier 0 and tier 1 workloads.", cl)
        # CMDB: synced weekly, a week behind
        lag = at - 7 * DAY
        cl = []
        for sid in SERVICES:
            cl += [claim(sid, "service.owner", truth(sid, "service.owner").at(lag), since=at, exact=False),
                   claim(sid, "service.version", truth(sid, "service.version", "prod", "us-east-1").at(lag), {"env": "prod", "region": "us-east-1"},
                         since=at, exact=False)]
        event(at + H, "cmdb", f"CMDB weekly sync {week}.", cl)
        cl = [claim(sid, "service.cost", cost_of(sid, at), since=at, exact=False) for sid in SERVICES]
        event(at + 2 * H, "costs", f"Cost explorer: last 30 days, week {week + 1}.", cl)
    for day in range(2, 27, 3):
        at = START + day * DAY + 6 * H
        cl = []
        for sid in important:
            level = burn_at(sid, at)
            cl.append(claim(sid, "service.burn_rate", level, since=at, exact=False))
        event(at, "prometheus", f"SLO report {iso(at)}: tier 0 and tier 1 services.", cl)
        cl = [claim(a, "api.p99", 40 + stable("p99", a, str(day)) % 260, since=at, exact=False)
              for a in sorted(APIS) if SERVICES[APIS[a]["provider"]].tier == "tier 0"]
        event(at + 10 * M, "prometheus", f"Latency report {iso(at)}: p99 of tier 0 APIs.", cl)
    # the synthetic prober disagrees with Prometheus about search-api on the last Thursday: an open dispute
    at = NOW - 10 * H
    event(at, "prometheus", "SLO report: search-api burn elevated (5xx from one zone).", [claim("search-api", "service.burn_rate", "elevated", since=at, exact=False)])
    event(at + 5 * M, "prober", "Synthetic checks: search-api burn ok from all probe locations.", [claim("search-api", "service.burn_rate", "ok", since=at + 5 * M, exact=False)])
    # traces two weeks in: new calls appear, a few stop
    at = START + 14 * DAY
    cl = []
    for sid, svc in SERVICES.items():
        if stable("newcall", sid) % 6 == 0:
            extra = sorted(APIS)[stable("nc", sid) % len(APIS)]
            if APIS[extra]["provider"] != sid and extra not in svc.calls:
                svc.calls.add(extra)
                cl.append(claim(sid, "service.consumes_api", extra, since=at, exact=False))
    event(at, "traces", "Trace graph, 7 days: new caller-API pairs.", cl)
    # the wiki: months old, and confidently wrong
    cl = []
    for sid in MOVED:
        cl.append(claim(sid, "service.owner", "notifications"))
    event(START + 20 * DAY, "wiki", "Runbook index (last edited in June): notifications owns email, SMS and push.", cl)
    stale = [s for s, v in SERVICES.items() if v.runtime in ("python 3.9", "python 3.10")][:8]
    event(START + 12 * DAY, "wiki", "Platform standards page: all Python services run 3.12.",
          [claim(s, "service.runtime", "python 3.12", {"env": "prod"}) for s in stale])
    receipt = next(e for e in EVENTS if e["source"] == "deploy" and e["claims"][0]["entity"] == "checkout-api"
                   and e["claims"][0]["scope"]["env"] == "prod")
    event(receipt["at"] + 2 * H, "wiki", "Release notes page: " + receipt["text"],
          [dict(receipt["claims"][0])], quotes=receipt["id"])
    # chat: right, wrong and vague
    rng = random.Random(7)
    for k in range(40):
        sid = rng.choice(sorted(SERVICES))
        at = START + rng.randint(1, 26) * DAY + rng.randint(9, 18) * H
        right = truth(sid, "service.version", "prod", "us-east-1").at(at)
        if k % 13 == 0:
            event(at, "eng-chat", f"{sid} is on {right} I think.", [claim(sid, "service.version", right, kind="reported")])  # no env: a question
        elif k % 3 == 0:
            event(at, "eng-chat", f"Prod {sid} in us-east-1 should be {older(right)}.",
                  [claim(sid, "service.version", older(right), {"env": "prod", "region": "us-east-1"}, kind="reported")])
        else:
            event(at, "eng-chat", f"Confirmed {sid} {right} in us-east-1 prod.",
                  [claim(sid, "service.version", right, {"env": "prod", "region": "us-east-1"}, kind="reported")])


def burn_at(sid: str, t: datetime) -> str:
    level = "ok"
    for inc in INCIDENTS:
        if inc["primary"] != sid or inc["severity"] == "SEV4":
            continue
        end = inc["start"] + inc["steps"][-1][0] * M
        recover = end + (3 + stable("rec", inc["id"]) % 5) * DAY
        if end <= t < recover or (inc["steps"][-1][1] != "resolved" and t >= inc["start"]):
            level = "exhausted" if inc["severity"] == "SEV1" else "elevated"
    return level


def emit_plans() -> None:
    """Runtime upgrades announced in tickets before they ship; some never do within the month."""
    stale = [sid for sid, s in SERVICES.items() if s.runtime in ("python 3.9", "python 3.10", "node 18")]
    for sid in sorted(stale):
        svc = SERVICES[sid]
        target = "python 3.12" if svc.lang == "python" else "node 22"
        when = RUNTIME_UPGRADES.get(sid, NOW + (5 + stable("later", sid) % 20) * DAY)
        event(START + (1 + stable("plan", sid) % 4) * DAY + 9 * H, "jira", f"PLAT-{1000 + stable('tk', sid) % 900}: move {sid} to {target}.",
              [claim(sid, "service.runtime", target, {"env": "prod"}, kind="planned", since=when)])


def build_queries() -> None:
    def q(qid: str, question: str, e: str, attribute: str, valid_at: datetime, expect: dict, scope: dict | None = None,
          known_by: datetime | None = None, member: str | None = None) -> None:
        item: dict[str, Any] = {"id": qid, "question": question, "entity": e, "attribute": attribute, "valid_at": valid_at, "expect": expect}
        if scope:
            item["scope"] = scope
        if known_by:
            item["known_by"] = known_by
        if member:
            item["member"] = member
        QUERIES.append(item)

    q("P1", "Who owns email-sender after the reorg?", "email-sender", "service.owner", NOW - H, {"status": "accepted", "value": "messaging"})
    q("P2", "Who owned email-sender the week before?", "email-sender", "service.owner", START + 2 * DAY, {"status": "accepted", "value": "notifications"})
    inc = next(i for i in INCIDENTS if i["id"] == "INC-2051")
    q("P3", "Who was on call for payments when INC-2051 began?", "payments", "team.oncall", inc["start"],
      {"status": "accepted", "value": oncall("payments", inc["start"])})
    nxt = datetime(2026, 12, 8, 12, tzinfo=UTC)
    q("P4", "Who will be on call for checkout on Tuesday 8 December?", "checkout", "team.oncall", nxt,
      {"status": "accepted", "value": oncall("checkout", nxt)})
    q("P5", "What was payment-gateway's prod pool size at 13:00 on 24 November?", "payment-gateway", "service.db_pool",
      inc["start"] - 10 * M, {"status": "accepted", "value": 5}, scope={"env": "prod"})
    q("P6", "What did we believe about that pool size the day after the incident?", "payment-gateway", "service.db_pool",
      inc["start"] - 10 * M, {"status": "accepted", "value": 20}, scope={"env": "prod"}, known_by=inc["start"] + DAY)
    q("P7", "What caused INC-2051?", "INC-2051", "incident.root_cause", inc["start"] + H, {"status": "accepted", "value": inc["cause"]})
    p = ADVISORIES["SEC-2026-031"]["published"]
    q("P8", "Is payout-scheduler affected by SEC-2026-031, the evening it was published?", "payout-scheduler", "service.vulnerable_to",
      p + 3 * H, {"status": "disputed"}, member="SEC-2026-031", known_by=p + 4 * H)
    q("P9", "Is the new tax engine on in prod after INC-2049?", "checkout-api.new-tax-engine", "flag.rollout", NOW - H,
      {"status": "accepted", "value": "off"}, scope={"env": "prod"})
    q("P10", "Which Kubernetes version does prod-aps1-b run?", "prod-aps1-b", "cluster.k8s_version", NOW - H,
      {"status": "accepted", "value": "1.29.9"})
    q("P11", "Is prod-aps1-b out of support?", "prod-aps1-b", "cluster.out_of_support", NOW - H, {"status": "accepted", "value": True})
    q("P12", "Is search-api burning its error budget? Prometheus and the prober disagree.", "search-api", "service.burn_rate", NOW - H,
      {"status": "disputed"})


def build(out: Path) -> None:
    build_org()
    plan_deploys()
    plan_runtime_upgrades()
    plan_supply_chain()
    plan_oncall()
    plan_incidents()
    emit_baseline()
    emit_changes()
    emit_incidents()
    emit_snapshots()
    emit_plans()
    build_queries()
    EVENTS.sort(key=lambda e: (e["at"], e["id"]))
    claims = sum(len(e["claims"]) for e in EVENTS)
    scenario = {
        "scenario": "platform-month",
        "title": "Four weeks in the memory of a 13-team engineering organisation",
        "description": (
            f"Northwind (fictional): {len(SERVICES)} services, {len(APIS)} APIs, {len(DATASTORES)} datastores, {len(TOPICS)} topics, "
            f"{len(LIBRARIES)} libraries, {len(FLAGS)} feature flags, {len(INCIDENTS)} incidents, {len(PEOPLE)} people, "
            f"9 November to 6 December 2026. Built by scripts/build_platform_demo.py."
        ),
        "pack": "platform",
        "sources": {sid: {"kind": kind, "name": name} for sid, (kind, name) in SOURCES.items()},
        "entities": ENTITIES,
        "events": EVENTS,
        "queries": QUERIES,
    }
    out.write_text(yaml.safe_dump(scenario, sort_keys=False, allow_unicode=True, width=200))
    kinds = defaultdict(int)
    for e in ENTITIES.values():
        kinds[e["type"]] += 1
    print(f"wrote {out}: {len(EVENTS)} events, {claims} claims, {len(ENTITIES)} subjects {dict(kinds)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "scenarios" / "platform-month.yaml")
    build(parser.parse_args().out)
