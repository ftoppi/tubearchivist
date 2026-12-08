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


def _collect_composite_counts(
    index: str,
    field: str,
    query: dict | None = None,
    batch_size: int = 1000,
) -> dict[str, int]:
    """collect all channel doc counts via composite aggregation pagination"""
    counts: dict[str, int] = {}
    after_key = None

    while True:
        composite: dict = {
            "size": batch_size,
            "sources": [{"channel_id": {"terms": {"field": field}}}],
        }
        if after_key:
            composite["after"] = after_key

        data: dict = {
            "size": 0,
            "aggs": {"by_channel": {"composite": composite}},
        }
        if query is not None:
            data["query"] = query

        response, _ = ElasticWrap(f"{index}/_search").get(data=data)
        by_channel = response.get("aggregations", {}).get("by_channel", {})
        buckets = by_channel.get("buckets", [])
        if not buckets:
            break

        for bucket in buckets:
            counts[bucket["key"]["channel_id"]] = bucket["doc_count"]

        after_key = by_channel.get("after_key")
        if not after_key:
            break

    return counts


def get_all_indexed_video_counts(batch_size: int = 1000) -> dict[str, int]:
    """return indexed video counts for all channels having videos"""
    return _collect_composite_counts(
        "ta_video", "channel.channel_id", batch_size=batch_size
    )


def get_all_pending_download_counts(batch_size: int = 1000) -> dict[str, int]:
    """return pending download counts for all channels having queue items"""
    return _collect_composite_counts(
        "ta_download",
        "channel_id",
        query={"term": {"status": "pending"}},
        batch_size=batch_size,
    )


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


def attach_video_counts(
    channels: list[dict],
    indexed_counts: dict[str, int] | None = None,
    pending_counts: dict[str, int] | None = None,
) -> None:
    """attach indexed and pending video counts to each channel in place"""
    if not channels:
        return

    channel_ids = [channel["channel_id"] for channel in channels]
    if indexed_counts is None:
        indexed_counts = get_indexed_video_counts(channel_ids)
    if pending_counts is None:
        pending_counts = get_pending_download_counts(channel_ids)
    for channel in channels:
        channel_id = channel["channel_id"]
        channel["channel_indexed_videos"] = indexed_counts.get(channel_id, 0)
        channel["channel_pending_videos"] = pending_counts.get(channel_id, 0)
