"""Check real HTTP and MCP clients against one running local server."""
import asyncio
from fractions import Fraction
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main(base):
    async with httpx.AsyncClient(base_url=base, timeout=180) as http:
        response = await http.get("/v1/rules", params={"query": "ITA-122.5-1-AI"})
        response.raise_for_status()
        rule = next(r for r in response.json()["rules"] if r["id"] == "ITA-122.5-1-AI")
        request = {"key": rule["key"], "check": "formula", "facts": {}}
        missing = (await http.post("/v1/evaluate", json=request)).json()
        assert missing["status"] == "needs_facts" and set(missing["missing"]) == {"inc", "incQR"}
        request["facts"] = {"inc": {"num": "8500", "den": "1"}, "incQR": {"num": "23500", "den": "1"}}
        response = await http.post("/v1/evaluate", json=request)
        response.raise_for_status()
        arithmetic = response.json()
        assert arithmetic["status"] == "evaluated", arithmetic
        assert Fraction(int(arithmetic["value"]["num"]), int(arithmetic["value"]["den"])) == Fraction(32000)
        criminal = (await http.get("/v1/rules", params={"query": "AttendanceEvidenceB:CC-714"})).json()
        rule = next(r for r in criminal["rules"] if r["id"] == "CC-714")
        spec = next(s for s in rule["condition_checks"] if s["id"] == "remoteWitnessCond")
        facts = dict.fromkeys(spec["required"], False)
        for field in ("route", "refusal", "assurance", "legalPurpose"):
            facts[field] = None
        facts["consideredFactors"] = []
        facts["daysFromNoticeToScheduledTestimony"] = 0
        facts["partXXIICommissionerMatter"] = True
        facts["civilPracticeCanBeFollowed"] = True
        criminal_request = {"key": rule["key"], "check": spec["id"], "facts": facts}
        criminal_answer = (await http.post("/v1/evaluate", json=criminal_request)).json()
        assert criminal_answer["status"] == "evaluated" and criminal_answer["value"] is True, criminal_answer

        rebate_request = {
            "key": "CaLaw.Rules.EtaRebates:ETA-259.2-2",
            "check": "formula",
            "facts": {"eligibleTax": {"num": "77", "den": "1"}},
        }
        rebate = await http.post("/v1/evaluate", json=rebate_request)
        rebate.raise_for_status()
        rebate_answer = rebate.json()
        assert rebate_answer["status"] == "evaluated", rebate_answer
        assert rebate_answer["value"] == {"num": "77", "den": "1"}, rebate_answer

    async with httpx.AsyncClient(timeout=180) as client:
        async with streamable_http_client(base + "/mcp", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert {"search_law", "evaluate_law"} <= {tool.name for tool in tools.tools}
                response = await session.call_tool("evaluate_law", arguments=request)
                assert not response.isError and response.structuredContent == arithmetic, response
                response = await session.call_tool("evaluate_law", arguments=criminal_request)
                assert not response.isError and response.structuredContent == criminal_answer, response
                response = await session.call_tool("evaluate_law", arguments=rebate_request)
                assert not response.isError and response.structuredContent == rebate_answer, response
    print("HTTP and MCP agreed on Income Tax Act, Criminal Code, and Excise Tax Act checks.")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
