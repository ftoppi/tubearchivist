"""tests for live per-channel indexed video counts"""

# pylint: disable=redefined-outer-name
# flake8: noqa: E402

import os
from unittest.mock import Mock

import django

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


def test_channel_api_list_view_attaches_live_video_counts(monkeypatch):
    """GET /api/channel/ attaches live indexed and pending counts per channel"""
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)

    channel_es_response = {
        "hits": {
            "total": {"value": 2},
            "hits": [
                {
                    "_index": "ta_channel",
                    "_source": _sample_channel(
                        "ch1", channel_last_refresh=1700000000
                    ),
                },
                {
                    "_index": "ta_channel",
                    "_source": _sample_channel(
                        "ch2", channel_last_refresh=1700000000
                    ),
                },
            ],
        }
    }
    video_es_response = {
        "aggregations": {
            "by_channel": {"buckets": [{"key": "ch1", "doc_count": 9}]}
        }
    }
    download_es_response = {
        "aggregations": {
            "by_channel": {"buckets": [{"key": "ch2", "doc_count": 4}]}
        }
    }

    def fake_es_wrap(path):
        mock_es = Mock()
        if path == "ta_channel/_search/":
            mock_es.get.return_value = (channel_es_response, 200)
        elif path == "ta_video/_search":
            mock_es.get.return_value = (video_es_response, 200)
        elif path == "ta_download/_search":
            mock_es.get.return_value = (download_es_response, 200)
        else:
            raise AssertionError(f"Unexpected ES path: {path}")
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    factory = APIRequestFactory()
    request = factory.get("/api/channel/")
    user = Mock(is_authenticated=True, id=1)
    force_authenticate(request, user=user)

    response = ChannelApiListView.as_view()(request)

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
    calls = []
    responses = [
        (
            {
                "aggregations": {
                    "by_channel": {
                        "after_key": {"channel_id": "ch1"},
                        "buckets": [
                            {"key": {"channel_id": "ch1"}, "doc_count": 5}
                        ],
                    }
                }
            },
            200,
        ),
        (
            {
                "aggregations": {
                    "by_channel": {
                        "buckets": [
                            {"key": {"channel_id": "ch2"}, "doc_count": 2}
                        ]
                    }
                }
            },
            200,
        ),
    ]

    def fake_es_wrap(path):
        assert path == "ta_video/_search"
        mock_es = Mock()

        def get(data):
            calls.append(data)
            return responses[len(calls) - 1]

        mock_es.get = get
        return mock_es

    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    result = get_all_indexed_video_counts(batch_size=1000)

    assert result == {"ch1": 5, "ch2": 2}
    assert len(calls) == 2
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


def test_channel_api_list_view_has_videos_true(monkeypatch):
    """has_videos=true filters by indexed channels and reuses counts"""
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)

    recorded_queries = []
    video_calls = 0

    def fake_es_wrap(path):
        nonlocal video_calls
        mock_es = Mock()
        if path == "ta_video/_search":
            video_calls += 1
            mock_es.get.return_value = (
                {
                    "aggregations": {
                        "by_channel": {
                            "buckets": [
                                {"key": {"channel_id": "ch2"}, "doc_count": 3},
                                {"key": {"channel_id": "ch1"}, "doc_count": 9},
                            ]
                        }
                    }
                },
                200,
            )
        elif path == "ta_channel/_search/":

            def get(data):
                recorded_queries.append(data)
                return (
                    {
                        "hits": {
                            "total": {"value": 2},
                            "hits": [
                                {
                                    "_index": "ta_channel",
                                    "_source": _sample_channel(
                                        "ch1", channel_last_refresh=1700000000
                                    ),
                                },
                                {
                                    "_index": "ta_channel",
                                    "_source": _sample_channel(
                                        "ch2", channel_last_refresh=1700000000
                                    ),
                                },
                            ],
                        }
                    },
                    200,
                )

            mock_es.get = get
        elif path == "ta_download/_search":
            mock_es.get.return_value = (
                {"aggregations": {"by_channel": {"buckets": []}}},
                200,
            )
        else:
            raise AssertionError(f"Unexpected ES path: {path}")
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    factory = APIRequestFactory()
    request = factory.get("/api/channel/?has_videos=true")
    user = Mock(is_authenticated=True, id=1)
    force_authenticate(request, user=user)

    response = ChannelApiListView.as_view()(request)

    assert response.status_code == 200
    assert video_calls == 1
    assert recorded_queries[0]["sort"] == [
        {"channel_name.keyword": {"order": "asc"}}
    ]
    assert recorded_queries[0]["query"] == {
        "bool": {"must": [{"terms": {"channel_id": ["ch1", "ch2"]}}]}
    }
    assert response.data["data"][0]["channel_indexed_videos"] == 9
    assert response.data["data"][1]["channel_indexed_videos"] == 3


def test_channel_api_list_view_has_videos_false_with_filter(monkeypatch):
    """has_videos=false combines with subscription filter via bool AND"""
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)

    recorded_queries = []

    def fake_es_wrap(path):
        mock_es = Mock()
        if path == "ta_video/_search":
            mock_es.get.return_value = (
                {
                    "aggregations": {
                        "by_channel": {
                            "buckets": [
                                {"key": {"channel_id": "ch1"}, "doc_count": 5}
                            ]
                        }
                    }
                },
                200,
            )
        elif path == "ta_channel/_search/":

            def get(data):
                recorded_queries.append(data)
                return (
                    {
                        "hits": {
                            "total": {"value": 1},
                            "hits": [
                                {
                                    "_index": "ta_channel",
                                    "_source": _sample_channel(
                                        "ch2", channel_last_refresh=1700000000
                                    ),
                                }
                            ],
                        }
                    },
                    200,
                )

            mock_es.get = get
        elif path == "ta_download/_search":
            mock_es.get.return_value = (
                {
                    "aggregations": {
                        "by_channel": {
                            "buckets": [{"key": "ch2", "doc_count": 2}]
                        }
                    }
                },
                200,
            )
        else:
            raise AssertionError(f"Unexpected ES path: {path}")
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    factory = APIRequestFactory()
    request = factory.get("/api/channel/?has_videos=false&filter=subscribed")
    user = Mock(is_authenticated=True, id=1)
    force_authenticate(request, user=user)

    response = ChannelApiListView.as_view()(request)

    assert response.status_code == 200
    assert recorded_queries[0]["query"] == {
        "bool": {
            "must": [{"term": {"channel_subscribed": {"value": True}}}],
            "must_not": [{"terms": {"channel_id": ["ch1"]}}],
        }
    }
    assert response.data["data"][0]["channel_id"] == "ch2"
    assert response.data["data"][0]["channel_indexed_videos"] == 0
    assert response.data["data"][0]["channel_pending_videos"] == 2


def test_channel_api_list_view_has_videos_true_empty_match(monkeypatch):
    """has_videos=true with zero indexed videos returns empty paginated list"""
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)

    def fake_es_wrap(path):
        assert path == "ta_video/_search"
        mock_es = Mock()
        mock_es.get.return_value = (
            {"aggregations": {"by_channel": {"buckets": []}}},
            200,
        )
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    factory = APIRequestFactory()
    request = factory.get("/api/channel/?has_videos=true")
    user = Mock(is_authenticated=True, id=1)
    force_authenticate(request, user=user)

    response = ChannelApiListView.as_view()(request)

    assert response.status_code == 200
    assert response.data["data"] == []
    assert response.data["paginate"]["total_hits"] == 0


def test_channel_api_list_view_has_videos_false_no_indexed_videos(monkeypatch):
    """has_videos=false with empty ta_video omits must_not and reuses {}"""
    config = Mock()
    config.return_value.get_value.return_value = 12
    monkeypatch.setattr("common.src.index_generic.UserConfig", config)

    recorded_queries = []
    video_calls = 0

    def fake_es_wrap(path):
        nonlocal video_calls
        mock_es = Mock()
        if path == "ta_video/_search":
            video_calls += 1
            mock_es.get.return_value = (
                {"aggregations": {"by_channel": {"buckets": []}}},
                200,
            )
        elif path == "ta_channel/_search/":

            def get(data):
                recorded_queries.append(data)
                return (
                    {
                        "hits": {
                            "total": {"value": 1},
                            "hits": [
                                {
                                    "_index": "ta_channel",
                                    "_source": _sample_channel(
                                        "ch1", channel_last_refresh=1700000000
                                    ),
                                }
                            ],
                        }
                    },
                    200,
                )

            mock_es.get = get
        elif path == "ta_download/_search":
            mock_es.get.return_value = (
                {"aggregations": {"by_channel": {"buckets": []}}},
                200,
            )
        else:
            raise AssertionError(f"Unexpected ES path: {path}")
        return mock_es

    monkeypatch.setattr("common.views_base.ElasticWrap", fake_es_wrap)
    monkeypatch.setattr("channel.src.video_counts.ElasticWrap", fake_es_wrap)

    factory = APIRequestFactory()
    request = factory.get("/api/channel/?has_videos=false")
    user = Mock(is_authenticated=True, id=1)
    force_authenticate(request, user=user)

    response = ChannelApiListView.as_view()(request)

    assert response.status_code == 200
    assert video_calls == 1
    assert recorded_queries[0]["query"] == {"bool": {"must": []}}
    assert response.data["data"][0]["channel_indexed_videos"] == 0
