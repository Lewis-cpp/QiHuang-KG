"""Zero-dependency domain vocabulary, structural patterns, and pure helpers (SSOT)."""

import os
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
CONNECT_KEYS = (
    'host', 'port', 'dbname', 'user', 'password', 'connect_timeout',
    'require_auth', 'sslmode', 'sslrootcert', 'sslcert', 'sslkey',
)
DATASETS = ('bencaodian', 'tcm-mkg')
TYPES = (
    'herb', 'formula', 'pattern', 'text', 'tcm_term',
    'patent_medicine', 'herbal_piece', 'icd11_code', 'medicinal_property',
)
TYPE_LABELS = {
    'herb': 'Herb', 'formula': 'Formula', 'pattern': 'Pattern', 'text': 'Text',
    'tcm_term': 'TcmTerm', 'patent_medicine': 'PatentMedicine', 'herbal_piece': 'HerbalPiece',
    'icd11_code': 'Icd11Code', 'medicinal_property': 'MedicinalProperty',
}
RELATIONS = (
    'CONTAINS', 'ASSOCIATED_WITH_PATTERN', 'CITED_IN', 'HAS_HERBAL_PIECE',
    'ASSOCIATED_WITH_TERM', 'MAPPED_TO_ICD11', 'HAS_MEDICINAL_PROPERTY',
)
ENDPOINT_RULES = {
    'CONTAINS': ('formula', 'herb'),
    'ASSOCIATED_WITH_PATTERN': ('formula', 'pattern'),
    'CITED_IN': (('herb', 'formula'), 'text'),
    'HAS_HERBAL_PIECE': ('patent_medicine', 'herbal_piece'),
    'ASSOCIATED_WITH_TERM': ('patent_medicine', 'tcm_term'),
    'MAPPED_TO_ICD11': ('patent_medicine', 'icd11_code'),
    'HAS_MEDICINAL_PROPERTY': ('herbal_piece', 'medicinal_property'),
}
# Ordered from highest to lowest display priority (used by relational and graph evidence ordering).
EVIDENCE_KINDS = ('source_quote', 'curated', 'bibliographic', 'auto_extracted', 'rule_inferred')
EVIDENCE_ORDER = (
    'CASE kind ' + ' '.join(f"WHEN '{kind}' THEN {rank}" for rank, kind in enumerate(EVIDENCE_KINDS)) + ' END, '
    'CASE WHEN field_path=\'\' THEN 1 ELSE 0 END, field_path COLLATE "C", id'
)
ROLE_ZH = {'jun': '君', 'chen': '臣', 'zuo': '佐', 'shi': '使'}
ROLE_RANK = {role: index for index, role in enumerate(ROLE_ZH)}
EDGE_PROPERTIES = ('role', 'position', 'dosage_raw')

# Hops are (relation, direction) from the start entity; column names come only from this table.
QUERY_TEMPLATES = {
    'formula_herbs': ('formula', [('CONTAINS', 'out')]),
    'herb_formulas': ('herb', [('CONTAINS', 'in')]),
    'formula_patterns': ('formula', [('ASSOCIATED_WITH_PATTERN', 'out')]),
    'herb_patterns_via_formula': ('herb', [('CONTAINS', 'in'), ('ASSOCIATED_WITH_PATTERN', 'out')]),
    'patent_medicine_pieces': ('patent_medicine', [('HAS_HERBAL_PIECE', 'out')]),
    'piece_patent_medicines': ('herbal_piece', [('HAS_HERBAL_PIECE', 'in')]),
    'piece_properties': ('herbal_piece', [('HAS_MEDICINAL_PROPERTY', 'out')]),
}
SAMPLE_FORMULA = 'bencaodian:formula:si_jun_zi_tang'

STUDY_SCHEMA = 'qihuang_study'
STUDY_TAGS = ('配伍心得', '功效记忆', '易混鉴别', '疑难勘误', '其他')
STUDY_ACTIONS = ('INSERT', 'UPDATE', 'DELETE')

BUILD_ID_PATTERN = r'^[a-f0-9]{64}$'
SCHEMA_PATTERN = r'^qihuang_[a-f0-9]{24}$'
EVIDENCE_ID_PATTERN = r'^evidence:[a-f0-9]{64}$'
NOTE_ID_PATTERN = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
ENTITY_PATTERN = r'^(' + '|'.join(DATASETS) + r'):(' + '|'.join(TYPES) + r'):[A-Za-z0-9_.-]{1,160}$'

# Explicit registry of 503 ServiceError codes (services.ERROR_STATUS holds only non-503 mappings).
UNAVAILABLE_ERRORS = frozenset({
    'app_not_configured',
    'postgresql_reader_not_configured',
    'vastbase_reader_not_configured',
    'postgresql_study_not_configured',
    'vastbase_study_not_configured',
    'study_not_initialized',
    'neo4j_not_configured',
    'model_not_configured',
    'invalid_app_config',
    'invalid_model_config',
    'database_unavailable',
    'build_mismatch',
    'neo4j_unavailable',
    'projection_not_ready',
    'model_unavailable',
    'model_busy',
})

# Query word → text.dynasty_zh values of the classics that formulas cite (measured on build cbadd11e…).
DYNASTY_V1 = {
    '汉': ('汉', '东汉', '战国至汉'), '宋': ('宋', '北宋', '南宋'),
    '唐': ('唐',), '金': ('金',), '元': ('元',), '明': ('明',), '清': ('清',), '民国': ('民国',),
    '近代': ('清末民初', '民国'), '现代': ('现代（中华人民共和国）',),
}
NATURE_V1 = {'温': 'warm', '寒': 'cold', '平': 'neutral', '凉': 'cool', '热': 'hot',
             '微寒': 'slightly_cold', '微温': 'slightly_warm', '大寒': 'very_cold'}
ROUTE_V1 = {'口服': 'Oral', '外用': 'Topical', '注射': 'Injection'}
DATASET_V1 = {'本草典': 'bencaodian', '本草典开放数据': 'bencaodian', 'TCM-MKG': 'tcm-mkg'}
REVIEW_V1 = {'已审核': 'editor_reviewed', '编辑已审核': 'editor_reviewed',
             '待审核': 'needs_review', '草稿': 'draft', '未标注': 'unknown'}


def config_dir():
    return Path(os.environ.get('QIHUANG_CONFIG_DIR') or (ROOT / 'config'))


def config_path(name):
    return config_dir() / name


def dynasty(value):
    """Stored dynasty values for a query word or a stored value itself; None outside the table."""
    if value in DYNASTY_V1:
        return DYNASTY_V1[value]
    return (value,) if any(value in values for values in DYNASTY_V1.values()) else None


def enum(table, value):
    """The stored English value for a Chinese or English term; None outside the table."""
    english = {stored.casefold(): stored for stored in table.values()}
    return table.get(value) or english.get(value.casefold())


def chinese(table, stored):
    return next((word for word, value in table.items() if value == stored), stored)


def normalize_text(text):
    return unicodedata.normalize('NFKC', text).strip().casefold()


def resolve_json_pointer(content, pointer):
    """Resolve an RFC 6901 pointer, rejecting invalid escapes, array indices, and non-container steps."""
    if not isinstance(pointer, str):
        raise ValueError(f'Invalid JSON Pointer: {pointer!r}')
    value = content
    if pointer == '':
        return value
    if not pointer.startswith('/'):
        raise ValueError(f'Invalid JSON Pointer: {pointer}')
    for token in pointer[1:].split('/'):
        if re.search(r'~(?![01])', token):
            raise ValueError(f'Invalid JSON Pointer escape: {pointer}')
        token = token.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', token):
                raise ValueError(f'Invalid array index: {pointer}')
            try:
                value = value[int(token)]
            except IndexError as error:
                raise ValueError(f'Array index out of range: {pointer}') from error
        elif isinstance(value, dict):
            try:
                value = value[token]
            except KeyError as error:
                raise ValueError(f'Missing object key: {pointer}') from error
        else:
            raise ValueError(f'Cannot traverse scalar value: {pointer}')
    return value
