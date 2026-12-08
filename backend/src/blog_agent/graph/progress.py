"""Progress events for the UI, sent through the LangGraph custom stream."""

from langgraph.config import get_stream_writer

_OUTSIDE_RUN = "outside of a runnable context"


def report(kind: str, **data: object) -> None:
    """Emit {"kind": kind, **data}; does nothing outside a graph run."""
    try:
        writer = get_stream_writer()
    except RuntimeError as exc:
        if _OUTSIDE_RUN not in str(exc):
            raise
        return
    writer({"kind": kind, **data})
