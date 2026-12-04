import type { EntityType } from './api/types'

// spec §5.6: per-type field order and Chinese labels. Keys come from attributes_json in the current batch.
// A configured `X_zh` field can show its `X_en` sibling when bilingual mode is enabled; unlisted keys go to "其他属性".

export const fieldLabels: Record<string, [string, string][]> = {
  formula: [
    ['name_pinyin', '拼音'], ['name_en', '英文名'], ['subcategory', '子分类'], ['source_text_key', '出处'],
    ['source_chapter', '出处篇章'], ['treatment_principle', '治法'], ['preparation_zh', '制法'],
    ['modifications', '加减'], ['rhyme', '方歌'], ['description_zh', '说明'],
  ],
  herb: [
    ['name_pinyin', '拼音'], ['name_latin', '拉丁名'], ['name_en', '英文名'], ['nature', '性'], ['flavors', '味'],
    ['actions', '功效'], ['indications', '主治'], ['dosage_range', '用量范围'], ['processing_methods', '炮制'],
    ['classical_references', '古籍记载'], ['pharmacology', '药理'], ['description_zh', '说明'],
  ],
  pattern: [
    ['name_pinyin', '拼音'], ['name_en', '英文名'], ['cardinal_symptoms', '主症'], ['secondary_symptoms', '次症'],
    ['tongue', '舌象'], ['pulse', '脉象'], ['etiology_zh', '病因'], ['pathomechanism_zh', '病机'],
    ['treatment_principle', '治法'], ['organ_systems', '相关脏腑'], ['description_zh', '说明'],
  ],
  text: [
    ['title_pinyin', '拼音'], ['title_en', '英文名'], ['author', '作者'], ['dynasty_zh', '朝代'],
    ['approximate_date', '成书年代'], ['tradition', '学派'], ['significance', '学术地位'], ['description_zh', '说明'],
  ],
  patent_medicine: [['Pinyin_term', '拼音'], ['Routes_of_administration', '给药途径']],
  herbal_piece: [['Chinese_synonyms', '中文异名'], ['Pinyin_term', '拼音'], ['English_term', '英文名'], ['Sources', '来源']],
  tcm_term: [
    ['Chinese_group', '中文分组'], ['English_group', '英文分组'], ['Pinyin_term', '拼音'],
    ['Chinese_synonyms', '中文同义词'], ['English_term', '英文名'], ['Synonyms', '英文同义词'],
    ['English_definition_description', '英文定义'],
  ],
  icd11_code: [['code', '编码']],
  medicinal_property: [['class', '类别'], ['name', '名称']],
} satisfies Record<EntityType, [string, string][]>

// Pure-English auxiliary fields hidden unless the reader enables "显示英文对照".
export const englishOnlyFields = new Set<string>([
  'name_en',
  'title_en',
  'English_term',
  'English_group',
  'Synonyms',
  'English_definition_description',
])

// Long fields shown in a collapsed block instead of inline.
export const collapsedFields: Record<string, string[]> = { text: ['passages'] }

// spec §5.0 item 5: source safety text, shown in its own section with a fixed notice.
export const safetyFields: [string, string][] = [
  ['contraindications_zh', '禁忌'], ['safety_notes_zh', '安全提示'], ['pregnancy', '孕期'],
  ['lactation', '哺乳期'], ['pediatric', '儿童'], ['acute_use_note', '急症使用说明'],
]

// Shown elsewhere on the page (header title, category, or entity ID), so never repeated as attributes.
export const hiddenFields = [
  'category',
  'Chinese_patent_medicine',
  'Chinese_herbal_pieces',
  'Chinese_term',
  'CPM_ID',
  'CHP_ID',
  'TCMT_ID',
]

// Canonical Chinese titles for classical & reference text keys across bencaodian.
export const sourceTextNames: Record<string, string> = {
  bei_ji_qian_jin_yao_fang: '备急千金要方',
  ben_cao_cong_xin: '本草从新',
  ben_cao_gang_mu: '本草纲目',
  ben_cao_gang_mu_shi_yi: '本草纲目拾遗',
  ben_cao_shi_yi: '本草拾遗',
  ben_cao_tu_jing: '本草图经',
  ben_cao_yan_yi: '本草衍义',
  ben_cao_zai_xin: '本草再新',
  ben_cao_zheng_yi: '本草正义',
  bensky_mm_3e: 'Bensky 中药学（第3版）',
  bin_hu_mai_xue: '濒湖脉学',
  chong_ding_tong_su_shang_han_lun: '重订通俗伤寒论',
  ci_shi_nan_zhi: '此事难知',
  dan_xi_xin_fa: '丹溪心法',
  dian_nan_ben_cao: '滇南本草',
  fu_qing_zhu_nv_ke: '傅青主女科',
  fu_ren_da_quan_liang_fang: '妇人大全良方',
  guang_xi_zhong_yao_zhi: '广西中药志',
  hai_yao_ben_cao: '海药本草',
  huang_di_nei_jing: '黄帝内经',
  ji_sheng_fang: '济生方',
  jia_you_ben_cao: '嘉祐本草',
  jiao_zhu_fu_ren_liang_fang: '校注妇人良方',
  jin_gui_yao_lue: '金匮要略',
  jing_yue_quan_shu: '景岳全书',
  kai_bao_ben_cao: '开宝本草',
  lan_shi_mi_cang: '兰室秘藏',
  lin_zheng_zhi_nan_yi_an: '临证指南医案',
  ling_nan_cai_yao_lu: '岭南采药录',
  ming_yi_bie_lu: '名医别录',
  nan_jing_min_jian_yao_cao: '南京民间药草',
  nei_ke_zhai_yao: '内科摘要',
  pi_wei_lun: '脾胃论',
  pu_ji_ben_shi_fang: '普济本事方',
  ri_hua_zi_ben_cao: '日华子本草',
  shang_han_liu_shu: '伤寒六书',
  shang_han_lun: '伤寒论',
  she_sheng_zhong_miao_fang: '摄生众妙方',
  shen_nong_ben_cao_jing: '神农本草经',
  si_bu_yi_dian: '四部医典',
  su_wen_bing_ji_qi_yi_bao_ming_ji: '素问病机气宜保命集',
  tai_ping_hui_min_he_ji_ju_fang: '太平惠民和剂局方',
  tang_ben_cao: '唐本草',
  tong_su_shang_han_lun: '通俗伤寒论',
  wai_ke_zheng_zhi_quan_sheng_ji: '外科证治全生集',
  wai_ke_zheng_zong: '外科正宗',
  wen_bing_tiao_bian: '温病条辨',
  wen_re_jing_wei: '温热经纬',
  xian_dai_shi_yong_zhong_yao: '现代实用中药',
  xiao_er_yao_zheng_zhi_jue: '小儿药证直诀',
  xin_xiu_ben_cao: '新修本草',
  xu_ming_yi_lei_an: '续名医类案',
  yao_xing_lun: '药性论',
  yi_fang_ji_jie: '医方集解',
  yi_fang_kao: '医方考',
  yi_lin_gai_cuo: '医林改错',
  yi_xue_zhong_zhong_can_xi_lu: '医学衷中参西录',
  yin_shan_zheng_yao: '饮膳正要',
  za_bing_zheng_zhi_xin_yi: '杂病证治新义',
  zheng_ti_lei_yao: '正体类要',
  zhong_hua_ben_cao: '中华本草',
  zhong_yao_xue: '中药学',
  zhong_yao_zhi: '中药志',
}

const meridianLabels: Record<string, string> = {
  heart: '心经', liver: '肝经', spleen: '脾经', lung: '肺经', kidney: '肾经', pericardium: '心包经',
  gallbladder: '胆经', stomach: '胃经', small_intestine: '小肠经', large_intestine: '大肠经',
  bladder: '膀胱经', triple_burner: '三焦经', san_jiao: '三焦经', sanjiao: '三焦经',
}

const medicinalPropertyLabels: Record<string, string> = {
  'Astringent medicinal': '涩',
  'Bitter medicinal': '苦',
  'Pungent medicinal': '辛',
  'Salty medicinal': '咸',
  'Sour medicinal': '酸',
  'Sweet medicinal': '甘',
  'Cold therapeutic': '寒',
  'Cool therapeutic': '凉',
  'Hot therapeutic': '热',
  'Neutral therapeutic': '平',
  'Warm therapeutic': '温',
  'Bladder meridian': '膀胱经',
  'Gallbladder meridian': '胆经',
  'Heart meridian': '心经',
  'Kidney meridian': '肾经',
  'Large intestine meridian': '大肠经',
  'Liver meridian': '肝经',
  'Lung meridian': '肺经',
  'Pericardium meridian': '心包经',
  'Small intestine meridian': '小肠经',
  'Spleen meridian': '脾经',
  'Stomach meridian': '胃经',
  'Triple burner meridian': '三焦经',
}

export const precautionStatuses: Record<string, string> = {
  contraindicated: '禁用',
  avoid: '忌用',
  caution: '慎用',
}

export const valueLabels: Record<string, Record<string, string>> = {
  nature: {
    very_cold: '大寒', cold: '寒', slightly_cold: '微寒', cool: '凉', slightly_cool: '微凉', neutral: '平',
    slightly_warm: '微温', warm: '温', hot: '热', very_hot: '大热',
  },
  flavors: {
    sour: '酸', bitter: '苦', slightly_bitter: '微苦', sweet: '甘', slightly_sweet: '微甘', acrid: '辛',
    pungent: '辛', salty: '咸', bland: '淡', astringent: '涩',
  },
  organ_systems: {
    heart: '心', liver: '肝', spleen: '脾', lung: '肺', kidney: '肾', pericardium: '心包', gallbladder: '胆',
    stomach: '胃', small_intestine: '小肠', large_intestine: '大肠', bladder: '膀胱',
    triple_burner: '三焦', san_jiao: '三焦', sanjiao: '三焦',
  },
  meridians: meridianLabels,
  channels: meridianLabels,
  meridian_tropism: meridianLabels,
  tradition: {
    materia_medica: '本草学',
  },
  Sources: {
    Viridiplantae: '植物来源',
    Metazoa: '动物来源',
    Fungi: '真菌来源',
    Algae: '藻类来源',
    Mineral: '矿物来源',
    'root of Membranous Milkvetch': '膜荚黄芪根',
  },
  class: {
    'Medicinal flavor': '五味',
    'Meridian tropism': '归经',
    'Therapeutic nature': '四气',
  },
  Class: {
    'Medicinal flavor': '五味',
    'Meridian tropism': '归经',
    'Therapeutic nature': '四气',
  },
  name: medicinalPropertyLabels,
  Medicinal_properties: medicinalPropertyLabels,
  source_text_key: sourceTextNames,
  text_key: sourceTextNames,
  source_key: sourceTextNames,
  source: sourceTextNames,
  category: precautionStatuses,
}

export function lookupValueLabel(field: string | undefined, raw: string): string | undefined {
  if (!field) return sourceTextNames[raw]
  const direct = valueLabels[field]?.[raw]
  if (direct) return direct
  const normalized = raw.trim().toLowerCase().replace(/[\s-]+/g, '_')
  return valueLabels[field]?.[normalized] ?? valueLabels.organ_systems?.[normalized]
}

// Routes keep the source value next to the translation (spec §5.6).
export const routeNames: Record<string, string> = { Oral: '口服', Topical: '外用', Injection: '注射' }

// Labels for keys inside nested source objects and unconfigured "其他属性" fields; unknown keys are shown as-is.
export const subKeyLabels: Record<string, string> = {
  min: '最小', max: '最大', unit: '单位', notes: '说明', note: '说明', add: '加', remove: '减',
  condition: '症状', rationale: '理由', classification: '品级', passage: '原文', text_key: '古籍',
  body: '舌质', coating: '舌苔', type: '类型', pinyin: '拼音', summary: '概述', evidence_notes: '依据',
  source: '来源', source_key: '来源', chapter: '篇章', title: '标题', text: '原文', annotations: '注释',
  phrase: '词句', target: '对象', is_primary: '主要', method: '方法', purpose: '目的', category: '分类',
  name: '名称', class: '类别', Class: '类别', effect: '作用', indication: '适应证', evidence_level: '证据等级',
  active_constituents: '主要成分', modern_clinical_uses: '现代临床应用',
  // Merged from AttributeValue nested object keys & extra batch fields
  text_zh: '原文', gloss_en: '英译', attribution: '出处',
  title_zh: '篇名', title_en: '英文篇名',
  translation_zh: '白话解', translation_en: '英译',
  context_zh: '古方记载', context_en: '英文说明',
  explanation_zh: '方义', explanation_en: '英文方义',
  reviewer: '审校', last_reviewed: '审校日期', status: '状态',
  approximate_year: '成书年份', wikidata_id: 'Wikidata 编号',
  CPM_ID: '中成药编号', CHP_ID: '饮片编号', TCMT_ID: '术语编号',
  Chinese_patent_medicine: '中成药名', Chinese_herbal_pieces: '饮片名', Chinese_term: '中文术语',
  Dosage_ratio: '配比', x_rank: '横轴序号', y_rank: '纵轴序号',
}
