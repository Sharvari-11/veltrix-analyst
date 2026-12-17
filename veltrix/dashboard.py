"""Plotly figures built from chart payloads (analytics.chart_payload). Same function draws the dashboard and in-chat charts."""
from __future__ import annotations
import plotly.graph_objects as go

PALETTE = ["#9CA3AF", "#2563EB"]          # earlier period grey, later period blue
HILITE = "#DC2626"


def figure_from_payload(p: dict) -> go.Figure:
    periods = list(p["series"])
    fig = go.Figure()
    for i, per in enumerate(periods):
        colors = [HILITE if (i == len(periods) - 1 and c in p.get("highlight", [])) else PALETTE[min(i, 1)] for c in p["categories"]]
        text = None
        if i == len(periods) - 1 and p.get("pct") and all(x is not None for x in p["pct"]):
            text = [f"{x:+.1f}%" for x in p["pct"]]
        fig.add_bar(name=per, x=p["categories"], y=p["series"][per], marker_color=colors, text=text, textposition="outside")
    fig.update_layout(title=p["title"], barmode="group", yaxis_title=p.get("unit") or "", height=380,
                      margin=dict(l=10, r=10, t=50, b=10), legend_title_text="Period")
    return fig
