#!/usr/bin/env python3
"""
Data ingestion pipeline for 2022 raw data to train NEXUS framework.
Supports: code repositories, documentation, articles, Stack Overflow, GitHub, etc.
"""

import os
import json
import hashlib
import asyncio
import aiohttp
from pathlib import Path
from typing import List, Dict, Any, Optional, AsyncGenerator
from dataclasses import dataclass, asdict
from datetime import datetime
from urllib.parse import urljoin, urlparse
import logging
from dataclasses import dataclass

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@dataclass
class RawDataPoint:
    """Single raw data point from 2022 sources."""
    id: str
    source: str  # github, stackoverflow, medium, dev.to, arxiv, etc.
    url: str
    title: str
    content: str
    language: Optional[str] = None
    tags: List[str] = None
    metadata: Dict[str, Any] = None
    scraped_at: str = None
    content_hash: str = None
    
    def __post_init__(self):
        if self.tags is None:
            self.tags = []
        if self.metadata is None:
            self.metadata = {}
        if self.scraped_at is None:
            self.scraped_at = datetime.now().isoformat()
        if self.content_hash is None:
            self.content_hash = hashlib.sha256(self.content.encode()).hexdigest()[:16]

class DataSource:
    """Base class for data sources."""
    
    async def fetch(self, limit: int = 100) -> AsyncGenerator[RawDataPoint, None]:
        raise NotImplementedError
    
    async def validate(self, data: RawDataPoint) -> bool:
        """Validate data quality."""
        return len(data.content) > 100 and data.content_hash is not None

class GitHubSource(DataSource):
    """Fetch code and issues from GitHub (2022)."""
    
    def __init__(self, token: Optional[str] = None):
        self.token = token or os.getenv("GITHUB_TOKEN")
        self.base_url = "https://api.github.com"
        self.headers = {"Authorization": f"token {self.token}"} if self.token else {}
    
    async def fetch(self, limit: int = 100) -> AsyncGenerator[RawDataPoint, None]:
        """Fetch 2022 repositories, issues, and code."""
        async with aiohttp.ClientSession(headers=self.headers) as session:
            # Search for 2022 repositories
            repos_url = f"{self.base_url}/search/repositories"
            params = {
                "q": "created:2022-01-01..2022-12-31 stars:>100",
                "sort": "stars",
                "order": "desc",
                "per_page": min(limit, 100)
            }
            
            async with session.get(repos_url, params=params) as resp:
                if resp.status != 200:
                    logger.warning(f"GitHub API error: {resp.status}")
                    return
                
                data = await resp.json()
                
                for repo in data.get("items", [])[:limit]:
                    # Get repository contents
                    repo_data = await self._fetch_repo_content(session, repo)
                    if repo_data:
                        yield repo_data
    
    async def _fetch_repo_content(self, session: aiohttp.ClientSession, repo: Dict) -> Optional[RawDataPoint]:
        try:
            # Get README
            readme_url = f"{self.base_url}/repos/{repo['full_name']}/readme"
            async with session.get(readme_url) as resp:
                if resp.status == 200:
                    readme_data = await resp.json()
                    import base64
                    readme_content = base64.b64decode(readme_data["content"]).decode('utf-8', errors='ignore')
                else:
                    readme_content = ""
            
            # Get top files
            contents_url = f"{self.base_url}/repos/{repo['full_name']}/contents"
            async with session.get(contents_url) as resp:
                files = await resp.json() if resp.status == 200 else []
            
            code_files = []
            for f in files[:20]:
                if f["type"] == "file" and f["name"].endswith(('.py', '.js', '.ts', '.rs', '.go', '.java', '.cpp', '.cs')):
                    async with session.get(f["download_url"]) as resp:
                        if resp.status == 200:
                            content = await resp.text()
                            code_files.append({"path": f["path"], "content": content[:5000]})
            
            content = f"# {repo['full_name']}\n\n{readme_content}\n\n"
            for cf in code_files[:5]:
                content += f"## {cf['path']}\n```\n{cf['content']}\n```\n\n"
            
            return RawDataPoint(
                id=f"github_{repo['id']}",
                source="github",
                url=repo["html_url"],
                title=repo["full_name"],
                content=content[:50000],
                language=repo.get("language"),
                tags=[repo.get("language", ""), "github", "2022"] + repo.get("topics", []),
                metadata={
                    "stars": repo["stargazers_count"],
                    "forks": repo["forks_count"],
                    "created_at": repo["created_at"],
                    "updated_at": repo["updated_at"],
                    "topics": repo.get("topics", [])
                }
            )
        except Exception as e:
            logger.error(f"Error fetching repo {repo.get('full_name')}: {e}")
            return None

class StackOverflowSource(DataSource):
    """Fetch Stack Overflow questions/answers from 2022."""
    
    def __init__(self, key: Optional[str] = None):
        self.key = key or os.getenv("STACKOVERFLOW_KEY")
        self.base_url = "https://api.stackexchange.com/2.3"
    
    async def fetch(self, limit: int = 100) -> AsyncGenerator[RawDataPoint, None]:
        async with aiohttp.ClientSession() as session:
            # Search for 2022 questions
            params = {
                "fromdate": int(datetime(2022, 1, 1).timestamp()),
                "todate": int(datetime(2022, 12, 31).timestamp()),
                "order": "desc",
                "sort": "votes",
                "tagged": "python;javascript;typescript;rust;go;java;cpp",
                "site": "stackoverflow",
                "pagesize": min(limit, 100),
                "filter": "withbody"
            }
            
            if self.key:
                params["key"] = self.key
            
            async with session.get(f"{self.base_url}/questions", params=params) as resp:
                data = await resp.json()
                
                for item in data.get("items", [])[:limit]:
                    content = f"Q: {item['title']}\n\n"
                    content += f"Tags: {', '.join(item.get('tags', []))}\n\n"
                    content += f"Body: {item.get('body', '')}\n\n"
                    
                    # Get answers
                    answers_url = f"{self.base_url}/questions/{item['question_id']}/answers"
                    async with session.get(answers_url, params={"filter": "withbody", "pagesize": 3}) as aresp:
                        adata = await aresp.json()
                        for ans in adata.get("items", []):
                            content += f"Answer (score: {ans['score']}):\n{ans.get('body', '')}\n\n"
                    
                    yield RawDataPoint(
                        id=f"so_{item['question_id']}",
                        source="stackoverflow",
                        url=item["link"],
                        title=item["title"],
                        content=content[:50000],
                        language=None,
                        tags=item.get("tags", []) + ["stackoverflow", "2022"],
                        metadata={
                            "score": item["score"],
                            "view_count": item["view_count"],
                            "answer_count": item["answer_count"],
                            "creation_date": datetime.fromtimestamp(item["creation_date"]).isoformat(),
                            "tags": item.get("tags", [])
                        }
                    )

class ArxivSource(DataSource):
    """Fetch arXiv papers from 2022."""
    
    BASE_URL = "http://export.arxiv.org/api/query"
    
    async def fetch(self, limit: int = 100) -> AsyncGenerator[RawDataPoint, None]:
        import xml.etree.ElementTree as ET
        
        query = "cat:cs.AI OR cat:cs.LG OR cat:cs.CL OR cat:cs.CV OR cat:cs.RO"
        params = {
            "search_query": query,
            "start": 0,
            "max_results": min(limit, 200),
            "sortBy": "submittedDate",
            "sortOrder": "descending"
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.get(self.BASE_URL, params=params) as resp:
                xml_content = await resp.text()
            
            root = ET.fromstring(xml_content)
            ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            
            for entry in root.findall("atom:entry", ns):
                arxiv_id = entry.find("atom:id", ns).text.split("/")[-1]
                title = entry.find("atom:title", ns).text.strip()
                summary = entry.find("atom:summary", ns).text.strip() if entry.find("atom:summary", ns) is not None else ""
                published = entry.find("atom:published", ns).text
                authors = [a.find("atom:name", ns).text for a in entry.findall("atom:author", ns)]
                categories = [c.get("term") for c in entry.findall("atom:category", ns)]
                
                # Only 2022
                if published and not published.startswith("2022"):
                    continue
                
                content = f"Title: {title}\n\nAuthors: {', '.join(authors)}\n\nCategories: {', '.join(categories)}\n\nAbstract: {summary}"
                
                yield RawDataPoint(
                    id=f"arxiv_{arxiv_id}",
                    source="arxiv",
                    url=f"https://arxiv.org/abs/{arxiv_id}",
                    title=title,
                    content=content[:50000],
                    language=None,
                    tags=categories + ["arxiv", "2022", "research"],
                    metadata={
                        "authors": authors,
                        "published": published,
                        "categories": categories
                    }
                )

class DevToSource(DataSource):
    """Fetch dev.to articles from 2022."""
    
    async def fetch(self, limit: int = 100) -> AsyncGenerator[RawDataPoint, None]:
        async with aiohttp.ClientSession() as session:
            for page in range(1, (limit // 30) + 2):
                params = {
                    "per_page": 30,
                    "page": page,
                    "tag": "python,javascript,typescript,rust,go,rust,ai,machinelearning",
                    "published": "2022"
                }
                
                async with session.get("https://dev.to/api/articles", params=params) as resp:
                    data = await resp.json()
                    
                    for article in data:
                        content = f"Title: {article['title']}\n\n"
                        content += f"Tags: {', '.join(article.get('tag_list', []))}\n\n"
                        content += f"Body: {article.get('body_markdown', '')}"
                        
                        yield RawDataPoint(
                            id=f"devto_{article['id']}",
                            source="dev.to",
                            url=article["url"],
                            title=article["title"],
                            content=content[:50000],
                            language=None,
                            tags=article.get("tag_list", []) + ["dev.to", "2022"],
                            metadata={
                                "published_at": article["published_at"],
                                "reading_time": article.get("reading_time_minutes"),
                                "reactions": article.get("public_reactions_count"),
                                "comments": article.get("comments_count")
                            }
                        )

class DataIngestionPipeline:
    """Main pipeline for ingesting 2022 data."""
    
    def __init__(self, output_dir: str = "training/data/raw_2022"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.sources: List[DataSource] = []
        self.stats = {"total": 0, "by_source": {}, "errors": 0}
    
    def add_source(self, source: DataSource):
        self.sources.append(source)
    
    async def run(self, limit_per_source: int = 100):
        """Run ingestion from all sources."""
        logger.info(f"Starting ingestion from {len(self.sources)} sources...")
        
        for source in self.sources:
            source_name = source.__class__.__name__
            logger.info(f"Fetching from {source_name}...")
            
            count = 0
            try:
                async for data_point in source.fetch(limit=100):
                    if await source.validate(data_point):
                        await self._save(data_point)
                        count += 1
                        self.stats["total"] += 1
                        self.stats["by_source"][source.__class__.__name__] = \
                            self.stats["by_source"].get(source.__class__.__name__, 0) + 1
                        
                        if count >= 100:
                            break
                
                logger.info(f"Completed {source_name}: {count} items")
            except Exception as e:
                logger.error(f"Error in {source_name}: {e}")
                self.stats["errors"] += 1
        
        self._save_stats()
        logger.info(f"Ingestion complete: {self.stats}")
        return self.stats
    
    async def _save(self, data: RawDataPoint):
        """Save data point to JSONL."""
        date_str = datetime.now().strftime("%Y%m%d")
        filename = self.output_dir / f"raw_{date_str}.jsonl"
        
        with open(filename, 'a', encoding='utf-8') as f:
            f.write(json.dumps(asdict(data), ensure_ascii=False) + '\n')

    def _save_stats(self):
        stats_file = self.output_dir / "ingestion_stats.json"
        with open(stats_file, 'w') as f:
            json.dump(self.stats, f, indent=2)

async def main():
    """Run the ingestion pipeline."""
    pipeline = DataIngestionPipeline()
    
    # Add sources (add API keys via environment variables)
    # pipeline.add_source(GitHubSource())
    # pipeline.add_source(StackOverflowSource())
    pipeline.add_source(ArxivSource())
    pipeline.add_source(DevToSource())
    
    stats = await pipeline.run(limit_per_source=50)
    print(json.dumps(stats, indent=2))

if __name__ == "__main__":
    asyncio.run(main())