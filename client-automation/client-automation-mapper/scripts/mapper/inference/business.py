from __future__ import annotations

from typing import Mapping, Sequence


def infer_business_payload(fixture: Mapping[str, object]) -> dict[str, object]:
    candidates = infer_business_candidates(fixture)
    status = business_inference_status(candidates)
    return {
        "command": "infer-business",
        "status": status,
        "primary": candidates[0] if candidates else None,
        "candidates": candidates,
        "reviewQuestions": business_review_questions(candidates, status),
    }


def infer_business_candidates(fixture: Mapping[str, object]) -> list[dict[str, object]]:
    rules = _business_signal_rules(fixture)
    scores: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}
    targets: dict[str, list[str]] = {}
    for candidate in _fixture_sequence(fixture, "uiaCandidates"):
        if not isinstance(candidate, Mapping):
            continue
        text = _candidate_text(candidate, ("target", "automationId", "name", "controlType"))
        target = str(candidate.get("target", "") or "")
        for domain, matched in _matched_domains(text, rules):
            scores[domain] = scores.get(domain, 0.0) + 0.45
            evidence.setdefault(domain, []).append(f"UIA matched {matched}")
            if target:
                targets.setdefault(domain, [])
                if target not in targets[domain]:
                    targets[domain].append(target)

    for candidate in _fixture_sequence(fixture, "visionCandidates"):
        if not isinstance(candidate, Mapping):
            continue
        text = _candidate_text(candidate, ("region", "text", "nearText", "label"))
        confidence = _candidate_confidence(candidate)
        for domain, matched in _matched_domains(text, rules):
            scores[domain] = scores.get(domain, 0.0) + 0.35 * confidence
            evidence.setdefault(domain, []).append(f"vision matched {matched}")

    candidates: list[dict[str, object]] = []
    for domain, score in sorted(scores.items(), key=lambda item: (-item[1], item[0])):
        candidates.append(
            {
                "businessDomain": domain,
                "confidence": min(0.99, round(score, 2)),
                "reviewState": "generated",
                "targets": targets.get(domain, []),
                "evidence": evidence.get(domain, []),
                "alternatives": [],
            }
        )
    if candidates:
        candidates[0]["alternatives"] = [
            {"businessDomain": item["businessDomain"], "confidence": item["confidence"]}
            for item in candidates[1:]
        ]
    return candidates


def business_inference_status(candidates: Sequence[Mapping[str, object]]) -> str:
    if not candidates:
        return "needs-disambiguation"
    if len(candidates) > 1:
        first = float(candidates[0].get("confidence", 0.0))
        second = float(candidates[1].get("confidence", 0.0))
        if first - second < 0.25:
            return "needs-disambiguation"
    return "review-required"


def business_review_questions(candidates: Sequence[Mapping[str, object]], status: str) -> list[dict[str, object]]:
    if status == "needs-disambiguation":
        options = [str(candidate["businessDomain"]) for candidate in candidates[:3]]
        if "reject" not in options:
            options.append("reject")
        if not candidates:
            return [
                {
                    "question": "No business-domain rules matched; provide mapper-reviewed domain rules.",
                    "defaultAnswer": "reject",
                    "options": ["reject"],
                }
            ]
        return [
            {
                "question": "Captured state has competing business-domain signals; choose the intended domain.",
                "defaultAnswer": options[0] if options else "reject",
                "options": options,
            }
        ]
    if not candidates:
        return []
    domain = str(candidates[0]["businessDomain"])
    return [
        {
            "question": f"Confirm captured state belongs to business domain '{domain}'.",
            "defaultAnswer": "confirm",
            "options": ["confirm", "choose-alternative", "reject"],
        }
    ]


def _fixture_sequence(fixture: Mapping[str, object] | None, key: str) -> list[object]:
    if fixture is None:
        return []
    value = fixture.get(key, [])
    return list(value) if isinstance(value, list) else []


def _candidate_text(candidate: Mapping[str, object], keys: Sequence[str]) -> str:
    return " ".join(str(candidate.get(key, "") or "") for key in keys).lower()


def _candidate_confidence(candidate: Mapping[str, object]) -> float:
    value = candidate.get("confidence", 1.0)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 1.0


def _business_signal_rules(fixture: Mapping[str, object]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    rules: list[tuple[str, tuple[str, ...]]] = []
    for item in _fixture_sequence(fixture, "businessDomains"):
        if not isinstance(item, Mapping):
            continue
        domain = item.get("businessDomain")
        tokens = item.get("tokens")
        if not isinstance(domain, str) or not domain:
            continue
        if not isinstance(tokens, list):
            continue
        normalized_tokens = tuple(
            str(token).lower()
            for token in tokens
            if isinstance(token, str) and token
        )
        if normalized_tokens:
            rules.append((domain, normalized_tokens))
    return tuple(rules)


def _matched_domains(text: str, rules: Sequence[tuple[str, tuple[str, ...]]]) -> list[tuple[str, str]]:
    matches: list[tuple[str, str]] = []
    normalized_text = _normalized_signal(text)
    for domain, tokens in rules:
        for token in tokens:
            normalized_token = _normalized_signal(token)
            if token in text or (normalized_token and normalized_token in normalized_text):
                matches.append((domain, token))
                break
    return matches


def _normalized_signal(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())
