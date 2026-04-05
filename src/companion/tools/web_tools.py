from __future__ import annotations

import ipaddress
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from readability import Document

from companion.config import Settings


class FetchWebpageInput(BaseModel):
    url: str


class ExtractArticleTextInput(BaseModel):
    url: str


class WebSafetyError(ValueError):
    pass


class WebTools:
    def __init__(self, settings: Settings, llm_client: object = None) -> None:
        self.settings = settings
        self.llm_client = llm_client

    async def fetch_webpage(self, url: str) -> dict[str, str]:
        safe_url = self._validate_url(url)
        async with httpx.AsyncClient(
            timeout=self.settings.lm_studio_timeout_seconds,
            follow_redirects=True
        ) as client:
            response = await client.get(safe_url)
            response.raise_for_status()

        text = response.text[: self.settings.max_webpage_chars]
        return {
            "url": safe_url,
            "status_code": str(response.status_code),
            "content_type": response.headers.get("content-type", ""),
            "html": text,
        }

    async def extract_article_text(self, url: str) -> dict[str, str]:
        fetched = await self.fetch_webpage(url)
        document = Document(fetched["html"])
        summary_html = document.summary(html_partial=True)
        soup = BeautifulSoup(summary_html, "html.parser")
        article_text = soup.get_text("\n", strip=True)[: self.settings.max_webpage_chars]
        return {
            "url": fetched["url"],
            "title": document.short_title(),
            "text": article_text,
        }

    def _validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise WebSafetyError("Only http and https URLs are allowed")
        if not parsed.netloc:
            raise WebSafetyError("URL must include a hostname")

        hostname = parsed.hostname
        if hostname is None:
            raise WebSafetyError("URL must include a hostname")
        if hostname in {"localhost", "127.0.0.1", "::1"}:
            raise WebSafetyError("Localhost targets are blocked")

        try:
            ip = ipaddress.ip_address(hostname)
        except ValueError:
            return url

        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise WebSafetyError("Private or local network targets are blocked")
        return url
