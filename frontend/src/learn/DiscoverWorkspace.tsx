import { useEffect, useRef, useState } from 'react';
import {
  findReadingSources, officialResourceGroups, readingTopics, searchPublicPapers,
  type PublicPaper, type ReadingTopic,
} from './discoverSources';

type SearchResult = { query: string } & (
  { state: 'loading' | 'error' } | { state: 'ready'; papers: PublicPaper[] }
);

export function DiscoverWorkspace() {
  const [input, setInput] = useState('');
  const [topic, setTopic] = useState<ReadingTopic>();
  const [result, setResult] = useState<SearchResult | null>(null);
  const activeRequest = useRef<AbortController | null>(null);
  useEffect(() => () => activeRequest.current?.abort(), []);

  function chooseTopic(selected?: typeof readingTopics[number]) {
    activeRequest.current?.abort();
    setTopic(selected?.id);
    setInput(selected?.query ?? '');
    setResult(null);
  }

  async function search() {
    const query = input.trim();
    if (query.length < 2) return;
    activeRequest.current?.abort();
    const request = new AbortController();
    activeRequest.current = request;
    setResult({ state: 'loading', query });
    try {
      const papers = await searchPublicPapers(query, AbortSignal.any([request.signal, AbortSignal.timeout(8_000)]));
      if (!request.signal.aborted) setResult({ state: 'ready', query, papers });
    } catch {
      if (!request.signal.aborted) setResult({ state: 'error', query });
    }
  }

  const curated = findReadingSources(result?.query ?? '', result ? undefined : topic);
  return <div className="learn-page study-destination discover-library">
    <header className="study-destination-header">
      <h1 data-workspace-heading tabIndex={-1} lang="en">Discover</h1>
      <p>直达雅思官方资料、研究报告与开放文献库。</p>
    </header>
    <nav className="discover-resource-index" aria-label="官方资源分类">
      {officialResourceGroups.map(group => <a key={group.id} href={`#discover-${group.id}`}>{group.label}</a>)}
    </nav>
    <div className="discover-resource-directory">
      {officialResourceGroups.map(group => <section key={group.id}
        id={`discover-${group.id}`} aria-labelledby={`discover-${group.id}-heading`}>
        <h2 id={`discover-${group.id}-heading`}>{group.label}</h2>
        <ul>
          {group.sites.map(site => <li key={site.name}>
            <a className="discover-resource-section" href={site.url} target="_blank" rel="noopener noreferrer">
              <span><strong lang="en">{site.name}</strong><span>{site.section}</span></span>
              <span className="discover-resource-arrow" aria-hidden="true">↗</span>
            </a>
            <a className="discover-resource-home" href={site.home} target="_blank" rel="noopener noreferrer"
              aria-label={`${site.name} 官网`}>官网</a>
          </li>)}
        </ul>
      </section>)}
    </div>
    <form className="discover-search" role="search" aria-labelledby="discover-search-heading"
      onSubmit={event => { event.preventDefault(); void search(); }}>
      <h2 id="discover-search-heading"><label htmlFor="discover-query">论文检索</label></h2>
      <div>
        <input type="search" id="discover-query" lang="en" value={input} maxLength={140}
          placeholder="例如 public transport" onChange={event => setInput(event.target.value)} />
        <button type="submit" className="focus-button" disabled={input.trim().length < 2}>查文献</button>
      </div>
    </form>
    <div className="discover-topics" role="group" aria-label="备考主题">
      <button type="button" aria-pressed={!topic} onClick={() => chooseTopic()}>全部</button>
      {readingTopics.map(item => <button type="button" key={item.id} aria-pressed={topic === item.id}
        onClick={() => chooseTopic(item)}>{item.label}</button>)}
    </div>
    {result && <section className="discover-result-section" aria-labelledby="discover-papers">
      <h2 id="discover-papers">检索结果</h2>
      <p className="discover-source-hint">关键词 <span lang="en">{result.query}</span> · Crossref</p>
      <div role="status">
        {result.state === 'loading' && <p>正在查找论文…</p>}
        {result.state === 'error' && <p>暂时无法连接 Crossref。下方的精选资料仍可查看。</p>}
        {result.state === 'ready' && result.papers.length === 0 && <p>没有找到相关论文。可试试更短的英文关键词。</p>}
        {result.state === 'ready' && result.papers.length > 0 && <p>找到 {result.papers.length} 条出版记录。语种及全文以出版方为准。</p>}
      </div>
      {result.state === 'ready' && result.papers.length > 0 && <ul className="discover-source-list">
        {result.papers.map(paper => <li key={paper.doi} className="discover-source">
          <p className="discover-source-meta">{[paper.journal, paper.year].filter(Boolean).join(' · ') || '期刊论文'}</p>
          <h3 lang="en">{paper.title}</h3>
          <a href={paper.url} target="_blank" rel="noopener noreferrer">查看 DOI 原始记录</a>
        </li>)}
      </ul>}
    </section>}
    <section className="discover-result-section" aria-labelledby="discover-reading">
      <h2 id="discover-reading">备考精读</h2>
      {curated.length === 0 ? <p>精选资料中没有匹配项。点「全部」可重新浏览。</p> : <ul className="discover-source-list">
        {curated.map(source => <li key={source.url} className="discover-source">
          <p className="discover-source-meta">{source.publisher}{source.year != null && ` · ${source.year}`}</p>
          <h3 lang="en">{source.title}</h3>
          <p>{source.description}</p>
          <div className="discover-source-actions">
            <a href={source.url} target="_blank" rel="noopener noreferrer">打开英文原文</a>
            <details><summary>备考练习</summary><p>{source.practice}</p></details>
          </div>
        </li>)}
      </ul>}
    </section>
  </div>;
}
