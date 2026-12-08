from bellwether.news import Headline, NewsFeed

_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
  <title>Test Feed</title>
  <item><title>Bitcoin ETF sees record inflows</title>
        <pubDate>Mon, 02 Jun 2025 12:00:00 GMT</pubDate></item>
  <item><title>Solana network upgrade goes live</title>
        <pubDate>Mon, 02 Jun 2025 09:00:00 GMT</pubDate></item>
  <item><title><![CDATA[Ethereum staking hits new high]]></title>
        <pubDate>Sun, 01 Jun 2025 18:00:00 GMT</pubDate></item>
</channel></rss>"""

_ATOM = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>XRP ruling appealed</title>
         <updated>2025-06-02T10:00:00Z</updated></entry>
</feed>"""


def test_parses_rss_items():
    items = NewsFeed._parse(_RSS, "https://www.coindesk.com/rss")
    titles = [h.title for h in items]
    assert "Bitcoin ETF sees record inflows" in titles
    assert "Ethereum staking hits new high" in titles  # CDATA handled
    assert all(h.source == "coindesk.com" for h in items)
    assert any(h.published is not None for h in items)


def test_parses_atom_entries():
    items = NewsFeed._parse(_ATOM, "https://decrypt.co/feed")
    assert len(items) == 1
    assert items[0].title == "XRP ruling appealed"
    assert items[0].published is not None


def test_parse_handles_garbage():
    assert NewsFeed._parse(b"not xml at all", "http://x") == []


def test_relevant_matches_name_and_symbol():
    heads = [
        Headline("Bitcoin ETF sees record inflows", "x"),
        Headline("Solana network upgrade goes live", "x"),
        Headline("Some unrelated stock news", "x"),
        Headline("BTC dominance climbs", "x"),
    ]
    btc = NewsFeed.relevant(heads, "BTC", "Bitcoin", limit=5)
    btc_titles = [h.title for h in btc]
    assert "Bitcoin ETF sees record inflows" in btc_titles  # matched by name
    assert "BTC dominance climbs" in btc_titles             # matched by symbol
    assert "Some unrelated stock news" not in btc_titles

    sol = NewsFeed.relevant(heads, "SOL", "Solana", limit=5)
    assert len(sol) == 1 and "Solana" in sol[0].title


def test_relevant_respects_limit():
    heads = [Headline(f"Bitcoin update {i}", "x") for i in range(10)]
    assert len(NewsFeed.relevant(heads, "BTC", "Bitcoin", limit=3)) == 3


# --- Reddit via Monid --------------------------------------------------------

from bellwether.news import RedditFeed  # noqa: E402

_MONID = {
    "status": "COMPLETED",
    "output": {
        "subreddit": "CryptoCurrency",
        "posts": [
            {"title": "Daily Crypto Discussion", "subreddit": "CryptoCurrency",
             "likes": 11, "comments": 64, "postedAt": "2026-12-07T05:03:11.862Z"},
            {"title": "Treasury company sells 805 BTC at a loss", "subreddit": "CryptoCurrency",
             "likes": 280, "comments": 17, "postedAt": "2026-12-07T18:09:14.761Z"},
        ],
    },
}


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_reddit_parse_filters_low_engagement_and_keeps_counts():
    items = RedditFeed._parse(_MONID, min_likes=50)
    assert [h.title for h in items] == ["Treasury company sells 805 BTC at a loss (280 upvotes, 17 comments)"]
    assert items[0].source == "r/CryptoCurrency"
    assert items[0].published is not None
    assert NewsFeed.relevant(items, "BTC", "Bitcoin") == items  # coin matching still works


def test_reddit_feed_caches_to_protect_the_free_quota(monkeypatch):
    calls = []

    def fake_post(url, json, headers, timeout):
        calls.append(json["input"]["body"]["subreddit"])
        return _Resp(_MONID)

    monkeypatch.setattr("bellwether.news.requests.post", fake_post)
    feed = RedditFeed("k", ["CryptoCurrency", "CryptoMarkets"], refresh_sec=3600)
    assert len(feed.headlines()) == 2
    assert len(feed.headlines()) == 2
    assert calls == ["CryptoCurrency", "CryptoMarkets"]  # second call served from cache


def test_reddit_failure_is_soft_and_cached(monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("429")

    monkeypatch.setattr("bellwether.news.requests.post", boom)
    feed = RedditFeed("k", ["CryptoCurrency"], refresh_sec=3600)
    assert feed.headlines() == [] and feed.headlines() == []
    assert len(calls) == 1  # no retry storm against the quota


def test_reddit_posts_survive_the_rss_cap(monkeypatch):
    class _Get:
        content = _RSS

        def raise_for_status(self):
            pass

    monkeypatch.setattr("bellwether.news.requests.get", lambda *a, **k: _Get())
    monkeypatch.setattr("bellwether.news.requests.post", lambda *a, **k: _Resp(_MONID))
    feed = NewsFeed(feeds=["https://www.coindesk.com/rss"], max_headlines=1,
                    social=RedditFeed("k", ["CryptoCurrency"]))
    sources = [h.source for h in feed.headlines()]
    assert sources.count("coindesk.com") == 1
    assert "r/CryptoCurrency" in sources
