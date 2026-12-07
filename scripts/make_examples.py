"""Regenerate the sample files in examples/ by calling the real MCP tools.
No model or API key involved: this shows what the tools produce.

    OUTPUT_DIR=examples python scripts/make_examples.py
"""

import asyncio

from salesdesk.mcp_client import MCPToolProvider


async def main() -> None:
    async with MCPToolProvider.connect() as t:
        vm = await t.call("run_value_model", {
            "company": "Northwind Logistics", "users": 600, "hours_saved_per_user_per_week": 1.5,
            "loaded_hourly_cost": 55, "adoption_rate": 0.6, "annual_license_cost": 250000,
            "implementation_cost": 40000,
        })
        d = vm.data
        await t.call("create_slide_deck", {
            "company": "Northwind Logistics",
            "title": "Faster dispatch reporting with SalesDesk",
            "slides": [
                {"title": "What we heard", "bullets": [
                    "Dispatch reporting is manual across 30+ hubs",
                    "Shippers wait too long for quotes",
                    "Five legacy reporting systems being consolidated"]},
                {"title": "The proposal", "bullets": [
                    "AI assistant in Slack for dispatch and account teams",
                    "Auto-generated weekly hub reports",
                    "Quote drafts from CRM and Snowflake data"]},
                {"title": "The ROI case", "bullets": [
                    f"${d['annual_gross_savings']:,.0f} annual savings (360 active users)",
                    f"{d['roi_percent']}% three-year ROI",
                    f"Payback in {d['payback_months']} months"],
                 "notes": "Assumptions: 600 users, 60% adoption, 1.5 h/week saved, $55/h loaded cost."},
                {"title": "Next steps", "bullets": [
                    "4-week pilot in the two new Texas hubs",
                    "Success metric: hours saved per dispatcher",
                    "Executive sponsor: Chief Digital Officer"]},
            ],
        })
        await t.call("create_proposal_document", {
            "company": "Northwind Logistics",
            "title": "Dispatch reporting pilot proposal",
            "sections": [
                {"heading": "Summary", "body": (
                    "A four-week pilot of SalesDesk in Northwind's two new Texas hubs, projected to save "
                    f"${d['annual_gross_savings']:,.0f} per year at full rollout.")},
                {"heading": "Scope", "bullets": [
                    "Weekly hub performance reports generated automatically",
                    "Quote drafting assistant for account managers",
                    "Slack-native, connected to Salesforce and Snowflake"]},
                {"heading": "Value", "body": (
                    f"Three-year ROI of {d['roi_percent']}% with payback in {d['payback_months']} months. "
                    "See the attached value model for assumptions.")},
            ],
        })


if __name__ == "__main__":
    asyncio.run(main())
