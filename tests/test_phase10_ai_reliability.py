"""Phase 10 AI reliability, multilingual support, safeguards, and fallback tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.classification import ClassificationAgent
from app.agents.duplicate import ComplaintSnapshot, DuplicateDetectionAgent
from app.agents.errors import AgentLlmError
from app.agents.evidence import EvidenceAnalysisAgent, EvidenceImage
from app.agents.intake import IntakeAgent
from app.agents.llm_client import LlmCallResult
from app.agents.pipeline import ComplaintPipeline
from app.agents.resolution import ResolutionAgent, ResolutionInput
from app.agents.routing import RoutingAgent, RoutingInput
from app.core.config import Settings
from app.models.enums import (
    ComplaintCategory,
    ComplaintLanguage,
    ComplaintPriority,
    EvidenceVerificationStatus,
)


class _UnavailableLlm:
    def is_available(self) -> bool:
        return False

    def complete(self, *, system: str, user: str) -> LlmCallResult:
        raise AgentLlmError("simulated ollama cold-start failure")


class _ScriptedLlm:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)

    def is_available(self) -> bool:
        return True

    def complete(self, *, system: str, user: str) -> LlmCallResult:
        if not self.responses:
            raise AgentLlmError("scripted llm exhausted")
        return LlmCallResult(
            text=self.responses.pop(0),
            model="civicbridge-ai:latest",
            provider="scripted",
            latency_ms=4.5,
        )


def _sample_png_bytes(width: int = 320, height: int = 240) -> bytes:
    img = np.full((height, width, 3), 128, dtype=np.uint8)
    cv2.rectangle(img, (25, 25), (width - 25, height - 25), (35, 95, 175), 3)
    cv2.line(img, (40, 40), (width - 40, height - 40), (220, 220, 220), 2)
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return bytes(encoded)


def test_pipeline_gracefully_degrades_when_ollama_fails_or_returns_invalid_json() -> (
    None
):
    cfg = Settings(_env_file=None, agent_use_llm=True)

    # Cold start / unavailable Ollama
    unavailable_pipeline = ComplaintPipeline.build(
        settings=cfg, llm=_UnavailableLlm(), use_llm=True
    )
    degraded_result = unavailable_pipeline.analyze(
        "No water supply in Ward 8 for three days near bus stand."
    )
    assert degraded_result.intake.degraded is True
    assert degraded_result.intake.llm_used is False
    assert degraded_result.classification.degraded is True
    assert degraded_result.classification.category == ComplaintCategory.WATER_SUPPLY
    assert degraded_result.classification.department_code == "WSS"

    # Malformed JSON from model still degrades safely without throwing
    broken_pipeline = ComplaintPipeline.build(
        settings=cfg,
        llm=_ScriptedLlm(["not-json", "{still broken", "not-json", "{broken"]),
        use_llm=True,
    )
    recovered = broken_pipeline.analyze("Garbage pile overflowing on Cross Street.")
    assert recovered.intake.degraded is True
    assert recovered.classification.degraded is True
    assert recovered.classification.category == ComplaintCategory.WASTE_MANAGEMENT


def test_multilingual_intake_and_classification_for_english_tamil_and_transliteration() -> (
    None
):
    cfg = Settings(_env_file=None, agent_use_llm=False)
    pipeline = ComplaintPipeline.build(settings=cfg, use_llm=False)

    en = pipeline.analyze("Broken street light near Gandhi Park for 4 days.")
    assert en.intake.language == ComplaintLanguage.EN
    assert en.classification.category == ComplaintCategory.STREET_LIGHTING

    ta = pipeline.analyze("வார்டு 10 இல் 5 நாட்கள் குப்பை அள்ளப்படவில்லை")
    assert ta.intake.language == ComplaintLanguage.TA
    assert ta.intake.ward == "Ward 10"
    assert ta.classification.category == ComplaintCategory.WASTE_MANAGEMENT

    tanglish = pipeline.analyze("Thanneer varala ward 6 la 2 naala romba kashtam")
    assert tanglish.intake.language == ComplaintLanguage.TA_LATN
    assert tanglish.classification.category == ComplaintCategory.WATER_SUPPLY


def test_intake_grounding_prevents_hallucinated_locations_and_durations() -> None:
    hallucinated = json.dumps(
        {
            "normalized_description": "Water leakage complaint.",
            "problem_type": "Water leak",
            "duration_days": 14,
            "duration_text": "14 days",
            "location_text": "Secretariat Road",
            "landmarks": ["Central Railway Station"],
            "missing_information": ["exact_location"],
            "clarification_questions": ["Which street is affected?"],
            "confidence": 0.91,
            "reasoning": "Restated complaint.",
        }
    )
    agent = IntakeAgent(
        settings=Settings(_env_file=None, agent_use_llm=True),
        llm=_ScriptedLlm([hallucinated]),
        use_llm=True,
    )
    result = agent.run("Water has been leaking since morning.")
    assert result.location_text is None
    assert result.duration_days is None
    assert result.landmarks == []


def test_critical_priority_ceiling_and_human_escalation_safeguard() -> None:
    overreaching_llm = _ScriptedLlm(
        [
            json.dumps(
                {
                    "category": "waste_management",
                    "priority": "critical",
                    "confidence": 0.99,
                    "reasoning": "Claiming critical priority without evidence.",
                }
            )
        ]
    )
    agent = ClassificationAgent(
        settings=Settings(_env_file=None, agent_use_llm=True),
        llm=overreaching_llm,
        use_llm=True,
    )
    capped = agent.run("Garbage bin is full near market gate.")
    assert capped.priority == ComplaintPriority.HIGH
    assert capped.needs_human_review is True

    # Genuine hazard wording DOES justify CRITICAL escalation
    deterministic = ClassificationAgent(
        settings=Settings(_env_file=None, agent_use_llm=False), use_llm=False
    )
    emergency = deterministic.run("Live wire sparking on the flooded road near school!")
    assert emergency.priority == ComplaintPriority.CRITICAL


def test_duplicate_detection_evidence_caps_and_routing_never_auto_act() -> None:
    dup_agent = DuplicateDetectionAgent(
        settings=Settings(_env_file=None, agent_use_llm=False), use_llm=False
    )
    candidate = ComplaintSnapshot(
        reference_id="CB-2026-000101",
        text="Large pothole on Anna Nagar 2nd Main Road near bus stop",
        category=ComplaintCategory.ROAD_MAINTENANCE,
        latitude=13.085,
        longitude=80.210,
        ward="Ward 12",
    )
    subject = ComplaintSnapshot(
        text="Huge pothole on Anna Nagar 2nd Main Road near the bus stop",
        category=ComplaintCategory.ROAD_MAINTENANCE,
        latitude=13.0851,
        longitude=80.2101,
        ward="Ward 12",
    )
    dup_result = dup_agent.run(subject, candidates=[candidate])
    assert dup_result.likely_duplicate_found is True
    assert dup_result.best_match is not None
    assert dup_result.best_match.reference_id == "CB-2026-000101"
    assert dup_result.linking_requires_human_approval is True

    ev_agent = EvidenceAnalysisAgent(use_llm=False)
    ev_result = ev_agent.run(
        EvidenceImage.from_bytes("pothole.png", _sample_png_bytes()),
        category=ComplaintCategory.ROAD_MAINTENANCE,
    )
    assert ev_result.is_proof_of_validity is False
    assert ev_result.requires_manual_review is True
    assert ev_result.verification_status in {
        EvidenceVerificationStatus.UNCERTAIN,
        EvidenceVerificationStatus.MANUAL_REVIEW_REQUIRED,
    }
    assert ev_result.content_digest

    routing = RoutingAgent().run(
        RoutingInput(text="General civic inquiry", category=None)
    )
    assert routing.recommended_department_code is None
    assert routing.requires_human_review is True

    resolution = ResolutionAgent().run(
        ResolutionInput(text="Unknown issue", category=None)
    )
    assert resolution.no_auto_resolution is True
    assert resolution.status_change_applied is False
    assert resolution.sla_hours is None
    assert resolution.sla_is_verified is False
