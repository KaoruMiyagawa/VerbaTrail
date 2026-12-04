export const officialResourceGroups = [
  {
    id: 'ielts',
    label: '雅思官方',
    sites: [
      {
        name: 'IELTS',
        section: '分数说明与评分标准',
        url: 'https://ielts.org/take-a-test/your-results/ielts-scoring-in-detail',
        home: 'https://ielts.org/',
      },
      {
        name: 'British Council',
        section: '免费听说读写模考',
        url: 'https://takeielts.britishcouncil.org/prepare/ielts-free-practice-mock-tests',
        home: 'https://takeielts.britishcouncil.org/',
      },
      {
        name: 'Cambridge English',
        section: '样题与备考资料',
        url: 'https://www.cambridgeenglish.org/exams-and-tests/ielts/preparation/',
        home: 'https://www.cambridgeenglish.org/',
      },
    ],
  },
  {
    id: 'reports',
    label: '研究报告',
    sites: [
      {
        name: 'UNESCO',
        section: '全球教育监测报告',
        url: 'https://www.unesco.org/gem-report/en/publications',
        home: 'https://www.unesco.org/en',
      },
      {
        name: 'OECD',
        section: 'PISA 教育研究报告',
        url: 'https://www.oecd.org/en/about/programmes/pisa/pisa-publications.html',
        home: 'https://www.oecd.org/en.html',
      },
      {
        name: 'WHO',
        section: '公共卫生事实清单',
        url: 'https://www.who.int/news-room/fact-sheets',
        home: 'https://www.who.int/',
      },
    ],
  },
  {
    id: 'libraries',
    label: '开放文献库',
    sites: [
      {
        name: 'PubMed Central',
        section: '健康与生命科学全文期刊',
        url: 'https://pmc.ncbi.nlm.nih.gov/journals/',
        home: 'https://pmc.ncbi.nlm.nih.gov/',
      },
      {
        name: 'arXiv',
        section: '科技与社会预印本',
        url: 'https://arxiv.org/list/cs.CY/recent',
        home: 'https://arxiv.org/',
      },
      {
        name: 'Crossref',
        section: '论文出版记录与 DOI',
        url: 'https://search.crossref.org/',
        home: 'https://www.crossref.org/',
      },
    ],
  },
] as const;

export const readingTopics = [
  { id: 'education', label: '教育科技', query: 'technology in education' },
  { id: 'environment', label: '环境城市', query: 'cities and climate change' },
  { id: 'health', label: '健康生活', query: 'physical activity and public health' },
] as const;

export type ReadingTopic = typeof readingTopics[number]['id'];

const readingSources = [
  {
    title: 'Technology in education', publisher: 'UNESCO', year: 2023, topic: 'education',
    description: '对比科技改善教育机会的条件，以及它可能带来的差距。',
    practice: '写作 Task 2：用一个具体例子，把设备投入与实际学习成效区分开。',
    url: 'https://gem-report-2023.unesco.org/technology-in-education/',
    terms: '教育 科技 人工智能 school teaching digital technology online learning artificial intelligence',
  },
  {
    title: 'PISA 2022 Results: Learning During – and From – Disruption', publisher: 'OECD', year: 2023, topic: 'education',
    description: '查看教育系统如何度过学校停课，并比较学生学习适应能力。',
    practice: '阅读：在执行摘要中标出结论、证据和结论适用范围。',
    url: 'https://www.oecd.org/en/publications/pisa-2022-results-volume-ii_a97db61c-en.html',
    terms: '教育 学校 远程学习 students school resilience remote teaching',
  },
  {
    title: 'Climate Change 2023: Summary for Policymakers', publisher: 'IPCC', year: 2023, topic: 'environment',
    description: '读气候影响与应对措施，留意科学写作如何表达确定程度。',
    practice: '阅读：对比两条结论的限定词，判断转述是否扩大了原意。',
    url: 'https://www.ipcc.ch/report/ar6/syr/summary-for-policymakers/',
    terms: '气候 环境 生态 climate change mitigation adaptation sustainability',
  },
  {
    title: 'World Cities Report 2024: Cities and Climate Action', publisher: 'UN-Habitat', year: 2024, topic: 'environment',
    description: '从城市规划角度看交通、住房和降碳之间的取舍。',
    practice: '口语 Part 3：给出一个城市交通方案，说明谁受益、条件是什么。',
    url: 'https://unhabitat.org/knowledge/publications/world-cities-report-2024-cities-and-climate-action',
    terms: '城市 公共交通 住房 环境 public transport urban planning climate action housing',
  },
  {
    title: 'Physical activity', publisher: 'WHO', topic: 'health',
    description: '阅读运动、公共健康及活动机会的关系。',
    practice: '口语 Part 3：比较个人选择与学校或社区能提供的支持。',
    url: 'https://www.who.int/news-room/fact-sheets/detail/physical-activity',
    terms: '体育 健康 运动 exercise physical activity public health inactivity',
  },
  {
    title: 'Food Waste Index Report 2024', publisher: 'UNEP', year: 2024, topic: 'health',
    description: '比较家庭、餐饮和零售端的食物浪费。',
    practice: '写作 Task 2：用一个场景解释为什么浪费产生，再给出可行的干预。',
    url: 'https://www.unep.org/resources/publication/food-waste-index-report-2024',
    terms: '食品 生活 浪费 环境 food waste consumption retail sustainability',
  },
] satisfies {
  title: string; publisher: string; year?: number; topic: ReadingTopic; description: string;
  practice: string; url: string; terms: string;
}[];

export function findReadingSources(query: string, topic?: ReadingTopic) {
  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  return readingSources.filter(source => (!topic || source.topic === topic) && words.every(word =>
    `${source.title} ${source.publisher} ${source.description} ${source.terms}`.toLowerCase().includes(word)));
}

export type PublicPaper = { title: string; doi: string; journal: string | null; year: number | null; url: string };

function record(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === 'object' ? value as Record<string, unknown> : undefined;
}

function firstText(value: unknown): string | null {
  return Array.isArray(value) && typeof value[0] === 'string' ? value[0].trim() || null : null;
}

export function parsePublicPapers(payload: unknown): PublicPaper[] {
  const items = record(record(payload)?.message)?.items;
  if (!Array.isArray(items)) throw new Error('文献库返回了无法读取的结果。');
  const papers = new Map<string, PublicPaper>();
  for (const item of items) {
    const row = record(item);
    const title = firstText(row?.title);
    const doi = row?.DOI;
    if (!title || typeof doi !== 'string' || !/^10\.\d{4,9}\/\S+$/.test(doi)) continue;
    const key = doi.toLowerCase();
    if (papers.has(key)) continue;
    const dates = record(row?.published)?.['date-parts'];
    const year = Array.isArray(dates) && Array.isArray(dates[0]) && typeof dates[0][0] === 'number' ? dates[0][0] : null;
    const slash = doi.indexOf('/');
    papers.set(key, { title, doi, year, journal: firstText(row?.['container-title']),
      url: 'https://doi.org/' + doi.slice(0, slash + 1) + encodeURIComponent(doi.slice(slash + 1)) });
  }
  return [...papers.values()];
}

export async function searchPublicPapers(query: string, signal: AbortSignal, fetcher = fetch): Promise<PublicPaper[]> {
  const params = new URLSearchParams({
    'query.bibliographic': query,
    filter: 'type:journal-article',
    rows: '8',
    select: 'DOI,title,container-title,published',
  });
  const response = await fetcher('https://api.crossref.org/works?' + params, { signal, credentials: 'omit' });
  if (!response.ok) throw new Error('暂时无法连接文献库，请稍后重试。');
  return parsePublicPapers(await response.json());
}
