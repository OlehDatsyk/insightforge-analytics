"""Shapes of API requests and responses. The TypeScript types of the web app are generated from them."""

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, computed_field

from app.analytics.specs import ChartSpec, Filter, Step
from app.datasets.profile import averaged_name

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Role = Literal["viewer", "analyst", "admin", "owner"]
_COMMON = {"password12", "password123", "1234567890", "qwertyuiop", "qwerty1234", "iloveyou12", "adminadmin"}


def _email(value: str) -> str:
    value = value.strip().lower()
    name, _, domain = value.partition("@")
    if not name or "." not in domain or domain[0] == "." or domain[-1] == "." or any(c.isspace() for c in value):
        raise ValueError("enter a valid email address")
    return value


def _password(value: str) -> str:
    if len(set(value)) < 4 or value.lower() in _COMMON:
        raise ValueError("this password is too easy to guess")
    return value


Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_email)]
NewPassword = Annotated[str, StringConstraints(min_length=10, max_length=200), AfterValidator(_password)]
Password = Annotated[str, StringConstraints(max_length=200)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Ok(BaseModel):
    ok: bool = True


# ---------------------------------------------------------------- account


class RegisterIn(In):
    name: Short
    email: Email
    password: NewPassword
    invitation: str | None = Field(None, max_length=100)


class LoginIn(In):
    email: Email
    password: Password


class UserOut(Out):
    id: uuid.UUID
    email: str
    name: str


class WorkspaceRef(BaseModel):
    id: uuid.UUID
    name: str
    role: Role


class ServerInfo(BaseModel):
    version: str
    max_upload_mb: int
    max_rows: int
    max_columns: int
    allow_registration: bool
    demo_mode: bool


class SessionOut(BaseModel):
    user: UserOut | None
    csrf_token: str
    workspaces: list[WorkspaceRef]
    server: ServerInfo


class AccountIn(In):
    name: Short


class PasswordIn(In):
    current_password: Password
    new_password: NewPassword


class DeleteAccountIn(In):
    password: Password


class LoginSessionOut(BaseModel):
    device: str
    created_at: dt.datetime
    last_seen_at: dt.datetime
    current: bool


# ---------------------------------------------------------------- workspace


class WorkspaceIn(In):
    name: Short


class MemberOut(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    role: Role
    joined_at: dt.datetime


class RoleIn(In):
    role: Role


class InviteIn(In):
    role: Literal["viewer", "analyst", "admin"]


class InvitationOut(Out):
    id: uuid.UUID
    role: Role
    created_at: dt.datetime
    expires_at: dt.datetime


class InvitationCreated(InvitationOut):
    token: str


class TokenIn(In):
    token: str = Field(max_length=100)


class InvitationPreview(BaseModel):
    workspace: str
    role: Role


class AuditOut(BaseModel):
    id: uuid.UUID
    action: str
    target: str
    user: str | None
    created_at: dt.datetime


Provider = Literal["openai", "anthropic", "gemini"]


class AiSettingsOut(BaseModel):
    configured: bool
    provider: Provider | None = None
    model: str | None = None
    key_hint: str | None = None
    share_results: bool = True


class AiSettingsIn(In):
    provider: Provider
    model: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._:/@\-]{1,100}$")]
    api_key: str | None = Field(None, min_length=8, max_length=400, description="Leave out to keep the saved key.")
    share_results: bool = True


class AiKeyIn(In):
    provider: Provider
    api_key: str | None = Field(None, min_length=8, max_length=400)


class AiModels(BaseModel):
    models: list[str]


# ---------------------------------------------------------------- datasets


class ColumnOut(Out):
    position: int
    name: str
    dtype: str
    role: str
    missing: int
    invalid: int
    distinct: int
    profile: dict[str, Any]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def averaged(self) -> bool:
        """Whether an average is a better first choice than a sum."""
        return averaged_name(self.name)


class DatasetOut(Out):
    id: uuid.UUID
    name: str
    description: str
    is_demo: bool
    original_filename: str
    file_kind: str
    size_bytes: int
    status: Literal["queued", "processing", "ready", "failed"]
    error: str | None
    row_count: int | None
    column_count: int | None
    duplicate_rows: int | None
    missing_cells: int | None
    created_at: dt.datetime
    processed_at: dt.datetime | None


class DatasetDetail(DatasetOut):
    source_info: dict[str, Any]
    warnings: list[str]
    options: dict[str, Any]
    columns: list[ColumnOut]
    chart_count: int


class DatasetPage(BaseModel):
    items: list[DatasetOut]
    total: int
    used_bytes: int
    limit_bytes: int


class DatasetPatch(In):
    name: Title | None = None
    description: Description | None = None


class ColumnOverride(In):
    type: Literal["integer", "decimal", "boolean", "date", "datetime", "text"]
    date_order: Literal["dmy", "mdy"] | None = None


class DatasetOptions(In):
    """How the file is read. Saving starts the processing again from the original file."""

    sheet: str | None = Field(None, max_length=100)
    encoding: Literal["utf-8", "cp1252", "cp1250", "cp1251", "koi8-r"] | None = None
    columns: dict[str, ColumnOverride] = Field(default_factory=dict, max_length=1000)


class PreviewIn(In):
    page: int = Field(1, ge=1, le=1_000_000)
    page_size: int = Field(50, ge=1, le=200)
    sort: str | None = Field(None, max_length=200)
    descending: bool = False
    filters: list[Filter] = Field(default_factory=list, max_length=20)


class PreviewOut(BaseModel):
    columns: list[dict[str, str]]
    rows: list[list[Any]]
    total: int
    page: int
    page_size: int


class ValuesOut(BaseModel):
    values: list[Any]
    more: bool


class AnalyzeIn(In):
    step: Step
    save: bool = True


class AnalysisOut(Out):
    id: uuid.UUID
    dataset_id: uuid.UUID
    kind: str
    title: str
    request: dict[str, Any]
    created_at: dt.datetime


# ---------------------------------------------------------------- charts and dashboards


class ChartIn(In):
    name: Title
    dataset_id: uuid.UUID
    spec: ChartSpec


class ChartOut(BaseModel):
    id: uuid.UUID
    name: str
    dataset_id: uuid.UUID
    dataset_name: str
    spec: ChartSpec
    updated_at: dt.datetime
    dashboards: int = 0


class DashboardFilters(In):
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    datasets: dict[uuid.UUID, Annotated[list[Filter], Field(max_length=10)]] = Field(
        default_factory=dict, max_length=20
    )


class WidgetIn(In):
    chart_id: uuid.UUID
    x: int = Field(ge=0, le=11)
    y: int = Field(ge=0, le=1000)
    w: int = Field(ge=1, le=12)
    h: int = Field(ge=1, le=20)


class DashboardIn(In):
    name: Title
    description: Description = ""


class DashboardSave(DashboardIn):
    widgets: list[WidgetIn] = Field(max_length=40)
    filters: DashboardFilters


class DashboardRef(Out):
    id: uuid.UUID
    name: str
    description: str
    updated_at: dt.datetime
    widget_count: int


class WidgetOut(BaseModel):
    id: uuid.UUID
    chart: ChartOut
    x: int
    y: int
    w: int
    h: int


class DashboardOut(DashboardRef):
    widgets: list[WidgetOut]
    filters: DashboardFilters


class DashboardDataIn(In):
    filters: DashboardFilters


class WidgetData(BaseModel):
    data: dict[str, Any] | None = None
    error: str | None = None
    spec: ChartSpec | None = Field(None, description="The chart with the filters of the dashboard, for exports.")


# ---------------------------------------------------------------- assistant and reports


class AskIn(In):
    dataset_id: uuid.UUID
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    conversation_id: uuid.UUID | None = None
    use_ai: bool = True


class MessageOut(Out):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    text: str
    answer: dict[str, Any] | None
    created_at: dt.datetime


class ConversationRef(Out):
    id: uuid.UUID
    title: str
    dataset_id: uuid.UUID | None
    updated_at: dt.datetime


class ConversationOut(ConversationRef):
    messages: list[MessageOut]


class ReportOptions(In):
    metric: str | None = Field(None, max_length=200, description="Main number column")
    aggregation: Literal["sum", "mean"] = "sum"
    date_column: str | None = Field(None, max_length=200)
    grain: Literal["day", "week", "month", "quarter", "year"] = "month"
    group_by: list[str] = Field(default_factory=list, max_length=3)
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    chart_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    include_trend: bool = True
    include_anomalies: bool = True
    include_quality: bool = True
    include_forecast: bool = False
    include_ai: bool = False


class ReportIn(In):
    name: Title
    dataset_id: uuid.UUID
    options: ReportOptions


class ReportRef(Out):
    id: uuid.UUID
    name: str
    dataset_id: uuid.UUID | None
    status: Literal["queued", "processing", "ready", "failed"]
    error: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None


class ReportOut(ReportRef):
    content: dict[str, Any] | None


class Overview(BaseModel):
    datasets: int
    datasets_by_status: dict[str, int]
    rows: int
    charts: int
    dashboards: int
    reports: int
    recent_datasets: list[DatasetOut]
    recent_analyses: list[AnalysisOut]
    recent_dashboards: list[DashboardRef]
    recent_reports: list[ReportRef]
    worker_running: bool
