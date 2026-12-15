from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(min_length=1, max_length=100)
    employee_id: str = Field(min_length=1, max_length=100)
    employee_grade: str = "standard"
    trip_purpose: str | None = None
    travel_start: date | None = None
    travel_end: date | None = None
    vendor: str | None = None
    bill_date: date | None = None
    invoice_number: str | None = None
    amount: float | None = Field(default=None, ge=0)
    category: str | None = None
    bill_text: str | None = None
    bill_text_path: str | None = None


class PersistentClaimInput(ClaimInput):
    """Phase 1 submission shape; operational storage requires company scope."""

    company_id: str = Field(min_length=1, max_length=100)
    # The new persistence route accepts only exact paise precision. The legacy
    # /claims/check schema remains unchanged for compatibility.
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    receipt_filename: str | None = Field(default=None, max_length=255)
    receipt_content_type: str | None = Field(default=None, max_length=128)
    bill_text: str | None = Field(default=None, max_length=200_000)


class PersistentClaimResult(BaseModel):
    persistent_claim_id: str
    claim_id: str
    workflow_status: Literal["SUBMITTED"]
    decision: Literal["APPROVE", "REJECT", "NEEDS_INFO"]
    detected_issues: list[str]
    policy_rules: list[str]
    explanation: str
    review_flags: list[dict[str, str]] = Field(default_factory=list)


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(max_length=1024)


class LoginResponse(BaseModel):
    authenticated: Literal[True] = True


class AuthUserProfile(BaseModel):
    id: str
    email: str


class AuthMembershipProfile(BaseModel):
    id: str
    company_id: str
    company_name: str
    employee_id: str | None
    roles: list[Literal["EMPLOYEE", "FINANCE", "ADMIN"]]


class AuthMeResponse(BaseModel):
    user: AuthUserProfile
    membership: AuthMembershipProfile


class AccountActivationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    activation_token: SecretStr = Field(min_length=43, max_length=43)
    password: SecretStr = Field(min_length=8, max_length=1024)


class AccountActivationResponse(BaseModel):
    activated: Literal[True] = True


class AuthenticatedClaimInput(BaseModel):
    """Claim submission payload; company and employee IDs are never authoritative."""
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(min_length=1, max_length=100)
    company_id: str | None = Field(default=None, max_length=100)
    employee_id: str | None = Field(default=None, max_length=100)
    employee_grade: str | None = Field(default=None, max_length=100)
    trip_purpose: str | None = None
    travel_start: date | None = None
    travel_end: date | None = None
    vendor: str | None = None
    bill_date: date | None = None
    invoice_number: str | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    category: str | None = None
    manager_approval_reference: str | None = Field(default=None, max_length=200)
    train_class: str | None = Field(default=None, max_length=20)
    bill_text: str | None = Field(default=None, max_length=200_000)
    receipt_filename: str | None = Field(default=None, max_length=255)
    receipt_content_type: str | None = Field(default=None, max_length=128)


class ClaimListItem(BaseModel):
    persistent_claim_id: str
    claim_id: str
    employee_id: str
    category: str | None
    manager_approval_reference: str | None = None
    train_class: str | None = None
    amount_paise: int | None
    trip_purpose: str | None
    travel_start: date | None
    travel_end: date | None
    vendor: str | None
    bill_date: date | None
    invoice_number: str | None
    workflow_status: str
    decision: Literal["APPROVE", "REJECT", "NEEDS_INFO"]
    explanation: str
    detected_issues: list[str]
    policy_rules: list[str]
    review_flags: list[dict[str, str]]
    receipt_filename: str | None
    receipt_content_type: str | None
    receipt_source_type: str | None


class ClaimDetailResponse(ClaimListItem):
    receipt_text: str | None


class PolicySourceReference(BaseModel):
    chunk_id: str
    document_name: str
    section_heading: str | None
    page_number: int | None
    relevance_score: float


class AISectionUse(BaseModel):
    chunk_id: str
    summary: str = Field(min_length=1, max_length=600)


class AIFinding(BaseModel):
    rule_reference: str = Field(pattern=r"^B(?:[0-8]|9|10|11)$")
    explanation: str = Field(min_length=1, max_length=1000)


class AIExplanationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plain_language_explanation: str = Field(min_length=1, max_length=4000)
    applicable_sections: list[AISectionUse] = Field(default_factory=list, max_length=8)
    findings: list[AIFinding] = Field(default_factory=list, max_length=9)
    missing_information: list[str] = Field(default_factory=list, max_length=12)
    corrective_actions: list[str] = Field(default_factory=list, max_length=12)
    advisory_observations: list[str] = Field(default_factory=list, max_length=12)


class ClaimAIExplanationResponse(BaseModel):
    deterministic_decision: Literal["APPROVE", "REJECT", "NEEDS_INFO"]
    deterministic_explanation: str
    ai_status: Literal["generated", "fallback", "unavailable", "disabled"]
    ai_generated: bool
    plain_language_explanation: str
    detected_issues: list[str] = Field(default_factory=list)
    applicable_sections: list[AISectionUse] = Field(default_factory=list)
    findings: list[AIFinding] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    corrective_actions: list[str] = Field(default_factory=list)
    advisory_observations: list[str] = Field(default_factory=list)
    sources: list[PolicySourceReference] = Field(default_factory=list)


class AdminEmployeeCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: str = Field(min_length=1, max_length=100)
    department_id: str | None = Field(default=None, max_length=100)
    grade: str = Field(default="standard", min_length=1, max_length=100)


class AdminEmployeeUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_id: str | None = Field(default=None, max_length=100)
    grade: str | None = Field(default=None, min_length=1, max_length=100)


class AdminEmployeeView(BaseModel):
    employee_id: str
    department_id: str | None
    grade: str


class AdminMembershipView(BaseModel):
    membership_id: str
    user_id: str
    email: str
    employee_id: str | None
    enabled: bool
    roles: list[Literal["EMPLOYEE", "FINANCE", "ADMIN"]]
