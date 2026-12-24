"""M4 AI query: whitelist checks, entity resolution and parameterized SQL over model-proposed conditions."""

from collections import Counter, OrderedDict
from pathlib import Path
import threading

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend import model_client, queries, services, vocab

QUERY_PROMPT = 'query_v1'
QUERY_SYSTEM = (Path(__file__).parent / 'prompts' / f'{QUERY_PROMPT}.md').read_text(encoding='utf-8')

TARGETS = ('formula', 'herb', 'patent_medicine', 'herbal_piece')
# Field → target types it applies to (spec §7.1); any other combination is unsupported.
FIELDS = {
    'name_contains': TARGETS, 'category': ('formula', 'herb'),
    'dataset': TARGETS, 'review_status': TARGETS,
    'includes_herb': ('formula', 'patent_medicine'), 'excludes_herb': ('formula', 'patent_medicine'),
    'associated_pattern': ('formula',), 'source_dynasty': ('formula',),
    'herb_nature': ('herb',), 'route': ('patent_medicine',),
}
LABELS = {
    'name_contains': '名称包含 {}', 'category': '分类 = {}',
    'dataset': '来源数据集 = {}', 'review_status': '审核状态 = {}',
    'includes_herb': '包含 {}',
    'excludes_herb': '来源未记录含有 {}',
    'associated_pattern': '关联证候 = {}', 'source_dynasty': '出处朝代 = {}', 'herb_nature': '药性 = {}',
    'route': '给药途径 = {}',
}
HERB_FIELDS = ('includes_herb', 'excludes_herb')
ENTITY_FIELDS = HERB_FIELDS + ('associated_pattern',)
HERB_LINKS = {'formula': ('CONTAINS', 'herb'), 'patent_medicine': ('HAS_HERBAL_PIECE', 'herbal_piece')}
ENUMS = {'herb_nature': (vocab.NATURE_V1, 'nature'), 'route': (vocab.ROUTE_V1, 'Routes_of_administration')}
COLUMN_ENUMS = {'dataset': (vocab.DATASET_V1, 'dataset_id'), 'review_status': (vocab.REVIEW_V1, 'review_status')}
RESULT_LIMIT = 50
COVERAGE_NOTE = '出处朝代覆盖本草典 112 首方剂；证候关联仅覆盖其中 56 首。'
DATASET_SCOPE_NOTE = '本草典收录经典方剂与中药；TCM-MKG 收录中成药与饮片。'
EXCLUSION_NOTE = ('无任何组成记录的条目归为成分未知，已从结果中排除。'
                  '其余条目仅表示来源未记录所选药味，不能据此认定实际不含。')
NOT_CONVERTED = '问题中有部分内容未能转换为条件'


class Condition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: str = Field(max_length=40)
    value: str = Field(min_length=1, max_length=40)


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    target_type: str
    conditions: list[Condition] = Field(max_length=6)
    unsupported: list[str]


def parse_output(data):
    """The model's JSON as plain dicts; only a broken structure fails, unknown names are handled by check()."""
    try:
        return ModelOutput.model_validate(data).model_dump()
    except ValidationError:
        raise services.ServiceError('model_invalid_response', '模型响应不符合 JSON 接口约定') from None


def link(field, target_type):
    """(relation, entity type) an entity-valued field resolves against."""
    return ('ASSOCIATED_WITH_PATTERN', 'pattern') if field == 'associated_pattern' else HERB_LINKS[target_type]


def stored_value(field, value):
    if field == 'source_dynasty':
        return vocab.dynasty(value)
    if field in ENUMS:
        return vocab.enum(ENUMS[field][0], value)
    if field in COLUMN_ENUMS:
        return vocab.enum(COLUMN_ENUMS[field][0], value)
    return value


def check(target_type, conditions, unsupported=()):
    """Split conditions into whitelisted ones with stored values, and unsupported descriptions."""
    unsupported = list(unsupported)
    if target_type not in TARGETS:
        return [], unsupported + ['查询对象不在支持范围内']
    counts = Counter(item['field'] for item in conditions)
    kept = []
    for item in conditions:
        field, value = item['field'], item['value'].strip()
        stored = stored_value(field, value) if value else None
        # A repeated single-valued field has no defined meaning; drop every copy rather than pick one.
        if field not in LABELS:
            # An unknown field name is model text; never echo it (spec §7.1).
            if NOT_CONVERTED not in unsupported:
                unsupported.append(NOT_CONVERTED)
        elif target_type not in FIELDS[field] or stored is None or (counts[field] > 1 and field not in HERB_FIELDS):
            unsupported.append(LABELS[field].format(value))
        else:
            kept.append(dict(field=field, value=value, stored=stored,
                             entity_id=item.get('entity_id') if field in ENTITY_FIELDS else None))
    return kept, unsupported


def label(item):
    field, stored = item['field'], item['stored']
    if field == 'source_dynasty':
        shown = '、'.join(stored)
    elif field in ENUMS:
        shown = vocab.chinese(ENUMS[field][0], stored)
    elif field in COLUMN_ENUMS:
        shown = vocab.chinese(COLUMN_ENUMS[field][0], stored)
    else:
        shown = item['value']
    return LABELS[field].format(shown)


_CATEGORY_LOCK = threading.Lock()
_CATEGORY_CACHE = OrderedDict()
_CATEGORY_MAXSIZE = 8


def categories(c, target_type, build=None):
    if build is None:
        build = queries.current_build(c)
    key = (build, target_type)
    with _CATEGORY_LOCK:
        cached = _CATEGORY_CACHE.get(key)
        if cached is not None:
            _CATEGORY_CACHE.move_to_end(key)
            return list(cached)
    c.execute('SELECT category FROM entity WHERE type=%s AND category IS NOT NULL GROUP BY category '
              'ORDER BY category COLLATE "C"', (target_type,))
    values = tuple(row['category'] for row in c.fetchall())
    with _CATEGORY_LOCK:
        _CATEGORY_CACHE[key] = values
        _CATEGORY_CACHE.move_to_end(key)
        while len(_CATEGORY_CACHE) > _CATEGORY_MAXSIZE:
            _CATEGORY_CACHE.popitem(last=False)
    return list(values)


def candidates(c, kind, value):
    """Entities of one type whose name or alias is exactly `value`; 熟地黄 is one piece's name and another's alias."""
    norm = queries.normalize_query(value)
    c.execute('SELECT ' + queries.ENTITY_COLUMNS + ' FROM entity e WHERE e.type=%s AND (e.name_norm=%s OR EXISTS '
              '(SELECT 1 FROM alias a WHERE a.entity_id=e.id AND a.name_norm=%s)) ORDER BY e.id', (kind, norm, norm))
    return c.fetchall()


def fragment(target_type, item):
    """A fixed SQL condition on entity e and its bound parameters; no condition text enters the SQL."""
    field = item['field']
    if field == 'name_contains':
        sub = '%' + queries.like_escape(queries.normalize_query(item['value'])) + '%'
        return ('(e.name_norm LIKE %s OR EXISTS (SELECT 1 FROM alias a WHERE a.entity_id=e.id AND a.name_norm LIKE %s))',
                [sub, sub])
    if field == 'category':
        return 'e.category=%s', [item['stored']]
    if field == 'dataset':
        return 'e.dataset_id=%s', [item['stored']]
    if field == 'review_status':
        return 'e.review_status=%s', [item['stored']]
    if field in ENTITY_FIELDS:
        clause = 'EXISTS (SELECT 1 FROM edge x WHERE x.source_id=e.id AND x.relation=%s AND x.target_id=%s)'
        return ('NOT ' if field == 'excludes_herb' else '') + clause, [link(field, target_type)[0], item['entity_id']]
    # shortcut: attributes_json is parsed per row (365 herbs, ~9,000 patent medicines); index it if M5 timings need.
    # CAST(text AS json) instead of a jsonb cast keeps the SQL shared with Vastbase (m6-spec §1.1).
    if field == 'source_dynasty':
        return ("EXISTS (SELECT 1 FROM edge x JOIN entity t ON t.id=x.target_id WHERE x.source_id=e.id "
                "AND x.relation='CITED_IN' AND CAST(t.attributes_json AS json)->>'dynasty_zh'=ANY(%s))",
                [list(item['stored'])])
    return 'CAST(e.attributes_json AS json)->>%s=%s', [ENUMS[field][1], item['stored']]


def run(c, target_type, conditions):
    clauses, params = ['e.type=%s'], [target_type]
    fields = {item['field'] for item in conditions}
    # A missing ingredient list is unknown. A positive match already proves the list exists.
    if 'excludes_herb' in fields and 'includes_herb' not in fields:
        clauses.append('EXISTS (SELECT 1 FROM edge x WHERE x.source_id=e.id AND x.relation=%s)')
        params.append(HERB_LINKS[target_type][0])
    for item in conditions:
        clause, values = fragment(target_type, item)
        clauses.append(clause)
        params += values
    where = ' FROM entity e WHERE ' + ' AND '.join(clauses)
    c.execute('SELECT count(*) AS total' + where, params)
    total = c.fetchone()['total']
    c.execute('SELECT ' + queries.ENTITY_COLUMNS + where + ' ORDER BY e.name_norm COLLATE "C", e.id LIMIT %s',
              params + [RESULT_LIMIT])
    return dict(items=[dict(row, match=None) for row in c.fetchall()], total=total)


def answer(target_type, conditions, unsupported=(), build_id=None):
    """Check, resolve and run conditions; the /ai/query response fields other than model metadata.

    A condition may carry the entity_id chosen after disambiguation; it must be one of the value's candidates.
    """
    kept, unsupported = check(target_type, conditions, unsupported)
    result = dict(status='unsupported', target_type=target_type if target_type in TARGETS else '',
                  conditions=[], unsupported=unsupported,
                  candidates=None, suggestions=None, coverage_note=None, results=None)
    with services.relational(build_id) as c:
        build = queries.current_build(c)
        result['build_id'] = build
        resolved, ambiguous, missing = [], [], []
        for item in kept:
            if item['field'] == 'category' and item['stored'] not in categories(c, target_type, build):
                unsupported.append(LABELS['category'].format(item['value']))
                continue
            if item['field'] in ENTITY_FIELDS:
                kind = link(item['field'], target_type)[1]
                rows = candidates(c, kind, item['value'])
                if item['entity_id'] is not None:
                    rows = [row for row in rows if row['id'] == item['entity_id']]
                    if not rows:
                        raise services.ServiceError('invalid_query', f"所选实体不是“{item['value']}”的候选")
                if len(rows) == 1:
                    item['entity_id'] = rows[0]['id']
                elif rows:
                    ambiguous.append(dict(field=item['field'], value=item['value'],
                                          items=[dict(row, match=None) for row in rows]))
                else:
                    missing.append(dict(field=item['field'], value=item['value'],
                                        items=queries.search_page(c, item['value'], kind, limit=5)['items']))
            resolved.append(item)
        result['conditions'] = [dict(field=item['field'], value=item['value'], entity_id=item['entity_id'],
                                     label=label(item)) for item in resolved]
        result['candidates'], result['suggestions'] = ambiguous or None, missing or None
        if ambiguous or missing:
            result['status'] = 'ambiguous' if ambiguous else 'unresolved'
            return result
        chosen = {field: {item['entity_id'] for item in resolved if item['field'] == field} for field in HERB_FIELDS}
        if not resolved or chosen['includes_herb'] & chosen['excludes_herb']:
            if resolved:
                unsupported.append('同一味药既要求包含又要求不含')
            return result
        result['results'] = run(c, target_type, resolved)
    notes = []
    if any(item['field'] in ('source_dynasty', 'associated_pattern') for item in resolved):
        notes.append(COVERAGE_NOTE)
    if any(item['field'] == 'dataset' for item in resolved):
        notes.append(DATASET_SCOPE_NOTE)
    if chosen['excludes_herb']:
        notes.append(EXCLUSION_NOTE)
    result['coverage_note'] = ''.join(notes) or None
    result['status'] = 'ok'
    return result


def ask(question, build_id=None):
    """/ai/query for a question: the model proposes conditions, answer() decides what runs.

    The model call stays outside the read-only transaction; answer() reopens it pinned to the same build.
    """
    with services.relational(build_id) as c:
        build = queries.current_build(c)
        system = QUERY_SYSTEM.replace('{formula_categories}', '、'.join(categories(c, 'formula', build))).replace(
            '{herb_categories}', '、'.join(categories(c, 'herb', build)))
    # Dropping the closing marker keeps the whole question inside the data delimiters.
    content = '<question>\n' + question.replace('</question>', '') + '\n</question>'
    data, meta = model_client.complete_json(system, content, log=dict(
        endpoint='query', prompt_version=QUERY_PROMPT, question=question))
    output = parse_output(data)
    # The page shows `unsupported`; keep only fragments of the question so the model cannot answer through it.
    quoted = [text.strip() for text in output['unsupported'] if text.strip() and text.strip() in question]
    if len(quoted) < len(output['unsupported']):
        quoted.append(NOT_CONVERTED)
    return dict(answer(output['target_type'], output['conditions'], quoted, build),
                model=meta['model'], prompt_version=QUERY_PROMPT)
