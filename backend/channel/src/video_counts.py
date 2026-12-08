"""live per-channel indexed video counts from ta_video"""

from common.src.es_connect import ElasticWrap


def get_indexed_video_counts(channel_ids: list[str]) -> dict[str, int]:
    """return indexed video counts keyed by channel_id"""
    if not channel_ids:
        return {}

    data = {
        "size": 0,
        "query": {"terms": {"channel.channel_id": channel_ids}},
        "aggs": {
            "by_channel": {
                "terms": {
                    "field": "channel.channel_id",
                    "size": len(channel_ids),
                }
            }
        },
    }
    response, _ = ElasticWrap("ta_video/_search").get(data=data)
    buckets = (
        response.get("aggregations", {})
        .get("by_channel", {})
        .get("buckets", [])
    )
    return {bucket["key"]: bucket["doc_count"] for bucket in buckets}


def attach_video_counts(channels: list[dict]) -> None:
    """attach channel_indexed_videos to each channel dict in place"""
    if not channels:
        return

    channel_ids = [channel["channel_id"] for channel in channels]
    counts = get_indexed_video_counts(channel_ids)
    for channel in channels:
        channel["channel_indexed_videos"] = counts.get(
            channel["channel_id"], 0
        )
