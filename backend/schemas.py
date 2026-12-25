"""M1 response contracts; JSON source fields retain their original structure."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend import vocab

# Same shape as the path-parameter pattern in app.py, reused for AI request bodies.
ENTITY_PATTERN = vocab.ENTITY_PATTERN


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Node(BaseModel):
    id: str
    type: str
    label: str


class DatasetSummary(BaseModel):
    id: str
    title: str


class DatasetVersion(DatasetSummary):
    version_label: str


class LiveStatus(BaseModel):
    status: Literal['alive']


class Service(BaseModel):
    model_config = ConfigDict(extra='allow')
    status: str
    code: str | None = None
    message: str | None = None
    queryable: bool | None = None
    projection: str | None = None
    version: str | None = None
    engine: str | None = None
    build_id: str | None = None
    model: str | None = None
    checked_at: str | None = None


class Health(BaseModel):
    status: Literal['ready', 'degraded', 'unavailable']
    services: dict[str, Service]


class Stats(BaseModel):
    build_id: str
    entities: int
    edges: int
    business_records: int
    evidence: int
    entity_types: dict[str, int]
    relations: dict[str, int]
    datasets: list[DatasetVersion]


class SampleEdge(BaseModel):
    id: str
    source_id: str
    target_id: str
    relation: str
    evidence_ids: list[str]


class SampleGraph(BaseModel):
    nodes: list[Node]
    edges: list[SampleEdge]
    build_id: str
    scope: Literal['bootstrap']


class Alias(BaseModel):
    name: str
    source_record_id: str
    field_path: str


class RelationSummary(BaseModel):
    relation: str
    direction: Literal['in', 'out']
    count: int


class EvidencePreview(BaseModel):
    id: str
    kind: str
    field_path: str
    excerpt: str | None


class EvidenceItem(EvidencePreview):
    source_record_id: str


class EntityDetail(Node):
    dataset: DatasetSummary
    category: str | None
    review_status: str
    review_status_raw: str | None
    source_record_id: str
    attributes: dict[str, Any]
    aliases: list[Alias]
    relation_summary: list[RelationSummary]
    evidence_total: int
    evidence_preview: list[EvidencePreview]
    same_name_entities: list[Node]
    build_id: str


class EvidencePage(BaseModel):
    items: list[EvidenceItem]
    total: int
    limit: int
    offset: int
    build_id: str


class Dataset(DatasetSummary):
    version_label: str
    source_url: str
    license_statement: str
    attribution: str


class SourceRecord(BaseModel):
    id: str
    dataset_id: str
    filename: str
    record_key: str
    record_locator: str
    file_sha256: str
    content: dict[str, Any] | None
    content_truncated: bool


class EvidenceEdge(BaseModel):
    id: str
    relation: str
    source: Node
    target: Node


class EntityTarget(BaseModel):
    kind: Literal['entity']
    entity: Node


class EdgeTarget(BaseModel):
    kind: Literal['edge']
    edge: EvidenceEdge


class EvidenceDetail(EvidencePreview):
    target: EntityTarget | EdgeTarget
    raw_value: Any
    source_record: SourceRecord
    dataset: Dataset
    build_id: str


class RelationPath(BaseModel):
    node_ids: list[str]
    edge_ids: list[str]


class RelationEdge(BaseModel):
    id: str
    relation: str
    source_id: str
    target_id: str
    properties: dict[str, Any]
    quality_state: str
    evidence_ids: list[str]


class RelationPage(BaseModel):
    template: Literal[tuple(vocab.QUERY_TEMPLATES)]
    entity_id: str
    paths: list[RelationPath]
    nodes: dict[str, Node]
    edges: dict[str, RelationEdge]
    note: str | None = None
    pattern_count: int | None = None
    total: int
    limit: int
    offset: int
    build_id: str


class Match(BaseModel):
    field: Literal['name', 'alias', 'pinyin', 'translation']
    text: str


class EntityHit(Node):
    dataset_id: str
    category: str | None
    review_status: str
    match: Match | None


class EntityPage(BaseModel):
    items: list[EntityHit]
    total: int
    limit: int
    offset: int
    build_id: str


class NeighborEdge(BaseModel):
    id: str
    relation: str
    properties: dict[str, Any]
    quality_state: str
    evidence_ids: list[str]


class Neighbor(Node):
    category: str | None


class NeighborItem(BaseModel):
    edge: NeighborEdge
    neighbor: Neighbor


class NeighborPage(BaseModel):
    entity_id: str
    relation: str
    direction: Literal['in', 'out']
    items: list[NeighborItem]
    total: int
    limit: int
    offset: int
    build_id: str


class DatasetCounts(BaseModel):
    entities: int
    edges: int
    source_records: int


class DatasetEntry(Dataset):
    counts: DatasetCounts


class DatasetPage(BaseModel):
    items: list[DatasetEntry]
    total: int
    build_id: str


class GraphNode(Node):
    category: str | None
    usage: int  # edges pointing at the node in the graph; a data-coverage count, not clinical frequency


class GraphLimits(BaseModel):
    nodes: int
    edges: int


class GraphPage(BaseModel):
    center: str
    nodes: list[GraphNode]
    edges: list[RelationEdge]
    truncated: bool
    limits: GraphLimits
    relations: list[str]
    relation_counts: list[RelationSummary]
    relation_counts_source: str
    graph_source: Literal['neo4j']
    build_id: str


class NoteSource(BaseModel):
    id: str
    label: str
    fields: dict[str, Any]


class PatternNote(NoteSource):
    evidence_ids: list[str]


class FormulaNotes(BaseModel):
    entity_id: str
    patterns: list[PatternNote]
    herbs: list[NoteSource]
    build_id: str


class AICondition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: str = Field(max_length=40)
    value: str = Field(min_length=1, max_length=40)
    entity_id: str | None = Field(default=None, max_length=200)


class AIQueryRequest(BaseModel):
    """Either a question for the model, or conditions chosen after disambiguation (no model call)."""
    model_config = ConfigDict(extra='forbid')
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    conditions: list[AICondition] | None = Field(default=None, min_length=1, max_length=6)
    target_type: str | None = Field(default=None, max_length=40)
    build_id: str | None = Field(default=None, pattern=vocab.BUILD_ID_PATTERN)

    @model_validator(mode='after')
    def check_mode(self):
        with_conditions = self.conditions is not None
        if (self.question is None) != with_conditions or with_conditions != (self.target_type is not None):
            raise ValueError('请只提供 question，或同时提供 conditions 与 target_type')
        return self


class AIConditionResult(BaseModel):
    field: str
    value: str
    entity_id: str | None
    label: str


class AIChoice(BaseModel):
    field: str
    value: str
    items: list[EntityHit]


class AIResults(BaseModel):
    items: list[EntityHit]
    total: int


class AIQueryResult(BaseModel):
    status: Literal['ok', 'ambiguous', 'unresolved', 'unsupported']
    target_type: str
    conditions: list[AIConditionResult]
    unsupported: list[str]
    candidates: list[AIChoice] | None
    suggestions: list[AIChoice] | None
    coverage_note: str | None
    results: AIResults | None
    model: str | None
    prompt_version: str | None
    build_id: str


class AIExplainRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    entity_id: Annotated[str, StringConstraints(pattern=ENTITY_PATTERN)]
    build_id: str | None = Field(default=None, pattern=vocab.BUILD_ID_PATTERN)


class ExplainSentence(BaseModel):
    text: str
    refs: list[str]
    citations: list[str]


class ExplainSection(BaseModel):
    heading: str
    sentences: list[ExplainSentence]


class ExplainMaterial(BaseModel):
    model_config = ConfigDict(extra='allow')
    ref: str
    kind: Literal['attributes', 'composition', 'pattern', 'source']
    text: str
    evidence_ids: list[str]


class AIExplainResult(BaseModel):
    status: Literal['ok', 'explanation_unavailable']
    entity_id: str
    sections: list[ExplainSection]
    insufficient: list[str]
    materials: list[ExplainMaterial]
    failure: list[str] | None
    attempts: int
    model: str | None
    prompt_version: str
    usage: list[dict[str, Any] | None]
    build_id: str


StudyTag = Literal[vocab.STUDY_TAGS]
StudyAction = Literal[vocab.STUDY_ACTIONS]


class StudyNoteCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    build_id: Annotated[str, StringConstraints(pattern=vocab.BUILD_ID_PATTERN)]
    entity_id: Annotated[str, StringConstraints(pattern=ENTITY_PATTERN)]
    related_entity_id: Annotated[str, StringConstraints(pattern=ENTITY_PATTERN)] | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    tag: StudyTag
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]

    @model_validator(mode='after')
    def check_distinct_entities(self):
        if self.related_entity_id is not None and self.related_entity_id == self.entity_id:
            raise ValueError('对比实体不能与主实体相同')
        return self


class StudyNoteUpdate(StudyNoteCreate):
    version: int = Field(ge=1)


class StudyNote(BaseModel):
    id: str
    entity_id: str
    entity_label: str
    entity_type: str
    related_entity_id: str | None
    title: str
    tag: StudyTag
    content: str
    version: int
    created_at: str
    updated_at: str


class StudyTagSummary(BaseModel):
    tag: StudyTag
    note_count: int
    last_updated_at: str | None


class StudyNotesPage(BaseModel):
    items: list[StudyNote]
    total: int
    page: int
    page_size: int
    tag_summary: list[StudyTagSummary]
    build_id: str


class StudySaveResult(BaseModel):
    note: StudyNote
    graph_synced: bool
    build_id: str


class StudyDeleteResult(BaseModel):
    deleted_id: str
    graph_synced: bool
    build_id: str


class StudyAuditItem(BaseModel):
    audit_id: int
    note_id: str
    entity_id: str
    action: StudyAction
    old_title: str | None
    new_title: str | None
    changed_at: str


class StudyAuditPage(BaseModel):
    items: list[StudyAuditItem]
    build_id: str


class StudyRelatedItem(BaseModel):
    note: StudyNote
    relation: str
    source_id: str


class StudyRelatedPage(BaseModel):
    items: list[StudyRelatedItem]
    build_id: str
