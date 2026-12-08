"""live per-channel indexed video and pending download counts"""

from common.src.es_connect import ElasticWrap


def _fetch_channel_counts(
    index: str, channel_field: str, query: dict, channel_ids: list[str]
) -> dict[str, int]:
    """query elasticsearch terms agg and return counts by channel_id"""
    if not channel_ids:
        return {}

    data = {
        "size": 0,
        "query": query,
        "aggs": {
            "by_channel": {
                "terms": {
                    "field": channel_field,
                    "size": len(channel_ids),
                }
            }
        },
    }
    response, _ = ElasticWrap(f"{index}/_search").get(data=data)
    buckets = (
        response.get("aggregations", {})
        .get("by_channel", {})
        .get("buckets", [])
    )
    return {bucket["key"]: bucket["doc_count"] for bucket in buckets}


def get_indexed_video_counts(channel_ids: list[str]) -> dict[str, int]:
    """return indexed video counts keyed by channel_id"""
    return _fetch_channel_counts(
        "ta_video",
        "channel.channel_id",
        {"terms": {"channel.channel_id": channel_ids}},
        channel_ids,
    )


def get_pending_download_counts(channel_ids: list[str]) -> dict[str, int]:
    """return pending download counts keyed by channel_id"""
    query = {
        "bool": {
            "filter": [
                {"term": {"status": "pending"}},
                {"terms": {"channel_id": channel_ids}},
            ]
        }
    }
    return _fetch_channel_counts(
        "ta_download", "channel_id", query, channel_ids
    )


def attach_video_counts(channels: list[dict]) -> None:
    """attach indexed and pending video counts to each channel in place"""
    if not channels:
        return

    channel_ids = [channel["channel_id"] for channel in channels]
    indexed_counts = get_indexed_video_counts(channel_ids)
    pending_counts = get_pending_download_counts(channel_ids)
    for channel in channels:
        channel_id = channel["channel_id"]
        channel["channel_indexed_videos"] = indexed_counts.get(channel_id, 0)
        channel["channel_pending_videos"] = pending_counts.get(channel_id, 0)
