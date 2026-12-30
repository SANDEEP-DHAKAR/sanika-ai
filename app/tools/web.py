"""Search, pages and weather. Only official services: Tavily (free key), DuckDuckGo's
answer service, Open-Meteo."""

import ipaddress
import logging
import re
import socket
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin

import httpx2
from pydantic import Field

from app import __version__
from app.security.secrets import TAVILY_API_KEY, SecretStore
from app.tools.base import Args, Plan, Question, Tool, ToolError, Turn
from app.tools.pc import check_url

log = logging.getLogger(__name__)
TAVILY = "https://api.tavily.com/search"
DUCKDUCKGO = "https://api.duckduckgo.com/"
PLACES = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER = "https://api.open-meteo.com/v1/forecast"
AGENT = f"SanikaAI/{__version__} (personal desktop assistant)"
MAX_PAGE = 2_000_000
PAGE_CHARS = 4_500
# The answer service knows names, not questions. The AI often adds these words.
FILLER = set("what who when where which why how is are was were the a an of about tell me explain meaning definition "
             "kya kaun kab kahan kaise hai hain tha thi the ka ki ke ko mein me baare bare batao bataiye matlab".split())
SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle",
       57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain",
       67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
       80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers",
       86: "heavy snow showers", 95: "thunderstorm", 96: "thunderstorm with hail",
       99: "thunderstorm with hail"}


class SearchArgs(Args):
    query: str = Field(min_length=1, max_length=380, description="Key words in English, such as a name. No question.")
    topic: Literal["general", "news"] = "general"


class PageArgs(Args):
    url: str


class WeatherArgs(Args):
    city: str = Field(min_length=2, max_length=100, description="City name in English")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "template"}
    BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, _attrs) -> None:
        self._skip += tag in self.SKIP
        self._in_title = tag == "title" and not self.title
        if tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def page_text(html: str) -> tuple[str, str]:
    """The title and the readable text, without menus where the page marks its main part."""
    main = re.search(r"(?is)<(main|article)\b.*?</\1>", html) or re.search(
        r"(?is)<[^>]+\brole=[\"']main[\"'].*", html)
    if main:
        title = re.search(r"(?is)<title\b.*?</title>", html)
        html = (title.group() if title else "") + main.group()
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return " ".join(parser.title.split())[:150], "\n".join(line for line in lines if line)


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def check_public(url: str) -> None:
    """The router, this PC and other devices at home must not be reachable through a link."""
    host = check_url(url)
    try:
        found = {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise ToolError("That website was not found.") from None
    if not found or not all(is_public(a) for a in found):
        raise ToolError("Addresses inside the home network are not opened.")


class WebTools:
    def __init__(self, secrets: SecretStore) -> None:
        self._secrets = secrets

    def tools(self) -> list[Tool]:
        full = self._secrets.get(TAVILY_API_KEY) is not None
        return [
            Tool("web_search", "Search the internet. Use it for news and for anything recent or uncertain."
                 if full else "Look up a short fact about a known thing. English words only. No news.", SearchArgs, self._search,
                 "Searching the web" if full else "Looking it up", True),
            Tool("read_page", "Read a web page, for example one found by a search.", PageArgs, self._page,
                 "Reading the page", True),
            Tool("weather", "Weather now and for the next days.", WeatherArgs, self._weather,
                 "Checking the weather"),
        ]

    @staticmethod
    def _ask(method: str, url: str, name: str, **options) -> dict:
        """One request to a fixed service."""
        headers = {"User-Agent": AGENT, **options.pop("headers", {})}
        try:
            response = httpx2.request(method, url, timeout=20, headers=headers, **options)
        except httpx2.HTTPError:
            raise ToolError(f"{name} could not be reached. Check the internet.") from None
        if response.status_code in (401, 403) and name == "Tavily":
            raise ToolError("Tavily rejected the key. Check it in the Automation screen.")
        if response.status_code in (429, 432, 433):
            raise ToolError(f"The free limit of {name} is used up for now.")
        if response.status_code >= 400:
            raise ToolError(f"{name} answered with error {response.status_code}.")
        try:
            return response.json()
        except ValueError:
            raise ToolError(f"{name} sent an unreadable answer.") from None

    # Search

    def _search(self, args: SearchArgs, turn: Turn) -> Plan:
        key = self._secrets.get(TAVILY_API_KEY)

        def run(_stop) -> str:
            turn.looked_up = True
            if key:
                found = self._tavily(args, key.get_secret_value())
            else:
                found = self._instant(args.query)
                shorter = " ".join(w for w in args.query.split() if w.casefold().strip("?.,!") not in FILLER)
                if not found and shorter and shorter != args.query:
                    found = self._instant(shorter)
            for title, url, _ in found:
                turn.sources[url] = title
            return "\n\n".join(f"{title}\n{url}\n{text}" for title, url, text in found)  or (
                "Nothing was found. Say so to the user." if key else "Nothing was found. Say so to the user. Full web and news search needs a free "
                "Tavily key, which the user can add in the Automation screen.")
        return Plan(run, None, args.query)

    def _tavily(self, args: SearchArgs, key: str) -> list[tuple[str, str, str]]:
        data = self._ask("POST", TAVILY, "Tavily", headers={"Authorization": f"Bearer {key}"},
                         json={"query": args.query, "topic": args.topic, "max_results": 5,
                               "search_depth": "basic"})
        return [(r.get("title") or r["url"], r["url"],
                 " ".join(filter(None, [r.get("published_date"), (r.get("content") or "")[:700]])))
                for r in data.get("results", []) if str(r.get("url", "")).startswith("http")]

    def _instant(self, query: str) -> list[tuple[str, str, str]]:
        """DuckDuckGo's public answer service. Short facts only, and sometimes out of date."""
        data = self._ask("GET", DUCKDUCKGO, "DuckDuckGo", params={
            "q": query, "format": "json", "no_html": 1, "skip_disambig": 1, "t": "SanikaAI"})
        found = []
        if data.get("AbstractText") and data.get("AbstractURL"):
            found.append((data.get("Heading") or query, data["AbstractURL"],
                          "May be out of date. " + data["AbstractText"][:1500]))
        for topic in data.get("RelatedTopics", [])[:4]:
            if topic.get("Text") and str(topic.get("FirstURL", "")).startswith("http"):
                found.append((topic["Text"][:60], topic["FirstURL"], topic["Text"][:300]))
        return found

    # Pages

    def _page(self, args: PageArgs, turn: Turn) -> Plan:
        url = args.url.strip()
        check_url(url)
        # A page could tell the AI to put private text into an address. So only addresses that
        # the user or a search gave are opened without asking.
        known = url in turn.sources or url in turn.user_text
        question = None if known else Question("Read this page?", url, "Read")

        def run(_stop) -> str:
            title, text, final = self._fetch(url)
            turn.sources[final] = title or final
            return f"{title}\n{final}\n\n{text[:PAGE_CHARS]}" if text else "The page has no readable text."
        return Plan(run, question, url)

    @staticmethod
    def _fetch(url: str) -> tuple[str, str, str]:
        try:
            with httpx2.Client(timeout=20, headers={"User-Agent": AGENT}, trust_env=False) as client:
                for _ in range(6):
                    check_public(url)
                    with client.stream("GET", url) as response:
                        # The name could have changed its address since the check.
                        peer = response.extensions["network_stream"].get_extra_info("server_addr")
                        if peer and not is_public(peer[0]):
                            raise ToolError("Addresses inside the home network are not opened.")
                        if response.is_redirect:
                            url = urljoin(url, response.headers["location"])
                            continue
                        if response.status_code >= 400:
                            raise ToolError(f"The page answered with error {response.status_code}.")
                        kind = response.headers.get("content-type", "").split(";")[0].strip()
                        if kind not in ("text/html", "text/plain", "application/xhtml+xml"):
                            raise ToolError(f"That is not a readable page ({kind or 'unknown type'}).")
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body += chunk
                            if len(body) > MAX_PAGE:
                                break
                        text = bytes(body).decode(response.encoding or "utf-8", "replace")
                        return ("", text, url) if kind == "text/plain" else (*page_text(text), url)
        except (httpx2.HTTPError, LookupError, httpx2.InvalidURL):
            raise ToolError("The page could not be read.") from None
        raise ToolError("The page redirects too many times.")

    # Weather

    def _weather(self, args: WeatherArgs, turn: Turn) -> Plan:
        def run(_stop) -> str:
            found = self._ask("GET", PLACES, "Open-Meteo", params={"name": args.city, "count": 1}).get("results")
            if not found:
                raise ToolError("That place was not found.")
            place = found[0]
            data = self._ask("GET", WEATHER, "Open-Meteo", params={
                "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
                "forecast_days": 4,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
            now, days = data["current"], data["daily"]
            turn.sources["https://open-meteo.com/"] = "Open-Meteo weather"
            lines = [f"{place['name']}, {place.get('admin1', '')}, {place.get('country', '')} at {now['time']}",
                     f"Now {now['temperature_2m']} °C, feels like {now['apparent_temperature']} °C, "
                     f"{SKY.get(now['weather_code'], 'unknown')}, humidity {now['relative_humidity_2m']}%, "
                     f"wind {now['wind_speed_10m']} km/h"]
            lines += [f"{day}: {low} to {high} °C, {SKY.get(code, 'unknown')}, rain chance {rain}%"
                      for day, low, high, code, rain in zip(
                          days["time"], days["temperature_2m_min"], days["temperature_2m_max"],
                          days["weather_code"], days["precipitation_probability_max"])]
            return "\n".join(lines)
        return Plan(run, None, args.city)
