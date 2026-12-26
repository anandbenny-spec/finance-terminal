"""Every ownership hand-over in the migrations is one Supabase accepts.

`postgres` isn't a superuser on Supabase, so ALTER ... OWNER TO a role needs that role to hold CREATE on the object's
schema at that point. CI applies the migrations as a superuser and can't see the refusal: 0060 passed CI and would have
stopped with "permission denied for schema equity" (FQ-01 re-review, 26 Dec 2026). This reads the files in order and
tracks the grants, so the mistake fails here instead of on the hosted project."""
import re
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
NAME = r"[a-z_][a-z0-9_]*"
STEP = re.compile(
    rf"(?P<verb>grant|revoke)\s+(?P<privs>[a-z, ]+?)\s+on\s+schema\s+(?P<schemas>{NAME}(?:\s*,\s*{NAME})*)\s+(?:to|from)\s+(?P<roles>{NAME}(?:\s*,\s*{NAME})*)"
    rf"|alter\s+(?:function|procedure|view|materialized\s+view|table|sequence|type)\s+(?:if\s+exists\s+)?(?P<schema>{NAME})\.(?P<object>{NAME})"
    rf"\s*(?:\([^;]*?\))?\s+owner\s+to\s+(?P<owner>{NAME})", re.IGNORECASE)


def refused(files: list[tuple[str, str]]) -> list[str]:
    """The hand-overs whose new owner holds no CREATE on the schema when the statement runs."""
    can_create: set[tuple[str, str]] = set()
    out = []
    for name, sql in files:
        for m in STEP.finditer(re.sub(r"--[^\n]*", "", sql)):
            if m["verb"]:
                if {"create", "all", "all privileges"} & {p.strip().lower() for p in m["privs"].split(",")}:
                    pairs = {(s.strip().lower(), r.strip().lower()) for s in m["schemas"].split(",") for r in m["roles"].split(",")}
                    can_create = can_create | pairs if m["verb"].lower() == "grant" else can_create - pairs
            elif (m["schema"].lower(), m["owner"].lower()) not in can_create:
                out.append(f"{name}: {m['schema']}.{m['object']} to {m['owner']}")
    return out


def test_every_new_owner_can_create_in_the_schema_when_it_takes_the_object():
    files = [(f.name, f.read_text()) for f in sorted(MIGRATIONS.glob("*.sql"))]
    assert files
    assert refused(files) == []


def test_the_check_sees_a_missing_grant_and_one_revoked_too_early():
    move = "alter function equity.f(jsonb, text) owner to semantic_owner;"
    grant, revoke = ("grant create on schema equity to semantic_owner;", "revoke create on schema equity from semantic_owner;")
    assert refused([("a", move)]) == ["a: equity.f to semantic_owner"]
    assert refused([("a", grant + move + revoke)]) == []
    assert refused([("a", grant + revoke), ("b", move)]) == ["b: equity.f to semantic_owner"]
    assert refused([("a", "grant usage on schema equity to semantic_owner;" + move)]) == ["a: equity.f to semantic_owner"]
    assert refused([("a", "-- " + grant + "\n" + move)]) == ["a: equity.f to semantic_owner"]
