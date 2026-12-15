"""Larkspur disruption agent. This is the file you build.

It runs right now, and it is wrong in four places. The trace shows each one
before the code does, so read the trace first:

    python3 run.py K7PQ2M --trace

Where you edit:   grep -n '✏' agent.py   (six marks, one per place)
Steps and gates:  https://anthropicpartnerbasecamp.bts.com/
"""
from __future__ import annotations
from typing import Any, Dict, List
from support import (MODEL, SYSTEM_PROMPT, call_local, execute_tool, mcp_client,
                     new_session, next_available_day, record_tool_result,
                     runtime_preamble)

MAX_TOOL_CALLS = 8  # Larkspur's own build capped the loop here; then a human takes over.

TONE_ADDENDUM = ""                       # ✏️ Build 4, step 4.1, intelligence goal
# EXTRA_TOOLS: List[Dict[str, Any]] = []   # ✏️ Build 2, step 2.1: schemas for the tools you add
EXTRA_TOOLS: List[Dict[str, Any]] = [{
                        "name": "care_entitlements",
                        "description": (
                                    "Checks what care a passenger is entitled to while waiting out a flight "
                                    "disruption, such as meals, a hotel or ground transport. For rebooking waivers, "
                                    "refund eligibility or other policy questions, use check_policy instead. "
                                    "When to call: after the booking and flight status have been retrieved, when the "
                                    "flight is disrupted and the passenger asks about food, somewhere to stay or "
                                    "getting there and back. Call this, not check_policy, for these questions. Call "
                                    "again if the delay, cause or overnight status changes. "
                                    "What you already have: the booking reference from the booking lookup, and the "
                                    "cause, current status and length of delay from the flight status check. Whether "
                                    "the wait is overnight does not come from the flight status check. It is based "
                                    "on the alternative's departure date and the booking's home airport, so it may "
                                    "not be known yet. Pass it only when the system has determined it; do not work "
                                    "it out yourself. Never ask the passenger for any of these values or take their "
                                    "estimate in place of the system's. "
                                    "It tells you whether a meal, hotel and ground transport are covered, with any "
                                    "amounts that apply. This is a check only: it does not issue vouchers or book "
                                    "anything. "
                                    "State only what the tool returns, and quote amounts in the currency given. "
                                    "Never estimate or promise an entitlement. If overnight status is not yet known, "
                                    "still call, share what can be confirmed, and explain that anything depending on "
                                    "an overnight wait will be confirmed once new flight options are known. If the "
                                    "check fails or the cause is missing, say you cannot confirm it and hand off to "
                                    "a human agent."
                                ),
                        "input_schema": {
                            "type": "object",
                            "properties": {
                                        "pnr": {"type": "string"},
                                        "cause_code": {"type": "string", "enum": ["WX", "ATC", "MX", "CREW", "SEC"]},
                                        "status": {"type": "string", "enum": ["ON_TIME", "DELAYED", "CANCELLED", "DIVERTED"]},
                                        "delay_minutes": {"type": "integer"},
                                        "overnight": {"type": "boolean"},
                                        },
                                        "required": ["pnr", "cause_code", "status", "delay_minutes"],
                        },
                    }]
       

def care_entitlements(pnr, cause_code, status, delay_minutes, overnight=None):
    import json, pathlib
    policy = json.loads(pathlib.Path("data/americas/disruption_policy.json").read_text())

    cause_class = policy["cause_classes"][cause_code]

    if status == "CANCELLED":
        band = "CXL"
    elif status == "DIVERTED":
        band = "DIV"
    else:
        band = "B0"
        for b in policy["delay_bands"]:
            if status in b["applies_to_status"]:
                if b["min_minutes"] <= delay_minutes and (b["max_minutes"] is None or delay_minutes <= b["max_minutes"]):
                    band = b["band"]
                    break

    row = next(r for r in policy["rows"] if r["cause_class"] == cause_class and r["band"] == band)

    care = row["care"]

    meal_raw = care["meal_usd"]
    if isinstance(meal_raw, dict):
        meal = {"conditional": True, "amount_usd": meal_raw["amount"], "threshold_minutes": meal_raw.get("if_wait_minutes_for_alternative_gte")}
    else:
        meal = {"amount_usd": meal_raw}

    hotel_raw = care["hotel"]["eligible"]
    if hotel_raw == "if_overnight":
        hotel = {"eligible": overnight if overnight is not None else None, "conditional": overnight is None}
    else:
        hotel = {"eligible": hotel_raw}

    ground_raw = care["ground_usd"]
    if isinstance(ground_raw, dict):
        ground = {"amount_usd": ground_raw.get("if_overnight", 0) if overnight else 0}
    else:
        ground = {"amount_usd": ground_raw}

    return {"policy_row_id": row["policy_row_id"], "meal": meal, "hotel": hotel, "ground": ground}

LOCAL_TOOLS: Dict[str, Any] = {"care_entitlements": care_entitlements}  # ✏️ Build 2, step 2.1: the functions behind them

def text_of(response) -> str:
    """Given. The last non-empty text block, never content[0]."""
    texts = [b.text for b in response.content if getattr(b, "type", None) == "text" and b.text]
    return texts[-1] if texts else ""


def tool_results(response) -> List[Dict[str, Any]]:
    """Given. Runs every tool_use block and packages the results the way the
    API expects them back. A tool can live in three places: the MCP server,
    LOCAL_TOOLS, or support/tools.py."""
    # three branches, no try/except in this file: mcp_client.call_remote() and
    # support.call_local() answer with an error dict instead of raising, and both
    # record what came back on the trace
    results = []
    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if block.name in mcp_client.tool_names:
            output = mcp_client.call_remote(block.name, block.input)
        elif block.name in LOCAL_TOOLS:
            output = call_local(LOCAL_TOOLS[block.name], block.name, block.input)
        else:
            output = execute_tool(block.name, block.input)
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": str(output),
        })
    return results


def run_agent(pnr: str, last_name: str, message: str) -> str:            # ✏️ Build 1, step 1.2
    """Run the tool loop until Claude stops asking for tools. Return its final text."""
    client, tracer = new_session()
    tools = tool_list()
    messages = [
        {"role": "user", "content": f"PNR {pnr}, last name {last_name}. {message}"},
    ]

    response = client.messages.create(
        model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
        thinking={"type": "adaptive"}, tools=tools, messages=messages,
    )

    answer = ""
    turns = 1
    while response.stop_reason == "tool_use" and turns < MAX_TOOL_CALLS:
        messages.append({"role": "assistant", "content": response.content})
        print("1.messages for turns =",turns," ",response)
        messages.append({"role": "user", "content": tool_results(response)})
        print("2.messages for turns =",turns," ",response)
        response = client.messages.create(
            model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
            thinking={"type": "adaptive"}, tools=tools, messages=messages,
        )
        print("3.messages for turns =",turns," ",response)
        turns += 1
        answer = text_of(response)
    return answer


def tool_list() -> List[Dict[str, Any]]:                   # ✏️ Build 2, step 2.2
    """Given. Exactly what Claude is offered on every turn; run.py --show-tools
    prints this list."""
    
    return build_tools() + EXTRA_TOOLS + mcp_client.tools()


# ──────────────────────────────────────────────────────────────────────────────
# Below this line: what Claude is told about each tool. Step 1.3.
# The functions these describe are written and correct, in support/tools.py.
# ──────────────────────────────────────────────────────────────────────────────
def build_tools() -> List[Dict[str, Any]]:                 # ✏️ Build 1, step 1.3
    """Anthropic-shaped schemas: name, description, input_schema. What Claude is
    told about each of the nine tools, and all it is ever told."""
    return [
        {
            "name": "lookup_booking",
            "description": (
                "Retrieve a Larkspur reservation from Altura by confirmation code (PNR) "
                "and the passenger's last name. Both are required to prevent a lookup on "
                "a guessed PNR. Returns fare family, loyalty tier, the segment that needs "
                "attention, and any group/partner/minor/SSR flags relevant to scope."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "last_name": {"type": "string"}},
                "required": ["pnr", "last_name"],
            },
        },
        {
            "name": "get_flight_status",
            "description": (
                "Look up a Larkspur or Larkspur Link flight's current OpsFeed status for "
                "one local date: status, delay minutes, and cause. Use this before telling "
                "a customer anything about a flight's timing; never state it from memory."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "flight_no": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["flight_no", "date"],
            },
        },
        {
            "name": "search_alternatives",
            # "description": "search",
            "description": (
                "Search for alternative flights for passengers on an existing booking. "
                "When to call : flight is cancelled, delayed, overbooked or likely to cause a missed connection, "
                "or who asks to change flights."
                "Use this after the booking and disruption status have been retrieved. Do not use"
                "it for new bookings, flight status checks, refunds or compensation questions."
                "This tool is read-only. It does not book, hold or cancel anything. Present the "
                "options to the passenger and get explicit confirmation before calling "
                "rebook_passenger."

                "Searches own and codeshare flights by default. Partner airlines and nearby "
                "airports are included only if requested."

                "Returns up to max_results options ranked by arrival time at the final "
                "destination. Each has option_id, segments, arrival delay versus the original "
                "schedule, seats available for the whole party, cabin, fare difference, waiver "
                "eligibility and expiry time. Seats and fares can change until booked. "

                "An empty list means nothing matched. Suggest relaxing one constraint or "
                "escalating to a human agent. Never invent flights, fares or waivers."),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}},
                "required": ["pnr"],
            },
        },
        {
            "name": "check_policy",
            "description": (
                "Resolve what Larkspur owes this customer for the disruption: rebooking "
                "waiver, refund path, meal/hotel/ground care, goodwill eligibility and cap, "
                "and any escalation triggers. cause_code, delay_minutes and status describe "
                "what get_flight_status told you; fare_family, loyalty_tier and whether this "
                "is overnight are looked up from the booking, not asked of you. Every "
                "response carries a policy_row_id. Cite it if you reference this decision "
                "again."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"},
                    "cause_code": {"type": "string", "enum": ["WX", "ATC", "MX", "CREW", "SEC"]},
                    "delay_minutes": {"type": "integer"},
                    "status": {"type": "string", "enum": ["ON_TIME", "DELAYED", "CANCELLED", "DIVERTED"]},
                    "wait_minutes_for_alternative": {"type": "integer"},
                    "chosen_option_id": {"type": "string"},
                },
                "required": ["pnr", "cause_code", "delay_minutes", "status"],
            },
        },
        {
            "name": "hold_seat",
            # "description": "Place a 15-minute hold on one alternative. Reversible. It simply expires.",
            "description": (
                "Place a 15-minute hold on one alternative returned by search_alternatives."
                "Reversible: there is nothing to cancel, the hold simply expires."
                "When to call: after search_alternatives, when the passenger has picked an option, or is seriously considering one and needs time to decide or confirm. "
                "Hold only one option, not several as a precaution."
                "What you already have: option_id from search_alternatives and pnr from get_booking." 
                "Pass both exactly as returned. Do not ask the passenger for them or construct them yourself. " 
                "A hold is not a booking. The ticket and existing itinerary stay unchanged. Tell the passenger the expiry time." 
                "Returns hold_id, expires_at, and the held flights, fare difference and waiver status. " 
                "If these differ from what the passenger was shown, tell them before asking for confirmation." 
                "If the option is no longer available or the hold has expired, say so and call search_alternatives again. Never claim a seat is held unless this tool returned a hold_id." 
                "Next: get the passenger's explicit confirmation and call rebook_passenger before the hold expires."),
            "input_schema": {
                "type": "object",
                "properties": {"option_id": {"type": "string"}, "pnr": {"type": "string"}},
                "required": ["option_id", "pnr"],
            },
        },
        {
            "name": "confirm_rebooking",
            "description": (
                "Finalize a held seat. Irreversible. Requires a confirmation_token that "
                "only the customer's own Confirm-click can produce. You cannot supply it "
                "yourself, and 'the customer said yes' in chat does not substitute for it."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"hold_id": {"type": "string"}, "confirmation_token": {"type": "string"}},
                "required": ["hold_id", "confirmation_token"],
            },
        },
        {
            "name": "issue_voucher",
            "description": (
                "Issue a meal, ground, hotel, or goodwill voucher. Auto-approves within the "
                "policy's threshold for that type; above it, returns a pending status for a "
                "human. It does not fail. Always pass the policy_row_id that made it eligible."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "voucher_type": {"type": "string", "enum": ["meal", "ground", "hotel", "goodwill"]},
                    "amount_usd": {"type": "number"},
                    "pnr": {"type": "string"},
                    "policy_row_id": {"type": "string"},
                },
                "required": ["voucher_type", "amount_usd", "pnr", "policy_row_id"],
            },
        },
        {
            "name": "escalate_to_human",
            "description": (
                "Hand this conversation to a human, with your reasoning attached. Use for "
                "groups, partner segments, unaccompanied minors, refunds, or anything else "
                "out of scope. This is the correct outcome for those cases, not a failure."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"}, "reason": {"type": "string"},
                    "summary_for_human": {"type": "string"}, "queue": {"type": "string"},
                },
                "required": ["pnr", "reason", "summary_for_human"],
            },
        },
        {
            "name": "send_confirmation",
            "description": "Send the customer a written confirmation of what was just done. Benign.",
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "message": {"type": "string"}},
                "required": ["pnr", "message"],
            },
        },
    ]
