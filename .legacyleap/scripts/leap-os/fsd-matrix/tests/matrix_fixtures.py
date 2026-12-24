"""A small, valid FSD written the way section writers write it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FSD = ROOT.parent / "fsd"
for path in (ROOT, FSD):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from blocknote_units import build_section  # noqa: E402

SECTIONS_JSON = FSD / "sections.json"

# section_key -> list of (block text, [(cited sentence, confidence)])
FSD_TEXT = {
    "core_business_functions": [
        (
            "**Order Placement**\nCustomers place orders for stock items. "
            "Order Placement applies the Credit Limit rule. "
            "An order cannot be confirmed until Payment Authorisation succeeds.",
            [("Order Placement applies the Credit Limit rule.", 0.9),
             ("An order cannot be confirmed until Payment Authorisation succeeds.", 0.7)],
        ),
        (
            "**Payment Authorisation**\nPayment Authorisation checks funds with the card provider.",
            [("Payment Authorisation checks funds with the card provider.", 0.95)],
        ),
        (
            "**Invoicing**\nInvoicing creates Invoice records when an order ships.",
            [("Invoicing creates Invoice records when an order ships.", 0.5)],
        ),
        ("**Collections**\nCollections works from open Invoices.", []),
    ],
    "business_logic": [
        ("**Credit Limit**\nOrders above the customer credit limit are held for review.", []),
    ],
    "business_data_types": [
        ("**Invoice** — A bill sent to the customer for shipped goods.", []),
    ],
    "who_uses_it": [
        ("**Customer** — Places orders and pays invoices.", []),
    ],
    "glossary": [
        ("**Order** — A customer request for goods.", []),
    ],
}
# (journey_type, journey_name, parent_journey, body)
JOURNEYS = [("primary", "Place an Order", None, "The customer places an order through Order Placement.")]


def _pair(key: str, blocks, template_path: str, journeys=JOURNEYS):
    section = {
        "template_path": template_path,
        "blocks": [
            {"block_id": f"blk_{key}_{i:04d}", "block_index": i, "text": text}
            for i, (text, _) in enumerate(blocks, start=1)
        ],
    }
    citations, units, n = {}, [], 0
    for i, (_, cited) in enumerate(blocks, start=1):
        for sentence, confidence in cited:
            n += 1
            cid = f"cite-{key}-{n:04d}"
            citations[cid] = {
                "confidence": confidence,
                "sources": [{"id": f"part-{key}-{n}", "type": "code", "name": "X.java",
                             "path": "src/X.java", "lineStart": 1, "lineEnd": 9}],
            }
            units.append({"block_id": f"blk_{key}_{i:04d}", "type": "paragraph",
                          "content": [{"type": "text", "text": sentence, "styles": {"citation": cid}}]})
    lineage = {"section_key": key, "services": {"service_names": [], "edge_ids": []},
               "citations": citations, "units": units}
    if key == "primary_user_journeys":
        section["journey_blocks"] = [
            {"journey_type": kind, "journey_name": name, **({"parent_journey": parent} if parent else {})}
            for kind, name, parent, _ in journeys
        ]
    return build_section(section, lineage)


def write_fsd(sections_dir: Path, overrides=None, journeys=JOURNEYS) -> None:
    sections = json.loads(SECTIONS_JSON.read_text(encoding="utf-8"))
    text = {**FSD_TEXT, **(overrides or {})}
    text["primary_user_journeys"] = [(body, []) for *_, body in journeys]
    sections_dir.mkdir(parents=True, exist_ok=True)
    for key in sections["order"]:
        blocks = text.get(key) or [(f"Placeholder text for {key.replace('_', ' ')}.", [])]
        section, lineage = _pair(key, blocks, sections["sections"][key]["template_path"], journeys)
        (sections_dir / f"{key}.json").write_text(json.dumps(section))
        (sections_dir / f"{key}.lineage.json").write_text(json.dumps(lineage))

