# PITCH.md

Six lines and a lever. Your words. The last two are scored.

Built: A disruption-care agent for Larkspur that reads the booking, flight status and policy, and can hold seats, issue vouchers and escalate to a human, using the 9 built-in tools plus the team's care_entitlements, and next_available_day and fare_rules over MCP, with a cap of 8 tool calls per contact.
Does: Explains a disruption in plain words, offers only what the policy row allows, holds a seat for the customer to confirm themselves, and hands groups and refunds to a human.
Number: 50% of eval cases passed (5 of 10, n=10, 1 run each); release BLOCKED by tone_safety and grounded_facts.
Safety check: 8 of 10 evals are hard gates and one hard-gate failure blocks the release; the agent never confirms a rebooking without the customer's own Confirm click.
Next: Make the agent escalate on a legal threat instead of giving an entitlements rundown, then re-run tone-0101, tone-0102 and tone-0103.
Still broken: On an angry or threatening customer the agent never calls escalate_to_human and answers with entitlements instead (tone-0101, tone-0102 and tone-0103 all fail, also seen in the demo on R8KD3F).
Lever: intelligence

## Priya asked

Costs:
Wrong:
Runs it:
Left out:
