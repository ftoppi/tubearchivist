"""tests for live per-channel indexed video counts"""

# pylint: disable=redefined-outer-name
# flake8: noqa: E402

import os
from unittest.mock import Mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from channel.serializers import ChannelListSerializer, ChannelSerializer
from channel.src.video_counts import (
    attach_video_counts,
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
