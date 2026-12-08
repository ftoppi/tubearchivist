"""tests for live per-channel indexed video and pending download counts"""

# pylint: disable=redefined-outer-name
# flake8: noqa: E402

import os
from unittest.mock import Mock

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from channel.serializers import (
    ChannelListQuerySerializer,
    ChannelListSerializer,
    ChannelSerializer,
)
from channel.src.video_counts import (
    attach_video_counts,
    get_all_indexed_video_counts,
    get_all_pending_download_counts,
    get_indexed_video_counts,
    get_pending_download_counts,
)
from channel.views import ChannelApiListView
from rest_framework.test import APIRequestFactory, force_authenticate


def test_get_indexed_video_counts_empty_short_circuits(monkeypatch):
    """empty channel list returns empty dict without querying elasticsearch"""
    es_mock = Mock()
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_mock)

    result = get_indexed_video_counts([])

    assert result == {}
    es_mock.assert_not_called()


def test_get_indexed_video_counts_queries_ta_video(monkeypatch):
    """queries ta_video/_search terms agg without vid_type or active filter"""
    es_instance = Mock()
    es_instance.get.return_value = (
        {
            "aggregations": {
                "by_channel": {
                    "buckets": [
                        {"key": "ch1", "doc_count": 12},
                        {"key": "ch2", "doc_count": 3},
                    ]
                }
            }
        },
        200,
    )
    es_cls = Mock(return_value=es_instance)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_cls)

    result = get_indexed_video_counts(["ch1", "ch2", "ch3"])

    es_cls.assert_called_once_with("ta_video/_search")
    es_instance.get.assert_called_once_with(
        data={
            "size": 0,
            "query": {"terms": {"channel.channel_id": ["ch1", "ch2", "ch3"]}},
            "aggs": {
                "by_channel": {
                    "terms": {"field": "channel.channel_id", "size": 3}
                }
            },
        }
    )
    assert result == {"ch1": 12, "ch2": 3}


def test_get_pending_download_counts_empty_short_circuits(monkeypatch):
    """empty channel list returns empty dict without querying elasticsearch"""
    es_mock = Mock()
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_mock)

    result = get_pending_download_counts([])

    assert result == {}
    es_mock.assert_not_called()


def test_get_pending_download_counts_queries_ta_download(monkeypatch):
    """queries ta_download/_search filtering status=pending (excludes ignore)"""
    es_instance = Mock()
    es_instance.get.return_value = (
        {
            "aggregations": {
                "by_channel": {
                    "buckets": [
                        {"key": "ch1", "doc_count": 4},
                        {"key": "ch2", "doc_count": 1},
                    ]
                }
            }
        },
        200,
    )
    es_cls = Mock(return_value=es_instance)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_cls)

    result = get_pending_download_counts(["ch1", "ch2", "ch3"])

    es_cls.assert_called_once_with("ta_download/_search")
    es_instance.get.assert_called_once_with(
        data={
            "size": 0,
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"status": "pending"}},
                        {"terms": {"channel_id": ["ch1", "ch2", "ch3"]}},
                    ]
                }
            },
            "aggs": {
                "by_channel": {"terms": {"field": "channel_id", "size": 3}}
            },
        }
    )
    assert result == {"ch1": 4, "ch2": 1}


def test_attach_video_counts_sets_counts_and_defaults_to_zero(monkeypatch):
    """attaches live counts and defaults missing channels to 0"""
    es_instance = Mock()
    es_instance.get.return_value = (
        {
            "aggregations": {
                "by_channel": {"buckets": [{"key": "ch1", "doc_count": 7}]}
            }
        },
        200,
    )
    es_cls = Mock(return_value=es_instance)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_cls)

    channels = [
        {"channel_id": "ch1", "channel_name": "One"},
        {"channel_id": "ch2", "channel_name": "Two"},
    ]

    attach_video_counts(channels)

    assert channels[0]["channel_indexed_videos"] == 7
    assert channels[1]["channel_indexed_videos"] == 0


def test_attach_video_counts_attaches_indexed_and_pending(monkeypatch):
    """attaches indexed and pending counts, defaulting missing channels to 0"""

    def fake_es_wrap(path):
        mock_es = Mock()
        if path == "ta_video/_search":
            mock_es.get.return_value = (
                {
                    "aggregations": {
                        "by_channel": {
                            "buckets": [{"key": "ch1", "doc_count": 7}]
                        }
                    }
                },
                200,
            )
        elif path == "ta_download/_search":
            mock_es.get.return_value = (
                {
                    "aggregations": {
                        "by_channel": {
                            "buckets": [{"key": "ch2", "doc_count": 3}]
                        }
                    }
                },
                200,
            )
        else:
            raise AssertionError(f"Unexpected ES path: {path}")
        return mock_es

    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    channels = [
        {"channel_id": "ch1", "channel_name": "One"},
        {"channel_id": "ch2", "channel_name": "Two"},
    ]

    attach_video_counts(channels)

    assert channels[0]["channel_indexed_videos"] == 7
    assert channels[0]["channel_pending_videos"] == 0
    assert channels[1]["channel_indexed_videos"] == 0
    assert channels[1]["channel_pending_videos"] == 3


def test_attach_video_counts_empty_list_noop(monkeypatch):
    """empty channel list does not query elasticsearch"""
    es_cls = Mock()
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_cls)
    channels = []

    attach_video_counts(channels)

    assert channels == []
    es_cls.assert_not_called()


def _sample_channel(channel_id="ch1", **extra):
    base = {
        "channel_id": channel_id,
        "channel_active": True,
        "channel_last_refresh": "2026-01-01",
        "channel_name": "Test Channel",
        "channel_subs": 100,
        "channel_subscribed": True,
    }
    base.update(extra)
    return base


def test_channel_list_serializer_vs_channel_serializer():
    """ChannelListSerializer includes counts while ChannelSerializer omits"""
    ch_with_count = _sample_channel(
        "ch1", channel_indexed_videos=5, channel_pending_videos=2
    )
    ch_without_count = _sample_channel("ch2")
    paginate = {
        "page_size": 12,
        "page_from": 0,
        "prev_pages": [],
        "current_page": 1,
        "max_hits": False,
        "params": "",
        "last_page": 0,
        "next_pages": [],
        "total_hits": 2,
    }

    list_data = ChannelListSerializer(
        {"data": [ch_with_count, ch_without_count], "paginate": paginate}
    ).data
    detail_data = ChannelSerializer(ch_with_count).data

    assert list_data["data"][0]["channel_indexed_videos"] == 5
    assert list_data["data"][0]["channel_pending_videos"] == 2
    assert list_data["data"][1]["channel_indexed_videos"] == 0
    assert list_data["data"][1]["channel_pending_videos"] == 0
    assert "channel_indexed_videos" not in detail_data
    assert "channel_pending_videos" not in detail_data


def _agg_response(buckets, after_key=None):
    by_channel = {"buckets": buckets}
    if after_key is not None:
        by_channel["after_key"] = after_key
    return {"aggregations": {"by_channel": by_channel}}, 200


def _channel_hits_response(channels):
    hits = [
        {"_index": "ta_channel", "_source": channel} for channel in channels
    ]
    return {"hits": {"total": {"value": len(channels)}, "hits": hits}}, 200


def _mock_composite_es(monkeypatch, expected_path, pages):
    calls = []

    def fake_es_wrap(path):
        assert path == expected_path
        mock_es = Mock()

        def get(data):
            calls.append(data)
            return pages[len(calls) - 1]

        mock_es.get = get
        return mock_es

    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)
    return calls


def _forbid_per_page_queries(monkeypatch):
    monkeypatch.setattr(
        "channel.src.video_counts.get_indexed_video_counts",
        Mock(side_effect=AssertionError("unexpected per-page indexed query")),
    )
    monkeypatch.setattr(
        "channel.src.video_counts.get_pending_download_counts",
        Mock(side_effect=AssertionError("unexpected per-page pending query")),
    )


def _resolve_handler(handler, data):
    return handler(data) if callable(handler) else handler


def _setup_list_view_es(
    monkeypatch,
    *,
    video_handler=None,
    download_handler=None,
    channel_hits=None,
    forbid_per_page=False,
):
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)
    if forbid_per_page:
        _forbid_per_page_queries(monkeypatch)

    state = {"video_calls": 0, "download_calls": 0, "channel_queries": []}

    def handle_channel(data):
        if channel_hits is None:
            raise AssertionError("Unexpected ES path: ta_channel/_search/")
        state["channel_queries"].append(data)
        return _channel_hits_response(channel_hits)

    def handle_video(data):
        state["video_calls"] += 1
        return _resolve_handler(video_handler, data)

    def handle_download(data):
        state["download_calls"] += 1
        return _resolve_handler(download_handler, data)

    routes = {
        "ta_video/_search": handle_video,
        "ta_download/_search": handle_download,
        "ta_channel/_search/": handle_channel,
    }

    def fake_es_wrap(path):
        if path not in routes:
            raise AssertionError(f"Unexpected ES path: {path}")
        mock_es = Mock()
        mock_es.get = routes[path]
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)
    return state


def _get_channel_list(url):
    request = APIRequestFactory().get(url)
    force_authenticate(request, user=Mock(is_authenticated=True, id=1))
    return ChannelApiListView.as_view()(request)


def test_channel_api_list_view_attaches_live_video_counts(monkeypatch):
    """GET /api/channel/ attaches live indexed and pending counts per channel"""
    _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response([{"key": "ch1", "doc_count": 9}]),
        download_handler=_agg_response([{"key": "ch2", "doc_count": 4}]),
        channel_hits=[
            _sample_channel("ch1", channel_last_refresh=1700000000),
            _sample_channel("ch2", channel_last_refresh=1700000000),
        ],
    )

    response = _get_channel_list("/api/channel/")

    assert response.status_code == 200
    assert response.data["data"][0]["channel_indexed_videos"] == 9
    assert response.data["data"][0]["channel_pending_videos"] == 0
    assert response.data["data"][1]["channel_indexed_videos"] == 0
    assert response.data["data"][1]["channel_pending_videos"] == 4


def test_channel_list_query_serializer_has_videos():
    """validates optional has_videos query parameter"""
    s_true = ChannelListQuerySerializer(data={"has_videos": "true"})
    assert s_true.is_valid()
    assert s_true.validated_data["has_videos"] == "true"

    s_false = ChannelListQuerySerializer(data={"has_videos": "false"})
    assert s_false.is_valid()
    assert s_false.validated_data["has_videos"] == "false"

    s_omitted = ChannelListQuerySerializer(data={})
    assert s_omitted.is_valid()
    assert "has_videos" not in s_omitted.validated_data

    s_invalid = ChannelListQuerySerializer(data={"has_videos": "maybe"})
    assert not s_invalid.is_valid()
    assert "has_videos" in s_invalid.errors


def test_get_all_indexed_video_counts_paginates_composite(monkeypatch):
    """collects all channel counts across composite pages without truncation"""
    calls = _mock_composite_es(
        monkeypatch,
        "ta_video/_search",
        [
            _agg_response(
                [{"key": {"channel_id": "ch1"}, "doc_count": 5}],
                after_key={"channel_id": "ch1"},
            ),
            _agg_response([{"key": {"channel_id": "ch2"}, "doc_count": 2}]),
        ],
    )

    result = get_all_indexed_video_counts(batch_size=1000)

    assert result == {"ch1": 5, "ch2": 2}
    assert len(calls) == 2
    assert "after" not in calls[0]["aggs"]["by_channel"]["composite"]
    assert calls[1]["aggs"]["by_channel"]["composite"]["after"] == {
        "channel_id": "ch1"
    }


def test_get_all_pending_download_counts_paginates_composite(monkeypatch):
    """collects pending download counts via composite agg excluding ignore"""
    calls = _mock_composite_es(
        monkeypatch,
        "ta_download/_search",
        [
            _agg_response(
                [{"key": {"channel_id": "ch1"}, "doc_count": 4}],
                after_key={"channel_id": "ch1"},
            ),
            _agg_response([{"key": {"channel_id": "ch2"}, "doc_count": 2}]),
        ],
    )

    result = get_all_pending_download_counts(batch_size=1000)

    assert result == {"ch1": 4, "ch2": 2}
    assert len(calls) == 2
    assert calls[0]["query"] == {"term": {"status": "pending"}}
    assert calls[1]["query"] == {"term": {"status": "pending"}}
    assert "after" not in calls[0]["aggs"]["by_channel"]["composite"]
    assert calls[1]["aggs"]["by_channel"]["composite"]["after"] == {
        "channel_id": "ch1"
    }


def test_attach_video_counts_reuses_precomputed_indexed_counts(monkeypatch):
    """reuses provided indexed_counts without querying ta_video again"""
    es_calls = []

    def fake_es_wrap(path):
        es_calls.append(path)
        assert path == "ta_download/_search"
        mock_es = Mock()
        mock_es.get.return_value = (
            {
                "aggregations": {
                    "by_channel": {"buckets": [{"key": "ch2", "doc_count": 1}]}
                }
            },
            200,
        )
        return mock_es

    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    channels = [
        {"channel_id": "ch1", "channel_name": "One"},
        {"channel_id": "ch2", "channel_name": "Two"},
    ]
    attach_video_counts(channels, indexed_counts={"ch1": 8})

    assert es_calls == ["ta_download/_search"]
    assert channels[0]["channel_indexed_videos"] == 8
    assert channels[0]["channel_pending_videos"] == 0
    assert channels[1]["channel_indexed_videos"] == 0
    assert channels[1]["channel_pending_videos"] == 1


def test_attach_video_counts_reuses_precomputed_pending_counts(monkeypatch):
    """reuses provided indexed_counts and pending_counts with zero ES calls"""
    es_cls = Mock()
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", es_cls)

    channels = [
        {"channel_id": "ch1", "channel_name": "One"},
        {"channel_id": "ch2", "channel_name": "Two"},
    ]
    attach_video_counts(
        channels,
        indexed_counts={"ch1": 8},
        pending_counts={"ch2": 3},
    )

    es_cls.assert_not_called()
    assert channels[0]["channel_indexed_videos"] == 8
    assert channels[0]["channel_pending_videos"] == 0
    assert channels[1]["channel_indexed_videos"] == 0
    assert channels[1]["channel_pending_videos"] == 3


def test_attach_video_counts_reuses_pending_counts_only(monkeypatch):
    """reuses provided pending_counts while fetching indexed counts"""
    es_calls = []

    def fake_es_wrap(path):
        es_calls.append(path)
        assert path == "ta_video/_search"
        mock_es = Mock()
        mock_es.get.return_value = (
            {
                "aggregations": {
                    "by_channel": {"buckets": [{"key": "ch1", "doc_count": 4}]}
                }
            },
            200,
        )
        return mock_es

    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    channels = [
        {"channel_id": "ch1", "channel_name": "One"},
        {"channel_id": "ch2", "channel_name": "Two"},
    ]
    attach_video_counts(channels, pending_counts={"ch2": 5})

    assert es_calls == ["ta_video/_search"]
    assert channels[0]["channel_indexed_videos"] == 4
    assert channels[0]["channel_pending_videos"] == 0
    assert channels[1]["channel_indexed_videos"] == 0
    assert channels[1]["channel_pending_videos"] == 5


def test_channel_api_list_view_has_videos_true(monkeypatch):
    """has_videos=true includes indexed and pending-only, excludes ignored"""

    def download_handler(data):
        if data.get("query") == {"term": {"status": "pending"}}:
            buckets = [{"key": {"channel_id": "ch2"}, "doc_count": 4}]
        else:
            buckets = [
                {"key": {"channel_id": "ch2"}, "doc_count": 4},
                {"key": {"channel_id": "ch3"}, "doc_count": 2},
            ]
        return _agg_response(buckets)

    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response(
            [{"key": {"channel_id": "ch1"}, "doc_count": 9}]
        ),
        download_handler=download_handler,
        channel_hits=[
            _sample_channel("ch1", channel_last_refresh=1700000000),
            _sample_channel("ch2", channel_last_refresh=1700000000),
        ],
        forbid_per_page=True,
    )

    response = _get_channel_list("/api/channel/?has_videos=true")

    assert response.status_code == 200
    assert state["video_calls"] == 1
    assert state["download_calls"] == 1
    assert state["channel_queries"][0]["sort"] == [
        {"channel_name.keyword": {"order": "asc"}}
    ]
    assert state["channel_queries"][0]["query"] == {
        "bool": {"must": [{"terms": {"channel_id": ["ch1", "ch2"]}}]}
    }
    assert response.data["data"][0]["channel_indexed_videos"] == 9
    assert response.data["data"][0]["channel_pending_videos"] == 0
    assert response.data["data"][1]["channel_indexed_videos"] == 0
    assert response.data["data"][1]["channel_pending_videos"] == 4


@pytest.mark.parametrize(
    ("filter_value", "expected_subscribed"),
    [
        ("subscribed", True),
        ("unsubscribed", False),
    ],
)
def test_channel_api_list_view_has_videos_true_with_subscription_filter(
    monkeypatch, filter_value, expected_subscribed
):
    """has_videos=true combines subscription term and channel_id terms"""
    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response(
            [{"key": {"channel_id": "ch1"}, "doc_count": 6}]
        ),
        download_handler=_agg_response(
            [{"key": {"channel_id": "ch2"}, "doc_count": 3}]
        ),
        channel_hits=[
            _sample_channel(
                "ch1",
                channel_last_refresh=1700000000,
                channel_subscribed=expected_subscribed,
            )
        ],
        forbid_per_page=True,
    )

    response = _get_channel_list(
        f"/api/channel/?has_videos=true&filter={filter_value}"
    )

    assert response.status_code == 200
    assert state["channel_queries"][0]["sort"] == [
        {"channel_name.keyword": {"order": "asc"}}
    ]
    assert state["channel_queries"][0]["query"] == {
        "bool": {
            "must": [
                {
                    "term": {
                        "channel_subscribed": {"value": expected_subscribed}
                    }
                },
                {"terms": {"channel_id": ["ch1", "ch2"]}},
            ]
        }
    }
    assert response.data["data"][0]["channel_indexed_videos"] == 6
    assert response.data["data"][0]["channel_pending_videos"] == 0


def test_channel_api_list_view_has_videos_false_with_filter(monkeypatch):
    """has_videos=false excludes indexed and pending, keeps ignored-only"""

    def download_handler(data):
        if data.get("query") == {"term": {"status": "pending"}}:
            buckets = [{"key": {"channel_id": "ch2"}, "doc_count": 2}]
        else:
            buckets = [
                {"key": {"channel_id": "ch2"}, "doc_count": 2},
                {"key": {"channel_id": "ch3"}, "doc_count": 3},
            ]
        return _agg_response(buckets)

    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response(
            [{"key": {"channel_id": "ch1"}, "doc_count": 5}]
        ),
        download_handler=download_handler,
        channel_hits=[_sample_channel("ch3", channel_last_refresh=1700000000)],
        forbid_per_page=True,
    )

    response = _get_channel_list(
        "/api/channel/?has_videos=false&filter=subscribed"
    )

    assert response.status_code == 200
    assert state["channel_queries"][0]["query"] == {
        "bool": {
            "must": [{"term": {"channel_subscribed": {"value": True}}}],
            "must_not": [{"terms": {"channel_id": ["ch1", "ch2"]}}],
        }
    }
    assert response.data["data"][0]["channel_id"] == "ch3"
    assert response.data["data"][0]["channel_indexed_videos"] == 0
    assert response.data["data"][0]["channel_pending_videos"] == 0


def test_channel_api_list_view_has_videos_true_empty_match(monkeypatch):
    """has_videos=true with zero indexed/pending downloads short-circuits"""
    _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response([]),
        download_handler=_agg_response([]),
        channel_hits=None,
    )

    response = _get_channel_list("/api/channel/?has_videos=true")

    assert response.status_code == 200
    assert response.data["data"] == []
    assert response.data["paginate"]["total_hits"] == 0


def test_channel_api_list_view_has_videos_false_no_videos(monkeypatch):
    """has_videos=false with empty indices omits must_not and reuses {}"""
    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response([]),
        download_handler=_agg_response([]),
        channel_hits=[_sample_channel("ch1", channel_last_refresh=1700000000)],
    )

    response = _get_channel_list("/api/channel/?has_videos=false")

    assert response.status_code == 200
    assert state["video_calls"] == 1
    assert state["download_calls"] == 1
    assert state["channel_queries"][0]["query"] == {"bool": {"must": []}}
    assert response.data["data"][0]["channel_indexed_videos"] == 0
    assert response.data["data"][0]["channel_pending_videos"] == 0


def test_channel_api_list_view_pending_only_channel_has_videos(monkeypatch):
    """pending-only channel matches has_videos=true with 0 indexed videos"""

    def download_handler(data):
        assert data["query"] == {"term": {"status": "pending"}}
        return _agg_response(
            [{"key": {"channel_id": "ch_pending"}, "doc_count": 3}]
        )

    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response([]),
        download_handler=download_handler,
        channel_hits=[
            _sample_channel("ch_pending", channel_last_refresh=1700000000)
        ],
    )

    response = _get_channel_list("/api/channel/?has_videos=true")

    assert response.status_code == 200
    assert state["channel_queries"][0]["query"] == {
        "bool": {"must": [{"terms": {"channel_id": ["ch_pending"]}}]}
    }
    assert response.data["data"][0]["channel_id"] == "ch_pending"
    assert response.data["data"][0]["channel_indexed_videos"] == 0
    assert response.data["data"][0]["channel_pending_videos"] == 3


def test_channel_api_list_view_ignored_only_channel_filtering(monkeypatch):
    """ignored-only channel is excluded from has_videos=true, shown in false"""

    def download_handler(data):
        if data.get("query") == {"term": {"status": "pending"}}:
            buckets = []
        else:
            buckets = [{"key": {"channel_id": "ch_ignored"}, "doc_count": 4}]
        return _agg_response(buckets)

    state = _setup_list_view_es(
        monkeypatch,
        video_handler=_agg_response([]),
        download_handler=download_handler,
        channel_hits=[
            _sample_channel("ch_ignored", channel_last_refresh=1700000000)
        ],
    )

    resp_true = _get_channel_list("/api/channel/?has_videos=true")
    assert resp_true.status_code == 200
    assert resp_true.data["data"] == []
    assert state["channel_queries"] == []

    resp_false = _get_channel_list("/api/channel/?has_videos=false")
    assert resp_false.status_code == 200
    assert state["channel_queries"][0]["query"] == {"bool": {"must": []}}
    assert resp_false.data["data"][0]["channel_id"] == "ch_ignored"
    assert resp_false.data["data"][0]["channel_indexed_videos"] == 0
    assert resp_false.data["data"][0]["channel_pending_videos"] == 0
