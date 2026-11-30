"""Line icons for the agents, drawn as inline SVG so they take the page's colours and need no image files."""


def _svg(body: str) -> str:
    return ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + "</svg>")


ICONS = {
    # a hub wired to three nodes
    "Orchestrator": _svg('<circle cx="12" cy="12" r="3"/><circle cx="5" cy="5" r="2"/><circle cx="19" cy="5" r="2"/>'
                         '<circle cx="12" cy="20" r="2"/><path d="M6.5 6.5l3.3 3.3M17.5 6.5l-3.3 3.3M12 15v3"/>'),
    # microphone
    "Transcript Agent": _svg('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>'),
    # bar chart
    "Financials Agent": _svg('<path d="M4 20h16M7 20v-6M12 20V6M17 20v-9"/>'),
    # target
    "Guidance & KPI Agent": _svg('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
    # pulse line
    "Tone Agent": _svg('<path d="M3 12h4l2-6 4 12 2-6h6"/>'),
    # magnifier with a tick
    "Fact-Check Agent": _svg('<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11l2 2 4-4"/>'),
    # document
    "Report Agent": _svg('<path d="M6 3h8l4 4v14H6zM14 3v4h4M9 13h6M9 17h6"/>'),
}
